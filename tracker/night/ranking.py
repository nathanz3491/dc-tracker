"""Which rows a search pass should take first: what rows like each have yielded, per yuan.

A search pass chooses its rows by a fixed rule — the pipeline pass the largest campuses
first, the T2 pass the rows fewest fields short of T2 — and neither rule asks whether a
search is likely to find anything. The outcome log (`tracker.night.outcomes`) records,
for every row a pass worked on, what it lacked when chosen and what it gained. This
module turns that record into a table, and the table into an order.

**The table.** For each field a reader acts on, the chance that a search adds a cited
value that holds, in cells by the pass, the row's stage, the field, how often the field
had been looked for in vain (never, once, twice or more), whether an article had come
out since the last look, and the kind of company that runs the row. A cell seen a
handful of times is mostly noise, so each borrows from the cell above it with the
weight of five trials (`PRIOR`): the full cell from its pass, stage and field; that from
its pass and field; that from the field alone; that from every field together. A cell
nothing has fallen in yet is its parent's estimate.

**Held, not merely found.** A find the survival check ruled out counts as a failure and
one it kept as a success. A find nobody re-read counts at the share of re-read finds on
its field that held (`HoldRates`), so a field whose finds are often wrong is worth less
even where nobody checked; before any check, every find counts in full. Investment is
not a field a reader acts on (`record.ACT_ON`) and scores nothing: the search agent's
own investment figures are never set, and they were 0 of 5 right when they were.

**Where it starts.** From what the passes found on the 41 nights before the outcome log
began, counted per cell and shipped with the code (`seed/search-yield.toml`), so it
orders rows from its first night. A cell of that history counts as at most
`HISTORY_CAP` trials, and the nights' own outcomes are added to it in full.

**The order.** A row's score is the sum of its missing fields' chances — the values a
search there is expected to add and keep — divided by what the pass has cost a row
over recent nights (the step record's median), so it reads as values per yuan. Within
one pass the divisor is the same for every row and changes no order; it makes scores
comparable across passes. The score is then divided by one plus the row's empty looks in
a row (`Score.empty`), because the table stops counting at two: a campus's first pass
filled a field 35% of the time and one after five empty ones 1%. A pass takes its rows best
first, with two shares set aside and spread through the list, so a pass the money cuts
short still has its part of each:

* **a third for rows no search pass has ever worked on** (`UNSEARCHED`), those lacking
  three or more of the fields a reader acts on first (`MANY`). From 11-06 to 12-22 one
  campus had 64 passes, which found nothing, and 666 that lacked such a field had none. On
  past nights a first look added 0.9 values to a row lacking three or more, 0.5 to one
  lacking two and 0.4 to one lacking one;
* **a tenth drawn at random from the rest** (`EXPLORE`), seeded by the night and the
  group so a night is reproducible: without them the table would only ever learn about
  the rows it already favours.

**How well it orders.** Fitted to the nights up to 12-12 and tried on the 34 passes of
12-13 to 12-22, the first half of each pass in this order held 176 of the 224 values
found, 0.23 a row; the first half of the order those passes ran in held 72, 0.10 a row.
Not all of that is choosing better. What a pass's early rows leave of its articles goes to
its later ones, and the rows this order puts first had read 4.4 pages each against 2.5: per
yuan it found 1.6 times as much there, and a third to two fifths more when each order stops
at half the pass's cost. Per yuan is what the morning report compares the groups on. It
re-orders rows the old rule had chosen, so it says little about rows never tried.

**What it is not.** The survival verdicts are the loop judging itself, so the table only
orders rows. It never decides what a value is and never promotes a model, a prompt or a
rule, and only group A's passes use it (`groups.RANKED_GROUPS`): group B keeps today's
order, and the comparison between the two is how the table's worth is measured. Each
order is kept with its night (`ranked_line`), so it can be judged later on the rows it
passed over as well as on those it took.
"""

