"""Is one project row trustworthy, and how far short of trustworthy is it.

**This module composes and reimplements nothing.** Every condition below is an
existing detector — `logic.check_rules`, `audit.check_project`, `quality`'s census
buckets, `gaps.for_project`, `blockcheck.scan`, `Risk.unconfirmed`, the prompt
vintage on `source.extractor`. A second implementation of any of them would drift
from the one the write path uses, which is the failure `logic.check_collisions`
exists to avoid.

It sits on the other side of the line `quality` draws in its own docstring: that
module asks a question about the **database**, every other module asks about one
row. A per-row gate belongs here, and putting it in `quality` is how `quality`
becomes another `logic`.

**Why a tier and not a boolean.** Reading Hyperion (#10) by hand turned up eleven
defects across six subsystems; "clean" as a single flag would have said `False`
before and `False` after nine of them were fixed. The four tiers are ordered by
what a reader can safely *do* with the row:

    T0 SOURCED    something real cites it, and nothing on it is self-contradictory
    T1 SOUND      nothing in a total is a lie          <- the campaign bar
    T2 COMPLETE   the fields a reader acts on are there and backed, or searched out
    T3 SETTLED    every open question has been answered

T1 is the bar because the numbers this tool exists to publish are sums. A row that
is merely incomplete makes a total *smaller*; a row carrying an implausible figure,
a duplicate, or a value decided by crawl order makes it **wrong**, and one wrong
row discredits the whole table.

**The definition is calibrated against a row, not asserted.** `tracker clean
--project 10` on the hand-cleaned Hyperion must reach T3. If it does not, the
definition is wrong and this file changes — not the row. That is what makes this a
measurement rather than a wish, and it is why `tests/test_clean.py` carries a
Hyperion-shaped fixture.

Nothing here writes, and nothing here needs the write lock: the whole free sweep
over 1,467 rows takes about 9 seconds, so there is nothing to store between runs —
inside one, each row's answers are kept for the sweep (`tracker.sweep`). Where
progress *is* stored is `data/runs/clean.jsonl`, because the one thing a column
cannot be is a time series.
"""

from __future__ import annotations

import collections
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import field as dc_field
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from tracker.models import IngestUrl, Project, Source, preload_options

#: Tier names, and the conditions each one adds to the tier below it. A row is at
#: tier N when every condition of tiers 0..N holds, so the tiers are cumulative by
#: construction and `tier` cannot report 3 for a row failing a T0 condition.
TIERS: Final[tuple[tuple[int, str, tuple[str, ...]], ...]] = (
    (0, "SOURCED", ("has_source", "no_silent_defect", "no_errors")),
    (1, "SOUND", ("audit_clear", "no_inversions", "duplicates_answered")),
    (2, "COMPLETE", ("fields_present", "values_backed")),
    (
        3,
        "SETTLED",
        (
            "warnings_settled",
            "blocks_settled",
            "risks_confirmed",
            "vintage_current",
            "twins_judged",
        ),
    ),
)

#: The fields that say what a project *is*: who, where, what stage, how big, when
#: live. Checked by `basics_defined`, which is reported but is deliberately not a
#: tier condition — see :func:`card`.
#:
#: Five of the eight can never be absent: `name`, `company`, `state`, `country` and
#: `phase` are NOT NULL, and `ck_project_locality` forces a city or a county. So
#: presence alone would be a check that always passes, and the condition asks about
#: provenance too — whether the value rests on a citation or on a schema default.
BASIC_FIELDS: Final[tuple[str, ...]] = (
    "name",
    "company",
    "state",
    "country",
    "phase",
    "mw_planned",
    "mw_built",
    "expected_online",
)

#: Basic fields where resting on the schema default is a real defect.
#:
#: `phase` and `country` are the only two columns that can be defaulted at all
#: (:data:`gaps.DEFAULTABLE_FIELDS`), and `country` is deliberately not here. No
#: trade-press article about a campus in Ohio says it is in the United States, so
#: `US` arrives by default on essentially every row and is *correct* — demanding a
#: citation for it would fail the whole database for being right, which the
#: hand-cleaned reference row caught immediately.
#:
#: `phase` is the opposite case and the reason this condition exists: a row whose
#: phase nobody ever stated presents `announced` as though a source had said it.
BASIC_SOURCED_FIELDS: Final[frozenset[str]] = frozenset({"phase"})

