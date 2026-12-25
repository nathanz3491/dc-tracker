"""Contradictions inside a project row, and which side of one should win.

Every other check in this project asks "is this value supported?". This one asks a
different question: **do the supported values agree with each other?** A row can be
entirely well-cited and still be impossible — `phase = operational` on a campus
whose construction track has not reached a single milestone is either the wrong
phase or a missing milestone, and both citations behind it can be perfectly good.

Three layers, in order of what they cost.

**1. Rules.** Deterministic contradictions computable from the row, its milestones
and its obstacles. These need no model and must not have one: paying an LLM to
notice that `mw_built > mw_planned` is paying for arithmetic, and a rule states its
reasoning in a way anybody can check.

**2. Collisions.** Two sources claiming different values for one field. The winner
is *not* decided here and is not decided by a model — `upsert.resolve_field` is
asked, because that is the function the write path used, and this layer reports the
answer with the reason.

That reason is **not always "the better source won"**, and assuming it was is the
mistake this module was built on. Each field has a declared policy: built capacity
takes the largest figure because energised megawatts only go up, `first_announced`
the earliest because that is what "first" means, `phase` the furthest along unless
a source says it stopped and nothing newer shows it moving again, and the identity
fields are never overwritten once set.
Only the remainder are settled by credibility and then recency. Re-deriving the
winner as though credibility always decided it reported 73 of 221 live rows as
having drifted from their sources; none of them had. A tool that invents 73 faults
is worse than one that finds none.

**3. Judgement.** Contradictions a rule cannot express — a blocker that describes a
resolved problem, a customer that is plainly the builder. That needs reading, so it
is the only layer that costs money, it is opt-in, and everything it returns is
tagged as a model's opinion. It is *not* allowed to pick a collision winner: which
of two cited numbers is right is a question about sources, and sources have weights
and dates precisely so that nobody has to guess.

Nothing here writes. A contradiction is a question for a person — `tracker review`
is where answers go, and `tracker merge` is where duplicate rows go. The one thing
this does that looks like a fix is telling you when a stored value no longer matches
what its own sources support, which `upsert.recompute_from_sources` resolves.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from tracker import delays
from tracker.dedup import looks_like_county
from tracker.models import Project, preload_options, utcnow
from tracker.normalize import is_blank
from tracker.tracks import IMPLIED_BY, RISK_TRACK, TRACK_MILESTONES, standing
from tracker.vocab import (
    BLOCK_LIVE,
    BLOCK_TERMINAL,
    OPEN_RISK_STATUS,
    PHASE_TERMINAL,
    TRACKED_FIELDS,
)

log = logging.getLogger(__name__)

#: A contradiction that cannot be explained away: the two values cannot both be
#: true of the same project at the same time.
ERROR: Final = "error"
#: Probably wrong, legitimately possible. A speculative build really can be under
#: construction with no customer; a plan really can be revised.
WARNING: Final = "warning"

#: Phases that assert the building exists and is running.
_LIVE_PHASES: Final[frozenset[str]] = frozenset({"operational"})
#: Phases that assert physical work has started.
_BUILDING_PHASES: Final[frozenset[str]] = frozenset({"construction", "operational"})

#: Event types that are milestones on a track. `delayed` and `expanded` are news
#: about a project rather than a rung on a ladder, and a future-dated `delayed` is
#: exactly what a slipped date looks like — flagging it would be wrong.
_MILESTONE_TYPES: Final[frozenset[str]] = frozenset(
    m for ladder in TRACK_MILESTONES.values() for m in ladder
)


@dataclass(frozen=True)
class Finding:
    """One contradiction, stated so a reader can check it without the code."""

    project_id: int
    code: str
    severity: str
    #: One line, naming both sides. This is what gets printed.
    summary: str
    #: The fields involved, for filtering and for the UI to highlight.
    fields: tuple[str, ...] = ()
    #: Where the reader should look, when there is a better answer than "both".
    remedy: str = ""
    #: True when a model produced it rather than a rule. Never presented as fact.
    inferred: bool = False
    #: What, specifically, this finding is about — `risk:water`, `track:permits`,
    #: `event:energized:2027-06-01`. Tokens, not prose.
    #:
    #: Added because the triage prompt was blind without it. A finding about an
    #: open `grid_capacity` obstacle on a finished power track declares
    #: `fields=("blocker",)`, so the evidence assembled for the model was one
    #: quote behind the derived `blocker` string — a sentence about something
    #: else entirely. The model read it and correctly answered "the provided
    #: quote addresses grid service approval, not the turbines", which looked
    #: like a stubborn model and was a prompt with the wrong page open. These
    #: tokens are what `_triage_context` uses to put the *right* evidence in
    #: front of it: the obstacle's own quote, and the milestone that is supposed
    #: to contradict it.
    subjects: tuple[str, ...] = ()

    def as_json(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "code": self.code,
            "severity": self.severity,
            "summary": self.summary,
            "fields": list(self.fields),
            "remedy": self.remedy,
            "inferred": self.inferred,
            "subjects": list(self.subjects),
        }

    @property
    def identity(self) -> tuple[Any, ...]:
        """What makes two findings the same finding.

        Duplicate `risk` rows produce duplicate findings — one campus had the
        same `community_opposition` obstacle stored twice under different
        `first_seen` dates, so `tracker logic resolve --llm` offered the identical
        question four times and the first answer had already closed all of them.
        Deduplicating on the sentence is enough: two findings that say the same
        thing about the same row are one question.
        """
        return (self.project_id, self.code, self.summary)


@dataclass(frozen=True)
class Collision:
    """One field, two sources, two different values, and who wins."""

    project_id: int
    field: str
    winner: Any
    loser: Any
    winner_url: str
    loser_url: str
    winner_type: str
    loser_type: str
    winner_weight: int
    loser_weight: int
    winner_fetched: dt.datetime | None
    loser_fetched: dt.datetime | None
    #: Which rule decided it: "confirmed", "whole site", "first-hand", "credibility",
    #: "recency", "tiebreak", "largest", "earliest", "furthest along", "terminal",
    #: "restarted" or "first seen".
    decided_by: str
    #: The field's declared merge policy, named so the reason is checkable.
    policy: str = "prefer_weight"
    #: True when the value on the project row is not the winner — meaning the row
    #: has drifted from its own sources and a recompute would move it.
    stored_disagrees: bool = False
    stored: Any = None

    @property
    def why(self) -> str:
        """The reason in the reader's terms, and it is not always credibility.

        Only fields on the `prefer_weight` policy are settled by how good the
        source is and how recent it is. Built capacity takes the largest figure
        because energised megawatts only go up; the first-announced date takes the
        earliest because that is what "first" means; the phase takes the furthest
        along unless somebody says it stopped. Reporting all of them as "the better
        source won" would be a plausible sentence and the wrong one.
        """
        return why_decided(
            self.decided_by,
            winner_type=self.winner_type,
            winner_weight=self.winner_weight,
            loser_type=self.loser_type,
            loser_weight=self.loser_weight,
            winner_fetched=self.winner_fetched,
            loser_fetched=self.loser_fetched,
        )

    def as_json(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "field": self.field,
            "winner": self.winner,
            "loser": self.loser,
            "winner_url": self.winner_url,
            "loser_url": self.loser_url,
            "decided_by": self.decided_by,
            "why": self.why,
            "stored_disagrees": self.stored_disagrees,
            "stored": self.stored,
        }


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    collisions: list[Collision] = field(default_factory=list)
    #: Projects examined, so a count of findings has a denominator.
    projects: int = 0
    #: Projects sent to a model, when the judgement layer ran.
    examined: int = 0
    #: Projects whose evidence was audited, when that layer ran.
    audited: int = 0
    #: Of those, the ones whose reply could not be used — reason -> count. Paid
    #: for and thrown away, so it belongs in the summary and not only in the log.
    unreadable: dict[str, int] = field(default_factory=dict)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == ERROR]

    def as_rows(self) -> list[tuple[str, int]]:
        return [
            ("projects checked", self.projects),
            ("contradictions", len(self.findings)),
            ("  of which impossible", len(self.errors)),
            ("source collisions", len(self.collisions)),
            ("  row disagrees with sources", sum(1 for c in self.collisions if c.stored_disagrees)),
            ("read by a model", self.examined),
            ("evidence audited", self.audited),
            *[(f"  unreadable ({reason})", n) for reason, n in sorted(self.unreadable.items())],
        ]


def _day(when: dt.datetime | None) -> str:
    return str(when)[:10] if when else "undated"


# --- Layer 1: rules -----------------------------------------------------------


def _reached(state) -> set[str]:
    return set(state.reached)


def _reported_after_finish(
    risk: Any,
    events: list[Any],
    track: str,
    *,
    today: dt.date,
    sources_by_id: dict[int, Any] | None = None,
) -> bool:
    """Whether an obstacle was first reported after its track had already finished.

    Such an obstacle is not a contradiction and is not stale. It is about something
    the finished milestone does not answer: the expansion, the next phase, the
    turbines behind the power that is already on. Colossus reads `energized` from
    2024 and carries a 2026 lawsuit over those turbines; Stargate Abilene is
    energised and carries a 2026 report of grid delays capping it at 1.2 GW. Both
    were flagged as obstacles "on a finished track", and the free repair would have
    closed both, taking them out of every exposure figure.

    When the obstacle was reported comes from its own `first_seen`, else the
    publication date of the article that reported it, else the day it was
    discovered. That last one is later than the truth, which errs towards keeping
    an obstacle open. With no dated milestone to compare against, the old reading
    stands.
    """
    final = TRACK_MILESTONES[track][-1]
    # The track finished no later than the first dated milestone that *implies* its
    # last one: a campus energised in January 2024 had its permit by then, whether
    # or not an approval was ever reported.
    implying = {final} | {m for m, implied in IMPLIED_BY.items() if final in implied}
    dated = [
        e.event_date
        for e in events
        if e.event_type in implying and isinstance(e.event_date, dt.date) and e.event_date <= today
    ]
    if not dated:
        return False
    reported = getattr(risk, "first_seen", None)
    if reported is None:
        source = (sources_by_id or {}).get(getattr(risk, "source_id", None))
        published = getattr(source, "published_at", None) if source is not None else None
        reported = published or getattr(risk, "created_at", None)
    if isinstance(reported, dt.datetime):
        reported = reported.date()
    return isinstance(reported, dt.date) and reported > min(dated)


def _nested_blocks(blocks: list[Any], nested: Any = None) -> list[tuple[str, str]]:
    """Pairs where one block's label is contained in another's. `(inner, outer)`.

    A pair the campus's tranche structure already relates (`blocks.structure`) — one
    part of the other, one the same as the other, either set aside — is answered and
    not reported again.

    Measured on Riot Rockdale, which came back as "AMD Lease" 25 MW, "AMD Lease
    Initial Deployment" 25 MW and "AMD Lease Expansion" 25 MW — one lease described
    at three grains. `block_key` correctly says those are three different strings;
    what it cannot know is that summing them counts the same megawatts three times.

    Deliberately a *report*, not a merge. Sometimes "Phase 1" and "Phase 1
    Remainder" really are the whole and a part; sometimes they are two tranches an
    operator named badly. Only a person can say which, and folding them silently is
    the failure mode `dedup.py` argues against at project grain.
    """
    # Compared as sets of segments rather than as prefixes, because the extra words
    # can arrive anywhere: "AMD Lease Expansion" appends, "Initial AMD Capacity"
    # prepends. Two distinct keys with *identical* segment sets would differ only in
    # order, which `block_key` builds deterministically, so the strict-subset test
    # below cannot be loosened by any input this codebase can produce.
    keyed = [(b.block_key, set(b.block_key.split("."))) for b in blocks]

    def related(inner: str, outer: str) -> bool:
        if nested is None:
            return False
        if any(
            (link := nested.link(k)) is not None
            and link.relation in ("same_as", "superseded", "elsewhere")
            for k in (inner, outer)
        ):
            return True
        seen, key = set(), inner
        while key is not None and key not in seen:
            seen.add(key)
            key = nested.parent(key)
            if key == nested.canonical(outer):
                return True
        return False

    out: list[tuple[str, str]] = []
    for inner, inner_parts in keyed:
        for outer, outer_parts in keyed:
            if inner == outer:
                continue
            # Strict superset: every segment of the outer key appears in the inner
            # one, so the inner names the outer plus something more.
            if outer_parts < inner_parts and not related(inner, outer):
                out.append((inner, outer))
    return sorted(set(out))


#: Scalars checked against the evidence beneath them. Money and megawatts only:
#: these are the fields that feed `tracker capex` and the national totals, so a
#: stored figure nothing supports is a figure that misstates a rollup.
_EVIDENCE_BACKED_FIELDS: Final[tuple[str, ...]] = ("mw_built", "mw_planned", "investment_usd")

_UNITS: Final[dict[str, str]] = {
    "mw_built": "MW built",
    "mw_planned": "MW planned",
    "investment_usd": "USD invested",
}


def _check_stored_against_evidence(project: Project) -> list[Finding]:
    """Stored scalars that the row's own citations cannot account for.

    `check_collisions` already asks a version of this — `stored_disagrees` means
    the row drifted from its sources — but only *inside a collision*, and a
    collision needs two or more claims on one field. So the cheapest shape of the
    error is invisible to it: **one claim, and the row does not match it.**

    Observed live on Stargate Abilene (#3), which read `mw_built = 1200` while the
    only `mw_built` claim on the row was a well-quoted 200. The 1.2 GW quotes had
    been re-extracted as `mw_planned`, correctly — "committed capacity" is not
    energised capacity — but `mw_built` is policy MAX and `_resolve` counted the
    stored value among its own candidates, so **MAX could not come back down.** Once
    written, the figure outlived the claim that produced it. 1,000 MW, against HTI's
    ~0.4 GW satellite read and our own `phase-1` block of 200 MW serving.

    A recompute lowers that row now — MAX and MIN honour `ratchet`, and both write
    paths turn it off — so this rule is a detector rather than a life sentence. It
    stays necessary because a repair needs something to re-derive *from*: the shape
    above is one claim and a row that disagrees with it, which `check_collisions`
    cannot see and `logic resolve` therefore cannot fix. Two of the three fields here
    are PREFER_WEIGHT besides, which never ratcheted at all.

    Two things can legitimately support a scalar, and both are consulted:

    * the field's own claims, resolved by the same policy the write path uses; and
    * the **block rollup**, because a tranche's capacity is cited capacity whether or
      not `reconcile` writes the sum onto the campus. Ignoring it reported 28 false
      positives.

    Deliberately *not* an ERROR. Nothing here is arithmetically impossible — the
    row may be right and the extraction stale — so this is a question for a person,
    which is what WARNING means everywhere else in this module.

    **`value_without_evidence` is now the transient half.** A recompute empties a
    claim-owned figure no live claim states (`upsert.CLAIM_OWNED_FIELDS`) and records
    that it did, so this code fires only on a row whose citation went away since it
    was last re-derived — the next `backfill derive` answers it. `value_above_its_
    evidence` is unchanged: there a claim does exist, and which of the two is right
    is still a question for a person.
    """
    from tracker import blocks as blocks_mod
    from tracker.confidence import values_conflict
    from tracker.upsert import claims_by_field, resolve_field

    sources = list(getattr(project, "sources", ()) or ())
    if not sources:
        return []
    by_field = claims_by_field(sources)
    stored_blocks = list(getattr(project, "blocks", ()) or ())
    # Read through the campus's tranche tree, as `reconcile` fills from it.
    roll = (
        blocks_mod.rollup(stored_blocks, blocks_mod.structure(project)) if stored_blocks else None
    )

    out: list[Finding] = []
    for name in _EVIDENCE_BACKED_FIELDS:
        stored = getattr(project, name, None)
        if not isinstance(stored, (int, float)):
            continue
        from_claims = resolve_field(name, by_field.get(name, []), None)
        from_blocks = getattr(roll, name, None) if roll is not None else None
        supported = [v for v in (from_claims, from_blocks) if isinstance(v, (int, float))]
        unit = _UNITS[name]

        if not supported:
            out.append(
                Finding(
                    project_id=project.id,
                    code="value_without_evidence",
                    severity=WARNING,
                    summary=(
                        f"{stored:g} {unit} is stored, and no source on this row claims "
                        f"{name} at all"
                    ),
                    fields=(name,),
                    remedy=(
                        "find the citation and record it, or clear the value — it is "
                        "counted in every total that reads this field"
                    ),
                )
            )
            continue

        ceiling = max(supported)
        # `values_conflict` rather than `!=`, so rounding between a quote and a
        # stored figure is not reported as drift.
        if stored > ceiling and values_conflict(stored, ceiling):
            out.append(
                Finding(
                    project_id=project.id,
                    code="value_above_its_evidence",
                    severity=WARNING,
                    summary=(
                        f"{stored:g} {unit} is stored, but the citations support at most "
                        f"{ceiling:g}"
                    ),
                    fields=(name,),
                    remedy=(
                        "usually a figure that outlived the claim behind it; "
                        "`tracker logic resolve` re-derives it when two claims disagree, "
                        "otherwise confirm and correct in `tracker review`"
                    ),
                )
            )
    return out


def check_rules(project: Project) -> list[Finding]:
    """Every deterministic contradiction on one row.

    Ordered roughly by how much a reader should care. Each rule names both sides,
    because "this project has a problem" is not actionable and "phase says
    operational, construction shows nothing" is.

    Worked out once per row inside a read-only sweep (`tracker.sweep`): the nightly
    counts and the row's tier card both ask.
    """
    from tracker import sweep

    return list(sweep.remembered("rules", (project,), lambda: _check_rules(project)))


def _check_rules(project: Project) -> list[Finding]:
    out: list[Finding] = []
    events = list(getattr(project, "events", ()) or ())
    risks = list(getattr(project, "risks", ()) or ())
    stand = standing(project.id, events, risks)
    by_track = {s.track: s for s in stand.tracks}
    phase = (project.phase or "").lower()
    today_ = _today()

    # --- what the blocks say, which several rules below must ask before firing ---
    #
    # Four of these rules were written when a campus was either built and serving
    # customers or not built. On a modern AI campus — part energised and serving one
    # buyer, part still going up — they fire on the ordinary shape of the thing and
    # tell an operator to "fix" data that is correct. That was 18 of 144 findings
    # outright and a share of another 45.
    #
    # So each of them now asks the blocks first. A campus that is *partly* live is
    # not contradicting itself, and saying so is the whole reason blocks exist. A
    # campus with no blocks keeps exactly today's behaviour, because the absence of
    # blocks is a gap in what has been read and not evidence of coherence.
    blocks = list(getattr(project, "blocks", ()) or ())
    live_blocks = [b for b in blocks if b.status in BLOCK_LIVE]
    pending_blocks = [b for b in blocks if b.status not in BLOCK_LIVE | set(BLOCK_TERMINAL)]
    partly_live = bool(live_blocks and pending_blocks)

    def add(
        code: str,
        severity: str,
        summary: str,
        fields: tuple[str, ...],
        remedy: str = "",
        subjects: tuple[str, ...] = (),
    ) -> None:
        out.append(
            Finding(
                project_id=project.id,
                code=code,
                severity=severity,
                summary=summary,
                fields=fields,
                remedy=remedy,
                subjects=subjects,
            )
        )

    # --- the phase against the milestones underneath it ----------------------
    #
    # Only checked on projects that have *some* milestone recorded. On a row with
    # no events at all the construction track is empty because nothing has been
    # read, not because the project contradicts itself — that is a gap, and
    # `tracker gaps` is where gaps are counted. Applying the check to those rows
    # would flag most of the database and mean nothing.
    power = by_track.get("power")
    energized = bool(power and "energized" in _reached(power))

    # Skipped when something else already proves the building exists. A running
    # campus with an `energized` milestone and no `groundbreaking` is a gap in what
    # we read, not a contradiction — and `IMPLIED_BY` deliberately does not fill
    # construction backwards from power, so the empty track is expected rather than
    # suspicious. Without this exclusion the rule fired on 82 of 221 projects,
    # most of them running sites whose groundbreaking simply never made the news.
    if events and phase in _BUILDING_PHASES and not energized and project.mw_built is None:
        construction = by_track.get("construction")
        if construction and not _reached(construction):
            add(
                "phase_without_construction",
                WARNING,
                f"phase is {phase}, but nothing says the building exists — no "
                f"construction milestone, no built capacity, no energised power, "
                f"and {len(events)} milestone(s) recorded on other tracks",
                ("phase",),
                "confirm the phase against a source, or record the missing milestone",
            )

    # A milestone dated in the future is a plan, not an achievement.
    #
    # `tracks.standing` reads only the *type* of an event, never its date, so an
    # `energized` dated next December counts as reached today and pulls the whole
    # power track with it. That is a reasonable simplification for a milestone
    # somebody reported as done; it is wrong for one a source described as
    # scheduled. Reported here rather than fixed in `tracks.py`, because changing
    # what "reached" means would move every track strip in the product and that is
    # not a decision this command gets to take on its own.
    ahead = sorted(
        {
            (e.event_type, e.event_date)
            for e in events
            if e.event_date and e.event_date > today_ and e.event_type in _MILESTONE_TYPES
        }
    )
    if ahead:
        listed = ", ".join(f"{name} on {when}" for name, when in ahead[:3])
        add(
            "milestone_in_the_future",
            WARNING,
            f"{len(ahead)} milestone(s) are dated ahead of today — {listed}",
            ("phase",),
            "these count as reached on the track strip; a scheduled date belongs in "
            "expected_online, not in a milestone",
            subjects=tuple(f"event:{name}:{when}" for name, when in ahead),
        )

    # A delay derived on a campus that is running. `upsert._record_slippage` writes a
    # sourceless `delayed` milestone whenever the stored forecast moves later; on an
    # operating campus that is a forecast changing hands, not lateness — 54 of the
    # 113 derived delays by 2026-10-19 sat on operating rows, Council Bluffs among
    # them at "+1827 days". The writer no longer does this; these are the ones from
    # before it learned.
    derived_delays = sorted(
        {
            e.event_date
            for e in events
            if e.event_type == "delayed" and getattr(e, "source_id", None) is None and e.event_date
        }
    )
    if phase in _LIVE_PHASES and derived_delays:
        add(
            "delay_on_an_operating_campus",
            WARNING,
            f"{len(derived_delays)} derived delay(s) recorded although the campus is operating",
            ("expected_online",),
            "an operating campus is not late; the delay was derived from two sources "
            "disagreeing about a forecast, and no source reported it",
            subjects=tuple(f"event:delayed:{when}" for when in derived_delays),
        )

    # A derived delay that only narrowed the date. The writer recorded one whenever
    # the stored date moved later, even inside the period the old date promised:
    # Microsoft SAT82 (#1533), due June 2028 and not yet built, read "delayed" on
    # 2026-10-28 because "2028" had become "June 2028". It no longer does
    # (`upsert._record_slippage`); these are the ones it left.
    restated = sorted({e.event_date for e in events if delays.restates(e) and e.event_date})
    if restated and phase not in _LIVE_PHASES:
        add(
            "restatement_recorded_as_delay",
            WARNING,
            f"{len(restated)} derived delay(s) only narrow the online date inside the "
            "period it already promised",
            ("expected_online",),
            "a date restated more precisely is not late; remove the derived delay",
            subjects=tuple(f"event:delayed:{when}" for when in restated),
        )

    if phase in _LIVE_PHASES and project.mw_built is None and project.mw_planned:
        if live_blocks:
            # Not a contradiction. Something *does* say part of it is running — the
            # block says so — and `mw_built` is empty because that block's capacity
            # arrived without a quote naming it, which `rollup` refuses to sum. The
            # remedy is a citation for a known tranche, not a phase to step back.
            named = ", ".join(sorted(b.label for b in live_blocks)[:3])
            add(
                "live_block_without_cited_capacity",
                WARNING,
                f"{len(live_blocks)} block(s) are running ({named}) but none carries a "
                "capacity any quote confirms, so mw_built stays empty",
                ("mw_built",),
                "find a source that states the megawatts of that tranche",
            )
        else:
            add(
                "operational_without_built_capacity",
                WARNING,
                f"phase is operational and {project.mw_planned:g} MW is planned, but no "
                "source says any of it is built",
                ("phase", "mw_built"),
                "a live campus has energised capacity; find it or step the phase back",
            )

    # The whole plan running on a campus that has not opened. `mw_built` takes the
    # largest figure any source states, so one directory page's "IT Load 51.54 MW" made
    # Microsoft SAT82 (#1533) read as fully running on 2026-10-28 — a campus whose own
    # sources put construction in 2026 and completion in June 2028.
    #
    # Only that shape, and only when nothing else says it runs. Part of a plan running
    # under a lagging phase is the ordinary state of a campus that is running and
    # growing: on the 10-28 copy 14 of the 20 rows with running capacity and no running
    # phase, tranche or energisation were that (Microsoft Cheyenne, Goodyear, Red Oak),
    # and offering a model their running figure to strike would remove correct data.
    # Every planned megawatt running while the campus is still due, or only announced
    # or permitted, cannot be true; that is the six that were left, SAT82 among them.
    energised_by_now = any(
        e.event_type == "energized" and e.event_date and e.event_date <= today_ for e in events
    )
    due = project.expected_online
    still_due = (
        due is not None and delays.period_end(due, project.expected_online_precision) >= today_
    )
    if (
        project.mw_built
        and project.mw_planned is not None
        and project.mw_built >= project.mw_planned
        and phase not in _LIVE_PHASES
        and phase not in PHASE_TERMINAL
        and (still_due or phase in ("announced", "permitting"))
        and not live_blocks
        and not energised_by_now
    ):
        when = (
            f"it is not due online until {delays.stated(due, project.expected_online_precision)}"
            if still_due
            else f"the phase is still {phase}"
        )
        add(
            "built_without_running_evidence",
            ERROR,
            f"all {project.mw_planned:g} MW planned is recorded as running, but {when}, "
            "no tranche is running and no energisation is recorded",
            ("mw_built",),
            "read the source behind the running figure: a plan or an IT load quoted as "
            "built is ruled out; a campus that really is live wants its phase or tranche",
        )

    # The sibling gap, observed live on Fairwater (#1): `mw_built` IS set, so the
    # branch above stays silent — but every running tranche carries either no
    # capacity at all or a 待确认 one `rollup` refuses to sum. The console then
    # prints "0 MW delivering of 350 MW" directly above an energized 350, and the
    # events say the site came online in April. Nothing was wrong *inside* any one
    # of those statements; the contradiction only exists between the scalar, the
    # blocks and the events, which is precisely the kind this module exists to
    # name. The remedy is the same citation hunt as its sibling — never summing
    # the 待确认 figure to make the zero go away.
    if phase in _LIVE_PHASES and project.mw_built and live_blocks:
        from tracker.blocks import mw_is_confirmed

        if not any(b.mw is not None and mw_is_confirmed(b) for b in live_blocks):
            named = ", ".join(sorted(b.label for b in live_blocks)[:3])
            add(
                "built_capacity_uncited_in_blocks",
                WARNING,
                f"{project.mw_built:g} MW is recorded as built and {len(live_blocks)} "
                f"block(s) are running ({named}), but no running block carries a "
                "capacity any quote confirms — so the delivering total reads 0",
                ("mw_built",),
                "find a source that states the megawatts of a running tranche; the "
                "待确认 figure is deliberately never summed in its place",
            )

    # Only on an energisation that has actually happened. A future-dated one is
    # caught by `milestone_in_the_future` above, and calling it a contradiction
    # with the phase as well would report one data fault twice.
    energized_on = min(
        (e.event_date for e in events if e.event_type == "energized" and e.event_date),
        default=None,
    )
    if (
        energized_on
        and energized_on <= today_
        and phase
        and phase not in _LIVE_PHASES
        and phase not in PHASE_TERMINAL
        # A campus with one tranche energised and another still going up is
        # *correctly* described as under construction. This was every one of the 18
        # `energized_but_not_operational` findings: one enum asked to answer for a
        # campus that is two things at once.
        and not partly_live
    ):
        if blocks and not live_blocks:
            # The tranches this row has disagree with its power track. Measured on
            # SDC Quincy: one block, "Newest Phase", under construction, beside a
            # cited 2022 energisation with no tranche to hold it. Reporting that as
            # "the phase is behind the milestone" points at the wrong thing — the
            # phase is right and the blocks are incomplete, which is a crawl to do
            # rather than a value to change.
            add(
                "no_block_for_energisation",
                WARNING,
                f"power was energised on {energized_on}, but none of the "
                f"{len(blocks)} tranche(s) recorded here is running",
                ("mw_built",),
                "the energised part of this campus has no block yet; re-read a "
                "source that describes it",
            )
        else:
            add(
                "energized_but_not_operational",
                ERROR,
                f"power was energised on {energized_on} but the phase is still {phase}",
                ("phase",),
                "energised means running; the phase is behind the milestone",
            )

    # --- the numbers against each other --------------------------------------
    if (
        project.mw_built is not None
        and project.mw_planned is not None
        and project.mw_built > project.mw_planned
    ):
        add(
            "built_exceeds_planned",
            ERROR,
            f"{project.mw_built:g} MW built against {project.mw_planned:g} MW planned",
            ("mw_built", "mw_planned"),
            "either the plan was revised upward and nobody recorded it, or one "
            "figure is about a different phase of the campus",
        )

    # --- the numbers against the citations under them -------------------------
    out.extend(_check_stored_against_evidence(project))

    # --- the dates against each other ----------------------------------------
    # The whole period the online date names has to end before the announcement.
    # "2025" is stored as 2025-01-01, so comparing the stored days called Meta
    # Prometheus (online 2025, announced July 2025) impossible on 2026-11-25, and the
    # resolver cleared a correct date. The announcement is read at its stored day,
    # the earliest it can be, so a finding means no reading of the two agrees.
    if (
        project.first_announced
        and project.expected_online
        and delays.period_end(project.expected_online, project.expected_online_precision)
        < project.first_announced
    ):
        add(
            "online_before_announced",
            ERROR,
            "expected online "
            f"{delays.stated(project.expected_online, project.expected_online_precision)} "
            "is before it was first announced in "
            f"{delays.stated(project.first_announced, project.first_announced_precision)}",
            ("expected_online", "first_announced"),
            "usually a year misread from a source, or two campuses conflated",
        )

    today = _today()

    # Each tranche against its own date, read the way the console's "was due" label
    # reads it (`delays.tranche_state`): the period a date names has to be over, and
    # a tranche that is running, has an energisation date, or was paused or
    # cancelled is not late. This used to compare the stored day, so a tranche dated
    # "2026" was late on 2 January, and the page kept its own copy of the test that
    # disagreed both ways: it flagged paused and cancelled tranches, this flagged
    # ones with an energisation date.
    late_blocks = [b for b in blocks if delays.tranche_state(b, today) == delays.LATE]
    if late_blocks:
        listed = ", ".join(f"{b.label} ({b.expected_online})" for b in late_blocks[:3])
        add(
            "block_past_its_own_date",
            WARNING,
            f"{len(late_blocks)} tranche(s) are past their own online date — {listed}",
            ("expected_online",),
            "that tranche specifically slipped or is running; the campus around it "
            "may be perfectly on schedule",
        )

    # The campus against its own date: a *suspected delay*, decided by the one
    # function the console, the export and the API also read (`delays.assess`), so
    # the command line and the page cannot disagree about which campus is late.
    #
    # Asked whether or not a tranche is late too. It used to be skipped whenever one
    # was, on the reasoning that the tranche finding was the finer question — but a
    # campus whose only dated tranche slipped, with nothing running and nothing still
    # to come, is late as a campus, and the console says so. The tranche finding
    # still names which tranche.
    #
    # No day count in the sentence. A finding the agent could not settle is held
    # back on a hash of the question it was shown (`declines.fingerprint`), and a
    # sentence that changes every midnight was a new question every night.
    late = delays.suspected_delay(project, today=today)
    if late is not None:
        span = "" if late.due == late.expected_online else f" (a period ending {late.due})"
        add(
            "past_its_own_date",
            WARNING,
            f"expected online {late.expected_online}{span} and the phase is still "
            f"{phase or 'unset'}, with nothing recorded since saying it is running",
            ("expected_online", "phase"),
            "either it slipped and we missed the news, or it is running and we "
            "missed that — both are worth one crawl",
            subjects=("milestones:recent",),
        )

    # --- the blocks against themselves ----------------------------------------
    #
    # These two are this design's own instrumentation. `block_key` is asserted to be
    # an identity; if it is not, the symptom is a generic label that cannot be placed
    # or two tranches summing capacity they share. Better to report that than to let
    # a silent double-count sit inside a campus total.
    if blocks:
        from tracker import blocks as blocks_mod

        nested = blocks_mod.structure(project)
        got = blocks_mod.rollup(blocks, nested)
        if got.unplaceable:
            listed = ", ".join(got.unplaceable[:3])
            add(
                "block_label_ambiguous",
                WARNING,
                f"{len(got.unplaceable)} block(s) name a phase without saying of which "
                f"facility ({listed}), and this row holds more than one",
                ("mw_planned",),
                "name the parent facility; until then their capacity is left out of "
                "the campus total rather than guessed at",
            )

        inside = _nested_blocks(blocks, nested)
        if inside:
            listed = ", ".join(f"{inner} within {outer}" for inner, outer in inside[:3])
            add(
                "blocks_may_double_count",
                WARNING,
                f"{len(inside)} block label(s) sit inside another's ({listed}), so "
                "summing them as separate tranches may count the same megawatts twice",
                ("mw_planned", "mw_built"),
                "if one describes part of the other, merge them or record only the finer grain",
            )

    # --- terminal states that are still moving --------------------------------
    if phase in PHASE_TERMINAL:
        construction = by_track.get("construction")
        live = construction and {"equipment_install"} & _reached(construction)
        if live:
            add(
                "cancelled_but_building",
                ERROR,
                f"phase is {phase}, but equipment installation is recorded as reached",
                ("phase",),
                "a cancelled project does not install equipment; one of the two is stale",
            )

    # --- an obstacle on a track that is already finished ----------------------
    sources_by_id = {s.id: s for s in getattr(project, "sources", ()) or ()}
    for risk in risks:
        if getattr(risk, "status", OPEN_RISK_STATUS) != OPEN_RISK_STATUS:
            continue
        track = RISK_TRACK.get(risk.category)
        if not track:
            continue
        state = by_track.get(track)
        if not state:
            continue
        final = TRACK_MILESTONES[track][-1]
        if final in _reached(state) and not _reported_after_finish(
            risk, events, track, today=today_, sources_by_id=sources_by_id
        ):
            add(
                "obstacle_on_a_finished_track",
                WARNING,
                f"`{risk.category}` is still open, but the {track} track already reached `{final}`",
                ("blocker",),
                "resolve the obstacle in `tracker review`, or the milestone is wrong",
                subjects=(f"risk:{risk.category}", f"track:{track}", f"event:{final}"),
            )

    # --- placeholder values that reached storage --------------------------------
    #
    # `normalize.is_blank` turns "TBD" / "N/A" / "—" into NULL on every ingest
    # path, so a stored placeholder means a path bypassed the normalizer or the
    # token predates the list. It is an ERROR, not a warning: "TBD" is "the
    # source did not say" asserted as though it were a fact, and everything
    # downstream (coverage, confidence, capex) counts it as a populated field.
    for name in TRACKED_FIELDS:
        value = getattr(project, name, None)
        if isinstance(value, str) and value and is_blank(value):
            add(
                "placeholder_value",
                ERROR,
                f"{name} holds the placeholder {value!r} — a non-answer stored as a fact",
                (name,),
                "clear it: a null we can cite is worth more than a token that means nothing",
            )

    # --- evidence that is itself a placeholder ----------------------------------
    #
    # The per-field quote is the sentence a value stands on. A quote that is
    # empty or a placeholder means the gate verified the value against nothing —
    # the hover in the console would show "TBD" as the evidence for a number.
    for source in getattr(project, "sources", ()) or ():
        if not source.quotes:
            continue
        try:
            quotes = json.loads(source.quotes)
        except (TypeError, ValueError):
            continue
        if not isinstance(quotes, dict):
            continue
        for field_name, quote in quotes.items():
            text = str(quote or "").strip()
            if text and not is_blank(text):
                continue
            shown = "empty" if not text else repr(text)
            add(
                "placeholder_quote",
                WARNING,
                f"the quote recorded for {field_name} is {shown} — the value has no "
                "sentence behind it",
                (field_name,) if field_name in TRACKED_FIELDS else (),
                f"re-read {source.url}, or confirm the value in `tracker review`",
            )

    # A county or parish name sitting in `city`.
    #
    # `city` is FILL_ONLY and identity fields skip the evidence gate, so a wrong
    # one written at insert is permanent: no recompute, merge or re-extraction has
    # ever been able to correct it. Hyperion (#10) has carried city="Richland
    # Parish" since the day it was created. `crawl` now routes these at the
    # boundary, but that only helps rows read from here on.
    #
    # The repair is key-neutral, which is why this one gets an action:
    # `dedup.locality` already reads a county-suffixed `city` as county
    # granularity, so moving it does not move `dedup_key` and cannot fork the row.
    if project.city and looks_like_county(project.city):
        add(
            "city_holds_a_county_name",
            WARNING,
            f"city is {project.city!r}, which names a county or parish rather than a municipality",
            ("city", "county"),
            "move it to `county` — the dedup key already reads it that way, so nothing re-keys",
        )

    return out


def _today() -> dt.date:
    from tracker.models import utcnow

    return utcnow().date()


# --- Layer 2: source collisions ------------------------------------------------


def check_collisions(project: Project) -> list[Collision]:
    """Fields where two sources disagree, and who the merge policy keeps.

    The winner is asked for, never re-derived. `upsert._resolve` applies the
    declared per-field policy — and that policy is *not* "the best source wins"
    for every field, which is the trap this originally fell into. Built capacity
    takes the largest figure, `first_announced` the earliest, `phase` the furthest
    along unless a source says it stopped, and the identity fields are never
    overwritten at all. Only `prefer_weight` fields are settled by credibility and
    recency.

    Getting that wrong is not a cosmetic error. Reported against the live database
    the first version claimed 73 rows had "drifted from their sources" when they
    had done nothing of the kind — the resolution was simply a different rule than
    the one being checked against. A tool that invents 73 faults is worse than one
    that finds none.
    """
    from tracker.confidence import values_conflict
    from tracker.upsert import (
        DERIVED_FIELDS,
        FIELD_POLICY,
        Policy,
        campus_claims,
        claim_value,
        resolve_field,
        settle_capacity,
    )

    sources = list(getattr(project, "sources", ()) or ())
    if len(sources) < 2:
        return []

    # The capacity rule the write path applies after resolving: running never
    # exceeds planned. Checked against the claims alone, every row it moves would
    # read as drifted and be "repaired" straight back across it every night.
    by_field = campus_claims(project)
    settled = dict(
        zip(
            ("mw_planned", "mw_built"),
            settle_capacity(
                resolve_field("mw_planned", by_field.get("mw_planned", []), None, ratchet=False),
                resolve_field("mw_built", by_field.get("mw_built", []), None, ratchet=False),
                by_field,
            )[:2],
            strict=True,
        )
    )

    out: list[Collision] = []
    for name, claims in by_field.items():
        # `blocker` and `notes` are not merged from claims at all — the first is
        # derived from the risk rows and the second is assembled. Sources record a
        # claim for `blocker` only to keep "every populated field is supported by
        # some citation" true, and that value is written and never read. Comparing
        # the stored blocker against those claims reported two projects as having
        # drifted from their sources when neither had.
        if name in DERIVED_FIELDS or name not in TRACKED_FIELDS or len(claims) < 2:
            continue

        stored = getattr(project, name, None)
        policy = FIELD_POLICY.get(name, Policy.PREFER_WEIGHT)
        # Resolve as the write path would — and the write path does not ratchet:
        # `upsert_record` and `recompute_from_sources` both pass `ratchet=False`,
        # because each re-derives from the complete claim set. Asking with the ratchet
        # on made this check tautological on MAX, MIN and PHASE: the stored value was
        # folded in as one of its own candidates, so it always won and
        # `stored_disagrees` could never be True. Abilene's `mw_built = 1200` resolved
        # to 1200 against a lone well-quoted 200, and `resolve_drift` — the one repair
        # a machine is allowed to make — had nothing to repair.
        #
        # `stored` is still passed, because FILL_ONLY consults it as policy rather
        # than as a ratchet; dropping it reported 73 healthy rows as drifted.
        chosen = resolve_field(name, claims, stored, ratchet=False)
        if chosen is None:
            # Every claim was ruled out, so nothing is contested: the field is empty.
            continue
        winner = next((c for c in claims if _same(c.value, chosen)), claims[0])
        # Never the winner itself. For an identity field the kept value need not be
        # any claim's, the winner then falls back to the first claim, and 74 of 1,183
        # reported disagreements named one citation as both sides.
        rival = next(
            (c for c in claims if c is not winner and values_conflict(chosen, c.value)), None
        )
        if rival is None:
            continue
        # What the write path actually stores, which for `phase` is not the claims'
        # answer alone: `blocks.reconcile` raises a campus to its furthest live
        # tranche after the merge. Compared against the claims, 48 rows read as
        # drifted every night and were "repaired" straight back into the same value.
        expected = chosen
        if name in settled:
            expected = settled[name]
        if name == "phase":
            from tracker.blocks import settled_phase

            expected = settled_phase(chosen, project)

        out.append(
            Collision(
                project_id=project.id,
                field=name,
                winner=chosen,
                loser=rival.value,
                winner_url=winner.url,
                loser_url=rival.url,
                winner_type=winner.source_type,
                loser_type=rival.source_type,
                winner_weight=winner.weight,
                loser_weight=rival.weight,
                winner_fetched=winner.fetched_at,
                loser_fetched=rival.fetched_at,
                decided_by=_decided_by(policy, winner, rival, claims),
                policy=policy.value,
                # The stored value should equal what the policy chooses. When it
                # does not, the row has drifted from its own citations — a hand
                # edit, or a source added since the last write — and
                # `recompute_from_sources` is what puts it back.
                stored_disagrees=stored is not None and not _same(claim_value(stored), expected),
                stored=stored,
            )
        )
    return out


def why_decided(
    decided_by: str,
    *,
    winner_type: str = "",
    winner_weight: int = 0,
    loser_type: str = "",
    loser_weight: int = 0,
    winner_fetched: Any = None,
    loser_fetched: Any = None,
) -> str:
    """A rule name rendered in the reader's terms, and it is not always credibility.

    Only fields on the `prefer_weight` policy are settled by how good the source is
    and how recent it is. Built capacity takes the largest figure because energised
    megawatts only go up; the first-announced date takes the earliest because that
    is what "first" means; the phase takes the furthest along unless somebody says
    it stopped and nothing newer shows it moving again. Reporting all of them as
    "the better source won" would be a plausible sentence and the wrong one.

    Taken out of `Collision.why` so `upsert._conflict_notes` can say the same thing
    in the row's own notes. It used to hardcode "kept higher-weighted value" there,
    which was **false** whenever two equally-weighted sources disagreed — and that
    is the common case, because `government_doc` and `company_filing` are both
    weight 3. Hyperion's notes claimed credibility settled $10B over $50B when the
    two sources were the same weight and crawl order decided it.
    """
    if decided_by == "confirmed":
        return "the other value has no quote behind it"
    if decided_by == "whole site":
        return (
            "the other figure is one building's or one phase's, by its own sentence, "
            "and fills the campus column only when nothing describes the whole site"
        )
    if decided_by == "first-hand":
        return (
            "a first-hand report outranks a directory, wiki or digest, which only "
            "fills a field nothing first-hand states"
        )
    if decided_by == "later stage":
        return (
            "a directory gives a later stage than the first-hand reports, and another "
            "directory, megawatts reported running or the reports' age bears it out"
        )
    if decided_by == "site power":
        return (
            "the other figure is the computing load alone, by its own sentence, and this "
            "one is the whole site's power"
        )
    if decided_by == "second report":
        return (
            "the other figure is newer, but one publisher states it and such replacements are "
            "wrong more often than right; it waits until a second publisher says the same"
        )
    if decided_by == "unnamed":
        return "the other source does not say which company it is"
    if decided_by == "operator":
        return "the other name is the company that runs the campus, not who it runs it for"
    if decided_by == "left":
        return "the other tenant has left"
    if decided_by == "spelling":
        return "both are one company, and most sources spell it this way"
    if decided_by == "more publishers":
        return (
            "more publishers name this customer; a campus can have several, and the others "
            "stay listed"
        )
    if decided_by == "named first":
        return "both are named by as many publishers, and this one was reported first"
    if decided_by == "credibility":
        return f"{winner_type} (weight {winner_weight}) beats {loser_type} (weight {loser_weight})"
    if decided_by == "recency":
        # Same-day fetches print the same date twice, which reads as a typo and
        # hides the real answer: the two were crawled minutes apart and the clock
        # decided a contested figure. Say that instead — it is the case an operator
        # most needs to distrust, and Hyperion's $10B is exactly it.
        if _day(winner_fetched) == _day(loser_fetched):
            return (
                "same credibility and both read on "
                f"{_day(winner_fetched)}; settled by which was crawled last, "
                "which is arbitrary with respect to the truth"
            )
        return (
            f"same credibility; kept the newer reading "
            f"({_day(winner_fetched)} over {_day(loser_fetched)})"
        )
    if decided_by == "largest":
        return "built capacity only grows, so the largest cited figure wins"
    if decided_by == "earliest":
        return "first announced means the earliest anybody saw, whatever the source"
    if decided_by == "furthest along":
        return "the phase furthest along the progression wins"
    if decided_by == "terminal":
        return "a source saying it stopped overrides one saying it progressed"
    if decided_by == "restarted":
        return (
            "a newer, quoted first-hand report of progress outranks an older report that it stopped"
        )
    if decided_by == "first seen":
        return "identity fields are never overwritten once set; churn is worse than staleness"
    return "identical credibility and date; settled on the source URL so the result is stable"


def decision(policy, winner, rival, claims) -> tuple[str, str]:
    """The rule that settled a field, and why, from the claims themselves.

    The public pair. Every surface that reports a contested field must ask this
    rather than re-derive it: the first version of `check_collisions` re-derived the
    ordering and reported 73 rows as drifted when none had.
    """
    code = _decided_by(policy, winner, rival, claims)
    return code, why_decided(
        code,
        winner_type=winner.source_type,
        winner_weight=winner.weight,
        loser_type=rival.source_type,
        loser_weight=rival.weight,
        winner_fetched=winner.fetched_at,
        loser_fetched=rival.fetched_at,
    )


def _decided_by(policy, winner, rival, claims) -> str:
    """Name the rule that actually settled this field."""
    from tracker.dedup import customer_key, one_company
    from tracker.upsert import Policy
    from tracker.vocab import PHASE_TERMINAL

    # Before any policy: `resolve` applies the 待确认 filter first, for every policy.
    # When that is what separated these two, "largest" or "furthest along" names a
    # comparison that never happened — the rival was discarded, not out-measured.
    # Reachable on MAX and MIN only since the ratchet stopped letting the stored value
    # win by default, which is what made those two branches unconditional.
    if winner.confirmed != rival.confirmed:
        return "confirmed"
    # Next in `upsert.contenders`, and for the same reason they are named before
    # any policy: the building's figure and the directory were dropped, not
    # out-measured. `getattr` because a caller may hand in claim-shaped objects
    # built before the flags existed.
    if getattr(winner, "part", False) != getattr(rival, "part", False):
        return "whole site"
    if getattr(winner, "tertiary", False) != getattr(rival, "tertiary", False):
        return "later stage" if getattr(winner, "borne_out", False) else "first-hand"
    if getattr(winner, "yields", False) != getattr(rival, "yields", False):
        return "site power"
    if getattr(winner, "held", False) != getattr(rival, "held", False):
        return "second report"
    if policy is Policy.FILL_ONLY:
        return "first seen"
    if policy is Policy.MAX:
        return "largest"
    if policy is Policy.MIN:
        return "earliest"
    if policy is Policy.PHASE:
        if winner.value in PHASE_TERMINAL:
            return "terminal"
        if rival.value in PHASE_TERMINAL and _restarted(winner, claims):
            return "restarted"
        return "furthest along"
    # PREFER_WEIGHT: the ordering itself is the answer, so say which step of it. A
    # customer has an order of its own (`upsert._rank_customers`), and marks its claims.
    if getattr(winner, "publishers", 0) and getattr(rival, "publishers", 0):
        ours, theirs = customer_key(str(winner.value)), customer_key(str(rival.value))
        same = one_company((ours, theirs))
        if same.get(ours, ours) == same.get(theirs, theirs):
            return "spelling"
        if (aside := getattr(rival, "aside", None)) != getattr(winner, "aside", None) and aside:
            return aside
        if winner.publishers != rival.publishers:
            return "more publishers"
        if winner.weight == rival.weight:
            return "named first" if _named_before(winner, rival) else "recency"
    if winner.weight != rival.weight:
        return "credibility"
    if (winner.fetched_at or _EPOCH) != (rival.fetched_at or _EPOCH):
        return "recency"
    return "tiebreak"


def _named_before(winner, rival) -> bool:
    """Whether the customer kept is the one reported first, rather than the one still named."""
    from tracker.upsert import _published_day

    ours, theirs = _published_day(winner), _published_day(rival)
    return ours is None or theirs is None or ours <= theirs


def _restarted(winner, claims) -> bool:
    """Whether `winner` is the newer quoted progress that outranked a stop.

    Asked of the claims rather than inferred from the two values: a caller that
    hands in its strongest claim as the winner may be naming one the stop beat, and
    "newer progress won" would then explain a value the row does not hold.
    """
    from tracker.upsert import _PHASE_RANK, _moving_again, contenders
    from tracker.vocab import PHASE_TERMINAL

    try:
        live = contenders(list(claims))
        stopped = [c for c in live if c.value in PHASE_TERMINAL]
        return bool(stopped) and winner in _moving_again(live, stopped, _PHASE_RANK)
    except AttributeError:
        # Claim-shaped objects built before the claims carried quotes and dates.
        return False


_EPOCH = dt.datetime(1970, 1, 1)


def _same(a: Any, b: Any) -> bool:
    """Loose equality, for a stored column against a JSON-round-tripped claim."""
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().lower() == b.strip().lower()
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, int | float) and isinstance(b, int | float):
        return float(a) == float(b)
    return a == b


# --- The report ----------------------------------------------------------------


# --- Layer 3: judgement --------------------------------------------------------

#: Below this the model is guessing, by its own account. Same floor `infer` uses.
MIN_CONFIDENCE: Final = 0.4
#: Per project. A row with five contradictions has one problem, not five.
MAX_PER_PROJECT: Final = 3


def build_context(project: Project, found: list[Finding]) -> dict[str, str]:
    """What the model is allowed to reason from.

    Includes the quote behind each value, because a contradiction between two
    *sourced* values is a different thing from one between two guesses, and the
    model cannot tell which it is looking at otherwise. Includes what the rules
    already found, so it does not spend its attention re-deriving them.
    """
    from tracker.gaps import provenance

    def show(value: Any) -> str:
        return "unknown" if value is None else str(value)

    quotes: list[str] = []
    for name in TRACKED_FIELDS:
        if getattr(project, name, None) is None:
            continue
        prov = provenance(project, name)
        if prov is None:
            continue
        text = (prov.quote or "").strip().replace("\n", " ")
        if not text:
            continue
        exact = "quoted for this field" if prov.quote_is_exact else "from the source excerpt"
        quotes.append(f'  {name} [{prov.tier}, {exact}]: "{text[:300]}"')

    milestones = sorted(
        {(e.event_type, str(e.event_date)) for e in getattr(project, "events", ()) or ()}
    )
    risks = [
        f"  - {r.category} ({r.severity}): {r.summary}"
        for r in getattr(project, "risks", ()) or ()
        if getattr(r, "status", OPEN_RISK_STATUS) == OPEN_RISK_STATUS
    ]

    return {
        "project_id": str(project.id),
        "name": show(project.name),
        "company": show(project.company),
        "customer": show(project.customer),
        "location": f"{project.city or project.county or 'unknown'}, {project.state}",
        "state": show(project.state),
        "mw_planned": show(project.mw_planned),
        "mw_built": show(project.mw_built),
        "investment_usd": show(project.investment_usd),
        "phase": show(project.phase),
        "first_announced": show(project.first_announced),
        "expected_online": show(project.expected_online),
        "blocker": show(project.blocker),
        "quotes": "\n".join(quotes) or "  (no quotes recorded)",
        "milestones": "\n".join(f"  - {t} on {d}" for t, d in milestones) or "  (none recorded)",
        "risks": "\n".join(risks) or "  (none open)",
        "already": "\n".join(f"  - {f.code}: {f.summary}" for f in found) or "  (nothing)",
        "today": str(_today()),
    }


def parse_contradictions(project: Project, payload: dict[str, Any]) -> list[Finding]:
    """Turn a reply into findings, dropping everything that is not checkable.

    Four ways a finding is dropped, and each has cost something to learn
    elsewhere in this project: fewer than two fields (an opinion, not a
    contradiction), a field name that does not exist (the model inventing a
    column), no evidence text (unverifiable), or confidence below the floor (the
    model saying so itself).
    """
    raw = payload.get("contradictions")
    if not isinstance(raw, list):
        return []

    out: list[Finding] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        fields = tuple(
            str(f).strip() for f in (entry.get("fields") or []) if str(f).strip() in TRACKED_FIELDS
        )
        summary = str(entry.get("summary") or "").strip()
        evidence = str(entry.get("evidence") or "").strip()
        try:
            confidence = float(entry.get("confidence", 0))
        except (TypeError, ValueError):
            confidence = 0.0

        if len(set(fields)) < 2 or not summary or not evidence:
            continue
        if confidence < MIN_CONFIDENCE:
            continue

        severity = ERROR if str(entry.get("severity", "")).lower() == "error" else WARNING
        out.append(
            Finding(
                project_id=project.id,
                code="model_contradiction",
                severity=severity,
                summary=f"{summary} [confidence {confidence:.1f}]",
                fields=tuple(dict.fromkeys(fields)),
                remedy=f"evidence given: {evidence[:200]}",
                inferred=True,
            )
        )
    return out[:MAX_PER_PROJECT]


@dataclass(frozen=True)
class Read:
    """What one model call produced. A failure is not an absence of findings.

    The distinction is the whole reason this type exists. A sweep that reports
    "read by a model: 200" and shows nothing looks like two hundred clean rows,
    and is indistinguishable from two hundred calls that were paid for and threw
    their replies away. `failure` makes that visible in the summary instead of
    only in a log line nobody scrolls back to.
    """

    findings: list[Finding] = field(default_factory=list)
    #: None when the row was read. Otherwise "truncated", "unusable" or "error".
    failure: str | None = None


def examine(
    project: Project, found: list[Finding], *, extractor, prompt_name: str = "logic-v1"
) -> Read:
    """Ask a model for contradictions the rules cannot express. Costs one call.

    Never raises: one unreadable row is not a reason to abandon a sweep of two
    hundred. It is reported rather than swallowed — see :class:`Read`.
    """
    from tracker.llm import (
        LLMError,
        LLMJsonError,
        complete_json,
        parse_json_object,
        ran_out_of_room,
    )
    from tracker.prompts import load_prompt

    prompt = load_prompt(prompt_name)
    try:
        reply = complete_json(
            extractor,
            system=prompt.system,
            user=prompt.render_user(**build_context(project, found)),
        )
    except LLMError as exc:
        log.warning("logic check failed for project %s: %s", project.id, exc)
        return Read(failure="error")
    try:
        payload = parse_json_object(reply.text)
    except (LLMJsonError, ValueError) as exc:
        # Distinguish the two, because they call for opposite responses: a reply
        # that never left its reasoning was cut off by a limit, and a reply that
        # produced malformed JSON needs a look at the prompt.
        if ran_out_of_room(reply):
            log.warning(
                "logic check for project %s: every reply was cut off before its answer; "
                "this is not a finding of 'no contradictions'",
                project.id,
            )
            return Read(failure="truncated")
        log.warning("logic check for project %s returned unusable JSON: %s", project.id, exc)
        return Read(failure="unusable")
    return Read(findings=parse_contradictions(project, payload))


# --- Layer 3b: the evidence audit ------------------------------------------------
#
# `examine` asks whether the values agree with each other; this asks the prior
# question — whether each value's own evidence actually says it. The gate that
# stored a quote checked mechanically (the figure appears in the sentence); what
# survives that and still goes wrong is semantic: a programme-wide total quoted
# as one campus's money, a figure about the building next door, an aspiration
# recorded as a schedule. Reading is the only way to catch those, so this layer
# costs one call per row and is off by default.
#
# Nothing it returns is written. A confirmed mismatch is answered in `tracker
# review` by demoting the value to 待确认 — and an unconfirmed investment figure
# already stays out of the capex sums, so the audit plugs into an existing
# repair path rather than needing one of its own.

AUDIT_VERDICTS: Final[frozenset[str]] = frozenset({"unsupported", "misattributed", "hedged"})


def _evidence_lines(project: Project) -> tuple[list[str], list[str]]:
    """``(field names shown, rendered lines)``. Both empty when nothing is auditable."""
    from tracker.gaps import provenance

    names: list[str] = []
    lines: list[str] = []
    for name in TRACKED_FIELDS:
        value = getattr(project, name, None)
        if value is None:
            continue
        prov = provenance(project, name)
        if prov is None:
            continue
        text = (prov.quote or "").strip().replace("\n", " ")
        if not text:
            continue
        kind = (
            "exact quote for this field" if prov.quote_is_exact else "fallback: the source excerpt"
        )
        names.append(name)
        lines.append(f'  {name} = {value}\n    [{prov.tier}, {kind}] "{text[:400]}"')
    return names, lines


def auditable_fields(project: Project) -> list[str]:
    """Fields whose stored value carries a sentence the audit can judge."""
    names, _lines = _evidence_lines(project)
    return names


def parse_evidence_findings(
    project: Project, payload: dict[str, Any], shown: list[str]
) -> list[Finding]:
    """Findings from an audit reply, dropping everything unverifiable.

    Same discipline as `parse_contradictions`, with the two-field rule swapped
    for a shown-field rule: the audit's subject *is* one field, so a single
    field is correct here — but it must be one the model was actually shown,
    the verdict must be one of the three defined kinds, the reason must exist,
    and the confidence floor still applies.
    """
    raw = payload.get("mismatches")
    if not isinstance(raw, list):
        return []

    allowed = set(shown)
    out: list[Finding] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        field_name = str(entry.get("field") or "").strip()
        verdict = str(entry.get("verdict") or "").strip().lower()
        reason = str(entry.get("reason") or "").strip()
        try:
            confidence = float(entry.get("confidence", 0))
        except (TypeError, ValueError):
            confidence = 0.0
        if field_name not in allowed or verdict not in AUDIT_VERDICTS or not reason:
            continue
        if confidence < MIN_CONFIDENCE:
            continue
        out.append(
            Finding(
                project_id=project.id,
                code="evidence_mismatch",
                severity=WARNING,
                summary=(
                    f"{field_name}: the evidence looks {verdict} — {reason} "
                    f"[confidence {confidence:.1f}]"
                ),
                fields=(field_name,),
                remedy=(
                    "if a person confirms this, demote the value in `tracker review`; "
                    "an unconfirmed investment figure already stays out of the capex sums"
                ),
                inferred=True,
            )
        )
    return out[:MAX_PER_PROJECT]


def audit_evidence(project: Project, *, extractor, prompt_name: str = "evidence-v1") -> Read:
    """Ask a model whether each value's evidence actually states it. One call.

    Never raises, for the same reason `examine` never does: one unreadable row
    is not a reason to abandon a sweep.
    """
    from tracker.llm import (
        LLMError,
        LLMJsonError,
        complete_json,
        parse_json_object,
        ran_out_of_room,
    )
    from tracker.prompts import load_prompt

    shown, lines = _evidence_lines(project)
    if not shown:
        return Read()

    def show(value: Any) -> str:
        return "unknown" if value is None else str(value)

    prompt = load_prompt(prompt_name)
    context = {
        "project_id": str(project.id),
        "name": show(project.name),
        "company": show(project.company),
        "customer": show(project.customer),
        "location": f"{project.city or project.county or 'unknown'}, {project.state}",
        "evidence": "\n".join(lines),
        "today": str(_today()),
    }
    try:
        reply = complete_json(extractor, system=prompt.system, user=prompt.render_user(**context))
    except LLMError as exc:
        log.warning("evidence audit failed for project %s: %s", project.id, exc)
        return Read(failure="error")
    try:
        payload = parse_json_object(reply.text)
    except (LLMJsonError, ValueError) as exc:
        if ran_out_of_room(reply):
            log.warning(
                "evidence audit for project %s: every reply was cut off before its "
                "answer; this is not a clean audit",
                project.id,
            )
            return Read(failure="truncated")
        log.warning("evidence audit for project %s returned unusable JSON: %s", project.id, exc)
        return Read(failure="unusable")
    return Read(findings=parse_evidence_findings(project, payload, shown))


# --- What a person can do about one -------------------------------------------
#
# "0 of 149 findings are mechanically resolvable" is true about a *machine* and
# says nothing about a person. An operator looking at `100 MW built against 32 MW
# planned` with both quotes in front of them can settle it in two seconds; what
# they lacked was a way to record the answer without hand-editing SQLite.
#
# So each finding declares the concrete edits that answer it. Every one is a
# statement an operator is entitled to make and the model is not — which is the
# line this whole project draws, not a line between "writes" and "does not write".
#
# Each action is (key, label, apply) where `apply` returns what it changed, for
# the audit note.


@dataclass(frozen=True)
class Action:
    key: str
    label: str
    apply: Any  # (session, project, finding) -> str


def _drop_future_milestones(session: Session, project: Project, _f: Finding) -> str:
    today = _today()
    doomed = [
        e
        for e in list(project.events)
        if e.event_date and e.event_date > today and e.event_type in _MILESTONE_TYPES
    ]
    for event in doomed:
        project.events.remove(event)
        session.delete(event)
    return f"removed {len(doomed)} milestone(s) dated in the future"


def _drop_derived_delays(session: Session, project: Project, _f: Finding) -> str:
    """Remove `delayed` milestones nothing cited, from a row that is operating."""
    if (project.phase or "") not in _LIVE_PHASES:
        return "removed 0 derived delay(s): the campus is no longer recorded as operating"
    doomed = [
        e
        for e in list(project.events)
        if e.event_type == "delayed" and getattr(e, "source_id", None) is None
    ]
    for event in doomed:
        project.events.remove(event)
        session.delete(event)
    return f"removed {len(doomed)} derived delay(s) from an operating campus"


def _drop_restated_delays(session: Session, project: Project, _f: Finding) -> str:
    """Remove the derived `delayed` milestones that only narrowed the date."""
    doomed = [e for e in list(project.events) if delays.restates(e)]
    for event in doomed:
        project.events.remove(event)
        session.delete(event)
    return f"removed {len(doomed)} derived delay(s) that only restated the online date"


def _move_city_to_county(_s: Session, project: Project, _f: Finding) -> str:
    """Put a parish name where it belongs, without moving the dedup key.

    Safe precisely because `dedup.locality` already treats a county-suffixed
    `city` as county granularity — so the row's identity is unchanged and no
    lookup starts missing. `ck_project_locality` holds because the value lands in
    `county` rather than being dropped.
    """
    was = project.city
    if not project.county:
        project.county = was
    project.city = None
    return f"city {was!r} -> empty (moved to county {project.county!r})"


# The four actions below edit a scalar, and **none of them assigns one**. They used to:
# `project.mw_built = None`, `project.mw_planned = project.mw_built`. A scalar is a
# cache of the claim set — `recompute_from_sources` re-derives it on the next ingest,
# merge or `backfill derive`, and `tracker init` runs on every deploy — so each of those
# assignments was undone within a day, while the decision note written beside it went
# on saying the repair had been made. Measured on the snapshot this was fixed against:
# 20 rows whose notes recorded a repair the row no longer carried, the worst #72,
# where "mw_built 6750 -> empty" sat above a stored 6,750 MW that was 24% of every
# built megawatt in the database. `audit.py` and `triage.py` had both been rebuilt
# around superseding the claims instead; this table had not.
#
# So each action now rules out the citations that state the value and lets the merge
# policy re-derive the field from what is left — which is the only edit that survives
# a recompute, and the one the sentence `settled_codes` parses back can be checked
# against.


def _stating(project: Project, field: str, keep: Any = None) -> list[Any]:
    """Citations whose live claim about `field` passes `keep` (default: equals the row).

    A claim already ruled out is skipped, so an action never reports superseding a
    claim that was out of the merge already.
    """
    from tracker.upsert import _decided_against, claim_value

    stored = getattr(project, field, None)
    target = claim_value(stored) if stored is not None else None
    out = []
    for source in getattr(project, "sources", ()) or ():
        try:
            claims = json.loads(source.claims or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(claims, dict) or claims.get(field) is None:
            continue
        if field in _decided_against(source):
            continue
        value = claims[field]
        if keep(value) if keep is not None else _same(value, target):
            out.append(source)
    return out


def _raise_planned_to_built(session: Session, project: Project, _f: Finding) -> str:
    """The plan was revised: rule out the planned figures smaller than what is built."""
    from tracker.audit import _rule_against

    built = project.mw_built
    below = _stating(
        project,
        "mw_planned",
        keep=lambda value: isinstance(value, (int, float)) and built is not None and value < built,
    )
    return _rule_against(
        session, project, "mw_planned", below, "the plan was revised past what is built"
    )


def _clear_built(session: Session, project: Project, _f: Finding) -> str:
    from tracker.audit import _rule_against

    return _rule_against(
        session, project, "mw_built", _stating(project, "mw_built"), "the built figure is wrong"
    )


def _clear_expected_online(session: Session, project: Project, _f: Finding) -> str:
    from tracker.audit import _rule_against

    return _rule_against(
        session,
        project,
        "expected_online",
        _stating(project, "expected_online"),
        "the online date is wrong",
    )


def _clear_first_announced(session: Session, project: Project, _f: Finding) -> str:
    from tracker.audit import _rule_against

    return _rule_against(
        session,
        project,
        "first_announced",
        _stating(project, "first_announced"),
        "the announced date is wrong",
    )


def _resolve_finished_obstacles(session: Session, project: Project, _f: Finding) -> str:
    """Close the obstacles reported before their track finished — and only those.

    One reported afterwards is about something the milestone does not answer; see
    `_reported_after_finish`, which the rule that raises this finding asks too.
    """
    events = list(project.events)
    stand = standing(project.id, events, list(project.risks))
    by_track = {s.track: s for s in stand.tracks}
    sources_by_id = {s.id: s for s in project.sources}
    today = _today()
    closed = 0
    for risk in project.risks:
        if getattr(risk, "status", OPEN_RISK_STATUS) != OPEN_RISK_STATUS:
            continue
        track = RISK_TRACK.get(risk.category)
        state = by_track.get(track) if track else None
        if (
            state
            and TRACK_MILESTONES[track][-1] in set(state.reached)
            and not _reported_after_finish(
                risk, events, track, today=today, sources_by_id=sources_by_id
            )
        ):
            risk.status = "resolved"
            risk.resolved_at = _today()
            risk.closed_at = utcnow()
            closed += 1
    session.flush()
    return f"closed {closed} obstacle(s) on a finished track"


#: finding code -> what an operator can do about it. `skip` and `verify` are
#: offered everywhere and are not listed here.
#: Per-finding operator edits.
#:
#: **Three actions were removed, and the reason is the point of this table.**
#: `_set_phase_operational`, `_drop_energized` and `_built_equals_planned` all
#: "fixed" a finding by rewriting the row to match a `phase` enum that cannot
#: describe the row in the first place.
#:
#: A modern campus is several states at once: 150 MW energised and serving, 150 MW
#: under construction, 300 MW planned. Measured on the live database, 28 projects
#: are partly built, 15 are `construction` with megawatts already live, and 12 have
#: power energised while construction is mid-track. Those are not contradictions —
#: they are the ordinary shape of the thing, and the schema has no room for it.
#:
#: So the findings they hung off were largely artefacts, and the edits destroyed
#: correct information to silence them. `_drop_energized` deleted a real, cited
#: energisation milestone. `_built_equals_planned` asserted a whole campus was
#: energised because one phase was. `_set_phase_operational` marked a campus
#: finished while most of it was still being built. `tracker logic resolve --llm`
#: could apply any of them unattended.
#:
#: The findings stay — they are still worth a person's eye — but with no action
#: offered they can only be verified or skipped, which is the honest set of
#: choices until `capacity_block` lands and the rules are re-expressed per block.
#: See the plan: those rules are then either per-block or retired.
#: The codes `free_answer` settles by reading stored data — and so the codes a past
#: answer must never mark settled.
#:
#: Settling a judgement is right: a model or a person looked, and asking again costs.
#: These cost nothing, and the condition they repair comes back on its own. A new
#: article adds another open obstacle on a track that finished long ago; a re-crawl
#: brings back a milestone dated next year. The earlier `closed 3 obstacle(s)` line
#: then settled the code, the finding was filtered out before the free path could
#: see it, and the obstacle stayed open and counted in every exposure figure.
#: Measured on a production copy: 39 findings hidden that way, 36 of them open
#: obstacles on finished tracks.
FREE_CODES: Final[frozenset[str]] = frozenset(
    {
        "obstacle_on_a_finished_track",
        "milestone_in_the_future",
        "city_holds_a_county_name",
        "delay_on_an_operating_campus",
        "restatement_recorded_as_delay",
    }
)


def free_answer(project: Project, finding: Finding) -> tuple[str, str] | None:
    """The action an unattended run may apply without asking, and why.

    Sibling of `audit.free_answer`, and held to the same bar: an answer qualifies
    only when it is a **read of data already stored**, never a judgement about
    which of two sourced figures to believe. A tool that guesses at the second is
    manufacturing facts, which is the failure the whole evidence model exists to
    prevent.

    Five codes clear it, and between them they are most of the resolvable findings
    in the database — which is what makes a whole-corpus pass affordable rather
    than a model call per finding. The last two, `delay_on_an_operating_campus` and
    `restatement_recorded_as_delay`, remove milestones no source wrote: they
    overrule nobody.

    Deliberately not extended further — `built_without_running_evidence` included,
    because whether a running figure is a misread plan or a tranche nobody recorded
    is only answered by reading its source. Every other resolvable code asks which
    source to trust, and `audit.free_answer`'s own comment makes the same point
    about its three cases.
    """
    if finding.code == "obstacle_on_a_finished_track":
        # Whether a track's last milestone is reached is read off `event` rows that
        # already carry their own dates and citations. No opinion enters.
        return "r", (
            "a track whose final milestone is reached cannot still be blocked by "
            "an obstacle to reaching it — the track state is read, not judged"
        )
    if finding.code == "milestone_in_the_future":
        # A date comparison. `tracks.standing` already refuses to count these as
        # reached; this removes the rows so the two surfaces agree.
        return "d", (
            "an event dated after today has not happened yet, which is a comparison "
            "rather than an opinion about the source"
        )
    if finding.code == "delay_on_an_operating_campus":
        # A phase read and an event's provenance read: the milestone has no source,
        # so no report is being overruled, and the row says the campus runs.
        return "d", (
            "a delay no source reported, derived on a campus the row says is operating, "
            "is a forecast changing hands rather than lateness"
        )
    if finding.code == "restatement_recorded_as_delay":
        # A date comparison on a milestone no source wrote: the new date lies inside
        # the period the old one promised, so nothing was missed.
        return "d", (
            "a derived delay whose new date lies inside the period the old date already "
            "promised is the date read more precisely, not lateness"
        )
    if finding.code == "city_holds_a_county_name":
        # A string test — does the name end in County, Parish, Borough — and a
        # repair that provably cannot fork the row: `dedup.locality` already reads
        # such a value as county granularity, so `dedup_key` is unchanged. No
        # source is judged and no identity moves.
        return "m", (
            "a name ending in County or Parish is not a municipality, and moving it "
            "leaves the dedup key untouched because it was already read that way"
        )
    return None


ACTIONS: Final[dict[str, tuple[Action, ...]]] = {
    # No action: the phase and the milestone disagree because one enum is being
    # asked to describe a campus that is partly live. Neither side is wrong.
    "energized_but_not_operational": (),
    "built_exceeds_planned": (
        Action(
            "u",
            "the plan was revised — rule out the planned figures below what is built",
            _raise_planned_to_built,
        ),
        Action("c", "the built figure is wrong — rule out the claims stating it", _clear_built),
    ),
    "online_before_announced": (
        Action(
            "c", "the online date is wrong — rule out the claims stating it", _clear_expected_online
        ),
        Action(
            "a",
            "the announced date is wrong — rule out the claims stating it",
            _clear_first_announced,
        ),
    ),
    # Clearing a stale date is still honest. Declaring the campus operational
    # because one phase's date passed is not.
    "past_its_own_date": (
        Action("c", "that date is stale — rule out the claims stating it", _clear_expected_online),
    ),
    "city_holds_a_county_name": (
        Action("m", "move it to county — the dedup key does not change", _move_city_to_county),
    ),
    # No action: "no source says any of it is built" is a gap to fill, not a
    # licence to assert the whole plan is energised.
    "operational_without_built_capacity": (),
    "obstacle_on_a_finished_track": (
        Action("r", "the obstacle cleared — mark it resolved", _resolve_finished_obstacles),
    ),
    "milestone_in_the_future": (
        Action("d", "those are plans, not milestones — remove them", _drop_future_milestones),
    ),
    "delay_on_an_operating_campus": (
        Action("d", "no source reported them — remove the derived delays", _drop_derived_delays),
    ),
    "restatement_recorded_as_delay": (
        Action("d", "only the date narrowed — remove the derived delays", _drop_restated_delays),
    ),
    # Read by a model, never applied unattended: a campus can be partly live before
    # its phase or its tranches say so, and only the source shows which.
    "built_without_running_evidence": (
        Action("c", "the running figure is wrong — rule out the claims stating it", _clear_built),
    ),
    "phase_without_construction": (),  # nothing to edit; accept or skip
    # The block rules are all report-only, and stay that way. Each names something
    # only a person can settle: which facility an unplaceable tranche belongs to,
    # whether two labels describe one lease, whether a slipped tranche slipped or
    # simply went live unreported. An automatic edit here would be guessing at the
    # sub-site grain, which is the grain this whole design exists to stop guessing at.
    "block_past_its_own_date": (),
    "live_block_without_cited_capacity": (),
    # Same reasoning as its sibling above: the fix is a citation for a running
    # tranche, and no automatic edit can find one.
    "built_capacity_uncited_in_blocks": (),
    "block_label_ambiguous": (),
    "blocks_may_double_count": (),
    "no_block_for_energisation": (),
}


# --- Letting a model make the choice --------------------------------------------

#: Below this a triage answer is discarded and treated as a skip. Higher than
#: `infer`'s 0.35 on purpose: an inferred obstacle is a labelled opinion sitting
#: beside the facts, whereas a triage answer *edits* the row. The cost of being
#: wrong is not symmetrical, so neither is the bar.
TRIAGE_MIN_CONFIDENCE: Final = 0.6


@dataclass(frozen=True)
class Decision:
    """One model answer to one contradiction.

    `outcome` separates two things the first version conflated, and the confusion
    was not cosmetic: a model that *declined* is doing exactly what it was asked —
    "skip when the evidence does not clearly favour one option" is rule one of the
    prompt — while a model whose answer was *rejected* returned something unusable.
    Reporting a correct decline as "'s' is not one of the options" made a working
    model look broken in its own summary.
    """

    key: str
    confidence: float
    reason: str
    #: "applied" | "declined" (the model chose to skip) | "rejected" (unusable).
    outcome: str = "applied"
    #: Why, for anything but applied.
    note: str = ""

    @property
    def acted(self) -> bool:
        return self.outcome == "applied"


def decide(project: Project, finding: Finding, *, extractor, prompt_name: str = "triage-v1"):
    """Ask a model which of the offered fixes to apply. Costs one call.

    **Why this is allowed where `infer` bars 关键数字.** `infer` asks a model to
    produce a value from general knowledge, and a capacity or a date it invents is
    indistinguishable in the database from one somebody reported. This asks a
    different question: given two figures that are *both already in the row with
    citations behind them*, which of two hand-written edits applies. The model's
    entire output is one character from a closed set. It cannot type a number, so
    the worst it can do is pick the wrong one of two options a person wrote — a
    mistake a person could equally make, and one the audit note makes visible.

    Never returns "v". Marking a row verified means "an operator says this is
    right", it feeds `confidence`, and a model may not say it. The option is not
    offered and is rejected if volunteered.
    """
    from tracker.llm import LLMError, LLMJsonError, complete_json, parse_json_object
    from tracker.prompts import load_prompt

    actions = ACTIONS.get(finding.code, ())
    if not actions:
        return Decision("s", 0.0, "", outcome="declined", note="nothing to choose between")

    prompt = load_prompt(prompt_name)
    try:
        reply = complete_json(
            extractor,
            system=prompt.system,
            user=prompt.render_user(**_triage_context(project, finding, actions)),
        )
    except LLMError as exc:
        log.warning("triage failed for project %s: %s", project.id, exc)
        return Decision("s", 0.0, "", outcome="rejected", note=f"call failed: {exc}")

    try:
        payload = parse_json_object(reply.text)
    except (LLMJsonError, ValueError):
        return Decision("s", 0.0, "", outcome="rejected", note="unusable reply")

    key = str(payload.get("key") or "").strip().lower()[:1]
    reason = str(payload.get("reason") or "").strip()
    try:
        confidence = float(payload.get("confidence", 0))
    except (TypeError, ValueError):
        confidence = 0.0

    allowed = {a.key for a in actions}
    if key == "v":
        return Decision(
            "s", confidence, reason, outcome="rejected", note="a model may not verify a row"
        )
    # A deliberate skip is the answer rule one of the prompt asks for, not a
    # malformed reply. Checked before the membership test, which would
    # otherwise report every correct decline as an invalid option.
    if key == "s":
        return Decision(
            "s",
            confidence,
            reason,
            outcome="declined",
            note=reason or "the evidence did not clearly favour one option",
        )
    if key not in allowed:
        return Decision(
            "s", confidence, reason, outcome="rejected", note=f"{key!r} is not one of the options"
        )
    if confidence < TRIAGE_MIN_CONFIDENCE:
        return Decision(
            "s",
            confidence,
            reason,
            outcome="declined",
            note=f"confidence {confidence:.2f} is below the {TRIAGE_MIN_CONFIDENCE} floor",
        )
    if not reason:
        return Decision("s", confidence, reason, outcome="rejected", note="no reason given")
    return Decision(key, confidence, reason)


def _subject_evidence(project: Project, finding: Finding) -> list[str]:
    """The obstacles and milestones this finding is actually about, quoted.

    **This is the fix for a model that kept declining sensibly.** The old context
    showed one provenance quote per declared field, and half the rules declare
    `blocker` or `phase` — derived strings whose quote is about something else. So
    a question like "`grid_capacity` is still open but the power track is
    finished" arrived beside a sentence about a 150 MW grid service approval, and
    the model answered, correctly, that the quote did not address the question. It
    was reading the only page it had been given.

    Each subject token names a row: the obstacle with its own quote and source,
    the milestone with its date and the sentence that reported it.
    """
    lines: list[str] = []
    wanted_risks = {s.split(":", 1)[1] for s in finding.subjects if s.startswith("risk:")}
    wanted_events = {s.split(":", 1)[1] for s in finding.subjects if s.startswith("event:")}
    tracks = {s.split(":", 1)[1] for s in finding.subjects if s.startswith("track:")}
    if tracks:
        wanted_events |= {m for t in tracks for m in TRACK_MILESTONES.get(t, ())}

    sources = {s.id: s for s in getattr(project, "sources", ()) or ()}

    for risk in getattr(project, "risks", ()) or ():
        if risk.category not in wanted_risks:
            continue
        if getattr(risk, "status", OPEN_RISK_STATUS) != OPEN_RISK_STATUS:
            continue
        lines.append(f"  OBSTACLE {risk.category} ({risk.severity}), first seen {risk.first_seen}")
        lines.append(f"    what it says: {risk.summary}")
        quote = (risk.quote or "").strip().replace("\n", " ")
        if quote:
            lines.append(f'    quoted: "{quote[:280]}"')
        else:
            reason = risk.unconfirmed or "no quote recorded"
            lines.append(f"    NOT QUOTED ({reason}) — a source named it and quoted nothing")
        source = sources.get(risk.source_id)
        if source is not None:
            lines.append(f"    source: {source.url[:110]}")

    for event in sorted(
        getattr(project, "events", ()) or (), key=lambda e: (str(e.event_date), e.event_type)
    ):
        key = f"{event.event_type}:{event.event_date}"
        if event.event_type not in wanted_events and key not in wanted_events:
            continue
        lines.append(f"  MILESTONE {event.event_type} dated {event.event_date}")
        if event.description:
            lines.append(f"    reported as: {event.description[:280]}")
        source = sources.get(event.source_id)
        if source is not None:
            lines.append(f"    source: {source.url[:110]}")

    if "milestones:recent" in finding.subjects:
        recent = sorted(
            getattr(project, "events", ()) or (), key=lambda e: str(e.event_date), reverse=True
        )[:3]
        for event in recent:
            lines.append(f"  MOST RECENT MILESTONE {event.event_type} dated {event.event_date}")
            if event.description:
                lines.append(f"    reported as: {event.description[:200]}")
    return lines


def _triage_context(project: Project, finding: Finding, actions) -> dict[str, str]:
    from tracker.gaps import provenance

    def show(value: Any) -> str:
        return "unknown" if value is None else str(value)

    evidence: list[str] = []
    for name in finding.fields or ():
        value = getattr(project, name, None)
        evidence.append(f"  {name} = {show(value)}")
        prov = provenance(project, name) if value is not None else None
        quote = (prov.quote or "").strip().replace("\n", " ") if prov else ""
        if quote:
            exact = "for this field" if prov.quote_is_exact else "from the source excerpt"
            evidence.append(f'      [{prov.tier}, {exact}] "{quote[:280]}"')
    subject_lines = _subject_evidence(project, finding)
    if subject_lines:
        evidence.append("")
        evidence.append("  WHAT THIS FINDING IS ABOUT, IN THE ROW'S OWN WORDS:")
        evidence.extend(subject_lines)

    milestones = sorted(
        {(e.event_type, str(e.event_date)) for e in getattr(project, "events", ()) or ()}
    )
    risks = [
        f"  - {r.category} ({r.severity}): {r.summary}"
        for r in getattr(project, "risks", ()) or ()
        if getattr(r, "status", OPEN_RISK_STATUS) == OPEN_RISK_STATUS
    ]
    return {
        "project_id": str(project.id),
        "company": show(project.company),
        "name": show(project.name),
        "location": f"{project.city or project.county or 'unknown'}, {project.state}",
        "phase": show(project.phase),
        "mw_planned": show(project.mw_planned),
        "mw_built": show(project.mw_built),
        "investment_usd": show(project.investment_usd),
        "first_announced": show(project.first_announced),
        "expected_online": show(project.expected_online),
        "customer": show(project.customer),
        "summary": finding.summary,
        "remedy": finding.remedy,
        "evidence": "\n".join(evidence) or "  (no values recorded)",
        "milestones": "\n".join(f"  - {t} on {d}" for t, d in milestones) or "  (none)",
        "risks": "\n".join(risks) or "  (none open)",
        "options": "\n".join(f"  {a.key}  {a.label}" for a in actions),
        "today": str(_today()),
    }


def one_line(text: Any, limit: int = 400) -> str:
    """Collapse a model's prose to a single bounded line.

    `record_decision` writes one line and dedupes with `if line not in lines`, so a
    multi-line detail never matches itself on the next read and the row's notes grow
    on every re-crawl. `gatekeeper` learned that the hard way and grew a private
    copy; this is that function, living in the module whose dedupe depends on it, so
    a park reason and a decision note cannot disagree about what "one line" means.
    """
    return " ".join(str(text or "").split())[:limit]


def record_decision(
    project: Project, code: str, what: str, *, by: str = "operator", detail: str = ""
) -> None:
    """Write the decision into the row's notes, permanently, naming who made it.

    Plain prose with no marker, which is the one class of note `upsert._merge_notes`
    never regenerates or deletes. That matters: a `[tracker]` line would be wiped
    by the next ingest and the record of a human overruling the data would vanish
    exactly when somebody later asks why the phase says operational.

    `by` is load-bearing and not decoration. A row edited by a model and a row
    edited by a person who read the sources are different things, and six months
    later the note is the only place that difference survives. Writing "operator"
    over a model's choice would be the single most damaging lie this file could
    tell, because every other honesty mechanism here assumes the provenance
    string is true.
    """
    from tracker.models import utcnow
    from tracker.upsert import NOTE_PREFIX, SOURCE_NOTE_PREFIX

    line = f"{utcnow().date()} {by} resolved `{code}`: {one_line(what)}"
    if detail:
        line += f" — {one_line(detail)}"
    lines = [ln for ln in (project.notes or "").splitlines() if ln.strip()]
    if line not in lines:
        # After the last line of prose, which is where `upsert._merge_notes` keeps
        # it: prose first, then the generated and per-source lines. Appended at the
        # very end, the next re-derive moved it up, so a row "changed" twice for one
        # decision — 58 rows on the second `backfill derive` after a deploy.
        prose = (NOTE_PREFIX, SOURCE_NOTE_PREFIX)
        at = max(
            (i + 1 for i, ln in enumerate(lines) if not ln.strip().startswith(prose)), default=0
        )
        lines.insert(at, line)
    project.notes = "\n".join(lines)


@dataclass
class Repair:
    """One row put back in step with its own sources."""

    project_id: int
    label: str
    #: field -> (what the row held, what its sources support)
    changes: dict[str, tuple[Any, Any]] = field(default_factory=dict)
    conflicts: list[str] = field(default_factory=list)


def resolve_drift(session: Session, *, apply: bool = False) -> list[Repair]:
    """Re-derive fields for rows whose stored values their sources do not support.

    **This is the only contradiction in the whole report that a machine may
    settle**, and it is worth being precise about why. It is not a judgement
    about which of two claims is true — that was decided when the row was
    written, by the declared per-field policy. It is the narrower observation
    that the row no longer matches the answer that policy gives, which happens
    after a hand edit or when a source is attached by a path that did not
    recompute. Re-running the policy is arithmetic, not an opinion.

    Everything else `tracker logic` reports needs a person. Whether 100 MW built
    against 32 MW planned means the plan was revised or the figure is about a
    different phase is not derivable from the row, and a tool that picked one
    would be inventing a fact — the exact thing the evidence tiers exist to
    prevent. Measured on the live database: 0 of 149 findings were mechanically
    resolvable.

    Args:
        apply: write. False returns the same list without touching anything, so
            the preview and the change are computed by identical code.
    """
    from tracker.upsert import recompute_from_sources

    repairs: list[Repair] = []
    # Collections up front, as `review` loads them: a repair re-derives only its own
    # row, so no row's collections change before they would have been lazy-loaded.
    for project in session.scalars(select(Project).options(*preload_options())).all():
        drifted = [c for c in check_collisions(project) if c.stored_disagrees]
        if not drifted:
            continue
        repair = Repair(
            project_id=project.id,
            label=f"{project.company} — {project.name}",
            changes={c.field: (c.stored, c.winner) for c in drifted},
        )
        if apply:
            repair.conflicts = recompute_from_sources(session, project)
        repairs.append(repair)
    return repairs


def dedupe(findings: list[Finding]) -> list[Finding]:
    """One question per question. Order preserved.

    Two `risk` rows for the same obstacle — same category, different `first_seen`,
    which the unique constraint permits — produce two identical findings, and the
    action offered for one closes both. `tracker logic resolve --llm` was paying
    for a model call per copy and printing the same line four times under one
    project, which is most of what made a run unreadable.
    """
    seen: set[tuple[Any, ...]] = set()
    out: list[Finding] = []
    for finding in findings:
        if finding.identity in seen:
            continue
        seen.add(finding.identity)
        out.append(finding)
    return out


def resolvable(finding: Finding) -> bool:
    """Whether any edit exists that answers this finding.

    Sixteen of the twenty-four codes in circulation offer no action — each names
    something only a person can settle, or a contradiction between a phase enum and
    a campus that is two things at once. Those are worth a reader's eye and are not
    worth an LLM call: `decide` can only ever return "nothing to choose between" for
    them. Filtering on this before spending is the difference between a run that
    reads as twelve refusals and one that reads as three decisions.

    **`.get`, and the default is doing real work.** Nine codes are in `ACTIONS` with
    a deliberate empty tuple and a comment saying why. Seven more are not in the
    table at all — `cancelled_but_building`, `placeholder_value`, `placeholder_quote`,
    `value_without_evidence`, `value_above_its_evidence`, and the two a model raises
    — and reach the same answer through the default. The behaviour is identical
    and the record is not: an empty entry is a decision somebody wrote down, a
    missing one is a rule that was added without anybody asking the question.
    `value_above_its_evidence` is the one worth revisiting — a claim exists there and
    is too low, which is exactly the shape `triage` repairs.
    """
    return bool(ACTIONS.get(finding.code))


def review(
    session: Session,
    *,
    extractor=None,
    read_limit: int | None = None,
    audit_limit: int | None = None,
    only: int | None = None,
    on_examine=None,
    on_audit=None,
    rows: Sequence[Project] | None = None,
) -> Report:
    """Every free check over every project, and optionally the paid ones.

    Args:
        extractor: when given, rows may also be read by a model. One call each.
        read_limit: contradiction reads to pay for. **None means none**, not
            unlimited — the caller must always name a number, because "however
            many rows the database happens to hold" is not a spend anybody
            chose. (None meant unlimited once, and the first `--audit`-only run
            silently started reading every row in the database.)
        audit_limit: also audit the evidence behind this many rows' values.
            Separate dial, separate question — see `audit_evidence`.
        only: check a single project id.
        on_examine: called with each project before its contradiction read.
        on_audit: called with each project before its evidence audit.
        rows: every row, already loaded with `models.preload_options` by a caller
            that holds them — loading them again fetches each collection again.
    """
    from tracker.llm import spend_about

    # Every collection with the rows, one query each rather than four per row; the
    # checks read the same rows either way (`models.preload_options`).
    if rows is not None and only is None:
        projects = list(rows)
    else:
        query = select(Project).options(*preload_options())
        if only is not None:
            query = query.where(Project.id == only)
        projects = session.scalars(query).all()

    report = Report(projects=len(projects))
    for project in projects:
        found = dedupe(check_rules(project))
        report.findings.extend(found)
        report.collisions.extend(check_collisions(project))

        if extractor is None or not read_limit or report.examined >= read_limit:
            continue
        if on_examine is not None:
            on_examine(project)
        report.examined += 1
        with spend_about(projects=[project.id]):
            read = examine(project, found, extractor=extractor)
        report.findings.extend(read.findings)
        if read.failure:
            report.unreadable[read.failure] = report.unreadable.get(read.failure, 0) + 1

    if extractor is not None and audit_limit:
        # Costliest rows first: the audit exists to protect the sums, so the
        # dollars at stake pick the reading order rather than the row id. Rows
        # with no quoted values are skipped outright — a call that could only
        # come back empty is not worth paying for.
        candidates = sorted(
            (p for p in projects if auditable_fields(p)),
            key=lambda p: (-(p.investment_usd or 0), -(p.mw_planned or 0.0), p.id),
        )
        for project in candidates[:audit_limit]:
            if on_audit is not None:
                on_audit(project)
            report.audited += 1
            with spend_about(projects=[project.id]):
                read = audit_evidence(project, extractor=extractor)
            report.findings.extend(read.findings)
            if read.failure:
                report.unreadable[read.failure] = report.unreadable.get(read.failure, 0) + 1

    return report


__all__ = [
    "ACTIONS",
    "AUDIT_VERDICTS",
    "ERROR",
    "MAX_PER_PROJECT",
    "MIN_CONFIDENCE",
    "TRIAGE_MIN_CONFIDENCE",
    "WARNING",
    "Action",
    "Collision",
    "Decision",
    "Finding",
    "Read",
    "Repair",
    "Report",
    "audit_evidence",
    "auditable_fields",
    "build_context",
    "check_collisions",
    "check_rules",
    "decide",
    "dedupe",
    "examine",
    "one_line",
    "parse_contradictions",
    "parse_evidence_findings",
    "record_decision",
    "resolvable",
    "resolve_drift",
    "review",
]