from __future__ import annotations

import functools
import random
import tomllib
from collections import defaultdict, deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from tracker.night import outcomes
from tracker.night import record as record_mod
from tracker.night.record import ACT_ON

#: Pseudo-trials a cell borrows from its parent: its own five trials weigh as much as
#: everything above it.
PRIOR: Final = 5.0
#: The share of a pass's picks drawn at random from the rows the table did not choose.
EXPLORE: Final = 0.1
#: The share of a pass's picks kept for rows no search pass has ever worked on.
UNSEARCHED: Final = 1 / 3
#: Rows lacking at least this many of the fields a reader acts on go first in that share.
MANY: Final = 3

#: What the search passes found before the outcome log began, counted per cell.
HISTORY: Final = "search-yield.toml"
#: The most trials one cell of that history counts as, so fresh nights still move it: a
#: cell seen 25 times since weighs as much as everything before. The order hardly depends
#: on it: any cap from 5 trials to none put 172 to 177 of the 224 values in the first
#: halves of the passes it was tried on.
HISTORY_CAP: Final = 25.0

#: The dated orders of the ranked passes, beside the outcome log.
ORDERS: Final = "search-ranking.jsonl"
#: Candidates kept of one pass's order, best first (its picks from further down too), and
#: passes kept in the file: about three months of nights in under 3 MB.
ORDER_KEPT: Final = 300
ORDERS_KEPT: Final = 400

#: What each level of a cell's key is, coarsest first.
LEVELS: Final = ("every field", "field", "pass, field", "pass, stage, field", "cell")


def bucket(attempts: int) -> str:
    """Fruitless looks so far, as the table counts them: `0`, `1` or `2+`."""
    return "0" if attempts <= 0 else "1" if attempts == 1 else "2+"


@dataclass(frozen=True)
class Trial:
    """One field of one row a pass worked on, and how far it came to a value that held."""

    kind: str
    stage: str
    field: str
    attempts: str
    new_citation: bool
    company: str
    #: 1 for a value that held, 0 for none, between for a find nobody re-read.
    success: float

    def cells(self) -> tuple[tuple[Any, ...], ...]:
        """The cells it counts in, coarsest first (`LEVELS`)."""
        return key_chain(
            self.kind, self.stage, self.field, self.attempts, self.new_citation, self.company
        )


def key_chain(
    kind: str, stage: str, name: str, attempts: str, new_citation: bool, company: str
) -> tuple[tuple[Any, ...], ...]:
    return (
        (),
        (name,),
        (kind, name),
        (kind, stage, name),
        (kind, stage, name, attempts, bool(new_citation), company),
    )


@dataclass
class HoldRates:
    """The share of re-read finds that held, per field, each shrunk toward the share
    over every field; 1 before anything was re-read."""

    held: dict[str, int] = field(default_factory=dict)
    judged: dict[str, int] = field(default_factory=dict)

    @classmethod
    def of(cls, verdicts: Iterable[Mapping[str, Any]]) -> HoldRates:
        out = cls()
        for v in verdicts:
            name = str(v.get("field", ""))
            out.judged[name] = out.judged.get(name, 0) + 1
            if v.get("verdict") == outcomes.HELD:
                out.held[name] = out.held.get(name, 0) + 1
        return out

    @property
    def overall(self) -> float:
        n = sum(self.judged.values())
        return sum(self.held.values()) / n if n else 1.0

    def rate(self, name: str) -> float:
        return (self.held.get(name, 0) + PRIOR * self.overall) / (self.judged.get(name, 0) + PRIOR)


