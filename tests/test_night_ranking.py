"""The ranking table: which rows a search pass takes first (stage 2 of the director's
rebuild).

A search pass chose its rows by a fixed rule that never asked whether a search there
was likely to find anything. These pin how the table estimates that from the outcome
log — each cell shrunk toward its parents, a find counted only as far as it held — and
how a pass's rows are ordered by it: less for every empty look in a row, a third kept for
rows no search pass has worked on, and a tenth drawn at random.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_cli import invoke
from tests.test_enrich import add_project
from tracker.db import init_db, session_scope
from tracker.night import groups, outcomes, ranking
from tracker.night.outcomes import COMPANY_TYPES, KINDS, Chosen
from tracker.night.record import ACT_ON
from tracker.vocab import PHASES


@pytest.fixture
def db(tmp_path: Path, migrated_copy, monkeypatch) -> Path:
    """A database `tracker init` has run on, as the CLI tests make one, and no shipped
    history: these tests give the table the record they mean it to read."""
    path = migrated_copy(tmp_path / "t.db")
    assert invoke(path, "init").exit_code == 0
    monkeypatch.setattr(ranking, "history", lambda: {})
    return path


# --- the table ---------------------------------------------------------------------------


def _line(pid: int, *, kind="pipeline", stage="construction", company="developer", gained=(),
          missing=("mw_planned", "expected_online"), night="20261219", attempts=None, new=False):  # fmt: skip
    return {
        "night": night,
        "kind": kind,
        "group": "A",
        "project_id": pid,
        "stage": stage,
        "company": company,
        "missing": list(missing),
        "attempts": attempts or {},
        "new_citation": new,
        "gained": list(gained),
        "values": dict.fromkeys(gained, 1.0),
    }


def test_a_cell_borrows_from_its_parents_with_the_weight_of_five_trials():
    lines = [_line(1, gained=("mw_planned",)), _line(2), _line(3, company="other")]
    found, hold = ranking.trials(lines, [])
    table = ranking.Table.build(found, hold)

    levels = table.chain("pipeline", "construction", "mw_planned", "0", False, "developer")
    assert [lv.trials for lv in levels] == [6, 3, 3, 3, 2]
    every = 1 / 6
    field = (1 + 5 * every) / (3 + 5)
    pass_field = (1 + 5 * field) / (3 + 5)
    stage = (1 + 5 * pass_field) / (3 + 5)
    cell = (1 + 5 * stage) / (2 + 5)
    assert levels[0].estimate == pytest.approx(every)
    assert levels[-1].estimate == pytest.approx(cell)

    unseen = table.chance("pipeline", "permitting", "mw_planned", "2+", True, "hyperscaler")
    assert unseen == pytest.approx(pass_field), "a cell nothing fell in is its parent's"
    assert table.chance("pipeline", "construction", "mw_planned", "0", False, "other") < cell


def test_a_find_counts_only_as_far_as_it_held():
    lines = [_line(1, gained=("mw_planned",)), _line(2, gained=("mw_planned",)), _line(3)]
    ruled_out = {"gained_night": "20261219", "project_id": 1, "field": "mw_planned",
                 "verdict": outcomes.RULED_OUT}  # fmt: skip
    found, _ = ranking.trials(lines, [ruled_out])
    successes = {(t.field, t.success) for t in found if t.field == "mw_planned"}
    # #1 was ruled out: a failure. #2 nobody re-read: it counts at the field's share of
    # re-read finds that held, 0 of 1, shrunk toward the share over every field (0).
    assert successes == {("mw_planned", 0.0)}

    kept = {**ruled_out, "verdict": outcomes.HELD}
    found, _ = ranking.trials(lines, [kept])
    assert sorted(t.success for t in found if t.field == "mw_planned") == [0.0, 1.0, 1.0]

    found, _ = ranking.trials(lines, [])
    assert sorted(t.success for t in found if t.field == "mw_planned") == [0.0, 1.0, 1.0], (
        "before any re-read, every find counts in full"
    )


def test_investment_is_never_scored():
    lines = [_line(1, missing=("investment_usd", "mw_planned"), gained=("investment_usd",))]
    found, _ = ranking.trials(lines, [])
    assert [t.field for t in found] == ["mw_planned"]


def test_a_rows_score_is_its_fields_chances_per_yuan():
    table = ranking.Table.build(ranking.trials([_line(1, gained=("mw_planned",))], [])[0])
    row = Chosen(9, "construction", "developer", ("mw_planned", "expected_online"))
    got = ranking.score(table, row, "pipeline", 0.5)
    assert got.expected == pytest.approx(sum(got.chances.values()))
    assert got.per_yuan == pytest.approx(got.expected / 0.5)
    assert ranking.score(table, row, "pipeline", None).per_yuan == pytest.approx(got.expected)


# --- the history it starts from ------------------------------------------------------------


def test_the_shipped_history_holds_counts_per_cell_and_nothing_else():
    """What the passes found before the outcome log began. The repo is public: a cell says
    what kind of row, never which one."""
    import datetime as dt
    import tomllib

    from tracker.config import seed_path

    data = tomllib.loads(seed_path(ranking.HISTORY).read_text(encoding="utf-8"))
    assert dt.date.fromisoformat(data["last_night"]) < dt.date(2026, 12, 22), (
        "the outcome log starts that night, and a night in both would count twice"
    )
    for kind, stage, name, looked, new, company, held, asked in data["cells"]:
        assert kind in KINDS and stage in PHASES and name in ACT_ON and company in COMPANY_TYPES
        assert looked in ("0", "1", "2+") and isinstance(new, bool)
        assert 0 <= held <= asked and asked > 0
    assert ranking.history()[()] == [
        sum(c[-2] for c in data["cells"]),
        sum(c[-1] for c in data["cells"]),
    ]


def test_the_table_ranks_from_its_first_night(tmp_path):
    """It started empty and would have ranked nothing for a week."""
    table = ranking.load(tmp_path)
    assert (table.trials, table.nights, table.passes) == (0, 0, {})
    never = table.chance("pipeline", "construction", "mw_planned", "0", False, "developer")
    twice = table.chance("pipeline", "construction", "mw_planned", "2+", True, "developer")
    assert never > 2 * twice > 0
    outcomes.append(tmp_path, outcomes.OUTCOMES, [_line(7), _line(7)])
    table = ranking.load(tmp_path)
    assert table.trials == 4 and table.passes == {7: 2}, "its own nights are added as they come"


def test_a_cell_of_the_history_weighs_no_more_than_its_cap():
    """So fresh nights still move it: 25 trials since weigh as much as all before."""
    cell = ("pipeline", "construction", "mw_planned", "0", False, "developer")
    before = dict.fromkeys(ranking.key_chain(*cell), (50.0, 100.0))
    assert ranking.Table(before=before).record(cell) == (12.5, 25.0)
    lines = [_line(i, missing=("mw_planned",)) for i in range(25)]  # looked for, not found
    table = ranking.Table.build(ranking.trials(lines, [])[0])
    table.before = before
    assert table.record(cell) == (12.5, 50.0)
    thin = ranking.Table(before={cell: (1.0, 4.0)})
    assert thin.record(cell) == (1.0, 4.0), "a thin cell counts as what it is"


# --- the order ---------------------------------------------------------------------------


def _rows(n: int, good: set[int]) -> list[Chosen]:
    """Rows looked for before, so none is in the share kept for rows never searched."""
    return [
        Chosen(
            pid,
            "construction",
            "developer" if pid in good else "other",
            ("mw_planned",),
            looked=True,
        )
        for pid in range(1, n + 1)
    ]


def _table() -> ranking.Table:
    lines = [_line(i, company="developer", gained=("mw_planned",), missing=("mw_planned",))
             for i in range(20)] + [_line(i, company="other", missing=("mw_planned",))
                                    for i in range(20, 40)]  # fmt: skip
    return ranking.Table.build(ranking.trials(lines, [])[0])


def test_a_pass_takes_the_best_first_and_a_tenth_at_random():
    rows = _rows(40, good=set(range(21, 41)))
    picked = ranking.choose(
        rows, kind="pipeline", limit=20, seed="n:A:pipeline", table=_table(), cost=0.2
    )

    ids = [got.project_id for got, _ in picked]
    hows = [how for _, how in picked]
    assert len(ids) == 20 and hows.count("random") == 2
    assert [i for i, how in enumerate(hows, 1) if how == "random"] == [10, 20]
    assert all(pid > 20 for pid, how in zip(ids, hows, strict=True) if how == "table")
    assert [pid for pid, how in zip(ids, hows, strict=True) if how == "table"] == list(
        range(21, 39)
    )
    assert all(
        pid in {39, 40, *range(1, 21)}
        for pid, how in zip(ids, hows, strict=True)
        if how == "random"
    )
    again = ranking.choose(
        rows, kind="pipeline", limit=20, seed="n:A:pipeline", table=_table(), cost=0.2
    )
    assert again == picked, "a night draws the same rows if it runs again"


def test_an_empty_table_keeps_the_passs_own_order_but_for_the_draw():
    rows = _rows(30, good=set())
    picked = ranking.choose(
        rows, kind="pipeline", limit=10, seed="s", table=ranking.Table(), cost=None
    )
    tops = [got.project_id for got, how in picked if how == "table"]
    assert tops == list(range(1, 10))
    assert ranking.show(ranking.Table())[-1].startswith("nothing recorded yet")


def test_a_boosted_row_moves_up_past_one_that_scores_alike():
    lines = [_line(i, company="developer", gained=("mw_planned",)) for i in range(10)] + [
        _line(100 + i, company="other", gained=("mw_planned",)) for i in range(10)
    ]
    found, hold = ranking.trials(lines, [])
    table = ranking.Table.build(found, hold)
    rows = [
        Chosen(1, "construction", "developer", ("mw_planned",), looked=True),
        Chosen(2, "construction", "other", ("mw_planned",), looked=True),
    ]

    def order(weights=None):
        got = ranking.choose(
            rows, kind="pipeline", limit=2, seed="s", table=table, cost=None, weights=weights
        )
        return [score.project_id for score, _ in got]

    assert order() == [1, 2], "alike, they keep the order they came in"
    assert order({2: 2.0}) == [2, 1]


def _picked(rows, limit, table=None) -> list[tuple[int, str]]:
    got = ranking.choose(
        rows, kind="enrich", limit=limit, seed="s", table=table or ranking.Table(), cost=None
    )
    return [(score.project_id, how) for score, how in got]


def test_a_third_of_the_picks_go_to_rows_never_searched_those_lacking_most_first():
    """666 campuses had had no search pass in 47 nights while one had had 64."""
    known = _rows(40, good=set(range(1, 41)))
    new = [
        Chosen(100 + i, "announced", "other", ("city",), lacks=lacks)
        for i, lacks in enumerate((1, 1, 2, 3, 4, 3, 2, 3))
    ]
    picked = _picked([*known, *new], 18, _table())

    kept = [pid for pid, how in picked if how == "unsearched"]
    assert kept == [103, 104, 105, 107, 100, 101], "three or more lacking first, then the rest"
    assert [place for place, (_, how) in enumerate(picked, 1) if how == "unsearched"] == [
        3, 6, 9, 12, 15, 17,
    ], "spread through the list, for a pass the money cuts short"  # fmt: skip
    assert len(picked) == 18 and len({pid for pid, _ in picked}) == 18

    short = _picked([*known, *new[:2]], 18, _table())
    assert [how for _, how in short].count("unsearched") == 2
    assert len(short) == 18, "what the share cannot fill, the table does"


def test_a_row_with_nothing_a_reader_acts_on_to_find_takes_no_kept_place():
    """Lacking only its investment, it is owed looks but can yield nothing counted here."""
    rows = [*_rows(9, good=set()), Chosen(50, "announced", "other", (), lacks=0)]
    assert "unsearched" not in [how for _, how in _picked(rows, 6)]


def test_a_row_the_outcome_log_saw_worked_on_is_not_a_row_never_searched():
    """An agent run that failed leaves no look on the row's notes. Without the log the row
    would take a kept place every night."""
    rows = [*_rows(9, good=set()), Chosen(50, "announced", "other", ("city",), lacks=3)]
    assert (50, "unsearched") in _picked(rows, 6)
    seen = ranking.Table(passes=ranking.empty_passes([_line(50, missing=("city",))]))
    assert "unsearched" not in [how for _, how in _picked(rows, 6, seen)]


def test_every_empty_look_in_a_row_divides_a_rows_score():
    """The table stops counting at two looks: one campus had been searched 64 times."""
    table = _table()

    def row(looks: int, pid: int = 1) -> Chosen:
        return Chosen(
            pid, "construction", "developer", ("mw_planned",), {"mw_planned": looks}, looked=True
        )

    two, eight = (ranking.score(table, row(n), "pipeline", None) for n in (2, 8))
    assert two.expected == eight.expected, "the forecast is the table's own"
    assert two.rank == pytest.approx(two.expected / 3)
    assert eight.rank == pytest.approx(eight.expected / 9)

    # Three passes the log saw end empty count too, though no look was recorded; a find
    # starts the count again, and a pass that asked for nothing counted says nothing.
    empty = [_line(1), _line(1), _line(1)]
    table.passes = ranking.empty_passes(empty)
    assert ranking.score(table, row(0), "pipeline", None).empty == 3
    assert ranking.empty_passes([*empty, _line(1, gained=("mw_planned",))]) == {1: 0}
    assert ranking.empty_passes([*empty, _line(1, missing=())]) == {1: 3}
    assert ranking.empty_passes([{"project_id": None}, _line(2, missing=())]) == {2: 0}


# --- the command line ----------------------------------------------------------------------


def _group_a(db: Path, n: int) -> tuple[list[int], list[int]]:
    """`n` campuses under construction; the ids in group A of draw `s`, developers and the
    rest, each in id order."""
    engine, _ = init_db(db)
    with session_scope(engine) as session:
        rows = [
            add_project(
                session,
                city=f"Town {i}",
                company="Compass Datacenters" if i % 2 else "Acme Holdings",
                phase="construction",
            )
            for i in range(n)
        ]
        built = [(row.id, row.company) for row in rows]
    in_a = [(pid, company) for pid, company in built if groups.group_of(pid, "s") == "A"]
    developers = [pid for pid, company in in_a if company.startswith("Compass")]
    others = [pid for pid, company in in_a if not company.startswith("Compass")]
    history = [
        _line(1000 + i, company="developer", gained=("mw_planned", "expected_online"))
        for i in range(10)
    ] + [_line(2000 + i, company="other", night="20200101") for i in range(10)]
    outcomes.append(db.parent / "runs", outcomes.OUTCOMES, history)
    return developers, others


def test_a_ranked_pass_takes_what_has_yielded_first(db, monkeypatch):
    from tracker.ingest import enrich as enrich_mod

    developers, others = _group_a(db, 24)
    assert len(developers) >= 2 and len(others) >= 2
    seen: list[list[int]] = []

    def run_many(session, project_ids, **kwargs):
        seen.append(list(project_ids))
        return enrich_mod.BatchReport()

    monkeypatch.setattr(enrich_mod, "run_many", run_many)
    args = ("enrich", "--select", "4", "--pipeline", "--group", "A", "--draw", "s", "--no-agent")

    result = invoke(db, *args, "--rank", "table")

    assert result.exit_code == 0, result.output
    (ids,) = seen
    assert sorted(ids) == sorted((developers + others)[:4]), "the developers, as the table says"
    assert (
        "in the ranking table's order, 1 of them kept for rows never searched and 0 drawn at"
        in " ".join(result.output.split())
    )


@pytest.mark.parametrize("dry", [False, True])
def test_a_ranked_passs_whole_order_is_kept_with_its_night(db, monkeypatch, dry):
    """The outcome log says what the rows worked on yielded; this says which rows the
    table put where, the ones it passed over among them."""
    from tracker.ingest import enrich as enrich_mod

    developers, others = _group_a(db, 24)
    monkeypatch.setattr(enrich_mod, "run_many", lambda *a, **k: enrich_mod.BatchReport())
    monkeypatch.setattr(outcomes, "night_of", lambda ledger: "20261224")
    result = invoke(
        db, "enrich", "--select", "4", "--pipeline", "--group", "A", "--draw", "s",
        "--no-agent", "--rank", "table", *(("--dry-run",) if dry else ()),
    )  # fmt: skip

    assert result.exit_code == 0, result.output
    lines = outcomes.read(db.parent / "runs", ranking.ORDERS)
    if dry:
        assert lines == [], "a dry run orders nothing for real"
        return
    (line,) = lines
    assert (line["night"], line["kind"], line["group"]) == ("20261224", "pipeline", "A")
    assert line["candidates"] == len(line["order"]) == len(developers + others)
    assert [entry[0] for entry in line["order"]] == developers + others, "best first"
    assert sorted(entry[3] for entry in line["order"] if entry[3]) == [
        "table", "table", "table", "unsearched",
    ]  # fmt: skip


def test_the_kept_orders_are_bounded(tmp_path, monkeypatch):
    for n in range(5):
        outcomes.append(tmp_path, ranking.ORDERS, [{"n": n}], keep=3)
    assert outcomes.read(tmp_path, ranking.ORDERS) == [{"n": 2}, {"n": 3}, {"n": 4}]
    assert [p.name for p in tmp_path.iterdir()] == [ranking.ORDERS], "nothing left beside it"

    monkeypatch.setattr(ranking, "ORDER_KEPT", 2)
    rows, table = _rows(5, good=set()), ranking.Table()
    drawn = [(ranking.score(table, rows[4], "enrich", None), "random")]
    line = ranking.ranked_line(
        rows, drawn, night="20261224", kind="enrich", group="A", table=table, cost=None
    )
    assert line["candidates"] == 5
    assert [(entry[0], entry[3]) for entry in line["order"]] == [(1, ""), (2, ""), (5, "random")], (
        "a pick from below the kept part is kept too: it is what tests the low ranks"
    )


def test_a_ranked_pass_keeps_the_file_of_orders_bounded(db, monkeypatch):
    from tracker.ingest import enrich as enrich_mod

    _group_a(db, 24)
    runs = db.parent / "runs"
    outcomes.append(runs, ranking.ORDERS, [{"night": "20261222"}, {"night": "20261223"}])
    monkeypatch.setattr(enrich_mod, "run_many", lambda *a, **k: enrich_mod.BatchReport())
    monkeypatch.setattr(outcomes, "night_of", lambda ledger: "20261224")
    monkeypatch.setattr(ranking, "ORDERS_KEPT", 2)
    result = invoke(
        db, "enrich", "--select", "4", "--pipeline", "--group", "A", "--draw", "s",
        "--no-agent", "--rank", "table",
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    kept = [line["night"] for line in outcomes.read(runs, ranking.ORDERS)]
    assert kept == ["20261223", "20261224"]


def test_the_analysts_segment_leaves_out_the_rows_it_names(db, monkeypatch):
    from tracker.ingest import enrich as enrich_mod

    developers, others = _group_a(db, 24)
    seen: list[list[int]] = []

    def run_many(session, project_ids, **kwargs):
        seen.append(list(project_ids))
        return enrich_mod.BatchReport()

    monkeypatch.setattr(enrich_mod, "run_many", run_many)
    result = invoke(
        db, "enrich", "--select", "4", "--pipeline", "--group", "A", "--draw", "s",
        "--no-agent", "--rank", "table", "--segment", "exclude:company_type=developer",
    )  # fmt: skip

    assert result.exit_code == 0, result.output
    (ids,) = seen
    assert sorted(ids) == sorted(others[:4]), "no developer, though the table puts them first"
    assert f"{len(developers)} row(s) left out, 0 moved up" in result.output


@pytest.mark.parametrize(
    "args",
    [
        ("--select", "4", "--pipeline", "--group", "A", "--draw", "s", "--segment",
         "exclude:stage=announced"),
        ("--select", "4", "--pipeline", "--group", "A", "--draw", "s", "--rank", "table",
         "--segment", "exclude:colour=red"),
    ],
    ids=["no ranking", "a key it does not know"],
)  # fmt: skip
def test_a_segment_given_wrongly_is_refused(db, args):
    assert invoke(db, "enrich", *args).exit_code == 2


@pytest.mark.parametrize(
    "args",
    [
        ("--select", "4", "--pipeline", "--rank", "table"),
        ("--select", "4", "--group", "A", "--draw", "s", "--rank", "table"),
        ("--select", "4", "--pipeline", "--group", "A", "--draw", "s", "--rank", "best"),
    ],
    ids=["no group", "no search pass", "an unknown order"],
)
def test_a_ranking_asked_for_wrongly_is_refused(db, args):
    assert invoke(db, "enrich", *args).exit_code == 2


def test_the_table_and_a_rows_score_can_be_read(db):
    developers, _ = _group_a(db, 24)

    shown = invoke(db, "director", "ranking")
    assert shown.exit_code == 0, shown.output
    assert "field(s) asked for, over 2 night(s)" in shown.output
    assert "no find re-read yet" in shown.output

    explained = invoke(db, "director", "ranking", "--row", str(developers[0]), "--kind", "pipeline")
    assert explained.exit_code == 0, explained.output
    assert f"#{developers[0]}: construction, developer" in explained.output
    assert "expected" in explained.output and "every field" in explained.output


# --- a log it cannot read --------------------------------------------------------------------


def test_a_line_it_cannot_read_is_left_out_not_fatal():
    bad = [
        {"night": "20261219", "project_id": "abc", "missing": ["mw_planned"]},
        {"night": "20261219", "project_id": 2, "missing": ["mw_planned"], "attempts": "x"},
        {"night": "20261219", "project_id": 3, "gained": 7, "values": None},
    ]
    found, _ = ranking.trials([*bad, _line(4, gained=("mw_planned",))], [{"field": None}])
    assert {t.field for t in found} == {"mw_planned", "expected_online"}
    assert outcomes.sample(bad, [{"project_id": "x"}], tonight="20261220", n=4) == []


def test_a_table_that_cannot_be_applied_leaves_the_pass_its_own_order(db, monkeypatch):
    from tracker.ingest import enrich as enrich_mod

    developers, others = _group_a(db, 24)
    seen: list[list[int]] = []

    def run_many(session, project_ids, **kwargs):
        seen.append(list(project_ids))
        return enrich_mod.BatchReport()

    def broken(where):
        raise ValueError("a torn line")

    monkeypatch.setattr(enrich_mod, "run_many", run_many)
    monkeypatch.setattr(ranking, "load", broken)
    result = invoke(
        db, "enrich", "--select", "4", "--pipeline", "--group", "A", "--draw", "s",
        "--no-agent", "--rank", "table",
    )  # fmt: skip

    assert result.exit_code == 0, result.output
    assert seen == [sorted(developers + others)[:4]], "the pass's own order: by id"
    assert "could not be applied" in result.output