#: What each condition means, and the command that answers it. The remedy is part
#: of the definition: a scorecard naming a failure an operator cannot act on is a
#: complaint, and `tracker clean --plan` renders these as runnable lines.
REMEDIES: Final[dict[str, str]] = {
    "has_source": "tracker point '<name>'",
    "no_silent_defect": "tracker ingest reread --cached-only --limit 50",
    "no_errors": "tracker logic resolve --project {id}",
    "audit_clear": "tracker audit resolve --project {id} --llm",
    # Not `logic resolve --auto`: that re-derives a value that differs from its own
    # sources' winner, and an inverted value IS the winner — the tiebreak picked it.
    # Only a ruling on which claim is superseded moves it.
    "no_inversions": "tracker logic conflicts {id} --apply",
    "duplicates_answered": "tracker duplicates  # then merge or park",
    "fields_present": "tracker enrich {id} --target 0",
    "values_backed": "tracker ingest reread --cached-only --limit 50",
    "basics_defined": "tracker enrich {id} --basics",
    "fields_published": "tracker point '<name>' --url <page>  # a page stating it fills it",
    "warnings_settled": "tracker logic resolve --project {id}",
    "blocks_settled": "tracker blocks {id}",
    "risks_confirmed": "tracker risks confirm --project {id}",
    "vintage_current": "tracker ingest reread --cached-only --limit 50",
    "twins_judged": "tracker duplicates resolve --limit 40",
}


#: What each condition means in a phrase, for a reader who has not read this file.
#:
#: Beside `REMEDIES` and for the same reason it gives: a scorecard naming a failure
#: an operator cannot act on is a complaint. A bare key like `vintage_current` is
#: the same problem one step earlier — it names the failure in this module's
#: vocabulary rather than in the reader's. Every phrase says what is *wrong*, not
#: what the condition tests, so it reads correctly in a list of things to fix.
CONDITION_LABELS: Final[dict[str, str]] = {
    "has_source": "no citation at all",
    "no_silent_defect": "a value presented as fact with no sentence behind it",
    "no_errors": "a contradiction the row fails on",
    "audit_clear": "a figure that cannot be true",
    "no_inversions": "a value crawl order chose over a newer article",
    "duplicates_answered": "a possible duplicate nobody has ruled on",
    "fields_present": "tracked fields still empty",
    "values_backed": "a stored value with no quote",
    "basics_defined": "a field that defines the project is empty or unsourced",
    "fields_published": "a tracked field searched for twice and still empty",
    "warnings_settled": "an open logic warning",
    "blocks_settled": "tranches that may be one thing counted twice",
    "risks_confirmed": "an obstacle with no usable quote",
    "twins_judged": "a candidate twin in the same county nobody has judged yet",
    "vintage_current": "last read by a superseded prompt",
}


@dataclass(frozen=True)
class Condition:
    """One question about one row, and the answer with its reason."""

    key: str
    ok: bool
    detail: str = ""

    def remedy(self, project_id: int) -> str:
        return REMEDIES.get(self.key, "").format(id=project_id)


@dataclass(frozen=True)
class CleanCard:
    """Every condition for one project, and the tier that follows from them."""

    project_id: int
    name: str
    conditions: tuple[Condition, ...] = ()

    @property
    def by_key(self) -> dict[str, Condition]:
        return {c.key: c for c in self.conditions}

    @property
    def tier(self) -> int:
        """The highest tier whose conditions — and every lower tier's — all hold.

        Returns -1 for a row failing T0, so "not even sourced" is distinguishable
        from "sourced", rather than both reading as 0.
        """
        answers = self.by_key
        reached = -1
        for level, _label, keys in TIERS:
            if not all(answers[k].ok for k in keys if k in answers):
                return reached
            reached = level
        return reached

    @property
    def label(self) -> str:
        for level, name, _keys in TIERS:
            if level == self.tier:
                return name
        return "UNSOURCED"

    @property
    def failed(self) -> tuple[Condition, ...]:
        return tuple(c for c in self.conditions if not c.ok)

    @property
    def blocking(self) -> tuple[Condition, ...]:
        """The failures at the tier immediately above this row — what to fix next.

        A row at T0 with eight failures does not need eight commands; it needs the
        three that reach T1. Ordering the work is most of what makes a 1,171-row
        campaign tractable.
        """
        answers = self.by_key
        for level, _label, keys in TIERS:
            if level <= self.tier:
                continue
            bad = tuple(answers[k] for k in keys if k in answers and not answers[k].ok)
            if bad:
                return bad
        return ()

    def as_json(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "name": self.name,
            "tier": self.tier,
            "label": self.label,
            "conditions": {c.key: {"ok": c.ok, "detail": c.detail} for c in self.conditions},
        }


