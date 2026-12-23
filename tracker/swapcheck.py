"""Whether a figure that replaced another waits for a second report: a check taught by verdicts.

The merge takes the newest of equally good reports, so each night about forty stored values
give way to another figure read that day. Judged from the evidence on file (1,528 of the
changes since 2026-11-13, drawn at random, each read by a stronger model than the loop's and
a third of them twice), a value that filled an empty field was right 71% of the time. One
that *replaced* a value was right 57%, and where the replaced value still had a report behind
it the swap was close to a coin toss: 148 better, 118 worse.

What separates the two is on the row: how many publishers stand behind each figure, which
was published last, whether the new sentence is about a phase. A logistic regression on that
scores 0.69 (0.63 to 0.75) on campuses it has not seen. The suspicion score, which was meant
to say the same thing, never got past a coin toss on new nights: it was taught by 200 answers
from sixty famous campuses and by what an agent had chosen to re-read. This one was taught by
a random draw of the loop's own changes, with those sixty left out.

**What it does.** At the end of the night (`tracker checks swaps`, before the report lists
what changed) every value that replaced another is scored. In the lowest-scoring part the new
figure's claims are marked as held (`rulings`, `held`) and the merge passes over them while
any other report of the field stands (`upsert.contenders`), so the row keeps the value it
had. Nothing is ruled out: the claim stays on its citation, quoted and confirmed, and comes
into its own when

* another publisher reports the same figure, which scores it again with two behind it;
* the reports of the old value fall away: a held claim is a last resort, never an empty field;
* its page is read again and says something else.

On the verdicts this holds 3 changes in 10 of those it can hold, which keeps 51 right values
for every 28 improvements it delays.

**One in ten it would hold goes through anyway**, picked by the change itself and written down
with that probability (`EXPLORE`). Without them nobody could ever tell from later verdicts
whether holding helps: the changes it lets by are not like the ones it stops.

Left alone: fields a verified answer covers (`answer_apply` keeps those), fills and emptied
fields (it cannot tell good from bad there, 0.57), and swaps where the old figure has no
report left. Free: no model call and no network, only weights in `seed/swapcheck.json`
(`scripts/fit_swapcheck.py` fits them).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from sqlalchemy.orm import Session

from tracker.models import Project, Source

#: Who a hold is recorded as, beside the claim (`source.rulings`).
BY: Final = "swap check"
#: One in this many changes the check would hold is let through, to keep it measurable.
EXPLORE: Final = 10
#: The fields it was taught on.
FIELDS: Final = (
    "investment_usd",
    "mw_planned",
    "mw_built",
    "phase",
    "expected_online",
    "first_announced",
    "customer",
)
_FIGURES: Final = frozenset({"investment_usd", "mw_planned", "mw_built"})
_DATES: Final = frozenset({"expected_online", "first_announced"})

#: What tonight's decisions are appended to, beside the other run records.
LOG: Final = "swaps.jsonl"

_CEILING: Final = re.compile(
    r"\b(up to|could|would|may|might|potential\w*|eventual\w*|over time|estimat\w*|as much as|"
    r"if approved|full build|at full|ultimately|expandable|scal\w+ to)\b",
    re.I,
)
_PART: Final = re.compile(
    r"\b(phase|first building|initial|expansion|additional|second|third|unit|one of|new building)\b",
    re.I,
)
_PAST: Final = re.compile(
    r"\b(previously|originally|was announced|had planned|initially|last year|in 20(?:1\d|2[0-5]))\b",
    re.I,
)


# --- the evidence on each side -------------------------------------------------------------


def same_value(name: str, a: Any, b: Any) -> bool:
    """Whether two values of a field say the same: figures within 5%, a date to the day, a
    tenant by any of its names."""
    if a is None or b is None:
        return False
    if name == "customer":
        from tracker.dedup import company_key

        return company_key(str(a)) == company_key(str(b))
    if name in _FIGURES:
        from tracker.upsert import _same_figure

        return _same_figure(a, b)
    if name in _DATES:
        return str(a)[:10] == str(b)[:10]
    return str(a).strip().lower() == str(b).strip().lower()


def replaces(name: str, before: Any, after: Any) -> bool:
    """Whether `after` contradicts `before`, rather than saying it again or more finely.

    "February 2025" stored as 2025-02-01 and then 2025-02-26 is one date told twice, in
    either order, and so is a year stored as its first of January.
    """
    if before is None or after is None or same_value(name, before, after):
        return False
    if name not in _DATES:
        return True
    a, b = str(before)[:10], str(after)[:10]
    if a[:4] == b[:4] and "01-01" in (a[5:], b[5:]):
        return False
    return not (a[:7] == b[:7] and "01" in (a[8:], b[8:]))


def _live(claims: Sequence[Any]) -> list[Any]:
    return [c for c in claims if c.confirmed and not c.decided_against]


def _side(claims: Sequence[Any], night: dt.date) -> dict[str, Any]:
    from tracker.confidence import registrable_domain

    def day(claim: Any) -> dt.date | None:
        when = claim.published_at
        return when.date() if isinstance(when, dt.datetime) else when

    ages = [(night - d).days for c in claims if (d := day(c)) is not None]
    return {
        "first": len({registrable_domain(c.url) for c in claims if not c.tertiary}),
        "weight": max((c.weight for c in claims), default=0),
        "age": min(ages, default=None),
        "listed": bool(claims) and all(c.tertiary for c in claims),
        "coarse": any(c.precision in ("year", "half") for c in claims),
        "said": " ".join([c.quote for c in claims if c.quote][:3]),
    }


def features(
    name: str, before: Any, after: Any, claims: Sequence[Any], night: dt.date
) -> dict[str, float] | None:
    """What the row says of the old figure and the new, or None when there is no holding it.

    `claims` is every claim of the field (`upsert.claims_by_field`). None when either side
    has no live claim: with nothing behind the old value, setting the new one aside would
    not bring it back.
    """
    live = _live(claims)
    new = [c for c in live if same_value(name, c.value, after)]
    old = [c for c in live if same_value(name, c.value, before)]
    if not new or not old:
        return None
    n, o = _side(new, night), _side(old, night)
    dated = n["age"] is not None and o["age"] is not None
    gap = o["age"] - n["age"] if dated else 0
    ratio = 0.0
    if name in _FIGURES and float(after) > 0 and float(before) > 0:
        ratio = math.log(float(after) / float(before))
    out = {
        "new_first": min(n["first"], 4),
        "old_first": min(o["first"], 6),
        "new_one": n["first"] <= 1,
        "old_two": o["first"] >= 2,
        "old_four": o["first"] >= 4,
        "lead": n["first"] > o["first"],
        "new_weight": n["weight"],
        "old_weight": o["weight"],
        "heavier": n["weight"] > o["weight"],
        "lighter": n["weight"] < o["weight"],
        "new_undated": n["age"] is None,
        "old_undated": o["age"] is None,
        "new_listed": n["listed"],
        "old_listed": o["listed"],
        "newer": gap > 14,
        "much_newer": gap > 180,
        "older": gap < -14,
        "much_older": gap < -180,
        "new_old_page": n["age"] is not None and n["age"] > 365,
        "new_ceiling": bool(_CEILING.search(n["said"])),
        "new_part": bool(_PART.search(n["said"])),
        "new_past": bool(_PAST.search(n["said"])),
        "old_ceiling": bool(_CEILING.search(o["said"])),
        "old_part": bool(_PART.search(o["said"])),
        "new_unquoted": not n["said"],
        "bigger": ratio > 0.05,
        "smaller": ratio < -0.05,
        "far": min(abs(ratio), 3.0),
        "coarser": n["coarse"] and not o["coarse"],
        **{f"is_{f}": f == name for f in FIELDS},
    }
    return {k: float(v) for k, v in out.items()}


# --- the model -----------------------------------------------------------------------------


@lru_cache(maxsize=4)
def _load(path: Path, _stamp: float) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def model() -> dict[str, Any] | None:
    """The weights in force, or None when they are missing or cannot be read: then nothing
    is held, and the command says so."""
    from tracker.config import seed_path

    path = seed_path("swapcheck.json")
    try:
        got = _load(path, path.stat().st_mtime)
        return got if {"names", "mean", "scale", "weights", "bias", "cut"} <= set(got) else None
    except (OSError, ValueError):
        return None


def score(facts: Mapping[str, float], weights: Mapping[str, Any]) -> float:
    """The chance that the new figure is the better one."""
    total = float(weights["bias"])
    for name, mean, scale, weight in zip(
        weights["names"], weights["mean"], weights["scale"], weights["weights"], strict=True
    ):
        total += float(weight) * (float(facts.get(name, 0.0)) - float(mean)) / float(scale)
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, total))))


# --- the holds -----------------------------------------------------------------------------


def _object(text: str | None) -> dict[str, Any]:
    try:
        out = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def held(source: Any, name: str, value: Any) -> bool:
    """Whether this citation's claim is held, and still says what it was held for."""
    text = getattr(source, "rulings", None)
    if not text or '"held"' not in text:
        return False
    entry = _object(text).get(name)
    return (
        isinstance(entry, dict)
        and entry.get("held") is not None
        and same_value(name, value, entry["held"])
    )


