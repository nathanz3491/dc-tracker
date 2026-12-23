"""What each search pass did to each row it chose, and whether what it found held.

The step record (`steps.jsonl`) says what a whole pass cost and found. Choosing rows
better needs to know which rows it found it on, and what those rows were like when
they were chosen. Two logs beside the step record, one JSON line each, say so:

* **fill-outcomes.jsonl**, written by `tracker enrich` whenever it chose its rows the
  way a search pass does (`--pipeline`, `--t2`) or was given them by id: one line per
  row it worked on. What the row was like when it was chosen — its stage, what kind of
  company runs it, which of the fields a reader acts on it lacked, how often each had
  been looked for in vain, whether an article had come out since the last look — and
  which of those fields held a value when the run ended. Every value a search pass
  stores rests on a quoted citation (the quote gate), so a field that went from empty
  to held gained a cited value.
* **survival.jsonl**, written by `tracker logic resolve --survival`: each night the
  logic agent re-reads a random sample of the previous night's finds, per test group,
  and files whether each one held or was ruled out. Without it every find would count
  as right for good, because nothing else re-reads a value no check flags.

**The second log is the loop judging itself.** The agent that re-reads a find is the
same kind of model that found it, so "held" means a second look agreed with the first,
not that a person confirmed it. Its verdicts rank rows for the search passes and
nothing more: they never promote a model, a prompt or a rule (`tracker.night.ranking`).

Nothing here may fail a run. A log that cannot be written loses its lines, never the
run's work.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import random
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from tracker.night.record import ACT_ON

log = logging.getLogger(__name__)

OUTCOMES: Final = "fill-outcomes.jsonl"
SURVIVAL: Final = "survival.jsonl"

#: Where a line comes from: the night's two selecting passes (`enrich --pipeline`,
#: `enrich --t2`) and rows named by id (`enrich ID ...`).
KINDS: Final = ("pipeline", "enrich", "rows")

COMPANY_TYPES: Final = ("hyperscaler", "developer", "ai_cloud", "other")

#: The fields the survival check can re-read: the ones a reader acts on that a ruling
#: can take a claim out of (`triage.RULEABLE_FIELDS`). Not the city, which is never
#: overwritten once set, so no ruling could undo a wrong one; its finds count at the
#: share of re-read finds that held (`ranking.HoldRates`).
REREADABLE: Final = ("mw_planned", "mw_built", "expected_online", "first_announced")

#: A re-read's finding code, `survival_<field>`: what the decline memory and the row's
#: notes file the question under.
CODE_PREFIX: Final = "survival_"

HELD: Final = "held"
RULED_OUT: Final = "ruled out"

#: The night a ledger is named for: `overnight.ledger_name`.
_NIGHT: Final = re.compile(r"overnight-(\d{8})-\d{6}")


def directory(db_path: Path | str, ledger: Path | str | None = None) -> Path:
    """Where both logs live: beside the step record and the spend ledger when a ledger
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
    #: How many of the fields a reader acts on the row lacks, asked for by the pass or not.
    lacks: int = 0
    #: Whether any field of the row was ever looked for in vain, as its notes record it.
    #: Without one the row has almost surely had no search pass: of the 601 rows with none
    #: that lacked a reader field on 2026-12-23, 42 had been in one since 11-06.
    looked: bool = False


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
    from tracker import gaps

    missing = asked(project, kind, fields)
    seen = attempts_mod.attempts(project)
    days = [a.day for a in seen.values() if a.day is not None]
    empty = {s.field for s in gaps.for_project(project) if s.is_gap}
    return Chosen(
        project_id=int(project.id),
        stage=project.phase or "",
        company=company_type_of(session, project),
        missing=missing,
        attempts={f: seen[f].attempts if f in seen else 0 for f in missing},
        new_citation=bool(days) and attempts_mod.published_since(project, max(days)),
        lacks=sum(f in empty for f in ACT_ON),
        looked=bool(seen),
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
    what chose the row — the table, the share kept for rows never searched, or the tenth
    drawn at random — and the values the table expected of it.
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
            "lacks": row.lacks,
            "looked": row.looked,
            "gained": gained,
            "values": {f: plain(now[f]) for f in gained},
        }
        if picks and project_id in picks:
            line["pick"], line["expected"] = picks[project_id][0], round(picks[project_id][1], 4)
        out.append(line)
    return out


# --- whether a find held ----------------------------------------------------------------


@dataclass(frozen=True)
class Find:
    """One value a search pass found, as the survival check re-reads it."""

    night: str
    kind: str
    group: str
    project_id: int
    field: str
    value: Any

    def key(self) -> tuple[str, int, str]:
        return (self.night, self.project_id, self.field)


def finds(lines: Iterable[Mapping[str, Any]], night: str) -> list[Find]:
    """The values the passes of `night` found on the fields a ruling can reach, once each.

    A line in a shape this code cannot read is left out, never the night's step.
    """
    seen: set[tuple[str, int, str]] = set()
    out = []
    for line in lines:
        if str(line.get("night", "")) != night:
            continue
        try:
            values = dict(line.get("values") or {})
            found = [
                Find(
                    night,
                    str(line.get("kind", "")),
                    str(line.get("group", "")),
                    int(line.get("project_id", 0)),
                    str(name),
                    values.get(name),
                )
                for name in line.get("gained") or ()
            ]
        except (TypeError, ValueError):
            continue
        for find in found:
            if find.field in REREADABLE and find.key() not in seen:
                seen.add(find.key())
                out.append(find)
    return out