@dataclass(frozen=True)
class Sweep:
    """Every row's card, plus the histogram a scorecard prints."""

    cards: tuple[CleanCard, ...] = ()
    #: condition key -> how many rows fail it.
    failures: dict[str, int] = dc_field(default_factory=dict)
    #: tier -> how many rows sit there.
    histogram: dict[int, int] = dc_field(default_factory=dict)

    def at_or_above(self, tier: int) -> int:
        return sum(1 for c in self.cards if c.tier >= tier)

    def as_json(self) -> dict[str, Any]:
        return {
            "projects": len(self.cards),
            "histogram": {str(k): v for k, v in sorted(self.histogram.items())},
            "failures": dict(sorted(self.failures.items())),
            "at_or_above": {str(t): self.at_or_above(t) for t, _n, _k in TIERS},
        }


def attention(sweep: Sweep, *, limit: int | None = None) -> list[dict[str, Any]]:
    """What is keeping rows out of the next tier, worst first.

    One entry per failing condition: how many projects fail it, the phrase that
    says what is wrong, the tier it gates, and the command that answers it.

    Here rather than in the console for the reason `docs/architecture.md` gives —
    the console makes no judgements of its own — and here rather than in
    `webui/dataset.py` because the CLI wants the same list.
    """
    tier_of = {key: (level, label) for level, label, keys in TIERS for key in keys}
    out = [
        {
            "condition": key,
            "label": CONDITION_LABELS.get(key, key),
            "projects": count,
            "tier": tier_of.get(key, (None, ""))[0],
            "tier_name": tier_of.get(key, (None, ""))[1],
            # `{id}` becomes `<id>` rather than being left as-is. The count spans
            # projects, so there is no single id to interpolate — but printing the
            # raw template reads as a bug that failed to substitute, where `<id>`
            # reads as the placeholder it is. `CleanCard.remedy` fills a real one
            # in per row, which is where an id exists.
            "remedy": REMEDIES.get(key, "").replace("{id}", "<id>"),
        }
        for key, count in sweep.failures.items()
        if count
    ]
    out.sort(key=lambda item: (-item["projects"], item["condition"]))
    return out[:limit] if limit else out


def _current_stamp() -> str:
    from tracker.prompts import load_prompt

    return load_prompt("extract-v1").stamp


@dataclass
class _Shared:
    """Whole-database answers, computed once and reused for every card.

    Four of the conditions are only answerable across rows — a duplicate and a
    candidate twin are statements about a pair, and `blockcheck.scan` and
    `recency_inversions` both query. Computing them per card would turn a 4.5-second
    sweep into 1,171 of them.
    """

    defects: set[int] = dc_field(default_factory=set)
    inversions: set[int] = dc_field(default_factory=set)
    block_groups: dict[int, list[str]] = dc_field(default_factory=dict)
    suspected: set[int] = dc_field(default_factory=set)
    #: Rows in a pair raised on place alone (`DuplicatePair.holds_rows_out` False):
    #: an open question, not a possible lie in a total, so it is asked at T3.
    asked: set[int] = dc_field(default_factory=set)
    stamp: str = ""
    #: Pages cited under an earlier prompt that the current one has read since, or that
    #: no edit since concerns (`ingest_url.read_by`).
    read_now: set[str] = dc_field(default_factory=set)