def _mark(source: Source, name: str, value: Any, before: Any, chance: float) -> None:
    from tracker.conflicts import note_ruling

    note_ruling(source, name, by=BY, held=value, instead=before, chance=round(chance, 3))


def release(source: Source, name: str) -> bool:
    """Forget a hold. The claim itself never left. Returns whether there was one."""
    entries = _object(source.rulings)
    entry = entries.get(name)
    if not isinstance(entry, dict) or "held" not in entry:
        return False
    entries.pop(name)
    source.rulings = json.dumps(entries, sort_keys=True, ensure_ascii=False) if entries else None
    return True


# --- the night -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Decision:
    """One replaced value and what became of it."""

    project_id: int
    label: str
    field: str
    before: Any
    after: Any
    chance: float
    #: `held`, `kept` (it scored well enough), `explored` (let through by the draw), or
    #: `stuck` (held, and the old value did not come back, so the hold was undone).
    action: str
    #: The new figure's sentence, for the report.
    quote: str = ""
    url: str = ""


@dataclass
class SwapReport:
    decisions: list[Decision] = field(default_factory=list)
    #: Replaced values with nothing left behind the old one, or covered by an answer.
    passed_over: int = 0
    #: Why nothing was scored, when nothing could be.
    note: str = ""

    def count(self, action: str) -> int:
        return sum(1 for d in self.decisions if d.action == action)


