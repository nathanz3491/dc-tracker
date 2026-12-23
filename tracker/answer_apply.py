"""Correct the stored values the answer key proved wrong, through the claims.

The answer key (`tracker.answer_key`) holds researched, quote-checked values for the
largest campuses, and on 2026-11-01 it judged 86 stored values wrong. Each verified
answer carries the page and the exact sentence that states it, so most of those can
be corrected without reading anything again.

**Through the claims, never the column.** A project scalar is a cache of its claims:
typing a value onto the row would be undone by the next recompute. So a correction
is the same two moves a person makes by hand:

1. **Cite the answer.** The answer's page and sentence become a citation on that row
   (`upsert_record(route_to=…)`, source type `manual`), its claim the answer's value,
   with the answer's date precision. On a page the row already cites, only this one claim
   is written, in place of what the page was read to say; everything else it says stays,
   and what it said is kept beside the ruling (`conflicts.note_ruling`).
2. **Rule out what the answer refutes.** Every live claim on the row that the key
   judges wrong for that field is marked decided against as `misread` (the sentence
   was about something else), exactly as `logic rule-out` does, and the row is
   re-derived from what stands.
3. **Lift the rulings the answer refutes.** A claim the key judges right that stands
   ruled out loses its ruling. On 2026-11-11, 7 of the 11 wrong answers whose right
   value had been read held it on such a claim: the citation was ruled out when it said
   something else ("construction", "cancelled") and a re-read changed it to the right
   value ("permitting", "denied") while the ruling stayed. Re-reads no longer carry a
   ruling onto a new value (`upsert._carried_reasons`); this clears the ones that did.

An answer of "no figure" (the field should be empty) is step 2 alone. The decision
goes into the row's notes as the answer key's. Afterwards each row is judged again;
one the merge still holds wrong (a tranche raising the stage, say) is reported, not
forced. A range answer is not cited (there is no one value to state), only its
out-of-range claims are ruled out, and only when a claim inside the range stands.

**Every night, on what was already published.** A correction wears off: pages are read
again, a judge rules the right claim out, an old article is found for the first time.
Applied on 11-01 and 11-13, the key read 204 of 220 right on 11-13 and 166 on 12-23,
while the loop's own readings hardly moved (`tracker.unaided`). So the nightly free step
runs `hold` (from `tracker logic expire`). It rules out only claims whose page was
published, or first read when it carries no date, by the day the answer was recorded, and
a later page that only prints one of those megawatt or dollar figures again. The answer
was researched against that evidence; a figure, a date or a stage nobody had given then
is not touched, so a real change can never be struck by it (the objection that kept this
from running nightly since 11-13). A year on (`HOLDS_FOR`) an answer is one more claim
among the others.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from tracker import answer_key
from tracker.conflicts import note_ruling, ruling_of
from tracker.models import AnswerKey, Project

NUMBERS = ("mw_planned", "investment_usd")
DATES = ("expected_online", "first_announced")

#: How long a verified answer is put back every night. After a year without a report of a
#: change it is a year-old answer, which the merge already weighs as one (`STALE_AFTER`).
HOLDS_FOR = dt.timedelta(days=365)

#: Who a correction is recorded as.
BY = "answer key"


@dataclass
class Fix:
    """One wrong value and what correcting it takes."""

    project_id: int
    field: str
    held: Any
    answer: str
    cite: bool
    refuted: list[int] = field(default_factory=list)  # source ids whose claim goes
    note: str = ""
    lifted: list[int] = field(default_factory=list)  # ruled-out right claims let back


@dataclass
class Outcome:
    fix: Fix
    before: Any
    after: Any
    verdict: str  # the key's verdict on the row afterwards


def _claims(source: Any) -> dict:
    try:
        return json.loads(source.claims or "{}")
    except ValueError:
        return {}


def _decided(source: Any, name: str) -> bool:
    from tracker.upsert import DECIDED_REASONS

    try:
        return json.loads(source.unconfirmed_reasons or "{}").get(name) in DECIDED_REASONS
    except ValueError:
        return False


def _shown(answer: AnswerKey) -> str:
    if answer.value is None and answer.low is None and answer.high is None:
        return "(no figure)"
    if answer.value is None:
        return f"{answer.low}..{answer.high}"
    return answer.value + (f" ({answer.precision})" if answer.precision else "")


def _claim_value(answer: AnswerKey) -> Any:
    """The value a citation of this answer claims, in the shape a reader writes it."""
    first = str(answer.value).split("|")[0]
    if answer.field in NUMBERS:
        return float(first)
    return first


def _precision(source: Any, name: str) -> str | None:
    """How coarsely this citation's sentence states the date, if it is one."""
    try:
        entry = json.loads(source.claim_meta or "{}").get(name)
    except (AttributeError, ValueError):
        return None
    return entry.get("date_precision") if isinstance(entry, dict) else None


