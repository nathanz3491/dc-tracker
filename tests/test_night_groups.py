"""The test groups and the money kept for upkeep (stage 1 of the director's rebuild).

From 11-05 to 12-19 a model planned every other night and nothing could tell whether it
helped: night-to-night noise in what the search passes found (about 22 values a night,
give or take 17) hid any effect. Running each pass once per group of rows, and
comparing the groups on the same night, cancels the news and the money that move both.
And on 2026-12-15 the night reached its money ceiling before the re-read of articles an
old prompt had read, because the search passes in front of it took the money.
"""

from __future__ import annotations

import datetime as dt
import types

import pytest

from tests.test_enrich import add_project
from tests.test_fixed_nights import _options
from tests.test_overnight import go, make
from tracker.night import groups, record, steps
from tracker.night.record import Price, StepRecord
from tracker.overnight import Night, Spent

# --- the draw ------------------------------------------------------------------------


def test_a_rows_group_is_fixed_by_the_draw_and_splits_the_rows_about_evenly():
    drawn = [groups.group_of(i, "salt") for i in range(1, 2001)]
    assert drawn == [groups.group_of(i, "salt") for i in range(1, 2001)], "never changes"
    assert 900 < drawn.count("A") < 1100
    assert [groups.group_of(i, "another") for i in range(1, 2001)] != drawn


def test_the_draw_is_made_once_and_kept(tmp_path):
    first = groups.load(tmp_path, dt.date(2026, 12, 20))
    assert groups.load(tmp_path, dt.date(2026, 12, 25)) == first
    assert first.drawn == "2026-12-20"


def test_the_group_whose_pass_runs_first_alternates_by_night():
    """The second pass of a pair is the one a money ceiling cuts short."""
    tonight, tomorrow = groups.order(dt.date(2026, 12, 20)), groups.order(dt.date(2026, 12, 21))
    assert tonight != tomorrow and sorted(tonight) == sorted(tomorrow) == ["A", "B"]


# --- the schedule ----------------------------------------------------------------------


def test_each_search_pass_runs_once_per_group_on_its_share():
    plan = steps.fixed_round(_options(), 1, order=("B", "A"))
    passes = [(s.kind, s.group, s.size, s.budget) for s in plan if s.kind in steps.SELECTING]
    assert passes == [
        ("pipeline", "B", 23, 90),
        ("pipeline", "A", 22, 90),
        ("enrich", "B", 38, 150),
        ("enrich", "A", 37, 150),
    ]
    whole = [s for s in steps.fixed_round(_options(), 1) if s.kind in steps.SELECTING]
    assert [(s.kind, s.group, s.size) for s in whole] == [("pipeline", "", 45), ("enrich", "", 75)]


def test_a_group_pass_asks_only_for_its_groups_rows():
    context = steps.Context(types.SimpleNamespace(), 2, "", draw="salt")
    step = steps.Step("enrich", size=37, budget=150, fresh=True, group="A")
    (command,) = steps.commands(step, context)
    assert command.args[-5:] == ("--fresh", "--group", "A", "--draw", "salt")
    assert "group A" in steps.label(step, context)


def _pass(group: str, result: int, round_: int = 1) -> StepRecord:
    return StepRecord(
        night="n", mode="fixed", round=round_, index=1, kind="pipeline", origin="fixed",
        size=22, started="", result=result, exits=[0], group=group,
    )  # fmt: skip


def test_a_rounds_group_passes_are_judged_as_the_one_pass_they_stand_for():
    def paying(records):
        return Night.paying(types.SimpleNamespace(records=records))

    assert paying([_pass("A", 3), _pass("B", 3)]) == {"pipeline"}, "3 and 3 are a pass of 6"
    assert paying([_pass("A", 2), _pass("B", 2)]) == set()
    six = [_pass(g, 9, round_=r) for r in range(1, steps.FIXED_PASSES + 1) for g in "AB"]
    assert paying(six) == set(), "the ceiling on passes counts rounds, not groups"