def trials(
    lines: Iterable[Mapping[str, Any]], verdicts: Sequence[Mapping[str, Any]]
) -> tuple[list[Trial], HoldRates]:
    """Every field of every outcome line, with how far it came to a value that held.

    A line in a shape this code cannot read is left out rather than stopping the pass
    that asked: a ranking built without it is still a ranking.
    """
    hold = HoldRates.of(verdicts)
    known: dict[tuple[str, int, str], bool] = {}
    for v in verdicts:
        try:
            key = (str(v.get("gained_night", "")), int(v.get("project_id", 0)), str(v["field"]))
        except (KeyError, TypeError, ValueError):
            continue
        known[key] = v.get("verdict") == outcomes.HELD
    out: list[Trial] = []
    for line in lines:
        try:
            out += _trials_of(line, known, hold)
        except (AttributeError, TypeError, ValueError):
            continue
    return out, hold


def _trials_of(
    line: Mapping[str, Any], known: Mapping[tuple[str, int, str], bool], hold: HoldRates
) -> list[Trial]:
    night, pid = str(line.get("night", "")), int(line.get("project_id", 0))
    gained = set(line.get("gained") or ())
    tries = line.get("attempts") or {}
    out = []
    for name in line.get("missing") or ():
        if name not in ACT_ON:
            continue
        if name in gained:
            held = known.get((night, pid, name))
            success = hold.rate(name) if held is None else float(held)
        else:
            success = 0.0
        out.append(
            Trial(
                kind=str(line.get("kind", "")),
                stage=str(line.get("stage", "")),
                field=name,
                attempts=bucket(int(tries.get(name, 0) or 0)),
                new_citation=bool(line.get("new_citation")),
                company=str(line.get("company", "")),
                success=success,
            )
        )
    return out


@dataclass(frozen=True)
class Level:
    """One level of a cell's estimate: what fell in it, and what it came to."""

    name: str
    key: tuple[Any, ...]
    successes: float
    trials: float
    estimate: float


#: Successes and trials per cell, at every level of `LEVELS`.
Counts = Mapping[tuple[Any, ...], Sequence[float]]


@functools.cache
def history() -> Counts:
    """What the passes found before the outcome log began (`HISTORY`), at every level."""
    from tracker.config import seed_path

    data = tomllib.loads(seed_path(HISTORY).read_text(encoding="utf-8"))
    counts: dict[tuple[Any, ...], list[float]] = defaultdict(lambda: [0.0, 0.0])
    for *cell, held, asked in data["cells"]:
        for key in key_chain(*cell):
            counts[key][0] += held
            counts[key][1] += asked
    return dict(counts)


def empty_passes(lines: Iterable[Mapping[str, Any]]) -> dict[int, int]:
    """Each row's search passes in a row that found nothing, by the outcome log.

    A row the log has no line for is absent. A pass that asked the row for nothing a
    reader acts on worked on it and counts as neither.
    """
    out: dict[int, int] = {}
    for line in lines:
        try:
            pid = int(line["project_id"])
        except (KeyError, TypeError, ValueError):
            continue
        out.setdefault(pid, 0)
        if line.get("missing"):
            out[pid] = 0 if line.get("gained") else out[pid] + 1
    return out