def _shared(
    session: Session, project_ids: list[int] | None = None, *, suspected: list | None = None
) -> _Shared:
    from tracker import blockcheck, capex, quality

    got = _Shared(stamp=_current_stamp())
    got.read_now = set(
        session.scalars(
            select(Source.url)
            .join(IngestUrl, IngestUrl.url == Source.url)
            .where(
                IngestUrl.read_by == got.stamp,
                Source.extractor.like("crawl:%"),
                Source.extractor.not_like(f"crawl:{got.stamp}:%"),
            )
        )
    )
    got.defects = {d.project_id for d in quality.silent_defects(session, project_ids=project_ids)}
    got.inversions = {
        i.project_id for i in quality.recency_inversions(session, project_ids=project_ids)
    }
    for group in blockcheck.scan(session, project_ids=project_ids):
        got.block_groups.setdefault(group.project_id, []).append(group.verdict)
    # Parked pairs are already excluded — `suspected_duplicates` drops them — so a
    # pair an operator has answered with "these are different" stops counting.
    #
    # A pair the county pass raised on place and a figure or a word alone holds no
    # row out of a total until it is judged, so it cannot make a total wrong, and is
    # asked as an open question at T3 instead. Counted at T1 when it shipped on
    # 2026-10-30, it took 36 rows out of complete that night for questions that had
    # simply not been asked yet.
    for pair in capex.suspected_duplicates(session) if suspected is None else suspected:
        rows = got.suspected if getattr(pair, "holds_rows_out", True) else got.asked
        rows.add(pair.a_id)
        rows.add(pair.b_id)
    return got


def basic_fillable() -> tuple[str, ...]:
    """The basic fields the agent pass is allowed to write.

    Four of the eight. `name`, `company`, `state` and `country` are outside
    `gapfill.FILLABLE_FIELDS` on purpose — identity is never overwritten once set,
    so a citation claiming it changes nothing and would only look as though it had —
    and all four are NOT NULL regardless, so there is nothing there to fill.

    Derived rather than written out, so it cannot drift from either list. Imported
    inside the function to keep `clean` free of the write path.
    """
    from tracker.gapfill import FILLABLE_FIELDS

    return tuple(f for f in BASIC_FIELDS if f in FILLABLE_FIELDS)


def basics_missing(project: Project) -> tuple[list[str], list[str]]:
    """The `basics_defined` test: (absent, never-sourced) basic fields for one row.

    One implementation, two callers — :func:`card` reports it and
    :func:`basics_worklist` orders by it. A second copy would drift, which is the
    failure this module's own docstring says it exists not to repeat.

    Two questions, because presence alone cannot be the check: five of the eight
    basic fields are NOT NULL, so asking only "is it there" would pass every row.

    A 待确认 value passes, on the same reasoning `values_backed` gives: the question
    is whether the row is honest about what stands behind a value, not whether every
    value is quoted. A *defaulted* value is different — nobody said it at all, and
    the row presents it as though somebody had.
    """
    from tracker import gaps

    missing = [s.field for s in gaps.for_project(project, fields=BASIC_FIELDS) if s.is_gap]
    # Only a NOT NULL column with a server default can be defaulted, and of those
    # only `phase` is a defect when it is — see BASIC_SOURCED_FIELDS. So this is one
    # provenance lookup per row, not eight.
    defaulted = [
        name
        for name in BASIC_FIELDS
        if name in BASIC_SOURCED_FIELDS
        and (prov := gaps.provenance(project, name)) is not None
        and prov.tier == gaps.DEFAULTED
    ]
    return missing, defaulted


def basics_worklist(session: Session, *, limit: int | None = None) -> list[int]:
    """Projects whose defining fields are absent or unsourced, fewest gaps first.

    Deliberately **not** built on :func:`scan`. `basics_defined` needs two cheap
    reads of the row; the full sweep also runs `logic`, `audit`, `quality` and the
    duplicate detector for the other ten conditions, none of which this question
    consults. Asking only what is being asked is what keeps `enrich --basics` able
    to start on the whole database without a minute of preamble.

    Fewest-first for the reason :func:`tracker.ingest.enrich.select_projects` gives:
    a bounded budget is judged on how many rows clear the bar, and taking a row from
    one gap to none is cheaper than taking one from five.
    """
    ranked: list[tuple[int, int]] = []
    for project in session.scalars(select(Project)).all():
        missing, defaulted = basics_missing(project)
        if missing or defaulted:
            ranked.append((len(missing) + len(defaulted), project.id))
    ranked.sort()
    ids = [project_id for _count, project_id in ranked]
    return ids[:limit] if limit else ids