def test_a_group_takes_only_its_own_rows(session):
    built = [
        add_project(session, city=f"Town {i}", company=f"Co {i}", phase="construction", mw_planned=100.0 + i)
        for i in range(12)
    ]  # fmt: skip
    from tracker.ingest import enrich

    a = enrich.select_pipeline(session, None, keep=lambda pid: groups.group_of(pid, "s") == "A")
    b = enrich.select_pipeline(session, None, keep=lambda pid: groups.group_of(pid, "s") == "B")
    assert sorted(a + b) == sorted(p.id for p in built) and not set(a) & set(b)
    assert all(groups.group_of(pid, "s") == "A" for pid in a)


# --- the report ----------------------------------------------------------------------------


def _measured(night: str, group: str, cny: float, before: int, after: int) -> StepRecord:
    return StepRecord(
        night=night, mode="fixed", round=1, index=1, kind="enrich", origin="fixed", size=37,
        started="", cny=cny, group=group, before={"acton": before}, after={"acton": after},
    )  # fmt: skip


def test_the_groups_are_compared_night_by_night_from_the_draw():
    records = [
        _measured("20261219-180100", "A", 9.0, 100, 190),  # before the draw: not counted
        _measured("20261220-180100", "A", 2.0, 100, 110),
        _measured("20261220-180100", "B", 2.0, 100, 106),
        _measured("20261221-180100", "A", 2.0, 100, 108),
        _measured("20261221-180100", "B", 2.0, 100, 104),
        _measured("20261222-180100", "A", 1.0, 100, 105),
        _measured("20261222-180100", "B", 1.0, 100, 103),
    ]
    text = "\n".join(record.group_report(records, "2026-12-20", "20261222-180100"))
    assert "tonight A: 1 pass(es), ¥1.00, 5 value(s)" in text
    assert "since the draw A: ¥5.00, 23 value(s), 4.6 per yuan" in text
    assert "A less B, per yuan, over 3 night(s): +2.00" in text


def test_a_pass_without_its_counts_is_left_out_of_cost_and_yield():
    unmeasured = StepRecord(
        night="20261220-180100", mode="fixed", round=1, index=1, kind="enrich",
        origin="fixed", size=37, started="", cny=5.0, group="A",
    )  # fmt: skip
    assert unmeasured.found is None
    assert record.group_nights([unmeasured]) == []


# --- the money kept for upkeep ------------------------------------------------------------


def _priced(tmp_path, spent: float = 0.0):
    run = make(tmp_path, ["--cny", "20"], spent=lambda: Spent(spent, 0))
    run.night.prices = {
        "reread": Price("reread", cny=(0.01, 0.02, 0.03)),
        "recheck": Price("recheck", cny=(0.0, 0.0, 0.001)),
    }
    return run


def _ceiling_for(run, kind_args: tuple[str, ...]) -> list[str]:
    return [
        env.get("TRACKER_SPEND_CEILING_CNY", "")
        for call, env in zip(run.stub.calls, run.stub.envs, strict=True)
        if call[: len(kind_args)] == kind_args
    ]


def test_a_search_pass_leaves_the_rereads_money_alone(tmp_path):
    """Reread 180 at ¥0.03 and recheck 180 at ¥0.001 keep ¥5.58 of the ¥20 back."""
    run = go(_priced(tmp_path))
    ceilings = _ceiling_for(run, ("enrich", "--select", "75", "--t2"))
    assert ceilings[0] == "14.42", "round 1: the re-read and recheck still to come"
    assert ceilings[1] == "20", "round 2 has no upkeep after it to keep money for"
    assert "keeping ¥5.58 for reread, recheck" in run.text