@dataclass
class Table:
    """What rows of each kind have yielded: the nights' own record, over the history's."""

    #: The outcome log's successes and trials per cell.
    counts: Counts = field(default_factory=dict)
    hold: HoldRates = field(default_factory=HoldRates)
    nights: int = 0
    #: The history's, each cell weighing at most `HISTORY_CAP` trials; empty for none.
    before: Counts = field(default_factory=dict)
    #: Each row's empty passes in a row, for the rows the outcome log knows.
    passes: Mapping[int, int] = field(default_factory=dict)

    @classmethod
    def build(cls, found: Iterable[Trial], hold: HoldRates | None = None, nights: int = 0) -> Table:
        counts: dict[tuple[Any, ...], list[float]] = defaultdict(lambda: [0.0, 0.0])
        for trial in found:
            for key in trial.cells():
                counts[key][0] += trial.success
                counts[key][1] += 1
        return cls(dict(counts), hold or HoldRates(), nights)

    @property
    def trials(self) -> int:
        return int(self.counts.get((), [0.0, 0.0])[1])

    def record(self, key: tuple[Any, ...]) -> tuple[float, float]:
        """Successes and trials behind one cell, the history's share capped."""
        successes, n = self.counts.get(key, (0.0, 0.0))
        held, asked = self.before.get(key, (0.0, 0.0))
        weight = min(1.0, HISTORY_CAP / asked) if asked else 0.0
        return successes + held * weight, n + asked * weight

    def chain(
        self, kind: str, stage: str, name: str, attempts: str, new_citation: bool, company: str
    ) -> list[Level]:
        """A cell's estimate level by level, coarsest first: each level's own record,
        shrunk toward the one above it by `PRIOR` trials."""
        out: list[Level] = []
        estimate = 0.0
        keys = key_chain(kind, stage, name, attempts, new_citation, company)
        for level, key in zip(LEVELS, keys, strict=True):
            successes, n = self.record(key)
            if not out:
                estimate = successes / n if n else 0.0
            else:
                estimate = (successes + PRIOR * estimate) / (n + PRIOR)
            out.append(Level(level, key, successes, n, estimate))
        return out

    def chance(
        self, kind: str, stage: str, name: str, attempts: str, new_citation: bool, company: str
    ) -> float:
        """The chance a search adds a value that holds, for one field of one kind of row."""
        return self.chain(kind, stage, name, attempts, new_citation, company)[-1].estimate


def load(where: Path) -> Table:
    """The table from the history and the outcome log and survival verdicts in `where`."""
    lines = outcomes.read(where)
    found, hold = trials(lines, outcomes.read(where, outcomes.SURVIVAL))
    table = Table.build(found, hold, nights=len({line.get("night") for line in lines}))
    table.before, table.passes = history(), empty_passes(lines)
    return table


def cost_per_row(where: Path, kind: str) -> float | None:
    """Yuan a row of a `kind` pass has cost, the median over recent nights of the step
    record (`record.prices`), or None when the record has not priced the kind."""
    price = record_mod.prices(record_mod.read(where / record_mod.FILENAME)).get(kind)
    if price is None or price.cny is None or price.cny[1] <= 0:
        return None
    return price.cny[1]


# --- a row's score, and a pass's order ------------------------------------------------


@dataclass(frozen=True)
class Score:
    """What a search on one row is expected to add and keep, and per yuan."""

    project_id: int
    #: The chance per missing field.
    chances: Mapping[str, float]
    #: Yuan a row of its pass has cost, or None when unpriced.
    cost: float | None
    #: Looks in a row that found nothing here: the most any missing field has had, as the
    #: row's notes record them, or the passes the outcome log saw end empty if more.
    empty: int = 0

    @property
    def expected(self) -> float:
        return sum(self.chances.values())

    @property
    def per_yuan(self) -> float:
        return self.expected / self.cost if self.cost else self.expected

    @property
    def rank(self) -> float:
        """What the order goes by: values per yuan, less for every empty look in a row."""
        return self.per_yuan / (1 + self.empty)


def score(table: Table, row: outcomes.Chosen, kind: str, cost: float | None) -> Score:
    return Score(
        row.project_id,
        {
            name: table.chance(
                kind,
                row.stage,
                name,
                bucket(int(row.attempts.get(name, 0))),
                row.new_citation,
                row.company,
            )
            for name in row.missing
        },
        cost,
        max(table.passes.get(row.project_id, 0), *map(int, row.attempts.values()), 0),
    )


