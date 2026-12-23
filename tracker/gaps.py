"""Which fields are actually missing, measured against an honest denominator.

Raw coverage over all projects misdirects effort, because for several fields a
NULL is the *correct* answer rather than a hole in our data:

* ``mw_built`` on an announced project is right — nothing is built yet. Counting
  61 announced projects as `mw_built` misses made the field look 13% covered when
  the reachable figure was already most of the way there.
* ``blocker`` is absent from almost every project because almost every project has
  no blocker. Chasing coverage here rewards inventing obstacles.
* ``county``, ``lat`` and ``lon`` follow deterministically from a known locality,
  so their denominator is "projects whose city or county we know". Today the
  schema's `ck_project_locality` makes that every row, but stating the rule keeps
  the number honest if that ever changes.

So each field declares what it is measurable *over*, and anything whose absence
carries no information is reported as unmeasurable instead of as a low score.
That keeps the number the operator chases pointed at work that can succeed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from dataclasses import field as dc_field
from typing import Any, Final, Protocol

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from tracker.models import Project

#: Fields where coverage is not a meaningful target, and why. Reported separately
#: so a low count reads as "expected" rather than as a backlog.
UNMEASURABLE: Final[dict[str, str]] = {
    "blocker": "absence is usually the truth — most projects have no blocker",
    "customer": "a self-built hyperscaler campus has no external customer",
}

#: Fields whose denominator is narrower than "every project", with the predicate
#: that defines it and the reason.
_RESTRICTED: Final[dict[str, tuple[str, str]]] = {
    "mw_built": ("built", "only projects with something operational"),
    "county": ("has_locality", "derivable from a known locality"),
    "lat": ("has_locality", "derivable from a known locality"),
    "lon": ("has_locality", "derivable from a known locality"),
    "expected_online": ("not_cancelled", "a cancelled or denied campus will not come online"),
}

#: Order the report in, chosen so the fields an operator can actually move sit
#: together rather than being interleaved with the always-100% identity columns.
REPORT_FIELDS: Final[tuple[str, ...]] = (
    "name",
    "company",
    "city",
    "state",
    "phase",
    "county",
    "lat",
    "lon",
    "mw_planned",
    "mw_built",
    "investment_usd",
    "first_announced",
    "expected_online",
    "customer",
    "blocker",
)


def _predicate(kind: str) -> ColumnElement[bool]:
    if kind == "built":
        # Not "construction": see `_NOT_BUILT_PHASES`.
        return Project.phase == "operational"
    if kind == "has_locality":
        # City *or* county: a project known only by county already has its county,
        # and scoping to `city IS NOT NULL` would drop those rows from the
        # numerator while they sat in the "filled" column, understating coverage.
        return Project.city.is_not(None) | Project.county.is_not(None)
    if kind == "not_cancelled":
        return Project.phase.is_(None) | Project.phase.not_in(("cancelled", "denied"))
    raise ValueError(f"unknown applicability rule {kind!r}")


@dataclass(frozen=True)
class FieldGap:
    """Coverage of one field over the rows where it could legitimately be set."""

    field: str
    filled: int
    applicable: int
    note: str | None = None
    measurable: bool = True

    @property
    def missing(self) -> int:
        return max(0, self.applicable - self.filled)

    @property
    def pct(self) -> int | None:
        if not self.measurable or not self.applicable:
            return None
        return round(100 * self.filled / self.applicable)


def measure(session: Session, fields: tuple[str, ...] = REPORT_FIELDS) -> list[FieldGap]:
    """Coverage per field, each against the rows where it is applicable."""
    total = session.scalar(select(func.count()).select_from(Project)) or 0
    out: list[FieldGap] = []

    for name in fields:
        column = getattr(Project, name)
        rule = _RESTRICTED.get(name)
        if rule is None:
            applicable, note = total, None
        else:
            kind, note = rule
            where = _predicate(kind)
            applicable = session.scalar(select(func.count()).select_from(Project).where(where)) or 0
        stmt = select(func.count(column))
        if rule is not None:
            stmt = stmt.where(_predicate(rule[0]))
        filled = session.scalar(stmt) or 0

        if name in UNMEASURABLE:
            out.append(FieldGap(name, filled, applicable, UNMEASURABLE[name], measurable=False))
        else:
            out.append(FieldGap(name, filled, applicable, note))
    return out


#: Per-project applicability. Whole-database coverage uses a SQL predicate over
#: many rows; for one project the same question is answered from the row itself,
#: and the *reason* has to be reportable so an all-out enrichment run can say
#: "this field cannot be filled" rather than "this field failed".
#:
#: Only `mw_built` is decidable this way. `blocker` and `customer` genuinely may
#: not exist, but nothing on the row proves it, so they stay MISSING and the
#: caller is told that a null may well be correct.
#:
#: **`construction` is one of them.** `mw_built` is what is energized today, and
#: the merge takes a row's phase as the furthest along any source reports, so a row
#: still at `construction` is one no source calls live: nothing on it is energized,
#: and no operator publishes "0 MW built". Requiring the figure anyway cost 24 rows
#: their T2 on 2026-10-05 for a fact that cannot exist, and was 31 of the gaps
#: enrich had already searched for twice and given up on.
_NOT_BUILT_PHASES: Final[frozenset[str]] = frozenset(
    {"announced", "permitting", "construction", "paused", "cancelled", "denied"}
)

#: A null here is frequently the truth, so an enrichment run must not report
#: failure when it comes back empty.
OFTEN_ABSENT: Final[dict[str, str]] = {
    "blocker": "most projects have no obstacle to report",
    "customer": "a self-built campus has no external customer",
}

FILLED: Final = "filled"
MISSING: Final = "missing"
NOT_APPLICABLE: Final = "not_applicable"

#: How a stored value came to be. The PRD draws exactly this line —
#: 不能直接把AI的回答当作事实 — so a reader must never have to guess which they are
#: looking at.
REPORTED: Final = "reported"  # a verbatim quote in a fetched article supports it
DERIVED: Final = "derived"  # computed from reference data (Census), deterministic
UNCONFIRMED: Final = "unconfirmed"  # 待确认: extracted, but nothing quotable backs it
INFERRED: Final = "inferred"  # a model's judgement over the recorded facts
#: The column is NOT NULL, nobody asserted anything, and the schema default is what
#: is sitting there. Distinct from UNCONFIRMED, which the value used to be reported
#: as, and the distinction is not pedantic: 待确认 says a source claimed this and
#: could not prove it, so rendering a defaulted `phase` that way told the reader
#: somebody had said "announced". Nobody had. `vocab.DEFAULT_PHASE` already relies
#: on ingest paths omitting the field from `source.fields` precisely so this case
#: stays visible; this names it.
DEFAULTED: Final = "defaulted"

#: field -> the value the schema puts there when no source speaks. Only columns
#: that are NOT NULL with a server default can be defaulted; everything else is
#: simply NULL and has no provenance to report.
_SCHEMA_DEFAULTS: Final[dict[str, object]] = {"phase": "announced", "country": "US"}

#: The fields :data:`DEFAULTED` can ever be reported for. Public because a caller
#: asking "is this value sourced" only needs to consult `provenance` for these —
#: every other field is NULL when nothing speaks, which is a different question and
#: a cheaper one. Derived from the table above so the two cannot drift.
DEFAULTABLE_FIELDS: Final[frozenset[str]] = frozenset(_SCHEMA_DEFAULTS)


def _asserted(source, field: str) -> bool:
    """Does this source list `field` at all, confirmed or 待确认?"""
    listed = f"{source.fields or ''},{source.unconfirmed_fields or ''}"
    return field in {f.strip() for f in listed.split(",") if f.strip()}


def _tier_of(source, field: str) -> str:
    """The tier one source's assertion about one field sits at."""
    confirmed = {f.strip() for f in (source.fields or "").split(",") if f.strip()}
    return tier_for(field in confirmed, source)