def test_a_search_pass_with_nothing_left_over_is_not_run(tmp_path):
    run = go(_priced(tmp_path, spent=15.0))
    assert "not run — the ¥5.58 the night has left is kept for reread, recheck" in run.text
    reread = next(i for i, c in enumerate(run.stub.calls) if c[:2] == ("ingest", "reread"))
    first_enrich = next(i for i, c in enumerate(run.stub.calls) if c[0] == "enrich")
    assert reread < first_enrich, "round 1 ran its upkeep; the passes waited for round 2"


def test_a_night_with_no_prices_keeps_nothing_back(tmp_path):
    run = go(make(tmp_path, ["--cny", "20"]))
    assert set(_ceiling_for(run, ("enrich",))) == {"20"}


def test_a_night_with_a_draw_runs_each_pass_per_group(tmp_path):
    run = make(tmp_path)
    run.night.draw = groups.Draw(salt="s4lt", drawn="2026-10-29")
    go(run)
    pipeline = [c for c in run.stub.calls if c[:2] == ("enrich", "--select") and "--pipeline" in c]
    first = groups.order(dt.date(2026, 10, 29))
    assert [c[c.index("--group") + 1] for c in pipeline[:2]] == list(first)
    assert all(c[c.index("--draw") + 1] == "s4lt" for c in pipeline)


# --- no search pass without searches ------------------------------------------------------


def test_a_search_pass_is_not_run_once_no_search_can_be_sent(tmp_path):
    """12-22: the third round's pass started after the night's last search, 53 minutes
    and ¥2.57 for nothing. The upkeep, which searches nothing, still runs."""
    run = make(tmp_path)
    run.night.draw = groups.Draw(salt="s4lt", drawn="2026-10-29")
    asked = iter(["", ""])  # both groups' first passes; every one after them is refused
    spent = "the night's 1,700 web searches are spent"
    run.night.no_search = lambda: next(asked, spent)
    go(run)

    passes = [c for c in run.stub.calls if c[:2] == ("enrich", "--select")]
    assert len(passes) == 2 and all("--pipeline" in c for c in passes)
    first, second = groups.order(dt.date(2026, 10, 29))
    assert f"    enrich {first}: not run — {spent}\n" in run.text
    assert ("ingest", "reread") in {c[:2] for c in run.stub.calls}
    brief = run.text.split("the night in brief", 1)[1]
    assert f"not run: enrich {second} in round 1: {spent}" in brief


def test_the_night_asks_with_its_own_cap_and_ledger(tmp_path, monkeypatch):
    """This process is not under the settings it gives its commands."""
    import io

    from tracker import overnight
    from tracker.config import get_settings
    from tracker.ingest import search

    ledger = tmp_path / "overnight-20261224-180100.spend"
    monkeypatch.setenv("TRACKER_SPEND_LEDGER", str(ledger))
    monkeypatch.setenv("TRACKER_DB", str(tmp_path / "tracker.db"))
    get_settings.cache_clear()
    seen = {}

    def out_of_searches(settings):
        seen.update(cap=settings.search_cap, ledger=settings.spend_ledger)
        return "spent"

    monkeypatch.setattr(search, "out_of_searches", out_of_searches)
    options = overnight.parse_options(["--search-cap", "900", "--repo", str(tmp_path)])
    night = overnight.build(options, io.BytesIO())
    assert night.no_search() == "spent"
    assert seen == {"cap": 900, "ledger": ledger}
    get_settings.cache_clear()


# --- the pause, and the night in brief ----------------------------------------------------


def _losing(run, kind: str, what: str = "lost"):
    """A guard that finds one answer lost, read while the first `kind` pass ran."""
    from tracker.night.guard import GuardResult, Item

    def guard(_first):
        found = GuardResult(stopped_right=1, answers=200)
        record = next((r for r in run.night.records if r.kind == kind), None)
        if record is not None:
            start = dt.datetime.fromisoformat(record.started) + dt.timedelta(seconds=30)
            read = start.astimezone(dt.UTC).replace(tzinfo=None)
            found.add(
                Item(42, "investment_usd", what, "#42 investment_usd stopped being right", read)
            )
        return found

    return guard


