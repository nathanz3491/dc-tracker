"""How right the loop is by itself: the answer key's own corrections taken back.

The answer key does two jobs that spoil each other. It measures the database, and every
night it corrects it (`answer_apply.hold`), so the share of its answers the rows hold says
less and less about how well the loop reads. On 2026-12-23 the rows held 166 of 220
answers against 204 six weeks earlier, and it looked as if the loop were getting worse by
an answer a night. It was not: taking the key's corrections out of both copies, the loop's
own readings went from 141 right on 12-01 to 135, a change chance can explain. What had
worn off was the corrections.

So this asks what each verified campus would hold had the key never touched it. It works on
a copy of the database in memory: drops the claims the key wrote, puts back what its pages
were read to say (`conflicts.note_ruling`, `was`), lifts the rulings it made and the
repeats carried from them, strikes again what it stopped a judge from striking, re-derives
those campuses with the merge every row goes through, and scores them.

Two limits. A ruling with no date on an answered field is taken to be the key's, which
nearly all are. And a judge that struck a rival because the key's citation stood beside it
is not undone. The number is for weeks, not nights: on 220 answers about one changes a
night either way.

Reads only. The file is copied with SQLite's backup, so a night can be running.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from tracker import answer_key
from tracker.answer_key import Held, Score
from tracker.models import AnswerKey, Project, Source


def _object(text: str | None) -> dict[str, Any]:
    try:
        out = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def _put(source: Source, name: str, said: dict[str, Any] | None) -> None:
    """Make a citation say of one field what it said before the key, or nothing: the claim,
    its sentence, and any ruling somebody else had made on it."""
    said = said or {}
    for column, key in (
        ("claims", "claim"),
        ("quotes", "quote"),
        ("claim_meta", "meta"),
        ("unconfirmed_reasons", "reason"),
        ("rulings", "ruling"),
    ):
        held = _object(getattr(source, column))
        held.pop(name, None)
        if said.get(key) is not None:
            held[name] = said[key]
        setattr(source, column, json.dumps(held, sort_keys=True) if held else None)
    quoted = {f.strip() for f in (source.fields or "").split(",") if f.strip()} - {name}
    doubted = {f.strip() for f in (source.unconfirmed_fields or "").split(",") if f.strip()}
    doubted.discard(name)
    if said.get("claim") is not None:
        (doubted if said.get("reason") else quoted).add(name)
    source.fields = ",".join(sorted(quoted)) or None
    source.unconfirmed_fields = ",".join(sorted(doubted)) or None


def take_back(project: Project, answer: AnswerKey) -> bool:
    """Undo what the key did to this row's field. Returns whether it had done anything."""
    from tracker.answer_apply import BY, wrote
    from tracker.conflicts import MISREAD, lift_ruling, ruling_of, supersede
    from tracker.expiry import BY_ECHO

    name, touched = answer.field, False
    for source in project.sources:
        if name not in _object(source.claims):
            continue
        if wrote(source, name):
            _put(source, name, _object(source.rulings)[name].get("was"))
            touched = True
        elif source.extractor == BY:
            _put(source, name, None)
            touched = True
        entry = _object(source.rulings).get(name)
        entry = entry if isinstance(entry, dict) else {}
        ruling = ruling_of(source, name)
        if ruling is not None and (
            ruling.by in (BY, BY_ECHO) or (ruling.reason == MISREAD and ruling.on is None)
        ):
            touched = lift_ruling(source, name) or touched
        elif ruling is None and entry.get("overruled"):
            # A person's ruling is never overruled, so writing it as one is what gets it
            # past the guard that stopped the judge (`conflicts.supersede`).
            touched = supersede(source, name, by="operator", reason=entry["overruled"]) or touched
    return touched


def rows(path: Path, answers: Sequence[AnswerKey]) -> dict[int, Held]:
    """What each answered campus would hold in this database without the key's help."""
    from tracker.db import memory_copy, session_scope
    from tracker.upsert import recompute_from_sources

    engine = memory_copy(path)
    try:
        with session_scope(engine, commit=False) as session:
            out: dict[int, Held] = {}
            for project_id in sorted({a.project_id for a in answers}):
                project = session.get(Project, project_id)
                if project is None:
                    continue
                mine = [a for a in answers if a.project_id == project_id]
                # Every one of them, so no short-circuit.
                if sum(take_back(project, a) for a in mine):
                    session.flush()
                    recompute_from_sources(session, project)
                out[project_id] = answer_key.held_values(project)
            session.rollback()
            return out
    finally:
        engine.dispose()


def score(session: Session, path: Path) -> Score:
    """The answers in force, judged on the loop's own readings in the database at `path`."""
    return answer_key.score(session, rows=rows(path, answer_key.answers(session)))


__all__ = ["rows", "score", "take_back"]