def tier_for(quoted: bool, source) -> str:
    """The tier of a statement the citation does or does not list as quoted.

    The one rule, whichever record the "listed as quoted" was read from — the
    citation's `fields` (`_tier_of`) or the fact table's `quoted`.
    """
    if not quoted:
        # Either explicitly 待确认, or listed nowhere — both mean nothing quotable
        # backs it, which is what the tier says.
        return UNCONFIRMED
    extractor = source.extractor or ""
    if extractor.startswith("derived:"):
        return DERIVED
    if extractor.startswith("inferred:"):
        return INFERRED
    return REPORTED


class Said(Protocol):
    """What `provenance` asks of one citation about one field. See `FromCitations`."""

    def tier(self, source: Any, field: str) -> str: ...

    def asserted(self, source: Any, field: str) -> bool: ...

    def states(self, source: Any, field: str, value: Any) -> bool: ...

    def quote(self, source: Any, field: str) -> Any: ...

    def axes(self, source: Any, field: str) -> dict[str, str]: ...

    def reason(self, source: Any, field: str) -> Any: ...


class FromCitations:
    """What one citation says about one field, read off the citation's own JSON.

    `provenance` asks five questions of a citation, and the export's claim table a
    sixth (`reason`); this answers them from `source.fields`, `unconfirmed_fields`,
    `claims`, `quotes`, `claim_meta` and `unconfirmed_reasons`. `facts.Statements`
    answers the same six from the fact table, which is what the export, the API and
    the project page read (client plan step 4.5). One algorithm, two records: the
    readers still on the JSON — `tracker show`, the nightly checks — and the ones on
    the table cannot pick a different winner, and the tests hold the two records to
    the same answers.
    """

    def tier(self, source, field: str) -> str:
        return _tier_of(source, field)

    def asserted(self, source, field: str) -> bool:
        return _asserted(source, field)

    def states(self, source, field: str, value) -> bool:
        return _states(source, field, value)

    def quote(self, source, field: str):
        """The sentence recorded for this field, as stored (not stripped), or None."""
        if not source.quotes:
            return None
        try:
            recorded = json.loads(source.quotes)
        except (TypeError, ValueError):
            return None
        return recorded.get(field) if isinstance(recorded, dict) else None

    def axes(self, source, field: str) -> dict[str, str]:
        return _axes_of(source, field)

    def reason(self, source, field: str):
        """Why the claim is 待确认 or ruled out, as recorded, or None."""
        if not source.unconfirmed_reasons:
            return None
        try:
            reasons = json.loads(source.unconfirmed_reasons)
        except (TypeError, ValueError):
            return None
        return reasons.get(field) if isinstance(reasons, dict) else None