def card(session: Session, project: Project, *, shared: _Shared | None = None) -> CleanCard:
    """Every condition for one row. Free, read-only, no LLM, no network."""
    from tracker import audit, gaps, logic, quality
    from tracker.upsert import agent_finds, any_claim

    got = shared if shared is not None else _shared(session, [project.id])
    checks: list[Condition] = []

    def add(key: str, ok: bool, detail: str = "") -> None:
        # `detail` describes the FAILURE, so a passing condition carries none.
        # Printing "a value is stored with no sentence behind it" beside a PASS
        # reads as the opposite of what it says.
        checks.append(Condition(key, ok, "" if ok else detail))

    # --- T0: is there anything here, and does it contradict itself? -------------
    # A `derived:` row cites a real checkable document but is not testimony about
    # the project — the Census confirms a county, it says nothing about a campus.
    # `confidence.compute` already refuses to let one corroborate; so does this.
    real = [s for s in project.sources if not (s.extractor or "").startswith("derived:")]
    add("has_source", bool(real), "nothing cites this row but reference data")

    add(
        "no_silent_defect",
        project.id not in got.defects,
        "a value is stored as established with no sentence recorded for it",
    )

    findings = logic.check_rules(project)
    settled = audit.settled_codes(project)
    errors = [f for f in findings if f.severity == logic.ERROR and f.code not in settled]
    add("no_errors", not errors, ", ".join(sorted({f.code for f in errors})))

    # --- T1: is anything in a total a lie? --------------------------------------
    open_audit = [f for f in audit.check_project(project) if f.code not in settled]
    add("audit_clear", not open_audit, ", ".join(sorted({f.code for f in open_audit})))

    add(
        "no_inversions",
        project.id not in got.inversions,
        "a value was decided by crawl order against publication order",
    )
    add(
        "duplicates_answered",
        project.id not in got.suspected,
        "another row may be the same campus; merge it or park the pair",
    )

    # --- T2: are the fields a reader acts on there, and backed? -----------------
    #
    # NOT_APPLICABLE counts as satisfied. `mw_built` on an announced project is
    # correctly null, and treating 12-of-12 as the bar reported 1,101 of 1,171 rows
    # as broken — a target nothing could reach, which is a target nobody uses.
    #
    # A field searched twice with nothing published counts as answered
    # (`gaps.unpublished`); it reopens once its wait is over and the row holds a citation
    # published since the last search, and `fields_published` below keeps it visible.
    gapped = sorted(gaps.t2_gaps(project))
    add("fields_present", not gapped, f"missing {', '.join(gapped)}" if gapped else "")

    # A 待确认 value is acceptable here and a silent one is not: the tier asks
    # whether the row is honest about what stands behind each value, not whether
    # every value is quoted. Demanding the latter would fail rows for correctly
    # reporting that a figure is unconfirmed.
    unbacked = [
        b.field
        for b in quality.value_bases(session, project_ids=[project.id])
        if b.bucket == quality.SILENT_DEFECT
    ]
    add("values_backed", not unbacked, f"unbacked: {', '.join(unbacked)}" if unbacked else "")

    # --- T3: has every open question been answered? -----------------------------
    warnings = [f for f in findings if f.severity == logic.WARNING and f.code not in settled]
    add("warnings_settled", not warnings, ", ".join(sorted({f.code for f in warnings})))

    groups = got.block_groups.get(project.id, [])
    add(
        "blocks_settled",
        not groups,
        f"{len(groups)} block group(s) unresolved: {', '.join(sorted(set(groups)))}",
    )

    unconfirmed = [r for r in project.risks if r.unconfirmed and r.status == "open"]
    add("risks_confirmed", not unconfirmed, f"{len(unconfirmed)} obstacle(s) with no usable quote")

    # A page counts as read by the current prompt when it was, or when no edit since the
    # version that read it is about anything the page says (`ingest.vintage.settle`):
    # `ingest_url.read_by` says both, and the re-read goes by it too.
    stale = sorted(
        {
            quality.vintage(s.extractor)
            for s in project.sources
            if (s.extractor or "").startswith("crawl:")
            and quality.vintage(s.extractor) != got.stamp
            and s.url not in got.read_now
        }
    )
    add("vintage_current", not stale, f"read by {', '.join(stale)}" if stale else "")

    add(
        "twins_judged",
        project.id not in got.asked,
        "another row in the same county states the same figure or a distinctive name word; "
        "the nightly duplicate agent will judge the pair",
    )

    # --- reported, but NOT a tier condition -------------------------------------
    #
    # `capex.suspected_duplicates` set this precedent and gave the reason: adding a
    # condition to `TIERS` "would move every row's tier in a single commit and bury
    # the signal it exists to raise". A number that jumps because the ruler changed
    # is a number nobody can act on, and this one is meant to be acted on.
    #
    # `CleanCard.tier` and `.blocking` both iterate `TIERS` and guard with
    # `if k in answers`, so a condition that is on the card but not in `TIERS`
    # reaches `Sweep.failures`, `attention()` and the JSONL snapshot while moving
    # nobody's tier. That is exactly the reporting this wants.
    #
    missing, defaulted = basics_missing(project)
    detail = "; ".join(
        part
        for part in (
            f"missing {', '.join(missing)}" if missing else "",
            f"never sourced: {', '.join(defaulted)}" if defaulted else "",
        )
        if part
    )
    add("basics_defined", not (missing or defaulted), detail)

    # The other side of T2's `fields_present`: the fields it counts as answered
    # because two searches set nothing. Reported, not a tier condition, for the
    # reason above — so a row at T2 still says which of its facts are unknown, which
    # has a figure the search agent found and may not set, and for which something was
    # published and then set aside.
    searched_out: dict[str, list[str]] = {}
    for name in sorted(gaps.unpublished(project)):
        came_to = (
            "found, not confirmed"
            if agent_finds(project, name)
            else "published and set aside"
            if any_claim(project, name)
            else "nothing published"
        )
        searched_out.setdefault(came_to, []).append(name)
    add(
        "fields_published",
        not searched_out,
        "; ".join(
            f"{came_to}: {', '.join(names)}" for came_to, names in sorted(searched_out.items())
        ),
    )

    return CleanCard(project_id=project.id, name=project.name, conditions=tuple(checks))


