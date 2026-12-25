"""The single write path. All three ingest paths converge here.

The PRD names no home for dedup matching, field-level merge policy, or its own
open question Q2 ("if two sources disagree on mw_planned, which wins?"), so this
module exists outside the PRD's file layout. Putting it in `normalize.py` would
break that module's side-effect-free, one-function-per-field contract.

The central design choice: **project fields are recomputed from the full set of
`source.claims`, not merged incrementally.** Each source records what it
asserts; after the source rows are written, every field is derived afresh from
all of them by a declared policy. Three consequences, all of which the PRD asks
for and none of which incremental merging gives you:

* **Idempotence.** Re-ingesting the same input recomputes the same values, so
  `updated_at` genuinely does not move. Incremental merge drifts on re-runs.
* **Order independence.** Ingesting PJM then news gives the same result as news
  then PJM. With incremental merge, whichever ran last quietly wins.
* **Q2 for free.** Both conflicting values persist in their own `source` rows;
  the project field takes the higher-weighted one; the disagreement is disclosed
  in `notes`. Nothing is destroyed to make the merge work.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dc_field
from dataclasses import replace as _dataclass_replace
from enum import Enum
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from tracker import confidence as conf
from tracker import exclude as exclude_mod
from tracker import keys as keys_mod
from tracker.dedup import (
    all_keys,
    customer_key,
    dedup_key,
    is_cross_granularity_match,
    looks_like_the_same_site,
    one_company,
)
from tracker.dedup import company_key as _party_key
from tracker.ingest.records import IngestRecord
from tracker.models import Event, Project, ProjectAlias, ProjectLead, Risk, Source, utcnow
from tracker.normalize import url_identity
from tracker.pairs import is_parked
from tracker.vocab import (
    AGENT_ONLY,
    DEFAULT_PHASE,
    OPEN_RISK_STATUS,
    PHASE_PROGRESSION,
    PHASE_TERMINAL,
    READING_REFUSALS,
    TRACKED_FIELDS,
    UNQUOTED_REASONS,
    WRITABLE_FIELDS,
    risk_precedence,
)

log = logging.getLogger(__name__)

#: Sort floor for a missing timestamp, so claim ordering never has to compare a
#: datetime against a string.
_EPOCH = _dt.datetime(1970, 1, 1)

#: Marks a note line as *derived* — recomputed from the current claims on every
#: upsert, so stale entries vanish on their own.
NOTE_PREFIX = "[tracker]"

#: Marks a note line as *contributed by a source* — a disclosure about one
#: citation, which accumulates rather than being regenerated. See _merge_notes.
SOURCE_NOTE_PREFIX = "[source]"

#: Derived lines only `upsert_record` can produce, because they describe the
#: *ingest* rather than the claims: which identity routed here, and which existing
#: row this one might duplicate. `recompute_from_sources` regenerates every other
#: derived line from the current claims and must not delete these on the way —
#: neither is recoverable from the row, and the duplicate proposal is the *only*
#: record that the identity question is still open.
_INGEST_ONLY_NOTES: tuple[str, ...] = (
    "possible duplicate of project #",
    "a record arriving as ",
)

#: The warning an ingest writes when a record looked like another row's twin.
_DUPLICATE_NOTE = re.compile(r"possible duplicate of project #(\d+)")


def _duplicate_standing(session: Session, project: Project, other: int) -> bool:
    """Whether a recorded "possible duplicate of #other" is still an open question."""
    return (
        other != project.id
        and session.get(Project, other) is not None
        and not is_parked(session, project.id, other)
    )


def standing_duplicate(session: Session, project: Project) -> int | None:
    """The row this one is recorded as possibly duplicating, if that still stands.

    The warning is written by an ingest, from the arriving record, and a re-derive
    cannot recompute it — it has no record — so it is kept (`_INGEST_ONLY_NOTES`).
    What was not kept was its consequence: the ingest caps such a row's confidence
    at 1, the re-derive and `tracker init` did not, so the row read 1 after every
    article and 3 again after every night, while its notes said "possible
    duplicate" throughout. This is what both re-derivations now read, so all three
    paths agree.
    """
    for line in (project.notes or "").splitlines():
        match = _DUPLICATE_NOTE.search(line) if line.startswith(NOTE_PREFIX) else None
        if match and _duplicate_standing(session, project, int(match.group(1))):
            return int(match.group(1))
    return None


def _settle_duplicate_note(session: Session, project: Project) -> int | None:
    """Drop a duplicate warning that no longer stands; return the id of one that does.

    Stale two ways, both measured on production: the other row was since merged
    away (24 of 62 warnings), or a person or model already ruled the pair out (8).
    Either way the question is answered, and a warning that outlives its answer
    goes on capping the row's confidence for nothing.
    """
    keep: list[str] = []
    standing: int | None = None
    for line in (project.notes or "").splitlines():
        match = _DUPLICATE_NOTE.search(line) if line.startswith(NOTE_PREFIX) else None
        if match is None:
            keep.append(line)
        elif _duplicate_standing(session, project, int(match.group(1))):
            standing = standing or int(match.group(1))
            keep.append(line)
    notes = "\n".join(keep) or None
    if notes != (project.notes or None):
        project.notes = notes
    return standing


class Policy(Enum):
    """How to pick one value for a field from several sources' claims."""

    #: Highest-weighted source wins; ties broken by most recently fetched.
    #: For contested quantitative facts.
    PREFER_WEIGHT = "prefer_weight"
    #: First non-null claim wins and is never overwritten. For identity fields,
    #: where churn is worse than staleness.
    FILL_ONLY = "fill_only"
    #: Largest claimed value. Energized capacity only grows as phases come online,
    #: and a source describing an earlier state should not walk it back.
    MAX = "max"
    #: Earliest claimed date. "First announced" means the first one anybody saw.
    MIN = "min"
    #: Furthest along the phase progression, unless a source asserts a terminal
    #: state (paused/cancelled), which overrides regardless of progression.
    PHASE = "phase"


#: Fields that are NOT merged from claims at all, because something else owns them.
#:
#: * `notes` is assembled by `_merge_notes` from derived and contributed lines.
#: * `blocker` is derived from the `risk` rows by `_derive_blocker`. Leaving it in
#:   the merge loop would make it unclearable: `_resolve` returns the existing value
#:   when a field has no claims, so a resolved obstacle could never go back to NULL.
#:   Sources still record a `blocker` claim, which is what keeps `source.fields`
#:   honest about which citation supports it — that value is written, never read.
DERIVED_FIELDS: frozenset[str] = frozenset({"notes", "blocker"})

#: Per-field merge policy. Any WRITABLE_FIELD absent here defaults to
#: PREFER_WEIGHT; the explicit table exists so the choices are reviewable.
FIELD_POLICY: dict[str, Policy] = {
    "name": Policy.FILL_ONLY,
    "company": Policy.FILL_ONLY,
    "city": Policy.FILL_ONLY,
    "county": Policy.FILL_ONLY,
    "state": Policy.FILL_ONLY,
    "country": Policy.FILL_ONLY,
    "lat": Policy.FILL_ONLY,
    "lon": Policy.FILL_ONLY,
    "customer": Policy.PREFER_WEIGHT,
    "mw_planned": Policy.PREFER_WEIGHT,
    "mw_built": Policy.MAX,
    "investment_usd": Policy.PREFER_WEIGHT,
    "phase": Policy.PHASE,
    "first_announced": Policy.MIN,
    "expected_online": Policy.PREFER_WEIGHT,
    # Same reasoning as `mw_built`: a later source counting more accelerators is
    # reporting a build-out, not contradicting the earlier one. Only reached when
    # a source stated a chip count; otherwise the value is derived from capacity
    # by `apply_h200_equivalent` and never consults this table.
    "h200_equivalent": Policy.MAX,
    # `blocker` is absent on purpose — see DERIVED_FIELDS above.
}

#: Fields whose stored value must be what a live claim states — or nothing.
#:
#: `resolve` hands back the value already on the row whenever no claim takes part,
#: which is right for the identity fields (never overwritten once set) and for the
#: derived ones (owned by something other than the claims). For these seven it was a
#: leak: a value outlived every claim that ever stated it. A re-extraction by a
#: better prompt drops a figure the old one misread, or every claim is ruled out,
#: and the figure stays — uncited, reported as fact, summed into every total.
#: Measured on the snapshot this was fixed against: $487B of investment, 7,046 MW
#: planned and 1,768 MW built stood on rows where no citation claimed them at all,
#: among them $450B on one Michigan campus whose only article gives that figure for
#: the whole Stargate programme. `#98` held 15.5 MW built with both of its claims
#: ruled out. `resolve`'s own docstring said a ruling "has to hold even when it is
#: the only claim left"; the code returned the ruled-out figure instead.
#:
#: So for these a field with no live claim resolves to empty, and the tranche and
#: party reconciles that run after the merge may still fill it from their own
#: citations. `phase` empties to `DEFAULT_PHASE`, as it always has. A value cleared
#: this way is recorded in the row's notes, so the history stays readable.
#:
#: An unquoted claim counts as no claim for six of them, and not for `phase`
#: (:data:`LAST_RESORT_FIELDS`).
CLAIM_OWNED_FIELDS: frozenset[str] = frozenset(
    {
        "customer",
        "mw_planned",
        "mw_built",
        "investment_usd",
        "phase",
        "first_announced",
        "expected_online",
    }
)


#: The claim-owned field an unquoted claim may still set when nothing quoted states it.
#:
#: The other six empty without a quoted claim. `phase` cannot: the column is NOT NULL, so
#: refusing the claim did not leave a gap, it put `announced` there, which nobody had said.
#: From 2026-11-18 to 12-24 that was Apple's Prineville, open since 2011, and Google's
#: Douglas County. On the night it began, 84 campuses went from operational to announced;
#: a stronger reader judged 44 of them and found 37 wrong and none right. Of 561 campuses
#: reading `announced` on 12-24, 316 had no quoted stage and 165 of those a citation that
#: gave another one. A directory's bare "Operational" is weak evidence, and shown as such
#: (待确认); it is better evidence than a default.
LAST_RESORT_FIELDS: frozenset[str] = frozenset({"phase"})


def unsupported(name: str, *, confirmed: bool, placeholder: bool = False) -> bool:
    """Whether a claim on `name` is out of the merge for want of a sentence.

    A claim the evidence gate could not confirm — no quote offered, a quote that is
    not in the article, or one that does not state the value — used to be a last
    resort: it set a claim-owned field whenever nothing quoted did, shown as 待确认.
    A last resort is still the stored value, read and summed as one, and the first
    nightly spot check (2026-11-16) drew two such changes out of fifteen: Amazon's
    Bridgefield replaced 121.62 MW with a 50 MW its own sentence does not state.
    On 2026-11-17, 456 values on 406 of 1,423 campuses stood on nothing but such a
    claim. So for :data:`CLAIM_OWNED_FIELDS` an unconfirmed claim leaves the merge as
    a ruled-out one does, and stays on its citation with its reason, where a reader
    can still find it and a better reading can confirm it.

    Two exemptions. `phase` (:data:`LAST_RESORT_FIELDS`), which has no empty to fall
    back to; there the claim is still the last resort, and any quoted one displaces it.
    And a placeholder: the shipped seed file's claims are unconfirmed by construction
    and exist to fill a smoke-test row (see `claims_by_field`).
    """
    return (
        name in CLAIM_OWNED_FIELDS
        and name not in LAST_RESORT_FIELDS
        and not confirmed
        and not placeholder
    )


_PHASE_RANK = {name: i for i, name in enumerate(PHASE_PROGRESSION)}


#: What a NEW row needs besides a company and a place, when the caller asks for it
#: (`upsert_record(require_figure=True)`): one of these, quoted. A size, money, or
#: the date it comes online — not `first_announced`, which any announcement has.
#:
#: Measured 2026-12-17: 151 of the 366 rows added since 12-03 were bare
#: announcements, and 1 of them reached T2. A row that names a company and a town
#: and nothing else is a lead, not a record; the article stays read, and the first
#: article that gives the campus a size or a date creates it.
FIGURE_FIELDS: Final[tuple[str, ...]] = (
    "mw_planned",
    "mw_built",
    "investment_usd",
    "expected_online",
)


def states_a_figure(rec: IngestRecord) -> bool:
    """Whether some citation of `rec` quotes a size, a money figure or an online date.

    Only confirmed claims count: a figure the gate could not quote, or refused as
    another kind of money (`unconfirmed`), is not what makes a campus real. A
    tranche counts too — "a 100 MW first phase" sizes the campus as well as a
    campus-wide figure does.
    """
    for source in rec.sources:
        confirmed = source.confirmed_claims()
        if any(confirmed.get(name) is not None for name in FIGURE_FIELDS):
            return True
        for block in source.blocks:
            for name in ("mw", "investment_usd", "expected_online"):
                if getattr(block, name) is not None and name not in block.unconfirmed:
                    return True
    return False


@dataclass
class UpsertResult:
    project_id: int
    #: "insert" | "update" | "unchanged" | "refused" | "excluded" | "thin"
    action: str
    conflicts: list[str] = dc_field(default_factory=list)
    duplicate_of: int | None = None
    events_written: int = 0
    risks_written: int = 0
    #: On an insert: articles turned away earlier for this campus (`ProjectLead`),
    #: for the caller to read onto the new row.
    leads: list[str] = dc_field(default_factory=list)


def derive_fields(claims: dict[str, Any]) -> str | None:
    """Render ``source.fields`` from a claims dict, in canonical order.

    Canonical ordering makes re-ingesting the same input produce a byte-identical
    row, which is what lets the idempotence test assert on `updated_at`.
    """
    present = [f for f in WRITABLE_FIELDS if claims.get(f) is not None]
    return ",".join(present) or None


def claim_value(raw: Any) -> Any:
    """Coerce a claim to something JSON can round-trip losslessly."""
    if hasattr(raw, "isoformat"):
        return raw.isoformat()
    return raw


#: Unconfirmed reasons that record a DECISION about a claim rather than a
#: measurement of it, and so must outlive a re-read of the same article.
#:
#: Everything else in `vocab.UNCONFIRMED_REASONS` is re-derived from the page
#: every time it is read — whether a quote was offered, whether it is really in the
#: text, whether it states this value. `superseded` is not: the article has not
#: changed, the world has. Re-crawling the page that reported $10B would otherwise
#: clear the mark and hand the merge straight back to crawl order.
#: `misread` joins it because it is the same *kind* of thing — a decision about the
#: claim that a re-read of the article cannot re-derive — even though it means the
#: opposite about time. `superseded` says the world moved; `misread` says the
#: sentence was always about something else. Both must leave the merge and survive
#: a re-crawl; only their lifetimes differ, and nothing here depends on that. See
#: `vocab.UNCONFIRMED_REASONS`.
DECIDED_REASONS: frozenset[str] = frozenset({"superseded", "misread"})


def _decided_against(row: Source) -> frozenset[str]:
    """Fields on this citation a decision has ruled out of the merge.

    Keyed off :data:`DECIDED_REASONS` rather than the literal `"superseded"`, so a
    second decision reason added there is honoured here without a second edit.
    """
    try:
        reasons = json.loads(row.unconfirmed_reasons or "{}")
    except (TypeError, ValueError):
        return frozenset()
    if not isinstance(reasons, dict):
        return frozenset()
    return frozenset(k for k, v in reasons.items() if v in DECIDED_REASONS)


#: Fields a citation may not set, by the step that wrote it (`source.extractor`
#: prefix). The research agent's investment figures were 0 of 5 right against the
#: verified answers on 2026-11-11, each a real figure that was not the campus's
#: data-center investment; its citations stay on the row as evidence, and its
#: investment claim is left out of the merge as a ruled-out one is.
#:
#: **The rule goes with the claim, not only with the citation.** 34 of the 85 figures
#: the agent found from 2026-12-18 to 12-22 were in an article the row already cited, so
#: they are folded into a citation the article reader wrote — where a rule that asks
#: only who wrote the citation lets the figure set the field, over the reader's own
#: refusal of it as a purchase price. So such a claim is 待确认, `agent_only`
#: (`vocab.AGENT_ONLY`), and an unconfirmed claim sets none of these fields on
#: anybody's citation (:func:`unsupported`).
WITHHELD: dict[str, frozenset[str]] = {"gapfill-agent": frozenset({"investment_usd"})}


def _withheld(row: Any) -> frozenset[str]:
    """Fields this citation's writer is not trusted to set (:data:`WITHHELD`)."""
    extractor = row.extractor or ""
    for prefix, fields in WITHHELD.items():
        if extractor.startswith(prefix):
            return fields
    return frozenset()


def _answered(field: str, why: str | None) -> bool:
    """Whether a claim's reason says what its figure is: ruled out, another kind of figure
    by its own sentence, or too large for the site. A missing sentence says nothing of the
    figure, and neither does `agent_only`."""
    return why in DECIDED_REASONS or why in READING_REFUSALS.get(field, ()) or why == "out_of_scale"


def _claimed(source: Any, field: str) -> Any:
    """What a citation claims for one field, or None. Parses only a citation that names it:
    the console asks this of every citation behind a thousand empty cells."""
    if f'"{field}"' not in (source.claims or ""):
        return None
    return _json_object(source.claims).get(field)


def agent_finds(project: Any, field: str) -> list[Any]:
    """The figures for `field` that only the search agent vouches for, smallest first.

    On a citation of its own (:data:`WITHHELD`), or `agent_only` on one another step
    wrote. Leads for a person, so not one this row has already answered (:func:`_answered`)
    on **any** of its citations: the agent finds a struck figure again on a page nobody had
    read, and offering it would put back what was removed. Of the 13 campuses the finds of
    2026-12-18 to 12-22 would have marked "found, unconfirmed", 4 showed such a figure:
    Kansas City's $1 billion was struck on eight citations on 12-20.
    """
    found: list[Any] = []
    answered: list[Any] = []
    for source in project.sources:
        value = _claimed(source, field)
        if value is None:
            continue
        why = _json_object(source.unconfirmed_reasons).get(field)
        if why == AGENT_ONLY or (why is None and field in _withheld(source)):
            found.append(value)
        elif _answered(field, why):
            answered.append(value)
    return sorted({v for v in found if not any(_same_claim(v, a) for a in answered)})


def any_claim(project: Any, field: str) -> bool:
    """Whether any citation gives a value for `field`, used or not: what tells "nobody
    published one" from "what was published was set aside"."""
    return any(_claimed(source, field) is not None for source in project.sources)


def _not_this_figure(row: Source) -> frozenset[str]:
    """Fields whose own sentence states another kind of figure than this campus's.

    Investment that is a purchase price, a loan, a contract's value or somebody
    else's estimate (`crawl.money_kind`), and investment or planned megawatts for
    more than the campus — several campuses, a power plant with it
    (`crawl.wider_kind`); `vocab.READING_REFUSALS`. Such a claim used to stand as a
    待确认 fallback whenever nothing else stated the figure, and a fallback is still
    the stored value: on 2026-11-11 that put 19 land and building prices and 7
    financing rounds into campus investment. It now leaves the merge as a ruled-out
    claim does, and stays on the row as evidence with its reason.
    """
    try:
        reasons = json.loads(row.unconfirmed_reasons or "{}")
    except (TypeError, ValueError):
        return frozenset()
    if not isinstance(reasons, dict):
        return frozenset()
    return frozenset(
        name for name, refused in READING_REFUSALS.items() if reasons.get(name) in refused
    )


def _part_fields(row: Source) -> frozenset[str]:
    """Fields this citation's sentence gives to one building or phase, not the site.

    Read from `claim_meta`, where the extraction gate and `backfill scope` record
    scope `building`; only :data:`vocab.PART_FIELDS` can carry it, because those are
    the campus totals one building's figure would misstate.
    """
    from tracker.vocab import PART_FIELDS

    try:
        meta = json.loads(row.claim_meta or "{}")
    except (TypeError, ValueError):
        return frozenset()
    if not isinstance(meta, dict):
        return frozenset()
    return frozenset(
        name
        for name in PART_FIELDS
        if isinstance(meta.get(name), dict) and meta[name].get("scope") == "building"
    )