def _drawn(project_id: int, name: str, after: Any) -> bool:
    """Whether a change the check would hold goes through to keep it measurable.

    By the change itself, so the same change gets the same answer on the next night and
    in a dry run.
    """
    digest = hashlib.sha1(f"{project_id}|{name}|{after}".encode(), usedforsecurity=False)
    return int(digest.hexdigest()[:8], 16) % EXPLORE == 0


def check(session: Session, was: Mapping[int, Any], night: dt.date, *, apply: bool) -> SwapReport:
    """Score every value that replaced another since `was`, and hold the unlikeliest.

    `was` is each row as the night began (`changes._snapshot_rows`). The caller commits.
    """
    from tracker import answer_key
    from tracker.changes import _label, _norm
    from tracker.upsert import claims_by_field, recompute_from_sources

    report = SwapReport()
    weights = model()
    if weights is None:
        report.note = "no weights to score with (seed/swapcheck.json): nothing held"
        return report
    answered = {(a.project_id, a.field) for a in answer_key.answers(session)}
    for project_id in sorted(was):
        project = session.get(Project, project_id)
        old = was[project_id]
        if project is None or old.dedup_key != project.dedup_key:
            continue
        claims: dict[str, list[Any]] | None = None
        for name in FIELDS:
            before, after = _norm(getattr(old, name)), _norm(getattr(project, name))
            if not replaces(name, before, after):
                continue
            if claims is None:
                claims = claims_by_field(list(project.sources))
            facts = features(name, before, after, claims.get(name, []), night)
            if facts is None or (project_id, name) in answered:
                report.passed_over += 1
                continue
            chance = score(facts, weights)
            action = "kept"
            if chance < float(weights["cut"]):
                action = "explored" if _drawn(project_id, name, after) else "held"
            behind = [
                s for s in project.sources if same_value(name, _object(s.claims).get(name), after)
            ]
            if action == "held" and apply:
                for source in behind:
                    _mark(source, name, after, before, chance)
                session.flush()
                recompute_from_sources(session, project)
                if not same_value(name, _norm(getattr(project, name)), before):
                    for source in behind:
                        release(source, name)
                    session.flush()
                    recompute_from_sources(session, project)
                    action = "stuck"
                claims = None  # the row was re-derived
            elif apply and action != "held" and sum(release(s, name) for s in behind):
                session.flush()  # a second report has settled an older hold
            quoted = next(
                (s for s in behind if _object(s.quotes).get(name)), behind[0] if behind else None
            )
            report.decisions.append(
                Decision(
                    project_id,
                    _label(project),
                    name,
                    before,
                    after,
                    chance,
                    action,
                    str(_object(quoted.quotes).get(name) or "") if quoted is not None else "",
                    quoted.url if quoted is not None else "",
                )
            )
    if apply:
        session.flush()
    return report


def write_log(runs: Path, report: SwapReport, night: dt.date) -> None:
    """Append tonight's decisions, each with the chance it had of being let through."""
    if not report.decisions:
        return
    weights = model() or {}
    runs.mkdir(parents=True, exist_ok=True)
    with (runs / LOG).open("a", encoding="utf-8", newline="\n") as out:
        for d in report.decisions:
            low = d.chance < float(weights.get("cut", 0))
            line = {
                "night": night.isoformat(),
                "project": d.project_id,
                "field": d.field,
                "before": d.before,
                "after": d.after,
                "chance": round(d.chance, 4),
                "action": d.action,
                "let_through": round(1 / EXPLORE, 3) if low else 1.0,
                "model": weights.get("fitted"),
            }
            out.write(json.dumps(line, ensure_ascii=False) + "\n")


__all__ = [
    "BY",
    "EXPLORE",
    "FIELDS",
    "LOG",
    "Decision",
    "SwapReport",
    "check",
    "features",
    "held",
    "model",
    "release",
    "replaces",
    "same_value",
    "score",
    "write_log",
]
