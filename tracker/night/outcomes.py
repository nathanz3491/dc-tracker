"""What each search pass did to each row it chose.

The step record (`steps.jsonl`) says what a whole pass cost and found. Choosing rows
better needs to know which rows it found it on, and what those rows were like when
they were chosen. `fill-outcomes.jsonl`, beside the step record, says so: `tracker
enrich` writes it whenever it chose its rows the way a search pass does (`--pipeline`,
`--t2`) or was given them by id, one JSON line per row it worked on. What the row was
like when it was chosen — its stage, what kind of company runs it, which of the fields
a reader acts on it lacked, how often each had been looked for in vain, whether an
article had come out since the last look — and which of those fields held a value when
the run ended. Every value a search pass stores rests on a quoted citation (the quote
gate), so a field that went from empty to held gained a cited value.

Nothing here may fail a run. A log that cannot be written loses its lines, never the
run's work.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from tracker.night.record import ACT_ON

log = logging.getLogger(__name__)

OUTCOMES: Final = "fill-outcomes.jsonl"

#: Where a line comes from: the night's two selecting passes (`enrich --pipeline`,
#: `enrich --t2`) and rows named by id (`enrich ID ...`).
KINDS: Final = ("pipeline", "enrich", "rows")

COMPANY_TYPES: Final = ("hyperscaler", "developer", "ai_cloud", "other")

#: The night a ledger is named for: `overnight.ledger_name`.
_NIGHT: Final = re.compile(r"overnight-(\d{8})-\d{6}")


def directory(db_path: Path | str, ledger: Path | str | None = None) -> Path:
    """Where the log lives: beside the step record and the spend ledger when a ledger
    is named (`TRACKER_SPEND_LEDGER`, as the nightly loop names one), else the
    database's own `runs` directory, which is the same place on the host."""
    return Path(ledger).parent if ledger else Path(db_path).parent / "runs"


def night_of(ledger: Path | str | None, today: dt.date | None = None) -> str:
    """`YYYYMMDD`: the night the ledger is named for, else today's date in UTC."""
    found = _NIGHT.search(Path(ledger).name) if ledger else None
    if found:
        return found.group(1)
    if today is None:
        from tracker.models import utcnow

        today = utcnow().date()
    return f"{today:%Y%m%d}"


# --- what kind of company runs a row ----------------------------------------------------

#: The roster's kinds of company (`seed/operators.toml`, `roster.KINDS`) as the four the
#: ranking tells apart. One list, as `tracker.capex` reads it, rather than a second one
#: to drift: the roster already names the hyperscalers (Oracle and Apple among them
#: beside Amazon, Google, Microsoft and Meta) and the landlords, and files the AI clouds
#: and former miners as `neocloud` and the AI labs as `ai_lab`. The EDGAR list's
#: utilities and contractors run no campuses and fall to `other`.
_FROM_KIND: Final = {
    "hyperscaler": "hyperscaler",
    "landlord": "developer",
    "neocloud": "ai_cloud",
    "ai_lab": "ai_cloud",
}

#: Former bitcoin miners now hosting AI that the roster does not carry, by company key.
_MINERS: Final = frozenset(
    {"cleanspark", "bitdeer", "marathon digital", "mara", "bit digital", "hive digital", "bitfarms"}
)


def company_type(company: str | None, kind: str | None = None) -> str:
    """`hyperscaler`, `developer`, `ai_cloud` or `other`, for an operator.

    `kind` is what the company registry says the company is (`Company.kind`, or its
    parent's) when the caller has it. Failing that, the roster's kind for the name's
    company key, which folds "AWS" and "Amazon Data Services" into Amazon; failing
    that, a short list of former miners the roster does not carry.
    """
    if kind in _FROM_KIND:
        return _FROM_KIND[kind]
    from tracker import companies, dedup

    key = dedup.company_key(company)
    if not key:
        return "other"
    seed = companies.seeds_cached().get(key)
    if seed is not None and seed.kind in _FROM_KIND:
        return _FROM_KIND[seed.kind]
    return "ai_cloud" if key in _MINERS else "other"


def company_type_of(session: Any, project: Any) -> str:
    """`company_type` for a row's operator, reading the registry first.

    A company the registry holds no kind for takes its parent's: a single-site company
    a person filed under its parent (`tracker company parent`) is that parent's campus.
    """
    kind = None
    company_id = getattr(project, "company_id", None)
    if session is not None and company_id:
        from tracker.models import Company

        row = session.get(Company, company_id)
        for _ in range(4):  # up a parent chain, and never round a loop
            if row is None:
                break
            if row.kind:
                kind = row.kind
                break
            row = row.parent
    return company_type(getattr(project, "company", None), kind)


# --- one row, as a pass chose it --------------------------------------------------------