def scan(
    session: Session,
    *,
    project_ids: list[int] | None = None,
    suspected: list | None = None,
    rows: Sequence[Project] | None = None,
) -> Sweep:
    """Every row's card. About 9 seconds over the 1,467 rows of 2026-11-22.

    `suspected` is `capex.suspected_duplicates(session)` when the caller already has
    it — the nightly counts need the pairs themselves too, and they are the same
    pairs whoever asks for them in one read-only session. `rows` likewise: every row
    already loaded with `models.preload_options`, which a second load would fetch
    again, collection by collection — nineteen queries and a second.
    """
    from tracker import sweep as sweep_mod

    query = select(Project)
    if project_ids:
        query = query.where(Project.id.in_(project_ids))
    # Loaded once with every collection a card or a shared pass reads, and held for
    # the whole sweep. The session keeps rows only weakly, so each pass below —
    # silent defects, inversions, tranche groups, duplicates, then the cards — used
    # to load every row afresh and lazy-load its collections again: 16,000 queries
    # for one sweep. A read-only sweep sees the same rows either way; this only
    # stops it reading them five times. For the same reason each row's claim map
    # is worked out once for the sweep rather than once per pass (`tracker.sweep`).
    projects = (
        list(rows)
        if rows is not None and not project_ids
        else session.scalars(query.options(*preload_options())).all()
    )
    with sweep_mod.memo():
        got = _shared(session, project_ids, suspected=suspected)

        cards: list[CleanCard] = []
        failures: collections.Counter[str] = collections.Counter()
        histogram: collections.Counter[int] = collections.Counter()
        for project in projects:
            one = card(session, project, shared=got)
            cards.append(one)
            histogram[one.tier] += 1
            for bad in one.failed:
                failures[bad.key] += 1

    return Sweep(cards=tuple(cards), failures=dict(failures), histogram=dict(histogram))


def worklist(sweep: Sweep, *, tier: int, limit: int | None = None) -> list[CleanCard]:
    """Rows short of `tier`, closest first.

    Closest-first for the reason `enrich.select_projects` gives: the run is judged
    on how many rows clear the bar, and taking a row from one failure to none is
    cheaper than taking one from eight. Ties break on capacity-free grounds — id —
    so a resumed run continues rather than reshuffling.
    """
    short = [c for c in sweep.cards if c.tier < tier]
    short.sort(key=lambda c: (len(c.blocking), -c.tier, c.project_id))
    return short[:limit] if limit else short


__all__ = [
    "BASIC_FIELDS",
    "BASIC_SOURCED_FIELDS",
    "CONDITION_LABELS",
    "REMEDIES",
    "TIERS",
    "CleanCard",
    "Condition",
    "Sweep",
    "attention",
    "basics_missing",
    "basics_worklist",
    "card",
    "scan",
    "worklist",
]