_FROM_CITATIONS: Final = FromCitations()


@dataclass(frozen=True)
class FieldProvenance:
    """Where one field's stored value came from, and the words behind it."""

    field: str
    tier: str
    quote: str | None = None
    #: True when `quote` is the sentence recorded for *this field*
    #: (`source.quotes`). False when it is the source's whole `excerpt`, which
    #: covers everything that source asserted and may not mention this value at
    #: all. A reader must be told which they are looking at — showing a paragraph
    #: as though it were the sentence behind one number is the failure this whole
    #: tier system exists to prevent.
    quote_is_exact: bool = False
    source_url: str | None = None
    #: Position in the project's sources sorted by url, matching the order
    #: `export.to_json_object` emits them in, so a consumer can index straight in.
    source_index: int | None = None
    #: The winning claim's envelope — `{scope, bound, modality, as_of,
    #: date_precision}` — or an empty dict when the source predates migration
    #: 0015. Carried here rather than read separately by each surface because both
    #: `cli.show` and the console's `prov` payload already come through this one
    #: function, so a value and the qualifiers on it cannot drift apart between
    #: the terminal and the browser.
    axes: dict[str, str] = dc_field(default_factory=dict)
    #: For a value no citation's claim holds, what set it instead, in words — the
    #: named buildings that lifted a campus's `phase`. None when a claim holds it.
    via: str | None = None

    @property
    def bound(self) -> str:
        return self.axes.get("bound") or "exact"

    @property
    def scope(self) -> str:
        return self.axes.get("scope") or "unnamed"

    @property
    def modality(self) -> str:
        return self.axes.get("modality") or "planned"

    @property
    def date_precision(self) -> str | None:
        return self.axes.get("date_precision")