def _by_person(source: Any, name: str) -> bool:
    ruling = ruling_of(source, name)
    return ruling is not None and ruling.by == "operator"


def _known(source: Any, answer: AnswerKey) -> bool:
    """Whether this page was there to be weighed when the answer was recorded.

    By its publication date, or for a page with none by the day it was first read.
    """
    when = source.published_at or source.fetched_at
    return when is not None and when.date() <= answer.recorded_at.date()


def _echo(source: Any, answer: AnswerKey, known: list[Any]) -> bool:
    """Whether a page published since only prints again a figure the answer had refuted.

    Megawatts and dollars alone, as `expiry.carry_misreads` has it: a stage or a date said
    again may have come true. Not when the sentence reports a change to the figure.
    """
    from tracker.expiry import ECHO_FIELDS
    from tracker.ingest.crawl import reports_change
    from tracker.upsert import _same_claim

    if answer.field not in ECHO_FIELDS:
        return False
    value = _claims(source).get(answer.field)
    if not any(_same_claim(value, old) for old in known):
        return False
    try:
        quote = json.loads(source.quotes or "{}").get(answer.field)
    except (AttributeError, ValueError):
        return False
    when = source.published_at or source.fetched_at
    return not reports_change(quote or "", value, answer.field, when.year if when else None)


def plan(
    session: Session, project_ids: list[int] | None = None, *, nightly: bool = False
) -> list[Fix]:
    """Every verified answer the row does not hold, with what correcting it takes.

    Not held is wrong, or empty or coarser than the answer where its own sentence can be
    cited. `nightly` is the part that is safe to repeat without anyone looking: only
    claims known when the answer was recorded are ruled out (`_known`) and later repeats
    of their figures (`_echo`), its sentence is cited only when nothing right stands, and
    an answer over a year old is left out.
    """
    from tracker.models import utcnow

    fixes = []
    for answer in answer_key.answers(session):
        if project_ids and answer.project_id not in project_ids:
            continue
        if nightly and answer.recorded_at < utcnow() - HOLDS_FOR:
            continue
        project = session.get(Project, answer.project_id)
        if project is None:
            continue
        held, precision = answer_key.held_values(project)[answer.field]
        outcome = answer_key.judge(answer, held, precision)
        quoted = answer.value is not None and bool(answer.source_url and answer.quote)
        if outcome == "right" or (outcome != "wrong" and not quoted):
            continue
        refuted, lifted, since = [], [], []
        known: list[Any] = []
        backing_inside = False
        for source in project.sources:
            claims = _claims(source)
            if answer.field not in claims:
                continue
            try:
                verdict = answer_key.judge(
                    answer, claims[answer.field], _precision(source, answer.field)
                )
            except (TypeError, ValueError):
                continue
            if _decided(source, answer.field):
                # A person's ruling is theirs to undo, by running this by hand.
                if verdict == "right" and not (nightly and _by_person(source, answer.field)):
                    lifted.append(source.id)
                    backing_inside = True
                continue
            if verdict == "wrong":
                if not nightly or _known(source, answer):
                    refuted.append(source.id)
                    known.append(claims[answer.field])
                else:
                    since.append(source)
            elif verdict in ("right", "imprecise"):
                backing_inside = True
        refuted += [source.id for source in since if _echo(source, answer, known)]
        point = answer.value is not None
        cite = quoted and not (nightly and backing_inside)
        note = ""
        if answer.value is None and answer.low is not None and not backing_inside:
            refuted, note = [], "range answer and no claim inside it: left for a reader"
        elif point and not quoted and not backing_inside:
            refuted, note = [], "no cited sentence to stand in for what would be ruled out"
        if nightly and (note or not (refuted or lifted or cite)):
            continue
        fixes.append(
            Fix(
                answer.project_id,
                answer.field,
                held,
                _shown(answer),
                cite,
                refuted,
                note,
                lifted=[] if note else lifted,
            )
        )
    return fixes


