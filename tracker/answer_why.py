"""Why a stored value is wrong, and which step wrote it.

The answer key (`tracker.answer_key`) says how many stored values are right; this
says why the rest are not, and which step wrote them, from the statements behind
each value (`fact`, where `held` marks the ones a stored value rests on). Measured
on 2026-11-11 it found what no count could: 10 of the 13 wrong investment figures
should have been empty — real figures for two campuses, a power plant, a company's
pledge to a state, or an estimate — and the right figure was never in any article
read for 12 of them. Choosing among sources was not the problem; letting the wrong
kind of number in was.

The checks that followed from that, and what each would fix, lose and empty before
it is built, are in `tracker.check_registry` (`tracker answers try`). Two of its word
lists name the causes here.

Reads only.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from tracker import answer_key
from tracker.check_registry import HEDGE, STANDING, WIDE
from tracker.models import AnswerKey, Fact, Project, Source

# --- which step wrote it ---------------------------------------------------------


def step_of(extractor: str | None) -> str:
    """The step that wrote a citation, in a reader's words."""
    e = (extractor or "").lower()
    if e.startswith("crawl:"):
        return "article reader"
    if e.startswith("gapfill-agent") or "agent" in e:
        return "research agent"
    if "answer" in e:
        return "answer key"
    if e.startswith("derived"):
        return "derived"
    return e.split(":")[0] or "unknown"


@dataclass(frozen=True)
class Statement:
    """One citation's statement of the field, as the diagnosis needs it."""

    value: str | None
    held: bool
    tier: str
    verdict: str
    quote: str
    step: str
    url: str | None


def statements(session: Session, answer: AnswerKey) -> list[Statement]:
    """Every campus statement of the answer's field, judged against it."""
    out = []
    for f in session.scalars(
        select(Fact).where(
            Fact.project_id == answer.project_id,
            Fact.entity == "campus",
            Fact.field == answer.field,
        )
    ):
        src = session.get(Source, f.source_id) if f.source_id else None
        try:
            verdict = answer_key.judge(answer, f.value)
        except (TypeError, ValueError):
            verdict = "?"
        out.append(
            Statement(
                f.value,
                bool(f.held),
                f.tier,
                verdict,
                f.quote or "",
                step_of(src.extractor if src else None),
                src.url if src else None,
            )
        )
    return out


# --- why -----------------------------------------------------------------------

#: Causes, in the order a report lists them.
CAUSES: Final = (
    "the figure's sentence is a guess, a condition or a ceiling",
    "the figure's sentence covers more than the campus",
    "another figure, the right one never read",
    "the right value was read and ruled out",
    "the right value was read, another kept",
    "nothing found",
    "found, not kept",
    "a date stored less precisely than it was given",
    "no citation behind it",
)


@dataclass(frozen=True)
class Diagnosis:
    """Why one verified answer is not right."""

    project_id: int
    name: str
    field: str
    stored: str | None
    answer: str | None
    outcome: str
    cause: str
    #: The steps that wrote the citations the stored value rests on.
    steps: tuple[str, ...]
    #: The first of those citations' sentences, and its address.
    quote: str
    url: str | None
    #: The answer says the field should be empty.
    should_be_empty: bool


def _cause(outcome: str, standing: list[Statement], all_: list[Statement]) -> str:
    right = [s for s in all_ if s.verdict == "right"]
    if outcome == "empty":
        return "found, not kept" if right else "nothing found"
    if outcome == "imprecise":
        return "a date stored less precisely than it was given"
    if not standing:
        return "no citation behind it"
    if right:
        if all(s.tier == "ruled_out" for s in right):
            return "the right value was read and ruled out"
        return "the right value was read, another kept"
    quotes = " ".join(s.quote for s in standing)
    if HEDGE.search(quotes):
        return "the figure's sentence is a guess, a condition or a ceiling"
    if WIDE.search(quotes):
        return "the figure's sentence covers more than the campus"
    return "another figure, the right one never read"


def diagnose(session: Session, *, fields: tuple[str, ...] | None = None) -> list[Diagnosis]:
    """Every verified answer the database does not get right, and why."""
    out = []
    for answer in answer_key.answers(session, ("verified",)):
        if fields and answer.field not in fields:
            continue
        project = session.get(Project, answer.project_id)
        if project is None:
            continue
        value, precision = answer_key.held_values(project)[answer.field]
        outcome = answer_key.judge(answer, value, precision)
        if outcome == "right":
            continue
        all_ = statements(session, answer)
        standing = [s for s in all_ if s.held and s.tier in STANDING]
        truth = (
            answer.value
            if answer.low is None and answer.high is None
            else f"{answer.low}..{answer.high}"
        )
        out.append(
            Diagnosis(
                project.id,
                f"{project.company} — {project.name}",
                answer.field,
                None if value is None else str(value),
                truth,
                outcome,
                _cause(outcome, standing, all_),
                tuple(sorted({s.step for s in standing})),
                standing[0].quote if standing else "",
                standing[0].url if standing else None,
                answer.value is None and answer.low is None and answer.high is None,
            )
        )
    return out


@dataclass
class StepScore:
    """Right and judged stored values whose citations one step alone wrote."""

    right: int = 0
    judged: int = 0


def by_step(session: Session) -> dict[str, StepScore]:
    """How often a stored value is right, by the step that wrote its citations.

    Only values whose standing citations all came from one step are counted, so a
    value two steps agree on is credited to neither. On 2026-11-11: the article
    reader 122 of 153, the research agent 3 of 9 (investment 0 of 5).
    """
    out: dict[str, StepScore] = {}
    for answer in answer_key.answers(session, ("verified",)):
        project = session.get(Project, answer.project_id)
        if project is None:
            continue
        value, precision = answer_key.held_values(project)[answer.field]
        outcome = answer_key.judge(answer, value, precision)
        if outcome == "empty":
            continue
        standing = [s for s in statements(session, answer) if s.held and s.tier in STANDING]
        steps = {s.step for s in standing} or ({"no citation"} if value is not None else set())
        if len(steps) != 1:
            continue
        score = out.setdefault(next(iter(steps)), StepScore())
        score.judged += 1
        score.right += outcome == "right"
    return out


def summary(diagnoses: list[Diagnosis]) -> dict[str, Counter]:
    """field -> Counter of causes."""
    out: dict[str, Counter] = {}
    for d in diagnoses:
        out.setdefault(d.field, Counter())[d.cause] += 1
    return out


def as_json(d: Diagnosis) -> dict[str, object]:
    return json.loads(
        json.dumps(
            {
                "project_id": d.project_id,
                "name": d.name,
                "field": d.field,
                "stored": d.stored,
                "answer": d.answer,
                "outcome": d.outcome,
                "cause": d.cause,
                "steps": list(d.steps),
                "quote": d.quote,
                "url": d.url,
                "should_be_empty": d.should_be_empty,
            }
        )
    )


__all__ = [
    "CAUSES",
    "HEDGE",
    "STANDING",
    "WIDE",
    "Diagnosis",
    "StepScore",
    "as_json",
    "by_step",
    "diagnose",
    "statements",
    "step_of",
    "summary",
]