def _winning_source(project, field: str, value, by_field=None, said: Said = _FROM_CITATIONS):
    """The source whose claim actually became the stored value.

    Not simply the strongest source that mentions the field. For a field two
    sources disagree on, "the source with the best tier" and "the source whose
    number won the merge" are different sources, and quoting the first would
    print a sentence stating a figure the row does not hold.

    So the merge order is asked for, not re-derived: `upsert.claims_by_field`
    applies the same confirmed-first, weight, recency, url ordering the write path
    used, and the first claim in it equal to the stored value is the one that won.
    """
    from tracker.upsert import claim_value, claims_by_field

    sources = list(getattr(project, "sources", ()) or ())
    by_url = {s.url: s for s in sources}

    # `by_field` is the whole claim map, optionally computed once by the caller.
    # Without it this recomputes every field's claims to read one of them, and a
    # caller walking all twelve fields pays for twelve — measured at 2.3s of the
    # console payload's 4.0s, re-parsing one project's 61 source blobs 732 times.
    claims = (claims_by_field(sources) if by_field is None else by_field).get(field, [])
    # `_resolve` discards 待确认 claims whenever a confirmed one exists; mirror that
    # or an unquoted claim could be credited with a quoted value.
    if any(c.confirmed for c in claims):
        claims = [c for c in claims if c.confirmed]

    target = claim_value(value)
    for claim in claims:
        if _same_value(claim.value, target) and claim.url in by_url:
            return by_url[claim.url]

    # No claim holds this value. Reachable for the columns `upsert` derives rather
    # than merges (`blocker` comes from the risk rows, `notes` is assembled), and
    # for a row edited by hand. Fall back to the strongest source that at least
    # says it supports the field — the citation is still the right one to show,
    # only its exact wording is not pinned down.
    supporting = [s for s in sources if said.asserted(s, field)]
    if not supporting:
        return None
    order = {tier: i for i, tier in enumerate((REPORTED, DERIVED, INFERRED, UNCONFIRMED))}
    supporting.sort(key=lambda s: (order[said.tier(s, field)], -_source_weight(s), s.url))
    return supporting[0]


def _source_weight(source) -> int:
    from tracker.confidence import SOURCE_WEIGHTS

    return SOURCE_WEIGHTS.get(source.source_type, 1)


def _same_value(claim_value_, stored) -> bool:
    """Compare a JSON-round-tripped claim against the stored column value.

    Claims go through JSON, so a date is an ISO string and an integer may have
    become a float. `state` is also upper-cased on write. Loose comparison here is
    correct: the question is "did this claim become this value", not "are these the
    same object".
    """
    if isinstance(claim_value_, str) and isinstance(stored, str):
        return claim_value_.strip().lower() == stored.strip().lower()
    if isinstance(claim_value_, bool) or isinstance(stored, bool):
        return claim_value_ is stored
    if isinstance(claim_value_, int | float) and isinstance(stored, int | float):
        return float(claim_value_) == float(stored)
    return claim_value_ == stored


def _reconciled_from(project, field: str, value) -> FieldProvenance | None:
    """The party or tranche a `reconcile` pass filled this field from, if any.

    Only `customer`, because that is the only column either pass may fill — see
    `parties.reconcile` and `blocks.reconcile`, both of which fill a null and
    never overwrite.

    The tier is `DERIVED` rather than `REPORTED`, and the distinction is the point:
    a sentence does evidence the tenant, but it evidences them *on a tranche* or
    *in a role*, not as the campus's single `customer` column. Deterministic from
    stored rows, which is what `DERIVED` means everywhere else here.

    Parties before tranches. A party in the `customer` role is a statement about
    the whole site; a tranche's tenant is a statement about part of it, so where
    both exist the broader one is what the campus column is reporting.
    """
    if field == "phase" and isinstance(value, str):
        return _phase_from_blocks(project, value)
    if field != "customer" or not isinstance(value, str):
        return None
    wanted = value.strip().lower()

    for party in getattr(project, "parties", ()) or ():
        if party.role != "customer" or party.unconfirmed is not None:
            continue
        if (party.name or "").strip().lower() != wanted:
            continue
        return FieldProvenance(field, DERIVED, quote=party.quote, quote_is_exact=bool(party.quote))

    for block in getattr(project, "blocks", ()) or ():
        if (block.customer or "").strip().lower() != wanted:
            continue
        quote = None
        if block.quotes:
            try:
                recorded = json.loads(block.quotes)
            except (TypeError, ValueError):
                recorded = {}
            if isinstance(recorded, dict):
                quote = recorded.get("customer")
        return FieldProvenance(field, DERIVED, quote=quote, quote_is_exact=bool(quote))

    return None