def _cite(session: Session, project: Project, answer: AnswerKey, now: dt.datetime) -> None:
    """Put the answer's sentence on the row, on its page's citation or as a new one."""
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.normalize import canonical_url, url_identity
    from tracker.upsert import _Citation, _withheld, reinstate, upsert_record

    url = canonical_url(answer.source_url)
    # True as of the day it was verified (`as_of`), so it ages like any other claim:
    # undated, it was never stale (`upsert.stale_claims`) and outranked every lighter
    # source for good. See `expiry`.
    entry: dict[str, str] = {"as_of": answer.recorded_at.date().isoformat()}
    if answer.field in DATES and answer.precision:
        entry["date_precision"] = answer.precision
    if answer.field == "mw_planned" and answer.basis:
        entry["basis"] = answer.basis
    meta = {answer.field: entry}
    record = SourceRecord(
        url=url,
        source_type="manual",
        fetched_at=now,
        excerpt=answer.quote,
        claims={answer.field: _claim_value(answer)},
        quotes={answer.field: answer.quote},
        claim_meta=meta,
        extractor=BY,
    )
    cited = next((s for s in project.sources if url_identity(s.url) == url_identity(url)), None)
    if cited is not None:
        was = _said(cited, answer.field)
        reinstate(cited, _Citation.of_record(record, record.claims), [answer.field])
        if answer.field in _withheld(cited):
            # The search agent's page: its writer may not set this field, and the key may.
            cited.extractor = BY
        note_ruling(cited, answer.field, by=BY, wrote=True, was=was)
        return
    upsert_record(
        session,
        IngestRecord(
            project={
                k: getattr(project, k)
                for k in ("company", "name", "city", "county", "state")
                if getattr(project, k, None)
            },
            sources=[record],
        ),
        route_to=project.id,
    )


def _said(source: Any, name: str) -> dict[str, Any] | None:
    """What a citation says of one field, before the key's claim takes its place.

    What it said before an earlier correction, if this is one more: the claim now there
    may be the key's own.
    """

    def held(column: str) -> Any:
        try:
            return json.loads(getattr(source, column) or "{}").get(name)
        except (AttributeError, ValueError):
            return None

    entry = held("rulings")
    if isinstance(entry, dict) and entry.get("wrote") and held("quotes") == entry.get("quote"):
        return entry.get("was")
    value = held("claims")
    if value is None:
        return None
    return {
        "claim": value,
        "quote": held("quotes"),
        "meta": held("claim_meta"),
        "reason": held("unconfirmed_reasons"),
    }


def apply(session: Session, fixes: list[Fix], *, now: dt.datetime | None = None) -> list[Outcome]:
    """Make each fix and judge the row again. The caller commits."""
    from tracker import logic as logic_mod
    from tracker.audit import fmt_value
    from tracker.conflicts import lift_ruling, supersede
    from tracker.models import Source
    from tracker.upsert import recompute_confidence, recompute_from_sources

    now = now or dt.datetime.now(dt.UTC).replace(tzinfo=None)
    keyed = {(a.project_id, a.field): a for a in answer_key.answers(session)}
    out = []
    for fix in fixes:
        if fix.note:
            continue
        answer = keyed[(fix.project_id, fix.field)]
        project = session.get(Project, fix.project_id)
        before = getattr(project, fix.field)
        if fix.cite:
            _cite(session, project, answer, now)
            session.flush()
        for source_id in fix.refuted:
            source = session.get(Source, source_id)
            if (
                source is not None
                and answer_key.judge(
                    answer, _claims(source).get(fix.field), _precision(source, fix.field)
                )
                != "right"
            ):  # not the page its own sentence was just written on
                supersede(source, fix.field, by=BY, reason="misread")
        for source_id in fix.lifted:
            source = session.get(Source, source_id)
            ruling = ruling_of(source, fix.field) if source is not None else None
            if ruling is not None and lift_ruling(source, fix.field):
                note_ruling(source, fix.field, by=ruling.by or "", overruled=ruling.reason)
        if Project.__table__.columns[fix.field].nullable:
            setattr(project, fix.field, None)
        session.flush()
        recompute_from_sources(session, project)
        after = getattr(project, fix.field)
        what = (
            f"{fix.field} {fmt_value(before)} -> {fmt_value(after)} (answer key: {fix.answer}; "
            f"{len(fix.refuted)} claim(s) ruled out as misread"
            + (f"; {len(fix.lifted)} ruling(s) on right claim(s) lifted" if fix.lifted else "")
            + ("; its sentence cited" if fix.cite else "")
            + ")"
        )
        logic_mod.record_decision(
            project, "answer_key_corrected", what, by=BY, detail=answer.source_url or ""
        )
        session.flush()
        held, precision = answer_key.held_values(project)[fix.field]
        out.append(Outcome(fix, before, after, answer_key.judge(answer, held, precision)))
    recompute_confidence(session)
    return out


def hold(session: Session, project_ids: list[int] | None = None, *, apply_: bool) -> list[Outcome]:
    """What the nightly free step puts back, and with `apply_` does so. The caller commits."""
    fixes = plan(session, project_ids, nightly=True)
    if apply_:
        return apply(session, fixes)
    return [Outcome(f, f.held, None, "") for f in fixes]


__all__ = ["BY", "HOLDS_FOR", "Fix", "Outcome", "apply", "hold", "plan"]