def previous_night(lines: Iterable[Mapping[str, Any]], tonight: str) -> str:
    """The latest night before `tonight` whose passes found a re-readable value, or ""."""
    nights = set()
    for line in lines:
        gained = line.get("gained") or ()
        if isinstance(gained, (list, tuple)) and any(name in REREADABLE for name in gained):
            nights.add(str(line.get("night", "")))
    earlier = sorted(n for n in nights if n and n < tonight)
    return earlier[-1] if earlier else ""


def sample(
    lines: Sequence[Mapping[str, Any]],
    verdicts: Sequence[Mapping[str, Any]],
    *,
    tonight: str,
    n: int,
) -> list[Find]:
    """`n` of the previous night's finds, drawn at random and split evenly per group.

    The test groups' finds only, when the passes ran in groups: finds from rows named by
    hand that night are left out of a sample meant to compare the groups. Each group's
    share is drawn on its own, seeded by tonight and the group, so a night run again
    draws the same values, and a group with few finds does not hand its share to the
    other — each group's verdicts stay a sample of its own finds. A find already judged
    is not drawn again.
    """
    night = previous_night(lines, tonight)
    if not night or n <= 0:
        return []
    done = set()
    for v in verdicts:
        try:
            done.add((str(v.get("gained_night", "")), int(v.get("project_id", 0)), str(v["field"])))
        except (KeyError, TypeError, ValueError):
            continue
    pool: dict[str, list[Find]] = defaultdict(list)
    for find in finds(lines, night):
        if find.key() not in done:
            pool[find.group].append(find)
    groups = sorted(g for g in pool if g) or sorted(pool)
    out: list[Find] = []
    for i, group in enumerate(groups):
        share = n // len(groups) + (1 if i < n % len(groups) else 0)
        mine = sorted(pool[group], key=lambda f: (f.project_id, f.field))
        out += random.Random(f"{tonight}:{group}").sample(mine, min(share, len(mine)))
    return out


def _carriers(session: Any, project_id: int, field_name: str) -> list[int]:
    """Ids of the citations whose live claim is the value the row holds."""
    from tracker.models import Project
    from tracker.upsert import DECIDED_REASONS, _same, claim_value

    project = session.get(Project, project_id)
    held = getattr(project, field_name, None) if project is not None else None
    if held is None:
        return []
    out = []
    for source in project.sources or ():
        try:
            claims = json.loads(source.claims or "{}")
            reasons = json.loads(source.unconfirmed_reasons or "{}") or {}
        except (TypeError, ValueError):
            continue
        if not isinstance(claims, dict) or claims.get(field_name) is None:
            continue
        if isinstance(reasons, dict) and reasons.get(field_name) in DECIDED_REASONS:
            continue
        if _same(claims[field_name], claim_value(held)):
            out.append(source.id)
    return sorted(out)


def reread_finding(session: Any, find: Find) -> Any:
    """A find as a question for the logic agent: what the figure is of, and the citations
    that state it, so the agent starts from them instead of looking for them in a long
    list. 28 re-reads in ten nights ended "cannot identify the citation"."""
    from tracker.logic import Finding

    carriers = _carriers(session, find.project_id, find.field)
    stated_by = (
        f" The citation(s) stating it: {', '.join(str(i) for i in carriers)} — "
        f"`list_sources` with field={find.field} shows each one's sentence."
        if carriers
        else ""
    )
    why = (
        f"a search pass found this row's {find.field} ({find.value}) on the night of "
        f"{find.night}, and it is one of a random sample re-read to learn which finds hold."
        if find.night
        else f"this row's {find.field} ({find.value}) is to be re-read."
    )
    return Finding(
        project_id=find.project_id,
        code=CODE_PREFIX + find.field,
        severity="warning",
        summary=(
            f"{why} Re-read what the figure is of: this campus or another, the whole plan "
            "or one phase, the data center or its power plant, a stated plan or a "
            f"potential.{stated_by}"
        ),
        fields=(find.field,),
        remedy="keep it if the sources state it for this campus; otherwise rule out the "
        "claims behind it",
    )


def verdict(find: Find, *, held: bool, how: str, tonight: str) -> dict[str, Any]:
    """One survival.jsonl line: whether a find held, how that was known, and when."""
    from tracker.models import utcnow

    return {
        "night": tonight,
        "at": utcnow().isoformat(timespec="seconds"),
        "gained_night": find.night,
        "kind": find.kind,
        "group": find.group,
        "project_id": find.project_id,
        "field": find.field,
        "value": plain(find.value),
        "verdict": HELD if held else RULED_OUT,
        "how": how,
    }


# --- the logs ---------------------------------------------------------------------------


def append(
    where: Path, name: str, lines: Sequence[dict[str, Any]], *, keep: int | None = None
) -> int:
    """Append `lines` to the log `name` in `where`; how many were written. Never raises.

    `keep` bounds a log nobody trims: only its newest `keep` lines stay.
    """
    if not lines:
        return 0
    path = where / name
    try:
        where.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            for line in lines:
                handle.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
        if keep is not None:
            held = path.read_text(encoding="utf-8").splitlines(keepends=True)
            if len(held) > keep:
                # Written whole beside the log and then put in its place, so a crash
                # part-way leaves the old log, never half of one.
                spare = path.with_name(path.name + ".new")
                spare.write_text("".join(held[-keep:]), encoding="utf-8")
                spare.replace(path)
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
    "CODE_PREFIX",
    "COMPANY_TYPES",
    "HELD",
    "KINDS",
    "OUTCOMES",
    "REREADABLE",
    "RULED_OUT",
    "SURVIVAL",
    "Chosen",
    "Find",
    "append",
    "asked",
    "chosen",
    "company_type",
    "company_type_of",
    "directory",
    "finds",
    "night_of",
    "outcome_lines",
    "plain",
    "previous_night",
    "read",
    "reread_finding",
    "same",
    "sample",
    "verdict",
]