def _phase_from_blocks(project, value: str) -> FieldProvenance | None:
    """The named buildings that lifted a campus's phase to `value`, if they did.

    `blocks.phase_after_blocks` raises the campus after the claim merge, and no
    block status carries a quote — so the honest tier is DERIVED with no sentence,
    and `via` names the buildings. Before this the panel credited the strongest
    source that mentioned the field and printed *its* sentence: "operational",
    marked quoted, over "Switch has unveiled plans".
    """
    from tracker.blocks import lifting_blocks
    from tracker.vocab import BLOCK_STATUS_TO_PHASE

    lifting = [
        block
        for block in lifting_blocks(project, list(getattr(project, "blocks", ()) or ()))
        if not getattr(block, "generic", False) and BLOCK_STATUS_TO_PHASE.get(block.status) == value
    ]
    if not lifting:
        return None
    names = ", ".join((b.label or b.block_key) for b in lifting[:4])
    more = f" and {len(lifting) - 4} more" if len(lifting) > 4 else ""
    return FieldProvenance(
        "phase",
        DERIVED,
        via=f"set by its buildings, not by a quote: {names}{more} ({lifting[0].status})",
    )


def _states(source, field: str, value) -> bool:
    """Whether this source's own claim for `field` is `value`."""
    from tracker.upsert import claim_value

    try:
        claims = json.loads(source.claims or "{}")
    except (TypeError, ValueError):
        return False
    if not isinstance(claims, dict) or field not in claims:
        return False
    return _same_value(claims[field], claim_value(value))


def provenance(
    project, field: str, by_field=None, said: Said = _FROM_CITATIONS
) -> FieldProvenance | None:
    """Which tier the value rests on, the sentence behind it, and whose it is.

    ``None`` when the field is NULL — there is nothing to justify.

    Derived rather than stored, for the same reason `confidence` is recomputed: a
    column recording provenance would drift the moment a source changed.

    `said` is where each citation's statements are read from: its own JSON by
    default, or the fact table (`facts.Statements`), with `by_field` read from the
    same place. See `FromCitations`.
    """
    value = getattr(project, field, None)
    if value is None:
        return None

    source = _winning_source(project, field, value, by_field, said)
    if source is None:
        # Nothing claims this value and nothing says it supports the field. Either
        # the NOT NULL column fell back to its schema default, or the row was
        # edited by hand. Say which — "defaulted" is checkable and 待确认 would be
        # an untrue statement about a source.
        if _SCHEMA_DEFAULTS.get(field) == value:
            return FieldProvenance(field, DEFAULTED)
        # Or a reconcile filled it from something that is not a claim. `customer`
        # can come from a tranche that names its own tenant or from a party in the
        # `customer` role, and both carry their own verified sentence — so
        # reporting 待确认 here told the reader "a source gave this figure and we
        # could not find a sentence proving it" when a sentence was right there.
        # Observed on screen, which is why this branch exists.
        derived = _reconciled_from(project, field, value)
        if derived is not None:
            return derived
        return FieldProvenance(field, UNCONFIRMED)

    ordered = sorted(getattr(project, "sources", ()) or (), key=lambda s: s.url)
    index = next((i for i, s in enumerate(ordered) if s.url == source.url), None)

    from tracker.upsert import DERIVED_FIELDS

    if field == "phase" and said.tier(source, field) != REPORTED:
        # A phase no quoted claim holds, credited to an unquoted one that happens to
        # agree. The merge discarded that claim; what actually set the value is the
        # campus's named buildings, when they did.
        derived = _phase_from_blocks(project, value)
        if derived is not None:
            return derived

    if field not in DERIVED_FIELDS and not said.states(source, field, value):
        # The fallback: no claim holds the stored value, so this is the strongest
        # source that merely mentions the field. Its tier and its sentence are about
        # the value IT claimed, not this one — so neither may be shown as this
        # value's. Something that is not a claim may have set it (a campus lifted by
        # its buildings); otherwise nothing quotable backs it.
        derived = _reconciled_from(project, field, value)
        if derived is not None:
            return derived
        return FieldProvenance(field, UNCONFIRMED, None, False, source.url, index)

    quote: str | None = None
    exact = False
    candidate = said.quote(source, field)
    if isinstance(candidate, str) and candidate.strip():
        quote, exact = candidate.strip(), True
    if quote is None:
        quote = source.excerpt

    return FieldProvenance(
        field,
        said.tier(source, field),
        quote,
        exact,
        source.url,
        index,
        axes=said.axes(source, field),
    )


def _axes_of(source, field: str) -> dict[str, str]:
    """The claim envelope this source recorded for one field.

    Empty for anything written before migration 0015, which is the honest answer:
    the axes are facts about how an article worded something and cannot be
    inferred after the fact. Rendering a default as though it had been observed
    would be the same mistake as printing a `defaulted` phase in red as 待确认.
    """
    raw = getattr(source, "claim_meta", None)
    if not raw:
        return {}
    try:
        meta = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    entry = meta.get(field) if isinstance(meta, dict) else None
    return {k: str(v) for k, v in entry.items() if v is not None} if isinstance(entry, dict) else {}