def test_a_search_pass_that_lost_an_answer_does_not_run_again_tonight(tmp_path):
    run = make(tmp_path)
    run.night.guard = _losing(run, "enrich")
    go(run)
    passes = [c for c in run.stub.calls if c[:2] == ("enrich", "--select") and "--t2" in c]
    assert len(passes) == 1, "round 2's pass is paused"
    assert "paused for the rest of the night: enrich" in run.text
    assert "enrich: not run — paused tonight: #42 investment_usd stopped being right" in run.text
    pipeline = [c for c in run.stub.calls if "--pipeline" in c]
    assert len(pipeline) == 2, "a pass that lost nothing keeps running"


@pytest.mark.parametrize(
    ("kind", "what"),
    [("news", "lost"), ("enrich", "filled")],
    ids=["read by the news", "a field the key says to leave empty"],
)
def test_what_does_not_pause_a_search_pass(tmp_path, kind, what):
    """The news is needed every night; and an answer that no source states a field may be
    out of date, not wrong: a source may have just stated it."""
    run = make(tmp_path)
    run.night.guard = _losing(run, kind, what)
    go(run)
    assert "paused for the rest of the night" not in run.text
    assert len([c for c in run.stub.calls if "--t2" in c]) == 2
    assert run.night.lost == ([("news", "", 42)] if what == "lost" else [])


def test_an_answer_lost_before_a_pass_began_is_not_put_to_it(tmp_path):
    """The re-read of round 1 loses an answer. Round 2's pass visits every citation of the
    rows it works, that page too, and finds it unchanged: its last read is now the pass's."""
    from tracker.night.guard import GuardResult, Item

    run = make(tmp_path)
    run.night.record_path = tmp_path / "steps.jsonl"

    def guard(_first):
        last = [r for r in run.night.records if r.kind in ("reread", "enrich")][-1]
        start = dt.datetime.fromisoformat(last.started) + dt.timedelta(seconds=30)
        found = GuardResult(stopped_right=1, answers=200)
        read = start.astimezone(dt.UTC).replace(tzinfo=None)
        found.add(Item(42, "mw_planned", "lost", "#42 mw_planned: was right", read))
        return found

    run.night.guard = guard
    go(run)
    assert [r.round for r in run.night.records if r.kind == "enrich"] == [1, 2]
    assert run.night.lost == [("reread", "", 42)]
    assert "paused for the rest of the night" not in run.text
    assert "#42 mw_planned: was right — read by the reread step, round 1" in run.text


def test_the_night_in_brief_says_what_was_kept_and_paused(tmp_path):
    run = _priced(tmp_path)
    run.night.guard = _losing(run, "enrich")
    go(run)
    brief = run.text.split("the night in brief", 1)[1]
    assert (
        "kept for upkeep: pipeline in round 1: held to ¥14.42, ¥5.58 kept for reread, recheck"
        in brief
    )
    assert "paused: enrich — #42 investment_usd stopped being right" in brief


# --- group A ranked by the table ---------------------------------------------------------------


def test_a_ranked_group_asks_for_the_tables_order_and_the_other_does_not():
    plan = steps.fixed_round(_options(), 2, order=("B", "A"), ranked=frozenset({"A"}))
    passes = [s for s in plan if s.kind in steps.SELECTING]
    assert [(s.kind, s.group, s.policy) for s in passes] == [
        ("pipeline", "B", ""),
        ("pipeline", "A", "ranked"),
        ("enrich", "B", ""),
        ("enrich", "A", "ranked"),
    ]
    context = steps.Context(types.SimpleNamespace(), 2, "", draw="salt")
    (b,) = steps.commands(passes[2], context)
    (a,) = steps.commands(passes[3], context)
    assert a.args[-7:] == ("--fresh", "--group", "A", "--draw", "salt", "--rank", "table")
    assert "--rank" not in b.args
    assert "group A, ranked by the table" in steps.label(passes[3], context)
    assert "ranked" not in steps.label(passes[2], context)