def choose(
    rows: Sequence[outcomes.Chosen],
    *,
    kind: str,
    limit: int | None,
    seed: str,
    table: Table,
    cost: float | None,
    weights: Mapping[int, float] | None = None,
) -> list[tuple[Score, str]]:
    """A pass's rows in the order it takes them, each marked with what chose it: `table`,
    `unsearched` or `random`.

    The best first (`Score.rank`); rows that score alike keep the order they came in
    (the pass's own rule), so an empty table changes nothing but the two shares set aside.
    `weights` multiplies a row's score for the order by its id: the morning analyst's
    boosted segments (`powers.segment_score`); a row with none counts once.

    A third of the picks are the best of the rows no search pass has worked on
    (`UNSEARCHED`: no look on the row's notes, no line in the outcome log), those lacking
    `MANY` fields first; what that share cannot fill goes to the table. A tenth are drawn
    at random from the rows left out, seeded by `seed` (the night, the group and the
    pass). Every tenth place goes to a draw and every other third one to an unsearched row.
    """
    scored = [score(table, row, kind, cost) for row in rows]
    weight = weights or {}
    ordered = sorted(
        range(len(scored)),
        key=lambda i: -scored[i].rank * weight.get(scored[i].project_id, 1.0),
    )
    n = len(ordered) if limit is None else min(limit, len(ordered))
    new = [
        i
        for i in ordered
        if rows[i].missing and not rows[i].looked and rows[i].project_id not in table.passes
    ]
    new = sorted(new, key=lambda i: rows[i].lacks < MANY)[: round(n * UNSEARCHED)]
    kept = set(new)
    known = [i for i in ordered if i not in kept]
    explore = round(n * EXPLORE)
    left = known[n - explore - len(new) :]
    queues = {
        "random": deque(random.Random(seed).sample(left, min(explore, len(left)))),
        "unsearched": deque(new),
        "table": deque(known[: n - explore - len(new)]),
    }
    out: list[tuple[Score, str]] = []
    for place in range(1, n + 1):
        due = (
            "random"
            if place % round(1 / EXPLORE) == 0
            else "unsearched"
            if place % round(1 / UNSEARCHED) == 0
            else "table"
        )
        how = next(h for h in (due, "table", "unsearched", "random") if queues[h])
        out.append((scored[queues[how].popleft()], how))
    return out


def ranked_line(
    rows: Sequence[outcomes.Chosen],
    picked: Sequence[tuple[Score, str]],
    *,
    night: str,
    kind: str,
    group: str,
    table: Table,
    cost: float | None,
) -> dict[str, Any]:
    """One pass's order as `ORDERS` keeps it, best first: a candidate's id, the values
    expected of it, its empty looks, and what chose it ("" for a row passed over).

    The outcome log says what the rows worked on yielded; this says which rows the table
    put where, so a row it passed over and a later pass filled can be counted against it.
    The best `ORDER_KEPT` and every pick below them: the random ones are the only fair test
    of what the table ranks low, and of the 523 candidates on 12-23 one of four was past 300.
    """
    how = {got.project_id: why for got, why in picked}
    scored = sorted((score(table, row, kind, cost) for row in rows), key=lambda s: -s.rank)
    return {
        "night": night,
        "kind": kind,
        "group": group,
        "candidates": len(scored),
        "order": [
            [s.project_id, round(s.expected, 3), s.empty, how.get(s.project_id, "")]
            for place, s in enumerate(scored)
            if place < ORDER_KEPT or s.project_id in how
        ],
    }


# --- reading it -------------------------------------------------------------------------


def _cell(key: tuple[Any, ...]) -> str:
    """A cell's key in words: pass · stage · field · looked for · new article · company."""
    if len(key) < 6:
        return " · ".join(map(str, key)) or "every field"
    kind, stage, name, attempts, new, company = key
    looked = {"0": "never looked for", "1": "looked for once"}.get(attempts, "looked for 2+ times")
    return (
        f"{kind} · {stage or '?'} · {name} · {looked} · "
        f"{'an article since' if new else 'no article since'} · {company or '?'}"
    )