def basis(project, field: str) -> str | None:
    """Which tier the project's current value for `field` rests on.

    The tier half of :func:`provenance`, kept as its own name because most callers
    want only this and reading it should not require knowing about quotes.
    """
    result = provenance(project, field)
    return result.tier if result is not None else None


@dataclass(frozen=True)
class FieldState:
    """One field of one project: what it holds, and whether a null is a gap."""

    field: str
    value: object = None
    status: str = MISSING
    reason: str | None = None

    @property
    def is_gap(self) -> bool:
        """True when this field is worth spending an LLM call on."""
        return self.status == MISSING


def for_project(project: Project, fields: tuple[str, ...] = REPORT_FIELDS) -> list[FieldState]:
    """Field-by-field state for a single project.

    Pure: takes the loaded row, touches no session. That keeps it usable both
    before and after an enrichment round without re-querying.
    """
    out: list[FieldState] = []
    for name in fields:
        value = getattr(project, name, None)
        if value is not None:
            out.append(FieldState(name, value, FILLED))
            continue
        if name == "mw_built" and (project.phase or "") in _NOT_BUILT_PHASES:
            out.append(
                FieldState(
                    name,
                    None,
                    NOT_APPLICABLE,
                    f"phase is {project.phase} — nothing is energized yet, so null is correct",
                )
            )
            continue
        # No date can exist for a campus that will not open. Asking for one counted
        # against all 28 cancelled rows without a date on 2026-10-29, and kept the
        # field on the list the nightly research searches for.
        if name == "expected_online" and project.phase in ("cancelled", "denied"):
            out.append(
                FieldState(
                    name,
                    None,
                    NOT_APPLICABLE,
                    f"phase is {project.phase} — the campus will not come online, so null is correct",
                )
            )
            continue
        out.append(FieldState(name, None, MISSING, OFTEN_ABSENT.get(name)))
    return out


def _measured_gaps(project: Project) -> set[str]:
    return {s.field for s in for_project(project) if s.is_gap and s.field not in UNMEASURABLE}


def unpublished(project: Project) -> set[str]:
    """Gaps already looked for twice with nothing found, and nothing published since.

    `tracker.attempts` records each search; two empty ones mean nobody has published
    the fact. The field reopens by itself once its wait is over (`Attempt.waiting`) and
    the row holds a citation published on or after the last search
    (`attempts.published_since`), so this is a statement about the evidence so far, not a
    permanent pass — but an older article the crawler attaches later does not reopen it,
    having been out there to find.
    """
    from tracker import attempts

    return _measured_gaps(project) & attempts.exhausted(project)


def t2_gaps(project: Project) -> set[str]:
    """The fields that keep this row below T2: missing, and not yet searched out.

    One definition for `tracker clean`'s `fields_present` condition and for
    `enrich --t2`'s choice of rows, so the two cannot disagree about which rows
    are short. `blocker` and `customer` are left out because their absence is
    usually the truth (`UNMEASURABLE`), a correct null is not a gap at all, and a
    field searched twice with nothing published (:func:`unpublished`) counts as
    answered: T2 asks for what a reader acts on *as far as anything says*, since
    asking for a fact nobody has published kept rows below it for good.
    """
    return _measured_gaps(project) - unpublished(project)


def worst(gaps: list[FieldGap], limit: int = 3) -> list[FieldGap]:
    """The measurable fields with the most missing rows — where effort pays."""
    ranked = [g for g in gaps if g.measurable and g.missing]
    ranked.sort(key=lambda g: (-g.missing, g.field))
    return ranked[:limit]


__all__ = [
    "DEFAULTABLE_FIELDS",
    "DEFAULTED",
    "DERIVED",
    "FILLED",
    "INFERRED",
    "MISSING",
    "NOT_APPLICABLE",
    "OFTEN_ABSENT",
    "REPORTED",
    "REPORT_FIELDS",
    "UNCONFIRMED",
    "UNMEASURABLE",
    "FieldGap",
    "FieldProvenance",
    "FieldState",
    "FromCitations",
    "Said",
    "basis",
    "for_project",
    "measure",
    "provenance",
    "t2_gaps",
    "tier_for",
    "unpublished",
    "worst",
]