@pytest.mark.parametrize("drawn", ["2026-10-20", "2026-10-29"])
def test_a_night_ranks_group_as_passes_from_the_night_of_the_draw(tmp_path, drawn):
    """The night of 2026-10-29: nine days after a draw, and the day of one. It used to
    wait a week, for a table that started empty; group B is the control either way."""
    run = make(tmp_path)
    run.night.draw = groups.Draw(salt="s4lt", drawn=drawn)
    run.night.record_path = tmp_path / "steps.jsonl"
    go(run)

    passes = [c for c in run.stub.calls if c[:2] == ("enrich", "--select")]
    with_rank = [c[c.index("--group") + 1] for c in passes if "--rank" in c]
    assert set(with_rank) == {"A"}
    policies = {(r.group, r.policy) for r in run.night.records if r.kind in steps.SELECTING}
    assert policies == {("A", "ranked"), ("B", "")}
    kept = record.read(tmp_path / "steps.jsonl")
    assert {r.policy for r in kept if r.group == "A"} == {"ranked"}


def _night(night: str, group: str, before: int, after: int, policy: str = "") -> StepRecord:
    return StepRecord(
        night=night, mode="fixed", round=1, index=1, kind="enrich", origin="fixed", size=37,
        started="", cny=1.0, group=group, before={"acton": before}, after={"acton": after},
        policy=policy,
    )  # fmt: skip


def test_the_report_says_from_which_night_group_a_is_ranked():
    same = [
        _night(f"202612{day}-180100", group, 100, 100 + found)
        for day, a, b in (("20", 6, 4), ("21", 5, 5), ("22", 7, 4))
        for group, found in (("A", a), ("B", b))
    ]
    text = "\n".join(record.group_report(same, "2026-12-20", "20261222-180100"))
    assert "no pass of group A has been ranked by the table yet" in text

    ranked = same + [
        _night(f"202612{day}-180100", group, 100, 100 + found, "ranked" if group == "A" else "")
        for day, a, b in (("27", 9, 4), ("28", 8, 5), ("29", 10, 4))
        for group, found in (("A", a), ("B", b))
    ]
    text = "\n".join(record.group_report(ranked, "2026-12-20", "20261229-180100"))
    assert "group A ranked by the table since 2026-12-27" in text
    assert "A less B, per yuan, over 6 night(s): +3.17" in text
    assert "A less B, before A was ranked, per yuan, over 3 night(s): +1.67" in text
    assert "A less B, since A was ranked, per yuan, over 3 night(s): +4.67" in text


def test_the_analysts_segment_and_note_reach_group_a_only(tmp_path):
    """Group B's passes never take either: they are what group A's are measured against."""
    from tracker.night import powers

    run = make(tmp_path)
    run.night.draw = groups.Draw(salt="s4lt", drawn="2026-10-25")
    run.night.record_path = tmp_path / "steps.jsonl"
    today = dt.date(2026, 10, 29)  # the stub night's date
    powers.set_review(tmp_path, True, today)
    number = powers.add_note(tmp_path, "Look for the county's rezoning minutes.")
    for kind, params in (
        ("segment", {"action": "exclude", "stage": "announced"}),
        ("note", {"note": number}),
    ):
        powers.propose(tmp_path, kind, params, reason="r", records=[], today=today)
    go(run)

    passes = [
        (c, env) for c, env in zip(run.stub.calls, run.stub.envs, strict=True)
        if c[:2] == ("enrich", "--select")
    ]  # fmt: skip
    a = [(c, env) for c, env in passes if c[c.index("--group") + 1] == "A"]
    b = [(c, env) for c, env in passes if c[c.index("--group") + 1] == "B"]
    assert a and b
    assert not any("--segment" in c or steps.NOTE_ENV in env for c, env in b)
    for c, env in a:
        assert c[c.index("--segment") + 1] == "exclude:stage=announced"
        assert env[steps.NOTE_ENV] == "Look for the county's rezoning minutes."