@dataclass(frozen=True)
class Chosen:
    """A row as a search pass chose it: what the ranking table knows a row by."""

    project_id: int
    stage: str
    company: str
    #: The fields a reader acts on that the pass asks this row for and it lacks.
    missing: tuple[str, ...]
    #: Looks that found nothing, so far, per missing field (`tracker.attempts`).
    attempts: Mapping[str, int] = field(default_factory=dict)
    #: An article published since the row was last looked at (`attempts.published_since`).
    new_citation: bool = False


def asked(project: Any, kind: str, fields: Iterable[str] | None = None) -> tuple[str, ...]:
    """The fields a reader acts on that a pass of `kind` asks this row for and it lacks.

    The pipeline pass asks for the online date and planned capacity; the T2 pass for
    the gaps that hold the row below T2 (`gaps.t2_gaps`, which leaves out a field
    searched out twice); rows named by id for whatever was asked (`--fields`), else
    every empty field. A null that is correct (nothing built yet, a cancelled campus's
    online date) is not missing.
    """
    from tracker import gaps
    from tracker.ingest.enrich import PIPELINE_FIELDS

    empty = {s.field for s in gaps.for_project(project) if s.is_gap}
    if kind == "pipeline":
        wanted = set(PIPELINE_FIELDS)
    elif kind == "enrich":
        wanted = gaps.t2_gaps(project)
    else:
        wanted = set(ACT_ON) if fields is None else set(fields)
    return tuple(f for f in ACT_ON if f in empty and f in wanted)


def chosen(session: Any, project: Any, kind: str, *, fields: Iterable[str] | None = None) -> Chosen:
    """What a row was like when a pass of `kind` chose it."""
    from tracker import attempts as attempts_mod

    missing = asked(project, kind, fields)
    seen = attempts_mod.attempts(project)
    days = [a.day for a in seen.values() if a.day is not None]
    return Chosen(
        project_id=int(project.id),
        stage=project.phase or "",
        company=company_type_of(session, project),
        missing=missing,
        attempts={f: seen[f].attempts if f in seen else 0 for f in missing},
        new_citation=bool(days) and attempts_mod.published_since(project, max(days)),
    )


def plain(value: Any) -> Any:
    """A stored value as JSON holds it: a date as its ISO text, anything else as is."""
    return value.isoformat() if isinstance(value, (dt.date, dt.datetime)) else value


def same(a: Any, b: Any) -> bool:
    """Whether two values, each stored or read back from a log, are one value."""
    a, b = plain(a), plain(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9)
    return a == b


def outcome_lines(
    *,
    night: str,
    kind: str,
    group: str,
    rows: Mapping[int, Chosen],
    held: Mapping[int, Mapping[str, Any]],
    picks: Mapping[int, tuple[str, float]] | None = None,
) -> list[dict[str, Any]]:
    """One line per row the run worked on, in the order it worked them.

    `held` is each worked row's filled fields and their values when the run ended; a
    chosen row missing from it was never reached (the article budget or the money ran
    out first) and gets no line. `picks` says, for a pass ordered by the ranking table,
    whether the table chose the row or it was one of the tenth drawn at random, and
    the values the table expected of it.
    """
    from tracker.models import utcnow

    at = utcnow().isoformat(timespec="seconds")
    out = []
    for project_id, now in held.items():
        row = rows.get(project_id)
        if row is None:
            continue
        gained = [f for f in row.missing if now.get(f) is not None]
        line: dict[str, Any] = {
            "night": night,
            "at": at,
            "kind": kind,
            "group": group,
            "project_id": project_id,
            "stage": row.stage,
            "company": row.company,
            "missing": list(row.missing),
            "attempts": dict(row.attempts),
            "new_citation": row.new_citation,
            "gained": gained,
            "values": {f: plain(now[f]) for f in gained},
        }
        if picks and project_id in picks:
            line["pick"], line["expected"] = picks[project_id][0], round(picks[project_id][1], 4)
        out.append(line)
    return out


# --- the log ----------------------------------------------------------------------------


def append(where: Path, name: str, lines: Sequence[dict[str, Any]]) -> int:
    """Append `lines` to the log `name` in `where`; how many were written. Never raises."""
    if not lines:
        return 0
    try:
        where.mkdir(parents=True, exist_ok=True)
        with open(where / name, "a", encoding="utf-8") as handle:
            for line in lines:
                handle.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
        return len(lines)
    except OSError as exc:
        log.warning("could not write %s: %s", name, exc)
        return 0


def read(where: Path, name: str = OUTCOMES) -> list[dict[str, Any]]:
    """Every line of one log, oldest first. A malformed line is skipped."""
    try:
        text = (where / name).read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


__all__ = [
    "COMPANY_TYPES",
    "KINDS",
    "OUTCOMES",
    "Chosen",
    "append",
    "asked",
    "chosen",
    "company_type",
    "company_type_of",
    "directory",
    "night_of",
    "outcome_lines",
    "plain",
    "read",
    "same",
]