def show(table: Table, *, top: int = 15) -> list[str]:
    """The table in a few lines: how much it rests on, each field's chance, and the
    cells with the highest chance among those something has fallen in."""
    held, judged = sum(table.hold.held.values()), sum(table.hold.judged.values())
    out = [
        f"{table.trials:,} field(s) asked for, over {table.nights} night(s); "
        + (
            f"{held} of {judged} re-read finds held ({held / judged:.0%})"
            if judged
            else "no find re-read yet, so every find counts as held"
        )
    ]
    if table.before:
        out.append(
            f"over a history of {table.before[()][1]:,.0f} asked before the log began "
            f"(`{HISTORY}`), each cell of it counting as at most {HISTORY_CAP:.0f}"
        )
    if not table.record(())[1]:
        return [*out, "nothing recorded yet: every row scores 0 and keeps its pass's own order"]
    out.append("the chance a search adds a value that holds, by field:")
    for name in ACT_ON:
        successes, n = table.record((name,))
        if n:
            since, before = (c.get((name,), (0, 0))[1] for c in (table.counts, table.before))
            out.append(
                f"  {name:<16} {successes / n:5.2f}  ({since:.0f} asked"
                + (f", {before:,.0f} in the history)" if before else ")")
            )
    fine = [key for key in {**table.before, **table.counts} if len(key) == 6]
    best = sorted(fine, key=lambda key: -table.chance(*key))[:top]
    if best:
        out.append(
            f"the {len(best)} cell(s) with the highest chance (each shrunk toward its parents):"
        )
        for key in best:
            successes, n = table.record(key)
            out.append(f"  {table.chance(*key):5.2f}  {_cell(key)}  ({successes:.1f} of {n:.0f})")
    return out


def explain(table: Table, row: outcomes.Chosen, kind: str, cost: float | None) -> list[str]:
    """One row's score, field by field, with every level each chance borrows from."""
    got = score(table, row, kind, cost)
    out = [
        f"#{row.project_id}: {row.stage or 'no stage'}, {row.company}, scored for the {kind} pass"
    ]
    if not row.missing:
        out.append("  it lacks no field this pass asks for and a reader acts on: it scores 0")
    for name in row.missing:
        tries = int(row.attempts.get(name, 0))
        looked = {0: "never looked for", 1: "looked for once"}.get(
            tries, f"looked for {tries} times"
        )
        new = "an article since the last look" if row.new_citation else "no article since"
        out.append(f"  {name} ({looked}, {new}): {got.chances[name]:.3f}")
        levels = table.chain(kind, row.stage, name, bucket(tries), row.new_citation, row.company)
        out.append(
            "    "
            + " -> ".join(
                f"{lv.name} {lv.successes:.1f}/{lv.trials:.0f} = {lv.estimate:.3f}" for lv in levels
            )
        )
    tail = (
        f"÷ ¥{cost:.3f} a row = {got.per_yuan:.2f} per yuan"
        if cost
        else "no price on record for this pass, so values per row"
    )
    out.append(f"  expected {got.expected:.3f} value(s) that hold; {tail}")
    if got.empty:
        out.append(
            f"  ÷ {1 + got.empty} for {got.empty} empty look(s) in a row: {got.rank:.2f} in the order"
        )
    elif not row.looked and row.project_id not in table.passes:
        out.append(
            f"  no search pass has worked on it: a third of the picks are kept for rows like it, "
            f"those lacking {MANY} or more fields first (it lacks {row.lacks})"
        )
    return out


__all__ = [
    "EXPLORE",
    "HISTORY",
    "HISTORY_CAP",
    "LEVELS",
    "MANY",
    "ORDERS",
    "ORDERS_KEPT",
    "ORDER_KEPT",
    "PRIOR",
    "UNSEARCHED",
    "HoldRates",
    "Level",
    "Score",
    "Table",
    "Trial",
    "bucket",
    "choose",
    "cost_per_row",
    "empty_passes",
    "explain",
    "history",
    "key_chain",
    "load",
    "ranked_line",
    "score",
    "show",
    "trials",
]