def _same_claim(was: Any, now: Any) -> bool:
    """Whether two readings of a citation claim the same value for a field.

    Numbers within half a percent (a re-read writes 1e10 for 10000000000.0), anything
    else as text, ignoring case and spacing.
    """
    if was is None or now is None:
        return False
    if isinstance(was, bool) or isinstance(now, bool):
        return was == now
    try:
        a, b = float(was), float(now)
    except (TypeError, ValueError):
        return " ".join(str(was).lower().split()) == " ".join(str(now).lower().split())
    return abs(a - b) <= 0.005 * max(abs(a), abs(b))


def _carried_reasons(
    row: Source, claims: dict[str, Any], before: dict[str, Any] | None = None
) -> dict[str, str]:
    """Decisions already recorded on this source row, for fields it still claims.

    And an operator's ruling on the citation's tranches (`blocks.RULED_OUT`), which
    is about the article rather than one claimed field: a re-read of NTT's land
    purchase would otherwise put the second campus's tranches straight back.

    With `before` (the claims the ruling was made against), a field's ruling is
    carried only while the re-read claims the same value. A ruling is about a value:
    on 2026-11-11, 7 of the 11 wrong answers whose right value had been read held it
    on a citation ruled out when that citation said something else — "construction"
    re-read as "permitting", "cancelled" re-read as "denied" — and the ruling had
    followed the field onto the right answer.
    """
    from tracker.blocks import RULED_OUT

    try:
        existing = json.loads(row.unconfirmed_reasons or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(existing, dict):
        return {}
    return {
        k: v
        for k, v in existing.items()
        if v in DECIDED_REASONS
        and (
            k == RULED_OUT
            or (k in claims and (before is None or _same_claim(before.get(k), claims[k])))
        )
    }


def _weight(source_type: str) -> int:
    return conf.SOURCE_WEIGHTS.get(source_type, 1)


def _published_at(session: Session, url: str) -> Any:
    """When the publisher published this URL, if anything recorded it.

    Read from `ingest_url`, which `discover` fills from the feed. Returns None for
    a URL supplied by hand: there is nowhere else to learn the date from, and
    guessing one would put a fabricated timestamp into a merge tiebreak, which is
    worse than falling back to `fetched_at`.
    """
    from tracker.models import IngestUrl

    return session.scalar(select(IngestUrl.published_at).where(IngestUrl.url == url))


@dataclass(frozen=True)
class _Claim:
    """One source's assertion about one field, with its tiebreakers."""

    value: Any
    weight: int
    fetched_at: Any
    source_type: str
    url: str
    #: False for a value the evidence gate could not tie to a quote. Such a claim
    #: is a last resort: `_resolve` uses it only when no confirmed claim exists,
    #: so a 待确认 value can never displace a quote-backed one however heavy its
    #: source or however recently it was fetched.
    confirmed: bool = True
    #: When the publisher published it (migration 0014), or None when nothing
    #: recorded a date. Only consulted when `merge_by_publication_date` is on.
    published_at: Any = None
    #: True when a *decision* ruled this claim out — the reasons in
    #: :data:`DECIDED_REASONS`, i.e. `superseded`. Deliberately distinct from
    #: `confirmed`, which is a *measurement* of the evidence: an unquoted value is a
    #: last resort and still better than nothing, whereas a figure a human ruled
    #: against must not come back the moment no confirmed rival remains. `resolve`
    #: drops these outright rather than demoting them.
    decided_against: bool = False
    #: True for a citation from a directory, a wiki or a digest
    #: (`confidence.TERTIARY_DOMAINS`) — a page compiled from other coverage, not a
    #: report of its own. Such a claim fills a field nothing first-hand states and
    #: never displaces one that does; see :func:`contenders`.
    tertiary: bool = False
    #: True for a campus capacity or investment figure its own sentence gives to
    #: one building or phase (`claim_meta` scope `building`, `vocab.PART_FIELDS`).
    #: It fills the campus column only when nothing describes the whole site.
    part: bool = False
    #: True for a capacity figure its own sentence states as a minimum — "a data
    #: center of more than 20 megawatts" (`claim_meta` bound `at_least`). More running
    #: than that does not contradict it; see :func:`settle_capacity`.
    floor: bool = False
    #: How precisely a date claim was stated ("month", "quarter", "half", "year"),
    #: from the source's `claim_meta`; None for day precision or not a date. Read
    #: by `_refine_date`, so a coarse date never displaces a finer one inside it.
    precision: str | None = None
    #: When the figure was true, when the sentence says so ("16 MW ... as of December
    #: 2016", `claim_meta` axis `as_of`). Dates the claim for `stale_claims` ahead of
    #: its article's publication: a 2026 article can quote a 2016 figure.
    as_of: Any = None
    #: The sentence the claim was quoted from (`source.quotes`, or the fact row's
    #: `quote`), or None. Read by the stage ladder: a newer `construction` whose own
    #: sentence reports a stop-work order is not a campus moving again.
    quote: str | None = None
    #: True for a planned capacity its sentence gives as computing (IT) load, while a
    #: bigger figure for the site's power stands (`it_load_beside_power`, set by
    #: `rank_claims`). Planned megawatts are the facility's power, so it gives way.
    yields: bool = False
    #: True for a figure that replaced another and waits for a second report
    #: (`swapcheck`): it stands only when nothing else states the field.
    held: bool = False
    #: True for an announcement date no sentence prints, taken from its article's own date
    #: (`claim_meta` axis `dated_by`, `ingest.dateline`). It fills a gap and never
    #: argues; see :func:`_only_where_undated`.
    by_article: bool = False
    #: True for a directory's stage, later than any first-hand report's, that something
    #: else bears out. It counts beside the first-hand ones; see :func:`_later_stages`.
    borne_out: bool = False
    #: For a customer claim: how many publishers name that company, and why it stands
    #: behind another one, if it does ("unnamed", "operator", "left"). Set by
    #: `rank_claims`; see :func:`_rank_customers`.
    publishers: int = 0
    aside: str | None = None

    def recency(self, *, by_publication: bool) -> Any:
        """The timestamp this claim is ranked by.

        `fetched_at` is when the crawler visited, which is arbitrary with respect
        to the truth — it decided six stored values against publication order,
        including Hyperion keeping Meta's superseded $10B. `published_at` is the
        right question but is only known for URLs that came from a feed, so it
        falls back rather than sorting an unknown date to the beginning of time.
        """
        if by_publication and self.published_at is not None:
            return self.published_at
        return self.fetched_at or _EPOCH


def is_placeholder(source: Source) -> bool:
    """A seed-file citation whose URL was never replaced with a real one.

    `confidence.compute` already drops these before weighting, so a placeholder
    cannot earn trust. That fix stopped at the *score* and left the *values*
    alone, which is the more dangerous half: a placeholder carries whatever
    `source_type` the seed file gave it, and `sample-projects.json` types them
    `company_filing` — weight 3, the heaviest in the system, on a URL that does
    not exist. Observed live on Fairwater (#1), where it set every identity field
    and was then recorded in `notes` as the "higher-weighted" side of a phase
    conflict it had no standing to enter.

    Demoted rather than dropped, because `--allow-placeholders` exists so the
    shipped seed file can smoke-test the pipeline, and a claim-less source would
    make that produce empty rows. See `claims_by_field` for what demotion buys.
    """
    return conf.PLACEHOLDER_MARKER in (source.url or "")


def _prefer_publication_date(settings: Any = None) -> bool:
    """Whether the merge tiebreak ranks by `published_at` instead of `fetched_at`.

    Resolved here rather than at each call site so the read paths that report a
    merge outcome — `gaps.provenance`, `logic.check_collisions` — cannot disagree
    with the write path about which rule was applied. That is the same failure the
    public `resolve_field` alias exists to prevent; re-deriving the order there
    once reported 73 rows as drifted when nothing had drifted.
    """
    if settings is None:
        from tracker.config import get_settings

        settings = get_settings()
    return bool(getattr(settings, "merge_by_publication_date", False))


def claims_by_field(sources: list[Source], *, settings: Any = None) -> dict[str, list[_Claim]]:
    """field -> every claim about it, strongest first.

    Worked out once per list of citations inside a read-only sweep (`tracker.sweep`);
    each caller gets its own copy of the dict and its lists.
    """
    from tracker import sweep

    kept = sweep.remembered(
        "claims",
        (settings, *sources),
        lambda: _claims_by_field(sources, settings=settings),
    )
    return {name: list(claims) for name, claims in kept.items()}


def _claims_by_field(sources: list[Source], *, settings: Any = None) -> dict[str, list[_Claim]]:
    from tracker.swapcheck import held

    out: dict[str, list[_Claim]] = {}
    #: Values whose own sentence was read as another kind of figure
    #: (`_not_this_figure`), per field, for `_fallbacks_of_refused`.
    refused: dict[str, list[Any]] = {}
    for s in sources:
        if not s.claims:
            continue
        # A placeholder is 待确认 by construction — its "quote" is the instruction
        # to go and paste one. Saying so routes it through the rule `resolve`
        # already applies to every policy: unconfirmed claims are discarded
        # outright the moment any confirmed claim exists. So the seed file still
        # populates a smoke-test row, and the first real source erases it —
        # including on `phase`, which ranks by progression and would otherwise
        # have let an unquoted "construction" outrank a cited "operational".
        placeholder = is_placeholder(s)
        tertiary = conf.is_tertiary(s)
        parts = _part_fields(s)
        try:
            claims = json.loads(s.claims)
        except (TypeError, ValueError):
            log.warning("source %s has unparseable claims JSON; ignoring", s.id)
            continue
        if not isinstance(claims, dict):
            continue
        unconfirmed = {f.strip() for f in (s.unconfirmed_fields or "").split(",") if f.strip()}
        read_out = _not_this_figure(s)
        for name in read_out:
            if claims.get(name) is not None:
                refused.setdefault(name, []).append(claims[name])
        decided = _decided_against(s) | _withheld(s) | read_out
        # Parsed once per source rather than once per claim and axis: it was 770,000
        # `json.loads` of the same few hundred envelopes per nightly count.
        meta = _claim_meta(s)
        quotes = _quotes(s)
        for name, value in claims.items():
            if name not in WRITABLE_FIELDS or value is None:
                continue
            confirmed = not placeholder and name not in unconfirmed
            out.setdefault(name, []).append(
                _Claim(
                    value,
                    0 if placeholder else _weight(s.source_type),
                    s.fetched_at,
                    s.source_type,
                    s.url,
                    confirmed=confirmed,
                    published_at=getattr(s, "published_at", None),
                    decided_against=name in decided
                    or unsupported(name, confirmed=confirmed, placeholder=placeholder),
                    tertiary=tertiary,
                    part=name in parts,
                    floor=name in _CAPACITY_FIELDS and _axis_in(meta, name, "bound") == "at_least",
                    precision=(
                        _axis_in(meta, name, "date_precision")
                        if name in _DATE_PRECISION_FIELDS
                        else None
                    ),
                    as_of=_axis_in(meta, name, "as_of"),
                    quote=quotes.get(name),
                    by_article=_axis_in(meta, name, "dated_by") == "article",
                    held=held(s, name, value),
                )
            )
    _fallbacks_of_refused(out, refused)
    return rank_claims(out, settings=settings, sources=sources)


def _fallbacks_of_refused(out: dict[str, list[_Claim]], refused: dict[str, list[Any]]) -> None:
    """Leave out an unquoted claim of a figure whose quoted sentences were refused.

    When every sentence that states "$22 billion" says it is a power campus's cost,
    the same $22 billion on a citation that quoted nothing is not better evidence —
    it is the same figure with less behind it. Left in, it became Project Star's
    stored investment on 2026-11-11 the moment both quoted claims were refused.
    """
    for name, values in refused.items():
        claims = out.get(name)
        if not claims:
            continue
        out[name] = [
            _dataclass_replace(c, decided_against=True)
            if not c.confirmed
            and not c.decided_against
            and any(_same_claim(c.value, v) for v in values)
            else c
            for c in claims
        ]


def _quotes(source: Source) -> dict[str, str]:
    """A source's quote per field, or {} when it has none or they are malformed."""
    try:
        quotes = json.loads(source.quotes or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(quotes, dict):
        return {}
    return {name: text for name, text in quotes.items() if isinstance(text, str)}


def rank_claims(
    out: dict[str, list[_Claim]], *, settings: Any = None, sources: Sequence[Any] = ()
) -> dict[str, list[_Claim]]:
    """Sort each field's claims into the merge engine's order, strongest first. In place.

    Shared by the two places claims are read from — each citation's JSON
    (`claims_by_field`) and the fact table (`facts.Statements.claims_by_field`) — so
    the page that lists them and the merge that decides between them cannot rank
    them differently.

    `sources` are the citations they came from, whose campus is asked who runs it and
    which of its tenants have left: a customer is chosen by who names it, not by weight
    and recency (:func:`_rank_customers`).
    """
    # Confirmed first, then first-hand, then strongest source, then most recent.
    # `url` is the final tiebreaker so the ordering is total and therefore
    # reproducible — without it, two equally-weighted same-timestamp sources could
    # resolve differently between runs and break idempotence.
    #
    # `confirmed` leads because a quote-backed value must never be displaced by a
    # 待确认 one, however authoritative or recent that source is. A claim a decision
    # ruled against leads even that, sorting last of all: `resolve` drops it from the
    # merge entirely, and the readers that *display* every claim — `export`, the web
    # UI — should show it where the engine ranks it. Whole-site and first-hand sit
    # ahead of weight for the same reason: `contenders` drops one building's figure
    # whenever a figure for the whole site survives, and a directory's claim
    # whenever a first-hand one does, so the order shown is the order that decides.
    #
    # What "most recent" means is the one part of this that is configurable, and
    # the default is the wrong answer kept deliberately: `fetched_at` is crawl
    # order. See `Settings.merge_by_publication_date`.
    #
    # One exception to weight before recency: a claim published more than
    # `STALE_AFTER` before another claim of the same standing (`stale_claims`) no
    # longer outranks it for being heavier. Reading a builder's whole newsroom made
    # its 2016 press releases (weight 3) beat 2026 trade press (weight 2) on
    # capacity, tenant and date — Aligned's DFW-02 read 30 MW and Sabre, its 2017
    # tenant, on 2026-10-21.
    #
    # Between weight and recency, an exact figure ranks ahead of one its sentence only
    # approximates (`rough_claims`): Vantage Lighthouse's "nearly 1 gigawatt", read
    # last, beat five articles saying 1,300 MW on 2026-11-11. A heavier source's
    # approximation still wins, and a year-old exact figure is stale before this.
    #
    # A computing load beside the site's power gives way after all of those
    # (`it_load_beside_power`), so which claims it gives way to is read off the order
    # they leave: hence the second sort. Where the load would have won, the power wins in
    # its place: else 300 MW of load gave way to 430 MW of power and a plain "50 MW data
    # center" of some weeks later took the field.
    by_publication = _prefer_publication_date(settings)

    def rank(name: str, claims_list: list[_Claim], first: set[int] | None = None) -> None:
        stale = stale_claims(claims_list)
        rough = rough_claims(name, claims_list)
        claims_list.sort(
            key=lambda c: (
                not c.decided_against,
                c.confirmed,
                not c.part,
                not c.tertiary,
                not c.yields,
                not c.held,
                bool(first) and id(c) in first,
                id(c) not in stale,
                c.weight,
                id(c) not in rough,
                c.recency(by_publication=by_publication),
                c.url,
            ),
            reverse=True,
        )

    _only_where_undated(out)
    _later_stages(out)
    for name, claims_list in out.items():
        if name == "customer":
            _rank_customers(claims_list, sources, by_publication=by_publication)
            continue
        rank(name, claims_list)
        if name != "mw_planned":
            continue
        yielding, power = it_load_beside_power(claims_list)
        if yielding:
            claims_list[:] = [
                _dataclass_replace(c, yields=True) if id(c) in yielding else c for c in claims_list
            ]
            rank(name, claims_list, first=power)
    return out


def _rank_customers(claims: list[_Claim], sources: Sequence[Any], *, by_publication: bool) -> None:
    """Order customer claims by how many publishers name the company. In place.

    A campus can have several customers, so a second name is not a correction of the
    first, and "the heavier source, then the newer" made it one. Nebius's Vineland site
    went from Microsoft to Nebius and back seven times between 2026-11-01 and 12-24, with
    every article about the lawsuit, while some thirty publishers named Microsoft; Nscale's
    Ward County went to Figure on one article. 65 such replacements on 35 campuses in those
    eight weeks, 13 of which came back to a name they had left.

    Within the filters every field shares (ruled out, quoted, first-hand), a company comes
    ahead of another when it is, in turn:

    * **really named**: "a U.S.-based investment-grade hyperscaler" in a filing (weight 3)
      stood over the eight publishers saying Oracle;
    * **a tenant still there, and not the campus's own operator**. A customer is somebody
      other than who runs the place, and one whose role here has ended is history;
    * **named by more publishers**, one vote each however many articles, and however long
      ago: a lease runs for ten or fifteen years, and silence since is not a departure;
    * on equal votes, named within a year of the newest claim (`stale_claims`). Aligned's
      Plano campus read Sabre, its 2017 tenant, over Lambda;
    * named by the heavier source, then **reported first**: nothing says the first has left.

    Which spelling of the company is stored is the one most claims use, so "Nebius" and
    "Nebius Group" do not take turns either.
    """
    asides: dict[str, str] = {}
    named_as = [customer_key(str(c.value)) for c in claims]
    same = one_company(named_as)
    keys = [same.get(key, key) for key in named_as]
    # Only a contest needs the campus. A survey that reads every citation holds no
    # campus rows, and asking for one here would load them one query at a time.
    if len(set(keys)) > 1:
        project = next((p for s in sources if (p := getattr(s, "project", None))), None)
        for party in getattr(project, "parties", None) or ():
            if party.role == "customer" and getattr(party, "ended_reason", None) is not None:
                asides[customer_key(party.name)] = "left"
        asides[customer_key(getattr(project, "company", None))] = "operator"
    asides[""] = "unnamed"

    def standing(c: _Claim) -> tuple[bool, ...]:
        return (not c.decided_against, c.confirmed, not c.part, not c.tertiary, not c.held)

    groups: dict[tuple[Any, ...], list[_Claim]] = {}
    for claim, key in zip(claims, keys, strict=True):
        groups.setdefault((standing(claim), key), []).append(claim)

    never = _dt.date.max
    stale = stale_claims(claims)
    ranked: list[tuple[tuple[Any, ...], _Claim]] = []
    for (stands, key), named in groups.items():
        publishers = len({conf.registrable_domain(c.url) for c in named})
        first = min(_published_day(c) or never for c in named)
        spelled = Counter(str(c.value).strip().casefold() for c in named)
        for claim in named:
            order = (
                stands,
                key not in asides,
                publishers,
                any(id(c) not in stale for c in named),
                max(c.weight for c in named),
                -first.toordinal(),
                key,
                spelled[str(claim.value).strip().casefold()],
                claim.weight,
                claim.recency(by_publication=by_publication),
                claim.url,
            )
            marked = _dataclass_replace(claim, publishers=publishers, aside=asides.get(key))
            ranked.append((order, marked))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    claims[:] = [claim for _, claim in ranked]


#: How much earlier than an article-dated announcement another report may be and still be
#: of the same news: a story breaks on one page and is reprinted for a day or two.
SAME_NEWS: _dt.timedelta = _dt.timedelta(days=2)


def _only_where_undated(out: dict[str, list[_Claim]]) -> None:
    """Set aside an announcement dated by its article where the row knows better. In place.

    "Announced today" gives a real date, of whatever was announced that day — which on a
    campus with a history is an expansion, a third building or a contractor's repost. Read
    by hand on 2026-12-23, 15 of the 97 dates such claims moved were wrong, and 8 of those
    replaced a better one. So one stands only when

    * nothing first-hand on the row was published more than :data:`SAME_NEWS` before it:
      a campus somebody had already reported was not announced that day;
    * no sentence on the row states an announcement date, or the one that does is coarser
      and contains it ("announced in 2021", and the article is of 2021-06-28).

    What is left out leaves the merge as a refused claim does (`_fallbacks_of_refused`)
    and stays on its citation. Of the 97, 50 still move and 3 of the 15 are left.
    """
    claims = out.get("first_announced")
    if not claims or not any(c.by_article and not c.decided_against for c in claims):
        return
    published = [
        c.published_at.date() if isinstance(c.published_at, _dt.datetime) else c.published_at
        for named in out.values()
        for c in named
        if c.published_at is not None and not c.tertiary
    ]
    first_seen = min(published, default=None)
    stated = [
        span
        for c in claims
        if not c.by_article and c.confirmed and not c.decided_against and not c.tertiary
        if (span := _date_span(c)) is not None
    ]

    def stands(claim: _Claim) -> bool:
        span = _date_span(claim)
        if span is None or (first_seen is not None and first_seen < span[0] - SAME_NEWS):
            return False
        return all(low <= span[0] and span[1] <= high and low < high for low, high in stated)

    out["first_announced"] = [
        _dataclass_replace(c, decided_against=True)
        if c.by_article and not c.decided_against and not stands(c)
        else c
        for c in claims
    ]


def _later_stages(out: dict[str, list[_Claim]]) -> None:
    """Mark a directory's later stage that something else bears out. In place.

    A first-hand report beats a directory because it says what a figure is, where the
    directory copies one. A stage is not like a figure: it moves, one way, and a report is
    of the day it was written. Google's Clarksville read `announced` on 2026-12-24 for a
    2022 article ("Google said it will build"), over a directory that lists it operating.
    Of 17 judged nights a stage went back while a quoted directory still gave the later
    one, 12 were made wrong and one right.

    Every directory's word would be too much: read by hand, about one in four of the later
    stages they gave that day was wrong ("This facility has been commissioned", of a site
    awaiting its rezoning). So one counts beside the first-hand reports only when

    * **another directory** gives a stage at least as late;
    * it says `operational`, and a quoted source gives the campus **megawatts running**; or
    * every first-hand report of a stage is dated, and **more than a year older**
      (:data:`STALE_AFTER`).

    Only a rung of the ladder above the latest first-hand one: a directory's `cancelled`
    beside a report of work stays out. A first-hand stop still wins (`_moving_again` hears
    no directory).
    """
    claims = out.get("phase")
    if not claims:
        return
    live = [c for c in claims if c.confirmed and not c.decided_against]
    reports = [c for c in live if not c.tertiary]
    listed = [c for c in live if c.tertiary and c.value in _PHASE_RANK]
    if not reports or not listed:
        return
    reached = max((_PHASE_RANK.get(c.value, -1) for c in reports), default=-1)
    running = any(
        c.confirmed and not c.decided_against and _mw(c.value) is not None
        for c in out.get("mw_built", [])
    )
    days = [_published_day(c) for c in reports]
    last = None if any(d is None for d in days) else max(days)

    def borne_out(claim: _Claim) -> bool:
        rung = _PHASE_RANK[claim.value]
        if rung <= reached:
            return False
        if running and claim.value == "operational":
            return True
        others = {
            conf.registrable_domain(c.url) for c in listed if _PHASE_RANK[c.value] >= rung
        } - {conf.registrable_domain(claim.url)}
        day = _published_day(claim)
        return bool(others) or (last is not None and day is not None and day - last > STALE_AFTER)

    out["phase"] = [
        _dataclass_replace(c, borne_out=True)
        if c.tertiary
        and c.confirmed
        and not c.decided_against
        and c.value in _PHASE_RANK
        and borne_out(c)
        else c
        for c in claims
    ]


def it_load_beside_power(claims: list[_Claim]) -> tuple[set[int], set[int]]:
    """`id()`s of the contenders giving computing (IT) load where the site's power is stated,
    and of the claims of that power which take the place of the load that would have won.

    Planned megawatts are the whole facility's power, decided on 2026-10-31: "430 MW of
    total utility power ... up to 300 MW of critical IT load" is one campus, of 430.
    Nothing in the merge knew it, so whichever article was read last set the figure, and
    a campus went from its power to its computing load and back.

    Such a claim gives way only to a figure whose own sentence calls it the site's power,
    and that is at least as large. A plain "50 MW data center" beside "165 MW of critical
    IT load" is one building's or an old plan's, and "30 kW per rack" was once read as a
    campus's 30 MW: neither says what the whole site draws. `claims` in ranked order.
    """
    from tracker.ingest.crawl import capacity_basis

    live = [c for c in contenders(claims) if _mw(c.value) is not None]
    kinds = {id(c): capacity_basis(c.quote, c.value) for c in live}
    it_load = [c for c in live if kinds[id(c)] == "it_load"]
    if not it_load:
        return set(), set()
    load = _mw(it_load[0].value)
    power = {id(c) for c in live if kinds[id(c)] == "facility" and _mw(c.value) >= load}
    if not power:
        return set(), set()
    return {id(c) for c in it_load}, power if live[0] is it_load[0] else set()


def rough_claims(name: str, claims: list[_Claim]) -> set[int]:
    """`id()`s of the investment or capacity claims stated only roughly.

    "Roughly", "nearly", "about" before a round figure — `crawl.stated_roughly`. Not
    when another live claim states the same
    figure exactly: Metrobloks Southfield's newest article said "roughly $1.5
    billion", three others said $1.5 billion outright, and marking the newest one
    rough handed the field to a lone "$500 million needed" on the 2026-11-13 copy.
    The approximation was never the problem there; the figure was agreed.
    """
    if name != "investment_usd" and name not in _CAPACITY_FIELDS:
        return set()
    from tracker.ingest.crawl import stated_roughly

    marked = {id(c) for c in claims if stated_roughly(c.quote, c.value, name)}
    if not marked:
        return marked
    exact = [
        c.value
        for c in claims
        if id(c) not in marked
        and not c.decided_against
        and c.confirmed
        and isinstance(c.value, (int, float))
    ]
    return {
        id(c)
        for c in claims
        if id(c) in marked and not any(_same_figure(c.value, v) for v in exact)
    }


def _same_figure(a: Any, b: Any) -> bool:
    """Two numeric claims within 5% of each other."""
    try:
        x, y = float(a), float(b)
    except (TypeError, ValueError):
        return False
    return abs(x - y) <= 0.05 * max(abs(x), abs(y))


#: How much older than another claim of the same standing a claim's article must be
#: before its source's weight stops deciding between them. A year: a plan restated
#: within months is the same plan told twice, and crawl order is as good as any for
#: that; one restated a year or more later has moved, and the older telling — however
#: authoritative its publisher — describes the site as it was.
STALE_AFTER: _dt.timedelta = _dt.timedelta(days=365)


def _published_day(claim: _Claim) -> _dt.date | None:
    """When a claim was true: its own `as_of` when the sentence gave one, else its
    article's publication date, else None."""
    value = claim.as_of or claim.published_at
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if isinstance(value, str):
        try:
            return _dt.date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def stale_claims(claims: list[_Claim]) -> set[int]:
    """`id()`s of the claims a newer claim of the same standing has outdated.

    Standing is what sorts ahead of weight — decided against or not, quoted or not,
    the whole site or one building, first-hand or a directory — so only rivals the
    weight comparison would otherwise decide between are compared. Both dates must be
    known: an undated claim is never stale and never makes another one stale, because
    the only date it has is when the crawler happened to visit.
    """
    newest: dict[tuple[bool, bool, bool, bool], _dt.date] = {}
    for claim in claims:
        day = _published_day(claim)
        if day is None:
            continue
        standing = (claim.decided_against, claim.confirmed, claim.part, claim.tertiary)
        if standing not in newest or day > newest[standing]:
            newest[standing] = day
    out: set[int] = set()
    for claim in claims:
        day = _published_day(claim)
        standing = (claim.decided_against, claim.confirmed, claim.part, claim.tertiary)
        if day is not None and newest[standing] - day > STALE_AFTER:
            out.add(id(claim))
    return out


def contenders(claims: list[_Claim], *, waiting: bool = False) -> list[_Claim]:
    """The claims a merge actually chooses among, in the order given.

    Six filters, applied once here so that
    `resolve`, the conflict notes and the dispute finder cannot disagree about who
    was in the contest. The first five are rules rather than judgements:

    1. **A claim a decision ruled against is out**, whatever is left — see
       :data:`DECIDED_REASONS`.
    2. **Quote-backed beats unquoted.** A 待确认 claim is a last resort, used only
       when nothing confirmed states the field — and for a campus's own
       :data:`CLAIM_OWNED_FIELDS` not even that, bar its stage: `claims_by_field` has
       already ruled it out (:func:`unsupported`). It still applies to the stage, a
       tranche's status and the other fields resolved here.
    3. **The whole site beats one building.** A campus capacity or investment whose
       own sentence gives it to one building or phase fills the campus column only
       when nothing describes the whole site. It answers a different question —
       "the 36MW Hillsboro 3 data center" is not the campus's 200 MW — so it comes
       before who said it.
    4. **First-hand beats tertiary.** A directory, wiki or digest fills a field no
       first-hand citation states, and never displaces one that does. Applied after
       the quote rule, deliberately: a directory's quoted figure still beats a news
       figure nobody could find a sentence for, because the second is not evidence
       of anything yet. One exception: a directory's later *stage* that something else
       bears out counts too (:func:`_later_stages`). `waiting` leaves that one out as
       well: a rule has settled it, so it is no dispute to put to a model.
    5. **The site's power beats its computing load**, for planned megawatts: see
       :func:`it_load_beside_power`, which marks the claims (`yields`).
    6. **A held replacement waits.** A figure that replaced another, and that the swap
       check found likelier wrong than right, stands aside until a second publisher
       says it (`swapcheck`). Like the others it is passed over, never dropped: with
       nothing else left it is the value. `waiting` keeps it in, for a reader asking
       what is still contested.

    Every policy needs them, not just PREFER_WEIGHT: MAX, MIN and the phase ladder
    scan every claim, so without the fourth a directory's larger `mw_built` or
    further-along phase would win however many reports said otherwise.
    """
    live = [c for c in claims if not c.decided_against]
    if any(c.confirmed for c in live):
        live = [c for c in live if c.confirmed]
    if any(not c.part for c in live):
        live = [c for c in live if not c.part]
    if any(not c.tertiary for c in live):
        live = [c for c in live if not c.tertiary or (c.borne_out and not waiting)]
    if any(not c.yields for c in live):
        live = [c for c in live if not c.yields]
    if not waiting and any(not c.held for c in live):
        live = [c for c in live if not c.held]
    return live


_CAPACITY_FIELDS: tuple[str, ...] = ("mw_planned", "mw_built")


def _mw(value: Any) -> float | None:
    """A capacity claim as a number, or None."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _fmt_mw(value: float) -> str:
    """A capacity for a note: "18,000", "6,750", "11.25", "0.5"."""
    return f"{value:,.0f}" if value >= 100 else f"{value:g}"


def _host(url: str | None) -> str:
    match = re.match(r"https?://(?:www\.)?([^/]+)", url or "")
    return match.group(1) if match else (url or "a source")


def hold_out_early_stops(by_field: dict[str, list[_Claim]]) -> dict[str, list[_Claim]]:
    """A stop its own sentence dates before the campus was first announced, held out.

    "Tract's $14 billion project in Arizona was withdrawn in May 2024" set Tract's
    Buckeye park (#1619), announced in August 2024, to cancelled on 2026-11-13: the
    sentence was about an earlier Tract project. A campus cannot have stopped before
    anybody announced it, so a paused, cancelled or denied claim whose `as_of` falls in
    an earlier month than the earliest quoted announcement leaves the merge, the way a
    ruled-out claim does. Only the sentence's own date counts: an article published
    later about a stop is the usual case, and says nothing about which campus it was.
    """
    stops = [
        c
        for c in by_field.get("phase", [])
        if c.value in PHASE_TERMINAL and not c.decided_against and c.as_of
    ]
    if not stops:
        return by_field
    announced = [
        str(c.value)[:7]
        for c in by_field.get("first_announced", [])
        if c.confirmed and not c.decided_against and c.value
    ]
    if not announced:
        return by_field
    first = min(announced)
    early = {id(c) for c in stops if str(c.as_of)[:7] < first}
    if not early:
        return by_field
    out = dict(by_field)
    out["phase"] = [
        _dataclass_replace(c, decided_against=True) if id(c) in early else c
        for c in by_field["phase"]
    ]
    return out


def hold_out_outlived_stops(
    by_field: dict[str, list[_Claim]], project: Project
) -> dict[str, list[_Claim]]:
    """The reports of a stop the campus has since moved past, held out.

    `_moving_again` restarts a stopped campus on newer *stage* claims. Its milestones say
    the same with a date and a sentence, and nothing read them: DAMAC's Edgerton site
    (#3004) stayed `denied` for the planning commission's vote of June 2026 after the
    city council had overridden it, approved the site plan and approved the final plat.

    So a stop gives way when milestones **reached after every quoted report of it**, each
    one that puts a campus on the ladder (`blocks.MILESTONE_PHASE`: an approval, ground
    broken, equipment going in) and quoted in words that do not themselves report a stop,
    are told by **two publishers**. One is not enough, as in `_moving_again`: after
    Farmington (#2445) went on hold its city page alone recorded a permit, to demolish
    what stood on the land. An undated quoted report of the stop could be the newest, so
    nothing is held out then.

    What goes with the stops is every stage reported before the last of them: a campus
    that restarted is at the stage it restarted at. An unquoted stop goes whatever its
    date, being weaker than what two publishers quote.
    """
    from tracker.blocks import MILESTONE_PHASE

    live = [c for c in by_field.get("phase", []) if not c.decided_against]
    stops = [c for c in live if c.value in PHASE_TERMINAL]
    days = [_published_day(c) for c in stops if c.confirmed]
    if not days or any(day is None for day in days):
        return by_field
    last_stop = max(days)
    today = _dt.date.today()
    publishers = {
        s.id: conf.registrable_domain(s.url) for s in getattr(project, "sources", ()) or ()
    }
    told_by = set()
    for event in getattr(project, "events", ()) or ():
        if event.event_type not in MILESTONE_PHASE or event.unconfirmed is not None:
            continue
        if not event.quote or _STOP_SAID.search(event.quote) or event.source_id not in publishers:
            continue
        when = event.event_date
        when = when.date() if isinstance(when, _dt.datetime) else when
        if when is not None and last_stop < when <= today:
            told_by.add(publishers[event.source_id])
    if len(told_by) < 2:
        return by_field

    def outlived(claim: _Claim) -> bool:
        if claim.value in PHASE_TERMINAL:
            return True
        day = _published_day(claim)
        return day is not None and day <= last_stop

    out = dict(by_field)
    out["phase"] = [
        _dataclass_replace(c, decided_against=True) if not c.decided_against and outlived(c) else c
        for c in by_field["phase"]
    ]
    return out


def campus_claims(project: Project) -> dict[str, list[_Claim]]:
    """What a campus's citations claim, less the stops that are not about it as it is now.

    One place for the two rules that need the whole row rather than one claim, so the
    writers, the nightly drift check and the tranches (`blocks.lifting_blocks`) agree on
    whether a campus is stopped.
    """
    by_field = hold_out_early_stops(claims_by_field(list(getattr(project, "sources", ()) or ())))
    return hold_out_outlived_stops(by_field, project)


def restate_phase(project: Project) -> None:
    """Put the claims' own answer back on `phase`, for a caller about to reconcile.

    `blocks.reconcile` raises the stage it finds on the row. Handed the stage an earlier
    reconcile had raised, it raises that again: 430 Jones Road (#2970) read `announced`
    after `backfill derive` and `permitting` after the next `tracker init`, in turn. So a
    rebuild starts where a recompute does. A row with no citations keeps what it has.
    """
    if not project.sources:
        return
    claims = campus_claims(project).get("phase", [])
    project.phase = _resolve("phase", claims, project.phase, ratchet=False) or DEFAULT_PHASE


def _support(claim: _Claim) -> int:
    """How much a capacity figure stands on: a quote, and a source that reports.

    2 for a quoted first-hand source, 1 for a directory's quote or an unquoted
    report, 0 for an unquoted directory line.
    """
    return int(claim.confirmed) + int(not claim.tertiary)


_SUPPORT_WORDS: dict[tuple[bool, bool], str] = {
    (True, False): "a quoted first-hand source",
    (True, True): "a directory's quote",
    (False, False): "an unquoted report",
    (False, True): "an unquoted directory line",
}


def _strongest(claims: list[_Claim]) -> _Claim | None:
    return max(claims, key=_support, default=None)


def _described(claim: _Claim | None) -> str:
    if claim is None:
        return "nothing stated"
    return _SUPPORT_WORDS[(claim.confirmed, claim.tertiary)]


def settle_capacity(
    planned: float | None, built: float | None, by_field: dict[str, list[_Claim]]
) -> tuple[float | None, float | None, list[str]]:
    """Planned and running capacity that agree: running never exceeds planned.

    Twelve rows on the 2026-10-21 copy of production showed more running than
    planned, because each field is resolved on its own. When running exceeds
    planned, one of the two figures is about something else, and the better
    supported one decides which (`_support`: a quote, and a first-hand source):

    * **The running figure is at least as well supported:** the plan described a
      phase. Planned becomes the smallest stated figure that covers what runs —
      the best supported first, never a bare unquoted directory line — and the
      running figure itself when none does: a campus has at least what it runs.
      IREN Childress read 600 planned against a quoted 650 running, with 750
      quoted beside it.
    * **The plan is better supported:** the running figure describes a bigger
      site. It gives way to the running figures the plan covers, resolved by the
      usual policy, or to nothing. NVA05 read 420 MW running from a directory page
      about the whole operator, against the 200 MW STACK's own releases plan for
      it; raising the plan to match would have taken another campus's 420.

    A plan its sentence states as a minimum is not contradicted by more running, so
    it never wins that comparison: Meta's Kuna was filed with Idaho Power as "a data
    center of more than 20 megawatts", and a directory estimates 152 MW of it.

    Pure, and the one rule both the write path (`recompute_from_sources`) and the
    drift check (`logic.check_collisions`) apply, so a row is never "repaired" back
    across it. Returns the pair and the notes explaining any move.
    """
    if planned is None or built is None or built <= planned:
        return planned, built, []
    built_claims = [c for c in by_field.get("mw_built", []) if not c.decided_against]
    planned_claims = [c for c in by_field.get("mw_planned", []) if not c.decided_against]

    def stating(claims: list[_Claim], keep: Callable[[float], bool]) -> list[_Claim]:
        return [c for c in claims if (n := _mw(c.value)) is not None and keep(n)]

    excess = _strongest(stating(built_claims, lambda n: n > planned))
    plan = _strongest(
        [c for c in stating(planned_claims, lambda n: abs(n - planned) < 0.5) if not c.floor]
    )
    if (_support(excess) if excess else -1) < (_support(plan) if plan else -1):
        held = resolve_field(
            "mw_built", stating(built_claims, lambda n: n <= planned), None, ratchet=False
        )
        shown = "empty" if held is None else _fmt_mw(held)
        return (
            planned,
            held,
            [
                f"mw_built {_fmt_mw(built)} -> {shown}: it rests on {_described(excess)}, "
                f"and exceeds the {_fmt_mw(planned)} MW planned that {_described(plan)} "
                "states, so it describes a bigger site"
            ],
        )

    covering = [c for c in stating(planned_claims, lambda n: n >= built) if _support(c) > 0]
    best = max((_support(c) for c in covering), default=None)
    raised = min((_mw(c.value) or built for c in covering if _support(c) == best), default=built)
    return (
        raised,
        built,
        [
            f"mw_planned {_fmt_mw(planned)} -> {_fmt_mw(raised)}: below the {_fmt_mw(built)} MW running, "
            "so it described a phase; the smallest stated figure covering what runs is used"
        ],
    )


def _cap_tranche_built(project: Project, built_from_claims: float | None) -> list[str]:
    """A running figure only the tranches supplied may not exceed the campus plan.

    `blocks.reconcile` fills an empty `mw_built` from the live tranches. When no
    source stated the figure and the tranches add up past the plan, they describe
    some capacity twice — ORD (#1482) read 552 MW running against 300 planned — so
    the figure is capped at the plan and the note says why.
    """
    if (
        built_from_claims is not None
        or project.mw_built is None
        or project.mw_planned is None
        or project.mw_built <= project.mw_planned
    ):
        return []
    note = (
        f"mw_built {_fmt_mw(project.mw_built)} -> {_fmt_mw(project.mw_planned)}: the tranches add "
        "up past the campus plan, so they describe some capacity twice"
    )
    project.mw_built = project.mw_planned
    return [note]


def _raise_tranche_plan(
    project: Project, planned_from_claims: float | None, built_from_claims: float | None
) -> list[str]:
    """A plan only the tranches supplied is never less than what a source says runs.

    :func:`settle_capacity` keeps running within planned, but it runs on the claims,
    before `blocks.reconcile` fills an empty `mw_planned` from the tranches. When no
    source states a plan, the tranches read are usually the ones still to come — the
    new buildings in an article about an expansion — and their sum can fall below a
    running figure a source does state: Meta's Eagle Mountain (#27) summed two
    40 MW buildings under construction to an 80 MW plan beside the 133 MW Epoch AI
    reads as running, and Flexential's Plano (#26) two tranches to 15 MW beside a
    quoted 18 MW. Each broke "running never exceeds planned" at every re-derive,
    logged as an error every round of every night. The rule `settle_capacity`
    applies when nothing covers what runs applies here too: a campus has at least
    what it runs.
    """
    if (
        planned_from_claims is not None
        or built_from_claims is None
        or project.mw_planned is None
        or project.mw_built is None
        or project.mw_built <= project.mw_planned
    ):
        return []
    note = (
        f"mw_planned {_fmt_mw(project.mw_planned)} -> {_fmt_mw(project.mw_built)}: the tranches "
        f"add up to less than the {_fmt_mw(project.mw_built)} MW running, so they describe "
        "only part of the campus; a campus has at least what it runs"
    )
    project.mw_planned = project.mw_built
    return [note]


def _coerce_like(value: Any, template: Any) -> Any:
    """Bring a JSON-round-tripped claim back to the column's Python type."""
    if isinstance(template, _dt.datetime) and isinstance(value, str):
        return _dt.datetime.fromisoformat(value)
    if isinstance(template, _dt.date) and isinstance(value, str):
        return _dt.date.fromisoformat(value)
    return value


def resolve_field(
    field_name: str, claims: list[_Claim], existing: Any, *, ratchet: bool = True
) -> Any:
    """Public alias for :func:`_resolve`.

    `tracker logic check` has to report which of two conflicting claims the database
    keeps, and the only way to report that faithfully is to ask the same function
    the write path asks. Re-deriving it produced a report that disagreed with the
    stored value on 73 rows.

    `ratchet` is exposed for the same reason, one level down. Both write paths pass
    `ratchet=False`, so a caller reporting what the write path *would* choose has to
    be able to say so. Asking with the ratchet on made every MAX and MIN comparison
    tautological: the stored value was folded in as a candidate of its own, so it
    always agreed with itself and no drift was reportable.

    Pass `existing` regardless of `ratchet`. FILL_ONLY consults it as **policy**, not
    as a ratchet: an identity field already on the row is never overwritten, and that
    is what the write path does too. Dropping it is what once reported 73 healthy rows
    as drifted.
    """
    return _resolve(field_name, claims, existing, ratchet=ratchet)


def _resolve(field_name: str, claims: list[_Claim], existing: Any, *, ratchet: bool = True) -> Any:
    """Apply the *field's* policy to choose one value. Thin wrapper over `resolve`.

    A field in :data:`CLAIM_OWNED_FIELDS` with no live claim is empty, whatever the
    row held — see that constant for why `existing` may not stand in for a citation.
    """
    if field_name in CLAIM_OWNED_FIELDS and all(c.decided_against for c in claims):
        return None
    return resolve(
        FIELD_POLICY.get(field_name, Policy.PREFER_WEIGHT),
        claims,
        existing,
        ratchet=ratchet,
        revive=True,
    )


def _unstated(project: Project, by_field: dict[str, list[_Claim]]) -> dict[str, Any]:
    """The claim-owned values a recompute is about to find no live claim for.

    Captured before the merge so the note can name what the row held; `_note_unstated`
    writes it only for what is still empty once the tranches and parties have had
    their say.
    """
    out: dict[str, Any] = {}
    for name in CLAIM_OWNED_FIELDS:
        held = getattr(project, name, None)
        if held is None or (name == "phase" and held == DEFAULT_PHASE):
            continue
        if all(c.decided_against for c in by_field.get(name, [])):
            out[name] = held
    return out


def _note_unstated(project: Project, held: dict[str, Any]) -> None:
    """Record, as a rule's decision, each value cleared because nothing states it.

    Plain prose through `logic.record_decision`, so a re-ingest never erases it and
    `audit.settled_codes` reads it back. Written only for what the recompute left
    empty: a figure the tranches restated is not "cleared", it is re-cited.
    """
    from tracker.audit import fmt_value
    from tracker.logic import record_decision

    for name, was in sorted(held.items()):
        now = getattr(project, name, None)
        if name == "phase":
            if now != DEFAULT_PHASE:
                continue
            what = f"phase {was} -> {DEFAULT_PHASE} (no citation on this row states a phase)"
        elif now is None:
            what = f"{name} {fmt_value(was)} -> empty (no citation on this row states it)"
        else:
            continue
        record_decision(project, "value_without_evidence", what, by="rule")


def resolve(
    policy: Policy,
    claims: list[_Claim],
    existing: Any,
    *,
    rank: dict[str, int] | None = None,
    terminal: tuple[str, ...] = PHASE_TERMINAL,
    default: Any = None,
    ratchet: bool = True,
    revive: bool = False,
) -> Any:
    """Apply a merge policy to choose one value.

    Split out from `_resolve` so `capacity_block` fields go through this engine
    rather than a second copy of it. Blocks need the same discipline fields need —
    most of all the 待确认 rule below — and two implementations of "confirmed
    first, then weight, then recency" would drift.

    `rank`/`terminal`/`default` parameterise the LADDER policy, so the project
    `phase` progression and a block's own status progression share one
    implementation. `revive` lets newer quoted progress outrank an older stop; the
    campus stage passes it (through `_resolve`) and a block's status does not.

    Unconfirmed (待确认) claims are discarded outright whenever any confirmed claim
    exists for the field. Done here, once, rather than inside each policy: MAX and
    MIN scan every claim and LADDER takes the furthest-along, so any of the three
    would otherwise let an unquoted value beat a quoted one.

    A claim a *decision* ruled against leaves the merge entirely, before that rule
    runs. The two are different questions: 待确认 measures the evidence, and an
    unquoted value is a last resort that still beats nothing, which is why the filter
    above is conditional on a confirmed rival existing. (For a campus's own
    :data:`CLAIM_OWNED_FIELDS`, bar its stage, it no longer beats nothing:
    :func:`unsupported` rules it out before it gets here.) `superseded` records that a
    human or the conflict solver ruled the figure out, and it has to hold even when
    it is the only claim left — otherwise "no source we trust states this" resolves
    straight back to the figure nobody trusts. That was why clearing a capacity never
    stuck: the claim was demoted, no confirmed rival remained, and the last-resort
    rule handed the bad figure back.

    One building's figure is dropped too whenever one for the whole site is left,
    and a directory's whenever a first-hand one is — the later filters in
    :func:`contenders`, where all four now live, so the readers that report a contest
    apply exactly the rules that decided it.

    `ratchet` folds the value already on the row into the comparison, and governs all
    three policies that scan the whole claim set — MAX, MIN and PHASE. It was
    threaded into PHASE alone, which made it a lie for the other two: a stored figure
    was one of its own candidates and therefore self-justifying, so Stargate Abilene
    held `mw_built = 1200` against a single well-quoted 200 and superseding a claim
    demoted the citation without moving the value. Both write paths pass
    `ratchet=False`, so the result is a deterministic function of the claim set.

    Turning the ratchet off does **not** make a field clearable here. With no
    candidate this policy can read — no claims at all, or none of the right type —
    `existing` comes back exactly as before, because :data:`DERIVED_FIELDS` cites that
    return as the reason `blocker` cannot live in the merge loop, and the identity
    fields depend on it. Clearing is decided one level up, in `_resolve`, and only for
    :data:`CLAIM_OWNED_FIELDS` — the facts that must be stated by a live claim or not
    stored at all.
    """
    if not claims:
        return existing
    claims = contenders(claims)
    if not claims:
        return existing

    if policy is Policy.FILL_ONLY:
        return existing if existing is not None else claims[0].value

    if policy is Policy.MAX:
        numeric = [c.value for c in claims if isinstance(c.value, (int, float))]
        if ratchet and isinstance(existing, (int, float)):
            numeric.append(existing)
        return max(numeric) if numeric else existing

    if policy is Policy.MIN:
        # Dates are ISO strings in claims, so lexical order is chronological.
        # `existing` participates only while the ratchet is on: an earlier date
        # already on the row is the earliest anybody saw *if* something still says
        # so. With it off, the row's own date gets no vote, which is what lets a
        # `first_announced` that outlived its citation move.
        values = [str(c.value) for c in claims]
        if ratchet and existing is not None:
            values.append(existing.isoformat() if hasattr(existing, "isoformat") else str(existing))
        if not values:
            return existing
        earliest = min(values)
        held = [c for c in claims if str(c.value) == earliest]
        if not held:
            return earliest  # the row's own date, under the ratchet
        winner = min(held, key=lambda c: _PRECISION_ORDER.get(c.precision or "day", 0))
        return _refine_date(winner, claims, earliest=True).value

    if policy is Policy.PHASE:
        return _resolve_ladder(
            claims,
            existing,
            rank=rank or _PHASE_RANK,
            terminal=terminal,
            default=default if default is not None else DEFAULT_PHASE,
            ratchet=ratchet,
            revive=revive,
        )

    # PREFER_WEIGHT: claims are pre-sorted by (weight, recency).
    return _refine_date(claims[0], claims, earliest=False).value


#: Date precision, finest first. A coarse claim is a span of days: "2025" is all of
#: 2025, "Q3 2025" July to September.
_PRECISION_ORDER: dict[str, int] = {"day": 0, "month": 1, "quarter": 2, "half": 3, "year": 4}
_PRECISION_MONTHS: dict[str, int] = {"month": 1, "quarter": 3, "half": 6, "year": 12}


def _date_span(claim: _Claim) -> tuple[_dt.date, _dt.date] | None:
    """The days a date claim covers at the precision it was stated, or None."""
    try:
        start = _dt.date.fromisoformat(str(claim.value)[:10])
    except ValueError:
        return None
    precision = claim.precision or "day"
    if precision == "year":
        return _dt.date(start.year, 1, 1), _dt.date(start.year, 12, 31)
    months = _PRECISION_MONTHS.get(precision)
    if months is None:
        return start, start
    month = start.month - 1 + months
    after = _dt.date(start.year + month // 12, month % 12 + 1, 1)
    return start, after - _dt.timedelta(days=1)


def _refine_date(winner: _Claim, claims: list[_Claim], *, earliest: bool) -> _Claim:
    """A finer date the winner's own span contains, if any claim states one.

    **A coarse date must never displace a finer one that falls inside it.** "2023"
    is stored as 2023-01-01 at year precision, so the MIN policy read it as earlier
    than Fairwater's announcement on 2023-03-30 and the row lost its day; on
    2026-10-19, re-reads and the archive walk did that to at least eight rows —
    Stargate Abilene's expected-online "September 2025" became "2025". The two claims
    do not disagree: one says when within the year. So the winner is narrowed, as
    long as some claim is finer and inside its span: the earliest such claim for
    MIN, the strongest for the other policies (claims arrive strongest first).
    Nothing outside the winner's span is consulted, so a refinement can never move
    a date to another year. A claim with no recorded precision is a day.
    """
    current = winner
    for _ in range(len(_PRECISION_ORDER)):
        span = _date_span(current)
        if span is None:
            return current
        rank = _PRECISION_ORDER.get(current.precision or "day", 0)
        inside = []
        for claim in claims:
            if _PRECISION_ORDER.get(claim.precision or "day", 0) >= rank:
                continue
            got = _date_span(claim)
            if got is not None and span[0] <= got[0] and got[1] <= span[1]:
                inside.append((got[0], claim))
        if not inside:
            return current
        current = min(inside, key=lambda pair: pair[0])[1] if earliest else inside[0][1]
    return current


def _resolve_ladder(
    claims: list[_Claim],
    existing: Any,
    *,
    rank: dict[str, int],
    terminal: tuple[str, ...],
    default: Any,
    ratchet: bool = True,
    revive: bool = False,
) -> Any:
    """Furthest along a progression, but a terminal state wins over older progress.

    A project a newer source says is cancelled is cancelled, even though
    "operational" sits further along. Paused/cancelled are statements about the
    thing stopping, not about its degree of completion.

    **With `revive`, a stop yields to newer, real progress** (:func:`_moving_again`).
    Until 2026-10-31 any stop won whatever its date, against the paragraph above:
    #2051 Joliet's February "on hold indefinitely" outranked its March and May
    approvals, so the campus read as stopped after it had moved on. Only the campus
    stage passes it; a block's status keeps the older rule.

    Parameterised so a block's status ladder reuses it: same argument, different
    rungs.

    `ratchet` folds the value already on the row into the comparison. **No write path
    uses it**: `upsert_record` and `recompute_from_sources` both pass `ratchet=False`,
    because each derives the row from the complete set of citations rather than from
    whatever the row happened to be carrying, so the guard has nothing to protect and
    the stored value stops being self-justifying. It stays on by default for the read
    paths, and `logic.check_collisions` turns it off for the same reason the writers
    do — to report what the write path would choose.

    Without that, `phase` can only ever climb. Hyperion (#10) read `operational`
    because a single Instagram post said so — a claim the evidence gate had already
    marked 待确认, which `resolve` discards outright whenever any confirmed claim
    exists. The confirmed claims say `construction`, `resolve` returns
    `construction` from them, and the row still said `operational` for weeks
    because nothing could lower it. It cannot flap, either: a recompute is a
    deterministic function of the claim set.
    """
    stopped = [c for c in claims if c.value in terminal]
    if stopped:
        moving = _moving_again(claims, stopped, rank) if revive else []
        if not moving:
            # Claims are sorted strongest-and-newest first.
            return stopped[0].value
        claims = moving
    ranked = [c.value for c in claims if c.value in rank]
    if ratchet and existing in rank:
        ranked.append(existing)
    if not ranked:
        return existing or default
    return max(ranked, key=lambda p: rank[p])


#: Wording that makes a stage sentence a report of stopping, whatever stage it was read
#: as. #1529's newer `construction` sentences were stop-work orders ("immediately cease
#: work"); read as progress, they would have restarted a campus the county had stopped.
_STOP_SAID = re.compile(
    r"\b(?:stop[- ]work|cease[sd]?|ceasing|halt(?:s|ed|ing)?|paus(?:e|es|ed|ing)|"
    r"on hold|suspend(?:s|ed|ing)?|withdr(?:aw|aws|awn|awing|ew))\b",
    re.IGNORECASE,
)


def _moving_again(
    claims: list[_Claim], stopped: list[_Claim], rank: dict[str, int]
) -> list[_Claim]:
    """The claims showing a stopped campus moving again, or [] when none do.

    Each must be:

    * **real progress**: a rung above the first (permitting, construction,
      operational). A newer article that only mentions the plan is not a restart;
    * **newer than every report of the stop**, both dated. An undated stop could be
      the newest and an undated claim the oldest, so neither is guessed at;
    * **quoted and first-hand**: a 待确认 value is evidence of nothing yet, and a
      directory restates whatever it last copied;
    * **not itself a stop** (:data:`_STOP_SAID`): a stop-work order read as
      `construction` reports the opposite of progress;
    * **told by two publishers**. One sentence is not enough: #1529's only newer
      report without a stop in it said its approvals "have not been overturned" amid
      threatened litigation, and was read as `permitting` beside two stop-work orders.

    Claims older than the latest stop are left out of the answer as well: a campus
    that restarted is at the stage it restarted at, not the one it had reached before
    it stopped.
    """
    stops = [_published_day(c) for c in stopped]
    if any(day is None for day in stops):
        return []
    last_stop = max(stops)
    first_rung = min(rank.values())
    out = []
    for claim in claims:
        if claim.value not in rank or rank[claim.value] <= first_rung:
            continue
        if not claim.confirmed or claim.tertiary or not claim.quote:
            continue
        day = _published_day(claim)
        if day is None or day <= last_stop or _STOP_SAID.search(claim.quote):
            continue
        out.append(claim)
    if len({conf.registrable_domain(c.url) for c in out}) < 2:
        return []
    return out


def _conflict_notes(by_field: dict[str, list[_Claim]]) -> tuple[list[str], list[str]]:
    """Disclosure lines for fields where sources materially disagree.

    Implements PRD open question Q2: both values stay in their own `source` rows,
    the spread is disclosed here when it exceeds the tolerance, and the project
    field takes the higher-weighted claim.
    """
    lines: list[str] = []
    fields: list[str] = []
    for field_name in conf.KEY_FIELDS:
        claims = by_field.get(field_name, [])
        # The same filters `resolve` applies, and for the same reason: a claim the
        # engine discarded outright is not a rival, and reporting it as one
        # describes a contest that never happened. Observed live on Fairwater (#1),
        # whose notes credited a placeholder URL as the "higher-weighted" side of a
        # phase conflict — a source that does not exist, disputing nothing. A
        # superseded figure is the same story with a decision behind it: once it is
        # ruled out, the disagreement is settled and the note should stop announcing
        # it every recompute. A directory beside a first-hand report is a third:
        # the rule settled it, so there is nothing for a reader to weigh.
        claims = contenders(claims, waiting=True)
        if len(claims) < 2:
            continue
        best = claims[0]
        others = [c for c in claims[1:] if conf.values_conflict(best.value, c.value)]
        if not others:
            continue
        fields.append(field_name)
        rival = others[0]
        detail = f"{best.value!r} ({best.source_type}) vs {rival.value!r} ({rival.source_type})"
        if isinstance(best.value, (int, float)) and isinstance(rival.value, (int, float)):
            scale = max(abs(float(best.value)), abs(float(rival.value)))
            if scale:
                spread = abs(float(best.value) - float(rival.value)) / scale
                detail += f" [{spread:.0%} spread]"
        # Say which rule actually settled it. This used to read "kept
        # higher-weighted value" unconditionally, which is false whenever the two
        # claims carry the same weight — the common case, since `government_doc`
        # and `company_filing` are both 3. Hyperion's notes asserted credibility
        # decided $10B over $50B when both sources were weight 3 and the tiebreak
        # was crawl order. The notes are where an operator judges whether a value
        # is trustworthy, so a wrong reason there is worse than no reason.
        #
        # Imported inside the function: `logic` imports this module, so a
        # module-level import would close the cycle.
        from tracker.logic import decision

        policy = FIELD_POLICY.get(field_name, Policy.PREFER_WEIGHT)
        _, why = decision(policy, best, rival, claims)
        lines.append(f"{NOTE_PREFIX} conflict {field_name}: {detail}; {why}")
    return lines, fields


def record_tag(urls: list[str]) -> str:
    """Short stable id for the set of sources one ingest record carries.

    Used to scope that record's note lines so re-ingesting it *replaces* its own
    disclosures instead of adding another variant beside them.
    """
    joined = "\n".join(sorted(urls))
    return hashlib.sha1(joined.encode("utf-8"), usedforsecurity=False).hexdigest()[:8]


def _merge_notes(
    existing: str | None,
    derived: list[str],
    contributed: list[str],
    *,
    tag: str | None,
    preserve_derived: tuple[str, ...] = (),
) -> str | None:
    """Rebuild the notes block from three kinds of line.

    * **Operator prose** — no marker at all. Never touched.
    * **Derived** (:data:`NOTE_PREFIX`) — a pure function of the current claims,
      so it is regenerated wholesale. That is what makes a resolved conflict's
      disclosure *disappear* rather than linger forever.
    * **Contributed** (``[source:<tag>]``) — a statement about one ingest record's
      sources, e.g. "this MW figure is generator nameplate". Lines carrying *this*
      record's tag are replaced; lines from other records are preserved.

    The tag is what makes both halves of that work. Contributed lines cannot be
    regenerated wholesale: when two records resolve to one project (two queue rows
    for one site), each carries its own disclosure, and rebuilding would let them
    erase each other and churn `updated_at` on every run forever. But they cannot
    simply accumulate either — re-extracting an article whose wording changed then
    leaves the stale variant sitting next to the new one, which was observed live:
    a corrected "dropped value" note appeared beside the wrong one it replaced.

    Scoping by record gives the right answer to both.

    `tag=None` means *no ingest record is in scope* — nothing contributed is
    superseded. `recompute_from_sources` calls it that way: it re-derives a row
    from the citations it already holds, without an incoming record.

    `preserve_derived` names derived lines the caller cannot regenerate, by the
    text following the marker. Without it a caller holding only *some* of the
    derived families would silently delete the others, since derived lines are
    rebuilt wholesale. See :data:`_INGEST_ONLY_NOTES`.
    """
    mine = f"{SOURCE_NOTE_PREFIX}[{tag}]" if tag is not None else None
    human: list[str] = []
    other_contributed: list[str] = []
    kept_derived: list[str] = []
    for raw in (existing or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if mine is not None and line.startswith(mine):
            continue  # this record's own, superseded by `contributed`
        if line.startswith(SOURCE_NOTE_PREFIX):
            other_contributed.append(line)
        elif line.startswith(NOTE_PREFIX):
            body = line[len(NOTE_PREFIX) :].lstrip()
            if any(body.startswith(prefix) for prefix in preserve_derived):
                kept_derived.append(line)
            continue  # derived; rebuilt below
        else:
            human.append(line)

    all_contributed = sorted(dict.fromkeys(other_contributed + contributed))
    combined = human + sorted(dict.fromkeys(kept_derived + derived)) + all_contributed
    return "\n".join(combined) or None


def _find_duplicate_candidate(
    session: Session, key: str, payload: dict[str, Any]
) -> Project | None:
    """A project that may be the same site at a different location granularity.

    Never merged automatically — surfaced so `review` can ask a human. See the
    `dedup.py` module docstring for why string matching cannot decide this.

    Two ways to match, both needed:

    * **Shared alternate key.** Either row knowing both a city and its county has
      two possible identities, so a city row and a county row for one site
      intersect even though their locality *names* differ ("mount pleasant" vs
      "racine"). This is the PRD's own example.
    * **Cross-granularity name match.** The locality names agree once the
      County/Parish word is discounted ("Racine" vs "Racine County").
    * **Same site, different party.** One campus routinely has three companies
      attached — one builds it, one leases it, one occupies it — and each spelling
      produces its own key, so the site is stored several times over. Measured:
      the Abilene Stargate campus existed four times, as Crusoe, as Oracle, as
      OpenAI and as "OpenAI/Oracle", each carrying the same 1.2 GW. Every key was
      correct and the building was one. This case does not share a company prefix
      with anything, so it needs its own query. See
      `dedup.looks_like_the_same_site` for why locality alone is not the test.
    """
    incoming = all_keys(
        payload.get("company"), payload.get("city"), payload.get("county"), payload.get("state")
    )
    same_company_prefix = key.split("|", 1)[0] + "|%"
    rows = session.scalars(select(Project).where(Project.dedup_key.like(same_company_prefix))).all()
    for row in rows:
        if row.dedup_key == key:
            continue
        existing = all_keys(row.company, row.city, row.county, row.state)
        if incoming & existing or is_cross_granularity_match(key, row.dedup_key):
            return row

    # Same locality, different company. Scoped by the locality half of the key so
    # this stays one indexed-ish scan rather than a comparison against every row.
    locality_suffix = "|" + key.split("|", 1)[1]
    neighbours = session.scalars(
        select(Project).where(Project.dedup_key.like("%" + locality_suffix))
    ).all()
    for row in neighbours:
        if row.dedup_key == key:
            continue
        if looks_like_the_same_site(
            payload.get("name"),
            payload.get("company"),
            row.name,
            row.company,
            locality=payload.get("city") or payload.get("county"),
        ):
            return row
    return None


def _snapshot(project: Project) -> tuple:
    """Every value that `updated_at` is meant to track."""
    return tuple(getattr(project, f) for f in (*WRITABLE_FIELDS, "confidence", "dedup_key"))


# --- Two projects from one article, one row -------------------------------------
#
# One article can name two projects that turn out to be one site: two spellings of
# a campus under one company and town, or the identity arbiter's `same_site` answer
# routing the second onto the row the first just made. Both records carry the same
# URL, so both are the one `(project, url)` citation. The write below used to treat
# the second as a re-read and *replace* the first's claims, quotes, blocks and
# parties — measured on a copy of production, a row kept 1000 MW and $3.3B while
# its only citation claimed `expected_online` alone, which left nothing to hold the
# values up the next time anything recomputed the row.
#
# They are not a re-read. They are two readings of one article about one site, and
# the citation is what the article says about the row — the union of the two.

#: Fields a second reading never reports as a disagreement. Identity fields are
#: FILL_ONLY and differ between two projects by construction (that is why they were
#: two projects), and `blocker` is derived from the risk rows, so a rival summary is
#: noise rather than a contested fact.
_NOT_A_RIVALRY: frozenset[str] = frozenset(
    {"name", "company", "city", "county", "state", "country", "lat", "lon", "blocker", "notes"}
)


def _agents(meta: dict[str, Any], name: str) -> bool:
    """Whether a claim's envelope says only the search agent vouches for it."""
    entry = meta.get(name)
    return isinstance(entry, dict) and bool(entry.get(AGENT_ONLY))


def _mark_agents(meta: dict[str, Any], name: str) -> None:
    """Say so on the envelope, where it outlives the citation's writer and the reason."""
    entry = meta.get(name)
    meta[name] = {**(entry if isinstance(entry, dict) else {}), AGENT_ONLY: True}


def _footing(why: str | None) -> int:
    """What an unconfirmed claim has behind it: 0 no usable sentence, 1 one only the search
    agent vouches for, 2 one that says what else its figure is, 3 a ruling."""
    if why in DECIDED_REASONS:
        return 3
    if why == AGENT_ONLY:
        return 1
    return 0 if why is None or why in UNQUOTED_REASONS else 2


def _beside_a_find(held: Any, value: Any, why: str | None, other: str | None) -> bool:
    """Whether the second of two unconfirmed claims is kept, one of them the agent's.

    Neither sets the field, so what is asked is which evidence is worth keeping: the one
    with more behind it (:func:`_footing`). Except that a refusal answers for its own
    figure only: against a find of another figure it is the find that is kept, whichever
    was read first. The price of the land says nothing of what the campus costs.
    """
    mine, theirs = _footing(why), _footing(other)
    if {mine, theirs} == {1, 2} and not _same_claim(held, value):
        return theirs == 1
    return theirs > mine


def fold_reading(
    claims: dict[str, Any],
    unconfirmed: dict[str, str | None],
    quotes: dict[str, str],
    meta: dict[str, Any],
    *,
    extra_claims: dict[str, Any],
    extra_unconfirmed: dict[str, str | None],
    extra_quotes: dict[str, str],
    extra_meta: dict[str, Any],
) -> tuple[list[tuple[str, Any, Any]], set[str]]:
    """Fold a second reading of one article into the first, in place.

    **The rule: the first reading stands, except where it has nothing to stand on.**
    A field the first reading did not claim, or claimed without a quote, takes the
    second's value — with its quote, its 待确认 reason and its envelope, so a value
    never travels without the evidence that admitted it. Otherwise the first value
    stays, and the rival is returned so the caller can disclose it.

    Why not the field's own merge policy (max for `mw_built`, earliest for
    `first_announced`): those policies choose between *sources*, and these are two
    halves of one. Two projects one article names — "Phase 1, 1,000 MW" and "Phase 2,
    1,200 MW" — landing on one row are each a part of the site, so neither the larger
    nor the first is the campus figure. The first is kept because the model lists the
    article's own subject first and because a fixed order makes the citation a pure
    function of the records; the other is not thrown away but named in the notes,
    which is where a person deciding whether the row should be split looks.

    A field carrying a DECISION (`superseded`, `misread`) is never taken over: it is a
    ruling about this citation's claim, and a second project arriving with a quote is
    not new evidence against it.

    **A figure only the search agent vouches for** gives way to a ruling and to a refusal
    of that same figure, which have answered it, and takes the place of a claim nothing
    was quoted for (:func:`_beside_a_find`). Until 2026-12-23 the first reading stood
    here too: a merge lost the ruling, and the sentence the agent brought for a claim that
    lacked only a sentence was thrown away.

    Returns `(rivals, taken)`: `(field, kept, rival)` for every tracked fact the two
    readings disagree on, and the fields the second reading supplied. `unconfirmed`
    maps a field to its reason, or None where none was recorded.
    """
    rivals: list[tuple[str, Any, Any]] = []
    taken: set[str] = set()
    for name, value in extra_claims.items():
        if value is None:
            continue
        held = claims.get(name)
        decided = unconfirmed.get(name) in DECIDED_REASONS
        takes = not decided and (
            held is None
            or (name in unconfirmed and name not in extra_unconfirmed)
            or (
                name in unconfirmed
                and (_agents(meta, name) or _agents(extra_meta, name))
                and _beside_a_find(held, value, unconfirmed[name], extra_unconfirmed[name])
            )
        )
        if not takes:
            if held is not None and not _same(held, value) and name not in _NOT_A_RIVALRY:
                rivals.append((name, held, value))
            continue
        taken.add(name)
        claims[name] = value
        for mine, theirs in ((quotes, extra_quotes), (meta, extra_meta)):
            if name in theirs:
                mine[name] = theirs[name]
            else:
                mine.pop(name, None)
        if name in extra_unconfirmed:
            unconfirmed[name] = extra_unconfirmed[name]
        else:
            unconfirmed.pop(name, None)
    return rivals, taken


def union_by_key(first: list[Any], second: list[Any], key: Any) -> list[Any]:
    """`first`, then whatever of `second` it does not already hold, by `key`.

    For the blocks and parties two readings of one article describe. On a collision
    the first reading's entry stands, the same rule `fold_reading` applies to fields.
    """
    seen = {key(item) for item in first}
    out = list(first)
    for item in second:
        marker = key(item)
        if marker not in seen:
            seen.add(marker)
            out.append(item)
    return out


def _block_key(block: Any) -> str:
    """The order `upsert_record` writes blocks in, and what counts as the same one."""
    label = block.get("label") if isinstance(block, dict) else getattr(block, "label", "")
    return str(label or "").lower()


def _party_marker(party: Any) -> tuple[str, str]:
    """(role, key) — the order `upsert_record` writes parties in, and their identity."""
    if isinstance(party, dict):
        return str(party.get("role") or ""), _party_key(str(party.get("name") or ""))
    return party.role, _party_key(party.name)


def union_blocks(first: list[Any], second: list[Any]) -> list[Any]:
    """Blocks two readings described, one per label. Records or stored JSON alike."""
    return union_by_key(first, second, _block_key)


def union_parties(first: list[Any], second: list[Any]) -> list[Any]:
    """Parties two readings named, one per (role, company). Records or JSON alike."""
    return union_by_key(first, second, _party_marker)


#: Who gave the rival figure, in the default disclosure.
_SIBLING = "another project this article names that resolved to this row"
#: The same for the search agent's facts, which are about this row and no other.
_AGENT_READING = "this row when the search agent read it"


def rival_note(
    field_name: str,
    kept: Any,
    rival: Any,
    *,
    given_by: str = _SIBLING,
    why: str | None = None,
) -> str:
    """The disclosure for a figure a second reading of the same article gave. `why` is the
    reason the kept one is 待确认 or ruled out, when it is: "kept" is not "in use"."""
    standing = f" ({why})" if why else ""
    return (
        f"this article also gave {field_name} = {rival!r} for {given_by}; "
        f"the first reading's {kept!r}{standing} was kept on the citation"
    )


def _json_object(raw: str | None) -> dict[str, Any]:
    try:
        got = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _json_array(raw: str | None) -> list[Any]:
    try:
        got = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return got if isinstance(got, list) else []


def _split(raw: str | None) -> set[str]:
    return {f.strip() for f in (raw or "").split(",") if f.strip()}


@dataclass
class _Citation:
    """One citation's per-field evidence, in the shape `fold_reading` works on.

    Built from a stored `Source` row or from an arriving `SourceRecord`, so the same
    fold serves a second project from one article (`upsert_record(reading=...)`) and
    the two copies of one URL a merge brings together (`fold_source`).

    `quoted` is its own fact rather than "claimed and not flagged": a superseded
    figure keeps its place in `source.fields` because its quote is still real — see
    `conflicts.supersede` — so it has to be carried, not re-derived.

    `extractor` is who wrote it, and what that writer may not set (:data:`WITHHELD`) is
    `agent_only` from the start: a claim leaves its writer behind when it is folded into
    another's citation. It has to be done here for the citations written before the agent
    filed its own finds that way, which a row merge would otherwise turn into the value.
    Such a claim's envelope is marked too, because the reason alone does not last: a find
    whose sentence is a purchase price is filed under that, and the day the rule stops
    reading the sentence so, the nightly re-gate would hand the figure back as quoted.
    """

    claims: dict[str, Any]
    unconfirmed: dict[str, str | None]
    quoted: set[str]
    quotes: dict[str, str]
    meta: dict[str, Any]
    blocks: list[Any]
    parties: list[Any]
    excerpt: str | None
    extractor: str | None
    #: When each ruling was made and by whom (`conflicts.note_ruling`). It goes with the
    #: claim it is about: undated, a ruling counts as made on `conflicts.DATED_FROM`, and
    #: any report since could lift it.
    rulings: dict[str, Any] = dc_field(default_factory=dict)

    def __post_init__(self) -> None:
        withheld = _withheld(self)
        for name, value in self.claims.items():
            if value is None:
                continue
            if name in withheld:
                # Not quoted even when it is ruled out, or lifting the ruling would leave
                # a live figure behind (`conflicts.lift_ruling`).
                self.quoted.discard(name)
                self.unconfirmed[name] = self.unconfirmed.get(name) or AGENT_ONLY
            if self.unconfirmed.get(name) == AGENT_ONLY or name in withheld:
                _mark_agents(self.meta, name)

    @classmethod
    def of_row(cls, row: Source) -> _Citation:
        reasons = _json_object(row.unconfirmed_reasons)
        unconfirmed: dict[str, str | None] = {
            f: reasons.get(f) for f in _split(row.unconfirmed_fields)
        }
        unconfirmed.update({f: r for f, r in reasons.items() if r in DECIDED_REASONS})
        return cls(
            claims=_json_object(row.claims),
            unconfirmed=unconfirmed,
            quoted=_split(row.fields),
            quotes=_json_object(row.quotes),
            meta=_json_object(row.claim_meta),
            blocks=_json_array(row.blocks),
            parties=_json_array(row.parties),
            excerpt=row.excerpt,
            extractor=row.extractor,
            # `losses` reads a snapshot's citations without it.
            rulings=_json_object(getattr(row, "rulings", None)),
        )

    @classmethod
    def of_record(cls, sr: Any, claims: dict[str, Any]) -> _Citation:
        reasons = dict(sr.unconfirmed_reasons)
        unconfirmed = {f: reasons.get(f) for f in sr.unconfirmed if f in claims}
        return cls(
            claims=dict(claims),
            unconfirmed=unconfirmed,
            quoted={f for f in claims if f not in unconfirmed},
            quotes=dict(sr.quotes or {}),
            meta=dict(sr.claim_meta or {}),
            blocks=[b.as_json() for b in sr.blocks],
            parties=[p.as_json() for p in sr.parties],
            excerpt=sr.excerpt,
            extractor=sr.extractor,
        )

    def finds(self) -> _Citation:
        """The claims on it only the search agent vouches for, as a reading of their own."""
        mine = {name for name in self.claims if _agents(self.meta, name)}

        def part(mapping: dict[str, Any]) -> dict[str, Any]:
            return {name: value for name, value in mapping.items() if name in mine}

        return _Citation(
            claims=part(self.claims),
            unconfirmed=part(self.unconfirmed),
            quoted=self.quoted & mine,
            quotes=part(self.quotes),
            meta=part(self.meta),
            blocks=[],
            parties=[],
            excerpt=None,
            extractor=self.extractor,
            rulings=part(self.rulings),
        )

    def absorb(self, other: _Citation) -> tuple[list[tuple[str, Any, Any]], set[str]]:
        """Fold `other` in by `fold_reading`'s rule. Returns (rivals, fields taken)."""
        rivals, taken = fold_reading(
            self.claims,
            self.unconfirmed,
            self.quotes,
            self.meta,
            extra_claims=other.claims,
            extra_unconfirmed=other.unconfirmed,
            extra_quotes=other.quotes,
            extra_meta=other.meta,
        )
        self.quoted = {f for f in self.quoted if f not in taken} | (taken & other.quoted)
        for name in taken:
            self.rulings.pop(name, None)
            if name in other.rulings:
                self.rulings[name] = other.rulings[name]
        for name in other.quoted - taken:
            # Ruled out here, and quoted there by a step that may set the field. The ruling
            # is about the figure, so it stands; but the figure is no longer the agent's
            # alone, and lifted it counts. Left the agent's, a verified answer on the page
            # ruled the wrong figure out and left the field empty (`answer_apply.apply`).
            if _agents(self.meta, name) and _same_claim(
                self.claims.get(name), other.claims.get(name)
            ):
                self.quoted.add(name)
                for mine, theirs in ((self.quotes, other.quotes), (self.meta, other.meta)):
                    mine.pop(name, None)
                    if name in theirs:
                        mine[name] = theirs[name]
        self.blocks = union_blocks(self.blocks, other.blocks)
        self.parties = union_parties(self.parties, other.parties)
        self.excerpt = self.excerpt or other.excerpt
        if _withheld(self) and not _withheld(other):
            # Read by a step that may set every field as well, so it is that step's
            # citation. Left under the agent's name, the figure the other reading quoted
            # would be withheld with the agent's own.
            self.extractor = other.extractor
        return rivals, taken

    def disclose(self, rivals: list[tuple[str, Any, Any]], *, given_by: str) -> list[str]:
        """The note lines for the rival figures an `absorb` left out."""
        return [
            rival_note(name, kept, rival, given_by=given_by, why=self.unconfirmed.get(name))
            for name, kept, rival in rivals
        ]

    def write(self, row: Source) -> None:
        """Store it back, sorted exactly as `upsert_record` writes a citation."""
        from tracker.blocks import RULED_OUT

        held = self.claims

        def dumped(mapping: dict[str, Any], *beside: str) -> str | None:
            kept = {k: v for k, v in mapping.items() if k in held or k in beside}
            return json.dumps(kept, sort_keys=True, ensure_ascii=False) if kept else None

        row.claims = json.dumps(held, sort_keys=True, ensure_ascii=False) if held else None
        row.fields = derive_fields({k: v for k, v in held.items() if k in self.quoted})
        row.unconfirmed_fields = derive_fields(
            {k: v for k, v in held.items() if k in self.unconfirmed}
        )
        # And the ruling on its tranches, which names no claimed field: dropped, a fold
        # put tranches an operator had ruled out of the row straight back on it.
        row.unconfirmed_reasons = dumped(
            {k: r for k, r in self.unconfirmed.items() if r}, RULED_OUT
        )
        row.rulings = dumped(self.rulings, RULED_OUT)
        row.extractor = self.extractor
        row.quotes = dumped(self.quotes)
        row.claim_meta = dumped(self.meta)
        row.excerpt = self.excerpt
        row.blocks = (
            json.dumps(sorted(self.blocks, key=_block_key), ensure_ascii=False)
            if self.blocks
            else None
        )
        row.parties = (
            json.dumps(
                sorted(self.parties, key=lambda p: (*_party_marker(p), str(p.get("name") or ""))),
                ensure_ascii=False,
            )
            if self.parties
            else None
        )


def _fold_into_row(row: Source, sr: Any, claims: dict[str, Any]) -> list[str]:
    """Merge a second reading's citation into the row the first reading wrote.

    The JSON-column twin of `crawl._fold_same_row`, which does the same on records
    before they reach here; both apply `fold_reading`, so the rule has one home.
    Returns the disclosure lines for rival figures.
    """
    citation = _Citation.of_row(row)
    rivals, _taken = citation.absorb(_Citation.of_record(sr, claims))
    citation.write(row)
    given_by = _AGENT_READING if _withheld(sr) else _SIBLING
    return citation.disclose(rivals, given_by=given_by)


def fold_source(into: Source, other: Source, *, given_by: str) -> tuple[list[str], int]:
    """Fold another stored copy of the same URL into `into`.

    For `tracker merge`, where the row being folded away can hold its own copy of a
    citation the survivor also has. Both are readings of one article, so the
    survivor's copy absorbs the other by `fold_reading`'s rule — its own values
    stand — instead of the other copy being deleted along with whatever only it
    said. Measured on a copy of production: across the suspected pairs, 9 of 25
    shared URLs held claims only the folded copy had, 13 fields in all.

    Returns the disclosure lines for rival figures, and how many claims the survivor's
    copy took from the other.
    """
    citation = _Citation.of_row(into)
    rivals, taken = citation.absorb(_Citation.of_row(other))
    citation.write(into)
    return citation.disclose(rivals, given_by=given_by), len(taken)


# --- Putting back a claim a later reading dropped --------------------------------
#
# A re-read replaces a citation wholesale, so a field the new reading did not repeat
# goes with it — the quote, the value, and the row's figure, since a claim-owned field
# with no live claim is emptied. From 2026-10-30 to 11-16 a re-read kept such a claim
# whenever the article still held its sentence. That was switched off: a newer reading
# may leave a field out *because* it no longer trusts the sentence, and nothing can
# tell that from a model answering differently twice. It kept 32 values; of the 21 still on
# rows on 11-17, several were a projection or an estimate, and a kept value never shows as a change, so
# no review saw it. A dropped value now shows in `tracker changes` and can be drawn
# for the spot check; `reinstate` remains for `tracker losses --restore`, run by a
# person who has read the list, and for what only the search agent found
# (`_carry_finds`), which sets no value either way.


def reinstate(row: Source, earlier: _Citation, names: list[str]) -> list[str]:
    """Put each of `names` back on `row` exactly as `earlier` held it.

    The value, the sentence, the envelope, and the reason it was set aside (a ruling,
    `agent_only`) if it was: a claim set aside stays set aside, so this restores
    evidence, never a figure somebody rejected. Patched into the JSON columns rather
    than through `_Citation.write`, which would rewrite the fields not named too.
    Returns the names it wrote.
    """
    names = [n for n in names if earlier.claims.get(n) is not None]
    if not names:
        return []
    claims = _json_object(row.claims)
    quotes = _json_object(row.quotes)
    meta = _json_object(row.claim_meta)
    reasons = _json_object(row.unconfirmed_reasons)
    quoted = _split(row.fields)
    flagged = _split(row.unconfirmed_fields)
    for name in names:
        claims[name] = earlier.claims[name]
        if name in earlier.quotes:
            quotes[name] = earlier.quotes[name]
        if name in earlier.meta:
            meta[name] = earlier.meta[name]
        else:
            meta.pop(name, None)
        for listed, held in ((quoted, earlier.quoted), (flagged, earlier.unconfirmed)):
            if name in held:
                listed.add(name)
            else:
                listed.discard(name)
        why = earlier.unconfirmed.get(name)
        if why:
            reasons[name] = why
        else:
            reasons.pop(name, None)

    def dumped(mapping: dict[str, Any]) -> str | None:
        return json.dumps(mapping, sort_keys=True, ensure_ascii=False) if mapping else None

    row.claims = dumped(claims)
    row.quotes = dumped(quotes)
    row.claim_meta = dumped(meta)
    row.unconfirmed_reasons = dumped(reasons)
    row.fields = derive_fields({k: v for k, v in claims.items() if k in quoted})
    row.unconfirmed_fields = derive_fields({k: v for k, v in claims.items() if k in flagged})
    return names


def _carry_finds(row: Source, finds: _Citation) -> None:
    """Keep what only the search agent found on a page through a new reading of it.

    A row's own pages are read again before the agent is asked its second time, the page
    it cited among them, and a reading replaces the citation. With the find gone, a second
    look that comes back empty (8 of the 25 rows asked again after a find from 2026-12-18
    to 12-22) leaves the console saying that no source published one. Unlike a value
    (above) a find sets nothing, so keeping it hides no change: it waits for a person
    either way. Folded into the new reading by `fold_reading`'s rule, so it yields to a
    figure that reading quotes, a ruling and its own refusal.
    """
    _rivals, taken = _Citation.of_row(row).absorb(finds)
    reinstate(row, finds, sorted(taken))


def upsert_record(
    session: Session,
    rec: IngestRecord,
    *,
    force_new: bool = False,
    existing_only: bool = False,
    route_to: int | None = None,
    arbiter: Any = None,
    reading: set[tuple[int, str]] | None = None,
    read_dates: Mapping[str, _dt.datetime] | None = None,
    require_figure: bool = False,
) -> UpsertResult:
    """Insert or update one project and its citations.

    Args:
        require_figure: refuse to create a project unless the record quotes a size,
            a money figure or an online date (:func:`states_a_figure`). Nothing is
            written and the result is `thin`. A record that reaches an existing row
            is never refused: the rule is about what may *start* a row. Asked for by
            the automated reads (`crawl.run`); a person adding a campus by hand is
            not held to it.

        read_dates: url -> a publication date the caller learned for that URL while
            reading it, for a date the discovery queue cannot yet hold. The queue row
            of a URL read for the first time is written *after* its citations, so a
            date learned in that very read would reach the citation only at the next
            `backfill dates`, and in between every rule that weighs evidence by its date
            would treat the citation as published the day it was read. It applies the
            way the queue's date does: fills a citation with none, and moves one only
            earlier — see the date step below. `crawl.run` passes the date of each page
            the queue does not date: its own, SEC's for a filing, else a search's.

        reading: the citations this *reading* of an article has already written, as
            `(project id, url)`, shared by a caller upserting several records from
            one read and added to here. A citation already in it belongs to another
            project the same article named, one that landed on this row too, so the
            record's claims are **folded into** it by `fold_reading` rather than
            replacing it. Absent — every caller but `crawl.run` — a citation is
            replaced, which is right for a re-read: that is a fresh derivation of
            the whole article, and an edited article must be able to withdraw a
            claim.

        force_new: bypass cross-granularity duplicate detection and insert a
            fresh project even when a candidate match exists. The operator's
            escape hatch for two genuinely separate campuses in one locality.
        existing_only: refuse to create a project. When nothing matches and no
            merge alias routes the record, nothing is written and the result comes
            back as `refused`.

            The guard a **re-read** needs, and the exact opposite of `force_new`.
            Re-reading Hyperion's own articles with today's instructions also
            yields "Project Everest" and "Richland Parish Units 1-4" — real names
            in those articles, and neither one a campus this database has decided
            to track. A repair pass that quietly adds rows is no longer a repair;
            it is an ingest with no worklist and no review. What it refuses is
            *reported*, so those names remain candidates to add deliberately.

        arbiter: consulted before a NEW project is inserted, and only when
            `_find_duplicate_candidate` found a near-match. Called as
            `arbiter(session=, record=, payload=, key=, candidate=)` and returns a
            project id to route the citations onto, or None to insert as usual.

            This is the only place a duplicate can be stopped instead of reported.
            Without it the row is created and the pair becomes a warning, `capex`
            holds one of them out of its totals, and settling it costs a person or
            a merge that deletes a row. An arbiter has the arriving article, which
            is the evidence no string comparison has.

            Fails open by design: an exception or a None inserts, so the worst an
            arbiter can do is leave today's behaviour in place. See
            `gatekeeper.same_site_arbiter`.

        route_to: attach this record to that project, whatever its dedup key would
            have said. For a caller that has identified the campus from the
            *article's own* extracted identity rather than from a typed name — see
            `point.identify_extracted`.

            The dedup key cannot express "this town is in that county", so an
            article naming Point Pleasant minted a second row beside the one stored
            under Mason County. `is_cross_granularity_match` already *notices* that
            pair and files a note; this is how a caller confident enough to act on
            it says so.

            Identity fields are FILL_ONLY, so a routed record contributes its
            claims without rewriting the target's name, company or locality — the
            same property that makes `project_alias` routing safe. Ignored, with a
            warning, if the id does not exist: a stale id should cost the run a
            merge, never its evidence.
    """
    payload = dict(rec.project)
    key = dedup_key(
        payload.get("company"), payload.get("city"), payload.get("county"), payload.get("state")
    )

    project = None
    action = "update"
    waiting: list[str] = []
    duplicate_of: int | None = None
    routed_from: str | None = None
    #: How the record got here, when not by its own key: "alias" is a remembered
    #: merge, "caller" is a decision made this run. The two need different notes —
    #: only one of them is written down anywhere else.
    routed_by: str | None = None

    if route_to is not None:
        if force_new:
            raise ValueError("route_to and force_new contradict each other")
        project = session.get(Project, route_to)
        if project is None:
            log.warning("route_to #%d does not exist; falling back to the dedup key", route_to)
        elif project.dedup_key != key:
            # Only worth disclosing when it actually overrode something. Routing a
            # record whose key already points at that row is a no-op, and a note
            # saying so would be noise on every re-read.
            routed_from = key
            routed_by = "caller"
            log.info("routing %s to project #%d as instructed by the caller", key, project.id)

    if project is None:
        project = session.scalar(select(Project).where(Project.dedup_key == key))

    if project is None and not force_new:
        # A merged-away identity. `tracker merge` records each folded row's key in
        # `project_alias`, and consulting it here is what makes a merge outlive
        # the next crawl: an article written from the folded company's angle
        # produces the folded key, and without this it would re-create the row
        # the operator just deleted. FILL_ONLY identity policies keep the routed
        # record from rewriting the survivor's name, company or locality.
        alias = session.scalar(select(ProjectAlias).where(ProjectAlias.from_dedup_key == key))
        if alias is not None:
            project = session.get(Project, alias.to_project_id)
            if project is not None:
                routed_from = key
                routed_by = "alias"
                log.info("routing %s to project #%d per project_alias", key, project.id)

    if project is None:
        # Not a data center: an identity `tracker exclude` removed, or a name that
        # says fab, factory or plant with nothing beside it saying data center. Only
        # ever an insert: a row that exists is reached above and never refused here.
        # Like `existing_only`, nothing is written, so no citation is left behind
        # for a project that does not exist. See `tracker.exclude`.
        why = exclude_mod.barred(session, key, payload.get("name"))
        if why is not None:
            log.info("not creating %r (%s): %s", payload.get("name"), key, why)
            return UpsertResult(project_id=0, action="excluded")

    if project is None and existing_only:
        # Nothing written at all — not a source row, not an event, not a risk.
        # Refusing after the citations were written would leave orphaned evidence
        # for a project that does not exist.
        log.info("existing_only: no project matches %s; refused", key)
        return UpsertResult(project_id=0, action="refused")

    if project is None and arbiter is not None and not force_new:
        # **The last moment a duplicate can be prevented rather than reported.**
        #
        # `_find_duplicate_candidate` already knows how to find the near-misses —
        # a city row against its own county, a campus stored under its builder as
        # well as its tenant. It just runs thirty lines below this, *after* the
        # insert, and all it can do there is attach a warning. By then the row
        # exists, `capex` is holding one of the pair out of its totals, and
        # settling it costs a person or a merge that deletes something.
        #
        # An arbiter is handed the same candidate before the insert, with the
        # arriving record in hand — so it can read the article, which is the thing
        # no string comparison has. Returning an id routes the citations onto that
        # row; returning None inserts as before. Failing open is deliberate: the
        # duplicate report is still there, and an arbiter that is unsure must land
        # on today's behaviour rather than on a guess.
        #
        # This module stays free of any model. The arbiter is a callable the caller
        # supplies, so the write path keeps one job and the judgement lives with
        # the code that can pay for it.
        candidate = _find_duplicate_candidate(session, key, payload)
        if candidate is not None:
            try:
                routed_to = arbiter(
                    session=session, record=rec, payload=payload, key=key, candidate=candidate
                )
            except Exception:
                log.warning("identity arbiter failed for %s; inserting", key, exc_info=True)
                routed_to = None
            if routed_to is not None:
                project = session.get(Project, int(routed_to))
                if project is not None:
                    routed_from = key
                    routed_by = "arbiter"
                    log.info("arbiter routed %s to project #%d", key, project.id)

    if project is None and require_figure and not force_new and not states_a_figure(rec):
        # After the arbiter, on purpose: a bare mention of a campus already held is
        # routed onto it above and adds its evidence. Only a row that would be
        # *started* by a company and a town alone is turned away.
        log.info(
            "not creating %r (%s): no size, money or online date quoted", payload.get("name"), key
        )
        remember_lead(session, key, payload.get("name"), rec)
        return UpsertResult(project_id=0, action="thin")

    if project is None:
        project = Project(
            name=payload.get("name") or payload.get("company") or "unnamed",
            company=payload.get("company") or "",
            state=(payload.get("state") or "").upper(),
            city=payload.get("city"),
            county=payload.get("county"),
            country=(payload.get("country") or "US").upper(),
            dedup_key=key,
            phase=DEFAULT_PHASE,
            confidence=0,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(project)
        session.flush()
        action = "insert"
        waiting = waiting_leads(session, key)

    # A possible duplicate is a fact about the CURRENT state of the database, not
    # about this particular run, so it is recomputed on every upsert rather than
    # recorded once at insert time. Two consequences, both wanted: re-ingesting a
    # record does not erase its own duplicate warning (the ambiguity has not gone
    # away just because the row already exists), and the warning disappears on its
    # own once an operator resolves it.
    candidate = None if force_new else _find_duplicate_candidate(session, key, payload)
    # A routed record's own survivor is not a duplicate of itself: the candidate
    # scan works on the arriving key, which is not the survivor's, so without the
    # id check an aliased record would flag — and confidence-cap — its own row.
    #
    # A pair an operator has already rejected is not a duplicate either. Only the
    # *reports* consulted `not_duplicate`, so every crawl of either row rewrote the
    # derived warning and re-capped confidence at 1 — the ingest path quietly
    # overruling a recorded decision, for as long as the row kept being read. Same
    # membership test `capex.suspected_duplicates` uses.
    if (
        candidate is not None
        and candidate.id != project.id
        and not is_parked(session, project.id, candidate.id)
    ):
        duplicate_of = candidate.id

    before = _snapshot(project)
    # Captured before the recompute so a slip can be measured against it — with the
    # precision, because "2028" moving to "June 2028" is no slip at all.
    expected_online_before = project.expected_online
    expected_online_precision_before = project.expected_online_precision

    # --- Write the citations ------------------------------------------------
    # By identity, not by exact string: the same article under another spelling of
    # its URL — `www.`, a trailing slash, the scheme, a click-tracking parameter —
    # is the same citation, and keyed on the string it became a second one. 19
    # projects on a copy of production cited one article twice that way. The row
    # keeps the spelling it was first read under. See `normalize.url_identity`.
    existing_sources = {url_identity(s.url): s for s in project.sources}
    #: Disclosures for figures a second reading of the same article gave; see
    #: `fold_reading`. Non-empty only when a citation was folded rather than written.
    folded_notes: list[str] = []
    folded = False
    for sr in rec.sources:
        claims = {k: claim_value(v) for k, v in sr.tracked_claims().items()}
        blob = json.dumps(claims, sort_keys=True, ensure_ascii=False) if claims else None
        row = existing_sources.get(url_identity(sr.url))
        if row is not None and reading is not None and (project.id, row.url) in reading:
            folded = True
            folded_notes += _fold_into_row(row, sr, claims)
            continue
        if row is None:
            row = Source(project_id=project.id, url=sr.url)
            session.add(row)
            project.sources.append(row)
            existing_sources[url_identity(sr.url)] = row
        if reading is not None:
            reading.add((project.id, row.url))
        # What the rulings on this citation were made against (`_carried_reasons`).
        claimed_before = _json_object(row.claims)
        finds = _Citation.of_row(row).finds()
        row.source_type = sr.source_type
        row.excerpt = sr.excerpt
        row.claims = blob
        # `fields` lists only what a verbatim quote supports. Everything that reads
        # it — confidence scoring, the traceability test, the "9 of 12" count —
        # therefore keeps counting facts, not 待确认 candidates.
        row.fields = derive_fields(sr.confirmed_claims())
        row.unconfirmed_fields = derive_fields(
            {k: v for k, v in claims.items() if k in sr.unconfirmed}
        )
        # Restricted to fields actually claimed, so the reason map cannot outlive
        # the value it explains. Sorted for the same byte-identical re-ingest
        # reason as `claims`.
        why = {k: v for k, v in dict(sr.unconfirmed_reasons).items() if k in claims}
        # `superseded` is an operator's decision about this claim, not a
        # measurement of it, so it survives a re-crawl of the same URL. Everything
        # else here is re-derived from the article and rightly overwritten — but
        # re-reading the page that said $10B would otherwise silently un-supersede
        # the figure and hand the merge back to crawl order. Only while the re-read
        # says $10B again: a ruling is about the value it was made against.
        carried = _carried_reasons(row, claims, claimed_before)
        why = {**carried, **{k: v for k, v in why.items() if k not in carried}}
        row.unconfirmed_reasons = (
            json.dumps(why, sort_keys=True, ensure_ascii=False) if why else None
        )
        if carried:
            row.unconfirmed_fields = derive_fields(
                {k: v for k, v in claims.items() if k in sr.unconfirmed or k in carried}
            )
        # Sorted so a re-ingest of the same article writes byte-identical JSON and
        # the idempotence test keeps holding, exactly as `claims` above.
        row.quotes = (
            json.dumps(sr.quotes, sort_keys=True, ensure_ascii=False) if sr.quotes else None
        )
        # Restricted to fields that survived the gate, for the same reason
        # `unconfirmed_reasons` is restricted to claimed fields: an envelope
        # describing a value the row does not hold is a qualifier with nothing to
        # qualify. Sorted, again for byte-identical re-ingest.
        meta = {k: v for k, v in (sr.claim_meta or {}).items() if k in claims}
        row.claim_meta = json.dumps(meta, sort_keys=True, ensure_ascii=False) if meta else None
        # Ordered by block key, for the same reason `claims` is sorted: a re-ingest
        # of the same article must write byte-identical JSON or the idempotence
        # test stops holding.
        row.blocks = (
            json.dumps(
                [b.as_json() for b in sorted(sr.blocks, key=lambda b: b.label.lower())],
                ensure_ascii=False,
            )
            if sr.blocks
            else None
        )
        # Ordered by (role, key) rather than by the order the model listed them,
        # for the same byte-identical re-ingest reason as `blocks` above. The key
        # rather than the name, so "AWS" and "Amazon Web Services" sort together
        # and a source rewording one party cannot reorder the array.
        row.parties = (
            json.dumps(
                [
                    p.as_json()
                    for p in sorted(sr.parties, key=lambda p: (p.role, _party_key(p.name), p.name))
                ],
                ensure_ascii=False,
            )
            if sr.parties
            else None
        )
        row.extractor = sr.extractor
        if finds.claims:
            _carry_finds(row, finds)
        # fetched_at is only advanced, never rewound: a cached re-read must not
        # make an old citation look newer than a genuinely newer one.
        if row.fetched_at is None or sr.fetched_at > row.fetched_at:
            row.fetched_at = sr.fetched_at
        # Publication date is carried over from the discovery queue rather than
        # threaded through every ingest path's record type. `discover` already
        # writes it on `ingest_url` for anything found in a feed, and that is a
        # fact about the URL, not about this particular reading of it — so the
        # lookup is by URL and every path (crawl, manual, EDGAR) gets it for free.
        # Never moved later: a re-read must not make an article look newer. It may
        # move *earlier*: the news watch dates a URL by when its search found it,
        # and the page's own date, learned on reading it, replaces that on the queue
        # row (`crawl.record_url`). A citation written in between kept the watch's
        # date — DCK's 2017 Digital Realty piece read as 2026-10-12, which then won a
        # merge on recency (`stale_claims`).
        known = _published_at(session, sr.url)
        # The reading's own date, where the caller learned one the queue has no row for
        # yet: the earlier of the two, the same rule applied to both.
        learned = (read_dates or {}).get(sr.url)
        if learned is not None and (known is None or learned < known):
            known = learned
        if known is not None and (row.published_at is None or known < row.published_at):
            row.published_at = known
    session.flush()

    # --- Recompute every field from all claims ------------------------------
    by_field = campus_claims(project)
    unstated = _unstated(project, by_field)
    for name in WRITABLE_FIELDS:
        if name in DERIVED_FIELDS:
            continue
        current = getattr(project, name)
        # `ratchet=False`: this function re-derives from the complete claim set, so
        # the value the row happens to be carrying gets no vote. It is what lets
        # `phase` come back DOWN when nothing confirmed supports it any more —
        # otherwise a single unquoted "operational" is permanent.
        chosen = _resolve(name, by_field.get(name, []), current, ratchet=False)
        if chosen is not None:
            chosen = _coerce_like(chosen, current if current is not None else _template_for(name))
        if name == "state" and isinstance(chosen, str):
            chosen = chosen.upper()
        if name == "country" and isinstance(chosen, str):
            chosen = chosen.upper()
        if chosen != current:
            setattr(project, name, chosen)

    if project.phase is None:
        project.phase = DEFAULT_PHASE
    project.mw_planned, project.mw_built, capacity_notes = settle_capacity(
        project.mw_planned, project.mw_built, by_field
    )

    apply_date_precision(project, by_field)

    # Blocks first, then the rollup, then h200 — so `apply_h200_equivalent` sees a
    # `mw_built` that already reflects the energised tranches.
    from tracker import blocks as blocks_mod
    from tracker import companies as companies_mod
    from tracker import parties as parties_mod

    blocks_written = blocks_mod.rebuild(session, project)
    planned_from_claims, built_from_claims = project.mw_planned, project.mw_built
    block_notes = blocks_mod.reconcile(project)
    capacity_notes += _cap_tranche_built(project, built_from_claims)
    capacity_notes += _raise_tranche_plan(project, planned_from_claims, built_from_claims)
    # After the reconcile, which can move the phase.
    capacity_notes += drop_halted_online_date(project)
    # Parties after the block reconcile, because both may fill a null `customer`
    # and a tranche naming its own tenant is the more specific statement. Same
    # ordering and same reason as in `recompute_from_sources`.
    parties_mod.rebuild(session, project)
    party_notes = parties_mod.reconcile(project)
    # Operator and parties onto their company rows (migration 0043), after the
    # rebuild that may have named new ones.
    companies_mod.attach(session, project)
    # After the rollup, which may have filled a null capacity from the tranches —
    # so the basis describes the figure the row ends up holding.
    apply_mw_basis(project, by_field)
    apply_h200_equivalent(project, by_field)

    # --- Notes: conflicts, path disclosures, duplicate proposals ------------
    derived, conflict_fields = _conflict_notes(by_field)
    derived.extend(f"{NOTE_PREFIX} {line}" for line in capacity_notes)
    # Path disclosures and duplicate proposals are contributed, not derived: they
    # are facts about a particular citation or a particular unresolved ambiguity,
    # and must survive a later record for the same project.
    if duplicate_of is not None:
        # Derived, not contributed: recomputed from current state every run.
        derived.append(
            f"{NOTE_PREFIX} possible duplicate of project #{duplicate_of}: same company "
            "and state, locality differs only by city/county granularity. Confirm or reject in "
            "`tracker review`."
        )
    if routed_from is not None and routed_by == "alias":
        derived.append(
            f"{NOTE_PREFIX} a record arriving as `{routed_from}` was routed here: that "
            "identity was merged into this row, and `project_alias` remembers the decision."
        )
    elif routed_from is not None and routed_by == "arbiter":
        derived.append(
            f"{NOTE_PREFIX} a record arriving as `{routed_from}` was routed here by the "
            "identity check, which read the article and judged it this campus; "
            "`project_alias` now remembers that key, so the next article spelled that way "
            "comes straight here. Undo with `tracker merge` or by deleting the alias."
        )
    elif routed_from is not None:
        # Deliberately not the sentence above. Nothing remembers this one: it was a
        # judgement made while reading one article, so the note has to say that the
        # key still disagrees, or a later reader would assume a merge had happened.
        derived.append(
            f"{NOTE_PREFIX} a record arriving as `{routed_from}` was routed here by the "
            "command that read it, from what the article said about the operator and the "
            "place. No merge was recorded, so that identity is still unclaimed — confirm "
            "with `tracker review`, or fold it properly with `tracker merge`."
        )

    tag = record_tag([s.url for s in rec.sources])
    marker = f"{SOURCE_NOTE_PREFIX}[{tag}]"
    contributed = [f"{marker} {line}" for line in [*rec.notes, *folded_notes]]
    derived.extend(f"{NOTE_PREFIX} {line}" for line in block_notes)
    derived.extend(f"{NOTE_PREFIX} {line}" for line in party_notes)
    # A folded record shares its URL set, and so its tag, with the reading that wrote
    # the citation first. Superseding by tag would let the second project's
    # disclosures erase the first's, so a fold adds to that reading's lines instead;
    # the next reading's first record replaces them all, which keeps a re-read exact.
    project.notes = _merge_notes(project.notes, derived, contributed, tag=None if folded else tag)
    _note_unstated(project, unstated)

    # --- Events -------------------------------------------------------------
    events_written = _upsert_events(session, project, rec)

    # --- Risks, and the blocker derived from them ---------------------------
    # After the sources exist, so a risk can cite one; before the change check, so
    # a newly-derived blocker counts as a change.
    risks_written = _upsert_risks(session, project, rec)
    # After the risks exist, so a measured slip can attach to the obstacle that
    # best explains it; before the blocker is derived, since neither depends on
    # the other but the ordering should read in the direction the data flows.
    events_written += _record_slippage(
        session, project, expected_online_before, expected_online_precision_before
    )
    project.blocker = _derive_blocker(session, project)

    # --- Confidence, LAST ----------------------------------------------------
    # **After the blocker, and that ordering is load-bearing.** `blocker` is one of
    # the twelve tracked fields, so it is part of the `populated` count scoring
    # reads — and computing confidence first scored the row against the blocker it
    # arrived with rather than the one it leaves with. Harmless while nothing
    # re-derived the whole table; `tracker backfill derive` exposed it on the first
    # run, as a second pass that moved a project from 2 to 1 having cleared its
    # blocker on the first.
    views = [conf.SourceView.from_row(s) for s in project.sources]
    populated = sum(1 for f in TRACKED_FIELDS if getattr(project, f, None) is not None)
    score = conf.compute(
        views,
        operator_verified=project.last_verified_at is not None,
        populated_tracked_fields=populated,
    )
    value = score.value
    if rec.confidence_cap is not None:
        value = min(value, rec.confidence_cap)
    if duplicate_of is not None:
        # An unresolved identity question is itself a reason to distrust the row.
        value = min(value, 1)
    project.confidence = value

    # --- Did anything actually change? -------------------------------------
    if action == "update":
        if (
            _snapshot(project) == before
            and not events_written
            and not risks_written
            # A run that only added blocks did change the row. Without this it
            # reports `unchanged`, `updated_at` never moves, and the watermark
            # that tells a post-run check what to look at misses it entirely.
            and not blocks_written
        ):
            action = "unchanged"
        else:
            project.updated_at = utcnow()
    session.flush()

    # --- Every statement, in one table (migration 0045) ---------------------
    # Last, after the events and obstacles this record wrote: a cache of every
    # statement the row's sources make, read by the facts download, never by a merge.
    from tracker import facts as facts_mod

    facts_mod.rebuild(session, project)

    # --- The relationships every write must keep (step 4.6) -----------------
    # Running never above planned, a campus's lines adding up to it, what it
    # delivers never above its total: guaranteed by the code above, so a break is a
    # bug, and the record is refused rather than published (`invariants.HeldBroken`).
    from tracker import invariants as invariants_mod

    invariants_mod.enforce(project)

    # --- Every key this row answers to --------------------------------------
    # The identity check's route is remembered: an article spelled that way will
    # arrive again, and on 2026-10-19 the same key was routed at insert and then,
    # two hours later, refused by a re-read that had no alias to follow. And the
    # row's own natural key is remembered when its identity has moved since it was
    # born — a town filled in, a spelling the company rules have since learned —
    # because the stored key is never rewritten. See `tracker.keys`.
    if routed_from is not None and routed_by == "arbiter":
        keys_mod.remember(session, project, key=routed_from, by=keys_mod.ARBITER)
    keys_mod.remember(session, project)

    return UpsertResult(
        project_id=project.id,
        action=action,
        conflicts=conflict_fields,
        duplicate_of=duplicate_of,
        events_written=events_written,
        risks_written=risks_written,
        leads=waiting,
    )


def remember_lead(session: Session, key: str, name: str | None, rec: IngestRecord) -> None:
    """Keep the article that named a campus no row was started for (`ProjectLead`)."""
    for url in dict.fromkeys(s.url for s in rec.sources if s.url):
        known = session.scalar(
            select(ProjectLead.id).where(ProjectLead.dedup_key == key, ProjectLead.url == url)
        )
        if known is None:
            session.add(ProjectLead(dedup_key=key, name=name, url=url))
    session.flush()


def waiting_leads(session: Session, key: str) -> list[str]:
    """Articles kept for a campus under `key` and not yet read onto its row."""
    return list(
        session.scalars(
            select(ProjectLead.url)
            .where(ProjectLead.dedup_key == key, ProjectLead.attached_at.is_(None))
            .order_by(ProjectLead.id)
        )
    )


def mark_leads_read(session: Session, key: str, urls: list[str], project_id: int) -> None:
    """Record that these kept articles have been read onto `project_id`."""
    for lead in session.scalars(
        select(ProjectLead).where(ProjectLead.dedup_key == key, ProjectLead.url.in_(urls))
    ):
        lead.attached_to = project_id
        lead.attached_at = utcnow()


def _template_for(name: str) -> Any:
    """A typed exemplar for a column, so JSON strings coerce back correctly."""
    if name in {"first_announced", "expected_online"}:
        return _dt.date(2000, 1, 1)
    return None


def _discovered_at(source: Source | None) -> _dt.datetime:
    """`created_at` for a milestone or an obstacle: the fetch that carried it.

    The citation's `fetched_at` rather than the clock, because it is what migration
    0018 backfilled every pre-existing row from, so the column means one thing
    across the whole table.

    **It is not when the row was written**, and nothing that asks "what is new"
    should read it: enrichment re-reads cached pages, so a fact is often written
    weeks after its page was fetched. Every insert here also stamps `recorded_at`
    with the clock, which is what the briefing and the mailer read (0029).

    Falls back to now for a row with no citation — `ingest manual` and the derived
    `delayed` event — where now is the truth.
    """
    return getattr(source, "fetched_at", None) or utcnow()


def _by_identity(project: Project) -> dict[str, Source]:
    """The project's citations keyed by `url_identity`, as `upsert_record` writes them."""
    return {url_identity(s.url): s for s in project.sources}


def _upsert_events(session: Session, project: Project, rec: IngestRecord) -> int:
    """Write events, deduplicating on (project, type, date) per the schema.

    Returns the number of rows inserted; updates to existing events do not count
    as writes, so a re-ingest reports `unchanged`.
    """
    if not rec.events:
        return 0
    # By identity, as the citations were written: an event names its article by the
    # spelling it arrived under, which need not be the spelling the citation keeps.
    by_url = _by_identity(project)
    url_to_id = {url: s.id for url, s in by_url.items()}
    # Queried rather than read off `project.events`: rows added earlier in this
    # same session are not necessarily reflected on the relationship yet, and a
    # stale view here means a second upsert re-inserts and trips the
    # (project, type, date) unique constraint.
    existing = {
        (e.event_type, e.event_date): e
        for e in session.scalars(select(Event).where(Event.project_id == project.id)).all()
    }
    inserted = 0
    for ev in rec.events:
        key = url_identity(ev.source_url) if ev.source_url else ""
        source_id = url_to_id.get(key) if ev.source_url else None
        found = existing.get((ev.event_type, ev.event_date))
        if found is None:
            row = Event(
                project_id=project.id,
                event_date=ev.event_date,
                event_type=ev.event_type,
                description=ev.description,
                quote=ev.quote,
                unconfirmed=ev.unconfirmed,
                source_id=source_id,
                created_at=_discovered_at(by_url.get(key)),
                recorded_at=utcnow(),
            )
            session.add(row)
            # Registered immediately, because ONE record can carry two events
            # with the same (type, date) and the map above only knows what was
            # already in the table. Without this the second one is added too and
            # the flush below dies on uq_event_project_type_date, taking the whole
            # run with it. Seen live on an SEC filing that listed two capacity
            # expansions dated the same day — an article rarely does, which is why
            # this survived until filings became a source.
            existing[(ev.event_type, ev.event_date)] = row
            inserted += 1
        else:
            found.description = ev.description
            if source_id is not None:
                found.source_id = source_id
            # A verified sentence upgrades an unverified milestone — this is how
            # the 0017 backfill's `no_quote` rows get confirmed on re-read. Never
            # the reverse: a later article that merely fails to quote the event is
            # not evidence against the sentence one already did.
            if ev.quote and ev.unconfirmed is None:
                found.quote = ev.quote
                found.unconfirmed = None
    session.flush()
    return inserted


def _upsert_risks(session: Session, project: Project, rec: IngestRecord) -> int:
    """Write obstacles, deduplicating on (category, first_seen) per the schema.

    Returns the number of rows inserted; updating an existing risk does not count as
    a write, so a re-ingest still reports `unchanged`.

    Deduplication happens here rather than being left to the UNIQUE constraint
    because `first_seen` is nullable and SQLite treats NULLs as distinct — two runs
    of the same undated risk would insert two rows. A Python dict keyed on
    ``(category, first_seen)`` handles ``None`` correctly, which is what makes
    re-ingest idempotent for undated obstacles.

    A risk is never deleted here. An article that has stopped mentioning an obstacle
    is not evidence the obstacle is gone, so clearing one is an operator action
    (`tracker review`) or a later source explicitly reporting the resolution.
    """
    if not rec.risks:
        return 0
    by_url = _by_identity(project)
    url_to_id = {url: s.id for url, s in by_url.items()}
    # Queried rather than read off `project.risks`, for the same reason as events:
    # rows added earlier in this session may not be on the relationship yet, and a
    # stale view here re-inserts and trips the UNIQUE constraint.
    existing = {
        (r.category, r.first_seen): r
        for r in session.scalars(select(Risk).where(Risk.project_id == project.id)).all()
    }
    inserted = 0
    for risk in rec.risks:
        key = url_identity(risk.source_url) if risk.source_url else ""
        source_id = url_to_id.get(key) if risk.source_url else None
        source_row = by_url.get(key)
        found = existing.get((risk.category, risk.first_seen))
        if found is None:
            row = Risk(
                project_id=project.id,
                category=risk.category,
                severity=risk.severity,
                status=OPEN_RISK_STATUS,
                summary=risk.summary,
                quote=risk.quote,
                first_seen=risk.first_seen,
                delay_days=risk.delay_days,
                source_id=source_id,
                unconfirmed=risk.unconfirmed,
                created_at=_discovered_at(source_row),
                recorded_at=utcnow(),
            )
            session.add(row)
            # Registered immediately, for the same reason as in `_upsert_events`:
            # the map only knows what was already stored, so two same-key risks in
            # one record would both insert and trip the UNIQUE constraint. The
            # crawl path happens to dedup its own risks before getting here, but
            # `ingest manual` does not, and this write path should not depend on
            # every caller remembering.
            existing[(risk.category, risk.first_seen)] = row
            inserted += 1
        else:
            # Re-reading an edited article updates the wording and the severity, but
            # never revives a risk an operator resolved: `status` is theirs, not the
            # extractor's.
            #
            # A confirmed reading never loses to a later unconfirmed one — and it is
            # kept *whole*. Two sources report the same kind of obstacle and only one
            # quotes it usably; the wording, the severity, the sentence and the
            # citation are one reading and move together. Keeping only the quote
            # paired a new summary with an old article's sentence under the new
            # article's address: on 2026-10-19 #5 read "A recent fire at the
            # property…" over a sentence about cooling-fan noise, and #1328 "A
            # November 3 ballot initiative…" over one about a $5 billion figure.
            if risk.unconfirmed is None or found.unconfirmed is not None:
                found.severity = risk.severity
                found.summary = risk.summary
                found.quote = risk.quote
                found.unconfirmed = risk.unconfirmed
                if source_id is not None:
                    found.source_id = source_id
            if risk.delay_days is not None:
                found.delay_days = risk.delay_days
    session.flush()
    return inserted


def _record_slippage(
    session: Session,
    project: Project,
    previous: _dt.date | None,
    previous_precision: str | None = None,
) -> int:
    """Record `expected_online` moving later. Returns events written.

    Why an event and not a changed merge policy: `expected_online` stays on
    PREFER_WEIGHT, so the strongest source still wins the *value*. Switching to
    newest-wins to make slips visible would throw away the source-quality ordering
    everywhere else. Recording the movement as history keeps both.

    **A move inside the period the old date promised is not a slip, and writes
    nothing.** "2028" is a promise for any day of 2028, so a source saying "June
    2028" narrows it; it does not break it. The old date is read at its recorded
    precision (`delays.period_end`, the reading the delay flags use), and only a new
    date past the end of that period is a delay. This used to write the event anyway,
    worded "this may be a more precise restatement rather than a delay": one reader
    knew to skip it by its wording, and the project page, the table's delayed filter,
    Capex and the email all showed a delay. Microsoft SAT82 (#1533), due June 2028
    and not yet built, showed "delayed" on 2026-10-28 for exactly that.

    No risk is invented when none is open. A date moving is not a report of *why*,
    and manufacturing an obstacle from it would put an uncited guess into the field
    an operator acts on.

    **A move is a delay only when the news is newer than the date it replaces.** The
    stored date moves for many reasons that are not a slip: a heavier source winning
    the merge, a re-read dropping the claim that held the earlier date, an archive
    post from 2021 being read tonight. Each wrote a `delayed` event with no source —
    113 in the database by 2026-10-19, 54 of them on campuses already operating:
    Google's Council Bluffs, running for years, "delayed +1827 days" because a
    shuttle company's blog said 2030. So an event is written only when some claim
    stating the new date was published no earlier than every claim still stating an
    earlier one — the newer report says later — and never on an operating campus,
    whose forecast moving is not lateness.
    """
    from tracker.delays import period_end

    current = project.expected_online
    if previous is None or current is None or current <= previous:
        return 0
    if current <= period_end(previous, previous_precision):
        return 0
    if (project.phase or "") in _OPERATING_PHASES:
        return 0
    if not _later_date_is_newer_news(project, current):
        return 0

    slipped_days = (current - previous).days
    detail = f"expected_online moved from {previous} to {current} (+{slipped_days} days)"

    written = 0
    # Keyed on the NEW target date, so the (project, type, date) unique constraint
    # gives one row per revised timeline rather than one per run.
    existing = session.scalar(
        select(Event).where(
            Event.project_id == project.id,
            Event.event_type == "delayed",
            Event.event_date == current,
        )
    )
    if existing is None:
        session.add(
            Event(
                project_id=project.id,
                event_date=current,
                event_type="delayed",
                description=detail,
                # No source: this milestone is derived from two citations
                # disagreeing, so the moment we learned it really is now.
                created_at=utcnow(),
                recorded_at=utcnow(),
            )
        )
        written = 1
    else:
        existing.description = detail

    open_risks = session.scalars(
        select(Risk)
        .where(Risk.project_id == project.id, Risk.status == OPEN_RISK_STATUS)
        .order_by(Risk.id.asc())
    ).all()
    if open_risks:
        # The most severe open obstacle is the one already presented as this
        # project's blocker, so it is where a measured slip belongs.
        worst = max(open_risks, key=risk_precedence)
        worst.delay_days = slipped_days

    session.flush()
    return written


#: Phases in which a moving forecast is not lateness. `logic` removes any derived
#: `delayed` milestone already standing on such a row (`delay_on_an_operating_campus`).
_OPERATING_PHASES: frozenset[str] = frozenset({"operational"})


def _later_date_is_newer_news(project: Project, current: _dt.date) -> bool:
    """Did a report at least as new as every earlier-dated one state `current`?

    Publication dates only: an undated claim cannot show it is the newer report, so
    it moves the stored date (that is the merge policy's business) without being
    called a delay.
    """
    claims = contenders(claims_by_field(list(project.sources)).get("expected_online", []))
    target = current.isoformat()
    movers = [c.published_at for c in claims if str(c.value)[:10] == target and c.published_at]
    if not movers:
        return False
    newest = max(movers)
    return not any(
        c.published_at is not None and c.published_at > newest
        for c in claims
        if str(c.value)[:10] < target
    )


def choose_blocker(open_risks: list[Risk]) -> Risk | None:
    """The obstacle that speaks for a project, from its open ones.

    One function, because two surfaces need the answer and a second copy of the
    rule would eventually name a different risk than the one the column holds:
    `_derive_blocker` writes the summary, and `blocker_rationale` explains the
    choice. An explanation that can disagree with the value it explains is worse
    than none.

    Ties break on the lowest id — `max` keeps the first maximum, and the list is
    sorted by id first — so the value is stable across runs rather than depending
    on which row the database happened to return first. Stable is not the same as
    meaningful, which is why the rationale says so out loud.
    """
    if not open_risks:
        return None
    return max(sorted(open_risks, key=lambda r: r.id or 0), key=risk_precedence)


def _open_risks(session: Session, project: Project) -> list[Risk]:
    return list(
        session.scalars(
            select(Risk)
            .where(Risk.project_id == project.id, Risk.status == OPEN_RISK_STATUS)
            .order_by(Risk.id.asc())
        ).all()
    )


def _derive_blocker(session: Session, project: Project) -> str | None:
    """`project.blocker` = the most severe open risk's summary, else NULL.

    Derived rather than merged, which is what finally lets an obstacle be *cleared*:
    the old column went through `_resolve`, and that returns the existing value when
    a field has no claims, so a blocker could be replaced but never set back to NULL.
    """
    chosen = choose_blocker(_open_risks(session, project))
    return chosen.summary if chosen else None


def blocker_rationale(project: Project, risks: list[Risk] | None = None) -> dict[str, Any] | None:
    """Why *this* obstacle out of the project's open ones. None when there are none.

    Hyperion (#10) carries twenty-seven open obstacles and shows one sentence. A
    reader has no way to tell whether that sentence is the worst of them, the
    newest, or the first row the database returned — and the answer changes what
    they do with it.

    Computed on the server for the reason every judgement is: the console makes
    none of its own, and a second copy of this rule in the browser would drift from
    the one that picked the value. It shares `choose_blocker` with the write path,
    so it cannot name a different risk than the column holds.

    Takes the risks rather than a session, so a read path with the rows already
    loaded does not go back to the database for them.
    """
    open_risks = [
        r for r in (project.risks if risks is None else risks) if r.status == OPEN_RISK_STATUS
    ]
    chosen = choose_blocker(open_risks)
    if chosen is None:
        return None

    top = risk_precedence(chosen)
    tied = [r for r in open_risks if risk_precedence(r) == top]
    confirmed = not chosen.unconfirmed
    # How many the *first* half of the rule eliminated — the ones with no verified
    # sentence behind them. Said separately from severity because it is the step a
    # reader is least likely to guess.
    unquoted = sum(1 for r in open_risks if r.unconfirmed)

    if len(open_risks) == 1:
        why = "the only open obstacle recorded on this project"
    else:
        why = f"the most severe of {len(open_risks)} open obstacles"
        if confirmed and unquoted:
            why += f", and one of the {len(open_risks) - unquoted} a verified sentence backs"
        if len(tied) > 1:
            why += (
                f" — {len(tied)} rank equally, and this one is shown because it has the "
                f"lowest row id, which is arbitrary"
            )
    return {
        "risk_id": chosen.id,
        "category": chosen.category,
        "severity": chosen.severity,
        "summary": chosen.summary,
        "confirmed": confirmed,
        "considered": len(open_risks),
        "tied": len(tied),
        # Named plainly, because an arbitrary choice presented as a judgement is
        # the failure this whole function exists to prevent.
        "arbitrary": len(tied) > 1,
        "why": why,
    }


#: Date columns whose stated precision is cached on the project.
_DATE_PRECISION_FIELDS: tuple[str, ...] = ("first_announced", "expected_online")

#: Capacity columns whose basis is cached on the project. A tuple rather than
#: `vocab.BASIS_FIELDS` directly, because the column suffix is built from these
#: names and a frozenset has no order — so a report iterating them would list the
#: two capacities differently from one run to the next.
BASIS_FIELDS_ORDERED: tuple[str, ...] = ("mw_planned", "mw_built")


def drop_halted_online_date(project: Project) -> list[str]:
    """Leave a paused or cancelled campus's online date empty. Returns the note, if any.

    The date its citations give is when the campus was meant to come online before
    it stopped, and a reader filtering "online in 2026" takes it as a forecast. The
    answer key's rule since 2026-10-31 (a halted campus's old online date should be
    empty) found two rows holding one — Sulphur Springs' "Q4 2026: 400MW" and Stream
    Genesee's "fully operational by 2030" — which no sentence check could refuse,
    because each sentence is real. The citations keep the date; a restart re-derives it.
    """
    from tracker.vocab import PHASE_TERMINAL

    if (project.phase or "") not in PHASE_TERMINAL or project.expected_online is None:
        return []
    was = project.expected_online
    project.expected_online = None
    project.expected_online_precision = None
    return [
        f"expected_online {was} left empty: the campus is {project.phase}, and the date "
        "its citations give is the plan it had before it stopped"
    ]


def apply_date_precision(project: Project, by_field: dict[str, list] | None = None) -> None:
    """Cache how precisely each date was stated, from the claim that won.

    A cache of a pure function of the claims, exactly like `confidence`,
    `h200_equivalent` and `blocker`, and recomputed in the same place for the same
    reason: anything derived that is stored instead of recomputed drifts the
    moment a source changes.

    The precision belongs to the *winning* claim rather than to the field. Two
    sources can state the same date at different precision — a filing giving
    2027-03-14 and a trade story giving "2027" — and the row must report the
    precision of the value it actually holds, not the best precision anybody
    offered.

    NULL means day precision or nothing recorded. Storing "day" explicitly would
    make every pre-envelope row indistinguishable from one whose article really
    did give a day, which is the distinction the column exists to draw.
    """
    sources = {s.url: s for s in (getattr(project, "sources", ()) or ())}
    claims = by_field if by_field is not None else claims_by_field(list(sources.values()))

    for name in _DATE_PRECISION_FIELDS:
        stored = getattr(project, name, None)
        precision = None
        if stored is not None:
            target = claim_value(stored)
            for claim in claims.get(name, []):
                if not _same(claim.value, target):
                    continue
                source = sources.get(claim.url)
                precision = _recorded_precision(source, name)
                break
        if getattr(project, f"{name}_precision", None) != precision:
            setattr(project, f"{name}_precision", precision)


def _same(claim_value_: Any, target: Any) -> bool:
    """Loose equality for a JSON-round-tripped claim against a stored value."""
    if isinstance(claim_value_, str) and isinstance(target, str):
        return claim_value_.strip().lower() == target.strip().lower()
    return claim_value_ == target


def _recorded_precision(source: Source | None, field: str) -> str | None:
    """The `date_precision` this source recorded for one field, if any."""
    return _recorded_axis(source, field, "date_precision")


def _recorded_axis(source: Source | None, field: str, axis: str) -> str | None:
    """One axis of one field's stored envelope, or None.

    Shared by `date_precision` and `basis` rather than written twice: both ask the
    same question of the same JSON and a second copy of the parse is a second
    place for the "malformed envelope is not a reason to fail a read" rule to be
    forgotten.
    """
    return _axis_in(_claim_meta(source), field, axis)


def _claim_meta(source: Source | None) -> dict | None:
    """A source's parsed `claim_meta`, or None when it has none or it is malformed."""
    if source is None or not getattr(source, "claim_meta", None):
        return None
    try:
        meta = json.loads(source.claim_meta)
    except (TypeError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def _axis_in(meta: dict | None, field: str, axis: str) -> str | None:
    """`_recorded_axis` on an envelope already parsed by `_claim_meta`."""
    if meta is None:
        return None
    entry = meta.get(field)
    if not isinstance(entry, dict):
        return None
    value = entry.get(axis)
    return str(value) if value else None


def apply_mw_basis(project: Project, by_field: dict[str, list] | None = None) -> None:
    """Cache which KIND of megawatt each capacity figure is.

    Exactly `apply_date_precision`'s shape, and for the same reasons. The basis
    belongs to the **winning** claim rather than to the field: two sources can
    state one campus at 200 MW gross and 150 MW of IT load, and the row must
    report the basis of the number it actually holds rather than the best-labelled
    one anybody offered.

    NULL means no claim records a basis, which covers two cases the column cannot
    separate: a source predating migration 0024 or with no quote to read, and a
    sentence that was read and did not say. The second is not stored on purpose —
    `crawl._claim_axes` drops a default `basis` so an envelope does not end up on
    nearly every capacity claim and inflate the coverage measurement that decides
    whether these axes are worth keeping. `tracker backfill basis` counts
    `unspecified` explicitly, which is where the split is visible.
    """
    sources = {s.url: s for s in (getattr(project, "sources", ()) or ())}
    claims = by_field if by_field is not None else claims_by_field(list(sources.values()))

    for name in BASIS_FIELDS_ORDERED:
        stored = getattr(project, name, None)
        basis = None
        if stored is not None:
            target = claim_value(stored)
            for claim in claims.get(name, []):
                if not _same(claim.value, target):
                    continue
                basis = _recorded_axis(sources.get(claim.url), name, "basis")
                break
        if getattr(project, f"{name}_basis", None) != basis:
            setattr(project, f"{name}_basis", basis)


def apply_h200_equivalent(project: Project, by_field: dict[str, list] | None = None) -> None:
    """Set the accelerator count: a cited chip count if there is one, else derived.

    Recomputed on every write rather than remembered, because it is a restatement
    of the capacity rather than an independent fact. A row whose megawatts move
    and whose accelerator count does not would be quietly self-contradictory, and
    `logic check` would be right to flag it.

    The derivation prefers *built* capacity where there is any, because that is
    the compute a site actually has today; planned capacity answers a different
    question and is the fallback. A row with neither, and no cited count, keeps
    null — a site nobody has sized gets no number rather than a zero that would be
    summed.
    """
    from tracker.compute import h200_equivalent

    cited = _resolve("h200_equivalent", (by_field or {}).get("h200_equivalent", []), None)
    if cited is not None:
        try:
            project.h200_equivalent = int(cited)
            return
        except (TypeError, ValueError):
            pass  # fall through to the derivation rather than storing rubbish

    basis = project.mw_built if project.mw_built else project.mw_planned
    project.h200_equivalent = h200_equivalent(basis)


def recompute_from_sources(session: Session, project: Project) -> list[str]:
    """Re-derive every field of one project from the citations it now holds.

    Returns the key fields where sources materially disagree.

    Extracted from :func:`upsert_record` so `tracker merge` gets the *same* merge
    policy rather than a second implementation of it. Folding two rows together is
    exactly the situation the recompute-from-claims design was built for: after
    the sources move, the surviving row's values are whatever the full set of
    citations now supports, computed by the declared per-field policy — not the
    values either row happened to be carrying.

    The derived notes are rewritten here too. They used to be computed and thrown
    away, which left a row's *disclosures* describing the claim set it had before
    the recompute: after a `tracker merge` or a `logic resolve` repair, values
    moved and the prose explaining them did not. Only the two ingest-only families
    survive untouched — see :data:`_INGEST_ONLY_NOTES`.
    """
    by_field = campus_claims(project)
    unstated = _unstated(project, by_field)
    for name in WRITABLE_FIELDS:
        if name in DERIVED_FIELDS:
            continue
        current = getattr(project, name)
        # `ratchet=False`: this function re-derives from the complete claim set, so
        # the value the row happens to be carrying gets no vote. That is what lets
        # `phase` come back DOWN when nothing confirmed supports it any more —
        # otherwise one unquoted "operational" is permanent, which is how Hyperion
        # (#10) reported a never-powered site as running for weeks.
        chosen = _resolve(name, by_field.get(name, []), current, ratchet=False)
        if chosen is not None:
            chosen = _coerce_like(chosen, current if current is not None else _template_for(name))
        if name in {"state", "country"} and isinstance(chosen, str):
            chosen = chosen.upper()
        if chosen != current:
            setattr(project, name, chosen)
    if project.phase is None:
        project.phase = DEFAULT_PHASE
    project.mw_planned, project.mw_built, capacity_notes = settle_capacity(
        project.mw_planned, project.mw_built, by_field
    )

    from tracker import blocks as blocks_mod
    from tracker import companies as companies_mod
    from tracker import parties as parties_mod

    blocks_mod.rebuild(session, project)
    planned_from_claims, built_from_claims = project.mw_planned, project.mw_built
    block_notes = blocks_mod.reconcile(project)
    capacity_notes += _cap_tranche_built(project, built_from_claims)
    capacity_notes += _raise_tranche_plan(project, planned_from_claims, built_from_claims)
    # After the reconcile, which can move the phase.
    capacity_notes += drop_halted_online_date(project)
    # **Parties before the block reconcile would be wrong, and after it is right.**
    # Both may fill a null `customer`, and a tranche that names its tenant is the
    # more specific statement — Lake Mariner's 378 MW for Fluidstack beside 60 MW
    # for Core42 is a fact about a block, not about the campus. So blocks get the
    # first refusal and this fills only what they left empty.
    parties_mod.rebuild(session, project)
    party_notes = parties_mod.reconcile(project)
    # Operator and parties onto their company rows (migration 0043), after the
    # rebuild that may have named new ones.
    companies_mod.attach(session, project)
    apply_date_precision(project, by_field)
    apply_mw_basis(project, by_field)
    apply_h200_equivalent(project, by_field)

    derived, conflict_fields = _conflict_notes(by_field)
    derived.extend(f"{NOTE_PREFIX} {line}" for line in capacity_notes)
    derived.extend(f"{NOTE_PREFIX} {line}" for line in block_notes)
    derived.extend(f"{NOTE_PREFIX} {line}" for line in party_notes)
    project.notes = _merge_notes(
        project.notes, derived, [], tag=None, preserve_derived=_INGEST_ONLY_NOTES
    )
    _note_unstated(project, unstated)

    # **Blocker before confidence.** `blocker` is one of the twelve tracked fields,
    # so it is part of the `populated` count that scoring reads — and deriving it
    # afterwards meant confidence was computed against the blocker the row arrived
    # with rather than the one it leaves with. Harmless while nothing re-derived
    # the whole table; `tracker backfill derive` made it visible immediately, as a
    # second pass that moved #79 from 2 to 1 having cleared its blocker on the
    # first. A derivation that is not a pure function of what is stored is the one
    # thing this path cannot be.
    project.blocker = _derive_blocker(session, project)
    duplicate_of = _settle_duplicate_note(session, project)

    views = [conf.SourceView.from_row(s) for s in project.sources]
    populated = sum(1 for f in TRACKED_FIELDS if getattr(project, f, None) is not None)
    value = conf.compute(
        views,
        operator_verified=project.last_verified_at is not None,
        populated_tracked_fields=populated,
    ).value
    # The same cap an ingest applies — see `standing_duplicate`.
    project.confidence = min(value, 1) if duplicate_of is not None else value
    session.flush()
    from tracker import facts as facts_mod

    facts_mod.rebuild(session, project)
    # A recompute is not refused — the row already exists and its sources are
    # unchanged — but a held relationship it breaks is a bug, said loudly.
    from tracker import invariants as invariants_mod

    for invariant, violation in invariants_mod.campus_breaks(project, kind=invariants_mod.HELD):
        log.error("#%s breaks %s: %s", project.id, invariant.key, violation.detail)
    return conflict_fields


def recompute_confidence(session: Session) -> int:
    """Recompute stored confidence for every project.

    `confidence` is a cache of a pure function, so it can drift — after a manual
    edit, or after the scoring rules change. `tracker init` calls this, and
    `test_confidence_cache_is_consistent` asserts it is a no-op on a fresh DB.
    """
    changed = 0
    for project in session.scalars(select(Project)).all():
        value = conf.compute_for_project(project, project.sources).value
        if standing_duplicate(session, project) is not None:
            value = min(value, 1)
        if project.confidence != value:
            project.confidence = value
            changed += 1
    session.flush()
    return changed


def recompute_blocks(session: Session) -> int:
    """Rebuild every project's blocks from its sources. Returns rows changed.

    Blocks are a cache of `source.blocks`, the same status `confidence` and
    `h200_equivalent` have, so they inherit the same obligation: `tracker init`
    recomputes them, and `test_blocks_cache_is_consistent` asserts a second pass is
    a no-op. If running it twice keeps changing rows then either the rebuild is not
    a pure function of what is stored, or `init` is reporting churn that is not
    real.
    """
    from tracker import blocks as blocks_mod

    changed = 0
    for project in session.scalars(select(Project)).all():
        before = _reconciled(project)
        touched = blocks_mod.rebuild(session, project)
        restate_phase(project)
        blocks_mod.reconcile(project)
        if touched or _reconciled(project) != before:
            changed += 1
    session.flush()
    return changed


def recompute_parties(session: Session) -> int:
    """Rebuild every project's parties from its sources. Returns rows changed.

    Same status and same obligation as `recompute_blocks`: parties are a cache of
    `source.parties`, `tracker init` recomputes them, and
    `test_parties_cache_is_consistent` asserts a second pass is a no-op.
    """
    from tracker import companies as companies_mod
    from tracker import parties as parties_mod

    # The companies a listed party name may be split into, read once for the pass and
    # afresh rather than from a session that has written since it last looked.
    parties_mod.forget_known_keys(session)
    changed = 0
    for project in session.scalars(select(Project)).all():
        before = _reconciled(project)
        touched = parties_mod.rebuild(session, project)
        parties_mod.reconcile(project)
        companies_mod.attach(session, project)
        if touched or _reconciled(project) != before:
            changed += 1
    session.flush()
    return changed


def _reconciled(project: Project) -> tuple[Any, ...]:
    """The scalars `blocks.reconcile` and `parties.reconcile` may fill.

    What a rebuild's count compares, rather than whether reconcile had anything to
    *say*: its disclosures are a description of the rows, returned every time the
    rows warrant one, so counting them reported a change on every `tracker init` —
    187 projects' blocks and 160 projects' parties "rebuilt" on a copy of production
    where not one row or value moved.
    """
    return (project.mw_planned, project.mw_built, project.phase, project.customer)


def recompute_h200(session: Session) -> int:
    """Restate every project's capacity as accelerators. Returns rows changed.

    Same reasoning as `recompute_confidence`: a cache of a pure function, which
    drifts when the function's inputs change. Here that includes a *setting* —
    `kw_per_h200` — so re-basing the whole table is running this rather than
    writing a migration.

    Idempotent, and `test_h200_cache_is_consistent` asserts it is a no-op on a
    database that is already current.
    """
    changed = 0
    for project in session.scalars(select(Project)).all():
        before = project.h200_equivalent
        apply_h200_equivalent(project, claims_by_field(list(project.sources)))
        if project.h200_equivalent != before:
            changed += 1
    session.flush()
    return changed


__all__ = [
    "DERIVED_FIELDS",
    "FIELD_POLICY",
    "NOTE_PREFIX",
    "Policy",
    "UpsertResult",
    "apply_date_precision",
    "apply_h200_equivalent",
    "blocker_rationale",
    "choose_blocker",
    "claim_value",
    "claims_by_field",
    "contenders",
    "derive_fields",
    "fold_reading",
    "fold_source",
    "is_placeholder",
    "rank_claims",
    "recompute_blocks",
    "recompute_confidence",
    "recompute_from_sources",
    "recompute_h200",
    "recompute_parties",
    "record_tag",
    "reinstate",
    "resolve_field",
    "rival_note",
    "union_blocks",
    "union_by_key",
    "union_parties",
    "upsert_record",
]
