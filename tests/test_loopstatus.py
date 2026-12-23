"""`tracker loop`: the nightly log parsed into rounds and phases, and drawn."""

from __future__ import annotations

import datetime as dt
import io

from rich.console import Console
from typer.testing import CliRunner

from tracker import loopstatus, overnight

LOG = """\
[2026-11-01 18:01:00] overnight starting  (pid 11)
[2026-11-01 21:00:00] round 1 of 20  (¥0.00, ~0 tokens, 599m left)
  round 1: findings 10 -> 9 (-1)  groups 3 -> 3 (+0)  below-T2 50 -> 49 (-1)
[2026-11-01 21:30:00] 2 rounds with no reduction — this is the fixed point, stopping
[2026-11-01 21:31:00] overnight complete — 90m, ¥8.50 on models, ~1,000 tokens

[2026-11-02 18:01:06] overnight starting  (pid 24806)
    ceilings  10h, 20 rounds, ¥45.00, 88524590 tokens, 2000 searches
    spend     /Users/x/repo/data/runs/overnight-20261102-180105.spend
    at start  385 finding(s), 32 duplicate group(s), 842 row(s) below T2

[2026-11-02 18:01:12] snapshot before anything is deleted
[2026-11-02 18:01:16] round 1 of 20  (¥0.00, ~0 tokens, 599m left)

--- 18:01:16  news — feeds and archives, 1350 queued article(s) read
INFO     HTTP Request: GET https://example.com/robots.txt "HTTP/1.1 200 OK"
--- 18:59:24  duplicates — 40 pair(s)
--- 23:40:00  enrich — 75 row(s) below T2, 300 article budget
--- 00:10:00  settle — re-derive and score
  round 1: findings 385 -> 397 (+12)  groups 32 -> 34 (+2)  below-T2 842 -> 785 (-57)
[2026-11-03 00:10:30] round 2 of 20  (¥10.49, ~17524207 tokens, 359m left)
--- 00:10:30  free — dates, geo, scope, derive, logic --auto
"""


def _nights():
    return loopstatus.parse(line for line in io.StringIO(LOG) if loopstatus.wanted(line))


def test_parse_reads_the_settings_the_rounds_and_the_phases():
    first, night = _nights()
    assert first.complete and first.stop == "fixed point" and first.cny_closing == 8.50
    assert night.pid == 24806
    assert (night.hours, night.rounds_cap, night.cny_cap) == (10.0, 20, 45.0)
    assert (night.tokens_cap, night.searches_cap) == (88524590, 2000)
    assert night.ledger is not None and night.ledger.name == "overnight-20261102-180105.spend"
    assert vars(night.at_start) == {"findings": 385, "groups": 32, "below": 842}
    assert [r.number for r in night.rounds] == [1, 2]
    one = night.rounds[0]
    assert [p.name for p in one.phases] == ["news", "duplicates", "enrich", "settle"]
    assert one.phases[0].ended == one.phases[1].started
    assert vars(one.after) == {"findings": 397, "groups": 34, "below": 785}
    assert night.rounds[1].cny_at_start == 10.49
    assert not night.complete


def test_a_phase_after_midnight_is_dated_the_next_day():
    night = _nights()[-1]
    settle = night.rounds[0].phases[-1]
    assert settle.started == dt.datetime(2026, 11, 3, 0, 10)
    assert night.rounds[0].phases[2].ended == settle.started


def test_the_phase_under_way_is_the_last_one_open():
    night = _nights()[-1]
    phase = night.current_phase()
    assert phase is not None and phase.name == "free" and phase.ended is None


def _draw(nights, state, now, width=120, **how):
    out = Console(width=width, file=io.StringIO(), color_system=None, legacy_windows=False)
    out.print(loopstatus.render(nights, state, now=now, width=width, **how))
    return out.file.getvalue()


def test_render_a_running_night_shows_its_meters_phase_and_history():
    state = loopstatus.Live(running=True, cny=11.25, tokens=18_000_000, searches=500)
    page = _draw(_nights(), state, dt.datetime(2026, 11, 3, 0, 20))
    assert "● running · 6h 18m so far" in page
    assert "Phase     free · 9m · dates, geo" in page
    assert "¥11.25 / ¥45.00   25%" in page and "18.0M / 88.5M" in page
    # The same money in dollars, under it: the plans bill in dollars.
    assert "$1.58 / $6.34" in page
    assert "12 more" in page and "57 fewer" in page
    assert "Round 2 so far" in page
    assert "The last 2 nights" in page and "fixed point" in page and "still running" in page
    assert "━" in page and "─" in page


def test_the_night_is_drawn_as_a_line_of_time_beside_the_meters():
    """The clock above the strip, the rounds under it, each kind of phase with its share."""
    state = loopstatus.Live(running=True, cny=11.25, tokens=18_000_000, searches=500)
    lines = _draw(_nights(), state, dt.datetime(2026, 11, 3, 0, 20)).splitlines()
    [title] = [n for n, line in enumerate(lines) if "Where the time went" in line]
    assert "nightly loop" in lines[title], "both columns start on the same row"
    assert "18:01 → now · 6h 18m" in lines[title]
    clock, strip, rounds = (line[-loopstatus.PANEL_W :] for line in lines[title + 2 : title + 5])
    assert clock.startswith("18:01") and clock.endswith("now") and "21:00" in clock
    assert strip == "█" * loopstatus.PANEL_W, "a phase was running the whole night"
    assert rounds.startswith("╵round 1") and rounds.rstrip().endswith("╵2")
    assert any("■ duplicates" in line and "4h 40m  74%" in line for line in lines)


def test_a_narrow_terminal_gets_the_time_line_under_the_meters():
    state = loopstatus.Live(running=True, cny=11.25)
    lines = _draw(_nights(), state, dt.datetime(2026, 11, 3, 0, 20), width=90).splitlines()
    [title] = [n for n, line in enumerate(lines) if "Where the time went" in line]
    assert "nightly loop" not in lines[title] and "Rounds" in lines[title - 2]
    assert max(len(line.rstrip()) for line in lines) <= 90


def test_render_a_night_cut_off_says_so():
    nights = _nights()
    page = _draw(nights, loopstatus.Live(running=False), dt.datetime(2026, 11, 3, 9))
    assert "✗ cut off · last heard of at 00:10" in page
    assert "by a reset, a power cut or a kill" in page
    assert "so far" not in page  # the phase list is for a night under way


def test_a_finished_night_says_why_it_stopped():
    page = _draw(_nights()[:1], loopstatus.Live(running=False), dt.datetime(2026, 11, 2, 9))
    assert "✓ finished · took 3h 30m" in page
    assert "Stopped   fixed point · the rounds moved nothing more" in page


def test_a_spend_line_says_which_ceiling_stopped_the_night():
    tokens = "spend ceiling reached (¥16.06 of ¥43.18, ~25280576 of 25000000 tokens) before reread"
    money = "spend ceiling reached (¥15.16 of ¥15.09, ~23208740 of 25000000 tokens) before tranches"
    assert loopstatus._which_ceiling(tokens) == "token ceiling"
    assert loopstatus._which_ceiling(money) == "money ceiling"


def test_ascii_bars_for_a_console_that_cannot_draw_lines():
    assert loopstatus.bar(0.5, 10, ascii_only=True).plain == "=====-----"
    assert loopstatus.bar(0.25, 10).plain == "━━╸───────"  # to the half cell
    assert loopstatus.bar(0.001, 10).plain == "╸─────────"  # a sliver still shows
    state = loopstatus.Live(running=True, cny=11.25)
    page = _draw(_nights(), state, dt.datetime(2026, 11, 3, 0, 20), ascii_only=True)
    assert "* running | 6h 18m so far" in page and "'round 1" in page
    assert not set("━╸─█■·→▲▼●▶✓✗╵…") & set(page)


def test_the_palette_follows_what_the_terminal_can_show(monkeypatch):
    """24-bit colour over ssh, where the terminal announces 256; never down a pipe."""
    from tracker import theme
    from tracker.cli import loop

    monkeypatch.delenv("TERM_PROGRAM", raising=False)
    plain = Console(file=io.StringIO(), color_system=None)
    monkeypatch.setattr(loop, "console", plain)
    assert loop._screen(loop.Palette.truecolor) == (plain, theme.XTERM), "no colour stays none"
    limited = Console(file=io.StringIO(), color_system="256", force_terminal=True)
    monkeypatch.setattr(loop, "console", limited)
    screen, look = loop._screen(loop.Palette.auto)
    assert screen.color_system == "truecolor" and look is theme.MERIDIAN
    assert loop._screen(loop.Palette.xterm) == (limited, theme.XTERM)
    monkeypatch.setenv("TERM_PROGRAM", "Apple_Terminal")
    assert loop._screen(loop.Palette.auto) == (limited, theme.XTERM)
    assert loop._screen(loop.Palette.truecolor)[1] is theme.MERIDIAN, "asked for by name"


def test_cli_reads_the_log_beside_the_database(tmp_path, monkeypatch):
    from tracker.cli import app

    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "overnight.log").write_text(LOG, encoding="utf-8")
    monkeypatch.setattr("tracker.cli.loop._db_path", lambda: tmp_path / "tracker.db")
    result = CliRunner().invoke(app, ["--json", "loop"])
    assert result.exit_code == 0, result.output
    assert '"running": false' in result.output
    assert '"phase": null' in result.output
    assert '"rules": null' in result.output, "a night before the rules has no line"
    result = CliRunner().invoke(app, ["loop"])
    assert result.exit_code == 0, result.output
    assert "nightly loop" in result.output


def test_the_history_reaches_into_the_month_before(tmp_path):
    """A month's first night moves the ones before it out of the log, and the past nights
    shown beside tonight's are mostly theirs (`overnight.rotate_log`)."""
    log = tmp_path / "overnight.log"
    days = [dt.date(2026, 10, 25) + dt.timedelta(days=n) for n in range(40)]
    log.write_text(
        "".join(
            f"[{day} 18:01:00] overnight starting  (pid 3)\n"
            f"[{day} 20:21:00] overnight complete — 140m, ¥2.00\n"
            for day in days
        ),
        encoding="utf-8",
    )
    whole = loopstatus.read_log(log)
    overnight.rotate_log(log, dt.date(2026, 12, 3))
    young = loopstatus.read_log(log)
    assert [n.started for n in young] == [n.started for n in whole[-len(young) :]]
    assert len(young) > loopstatus.NIGHTS_SHOWN, "tonight, and as many before it as are shown"
    assert young[0].started.month == 11, "and October's file is not read for them"


def test_cli_without_a_log_points_at_the_host(tmp_path, monkeypatch):
    from tracker.cli import app

    monkeypatch.setattr("tracker.cli.loop._db_path", lambda: tmp_path / "tracker.db")
    result = CliRunner().invoke(app, ["loop"])
    assert result.exit_code == 1
    assert "no nightly log" in result.output


# --- directed nights (`tracker.night`) ---------------------------------------------------

DIRECTED = """\
[2026-11-06 18:01:00] overnight starting  (pid 77)
    ceilings  10h, 20 rounds, ¥40.00, 80000000 tokens, 1700 searches
    spend     /Users/x/repo/data/runs/overnight-20261106-180100.spend
    steps     chosen by the director (director), inside the same ceilings
    at start  400 finding(s), 30 duplicate group(s), 760 row(s) below T2
[2026-11-06 18:01:10] round 1 of 20  (¥0.00, ~0 tokens, 599m left)
    referee: logic: effort low raised to high — it rules on published values
    referee: added audit 30: the night's floor is 30 findings
--- 18:01:10  news — feeds and archives, the campus news watch, 900 queued article(s) read
--- 18:40:00  duplicates — 20 pair(s)
[2026-11-06 19:00:00] the director failed (a check-in ran past 15 minutes) — the rest of the night runs the fixed schedule
--- 19:00:05  audit — implausible figures, 60 at a time
--- 19:20:00  settle — re-derive and score
  round 1: findings 400 -> 390 (-10)  groups 30 -> 29 (-1)  below-T2 760 -> 740 (-20)
    accuracy  answer key: 1 became right, 0 stopped being right (of 33); 0 value(s) set back to a week ago; 2 value(s) with nothing behind them
"""


def _directed():
    lines = io.StringIO(LOG + "\n" + DIRECTED)
    return loopstatus.parse(line for line in lines if loopstatus.wanted(line))


def test_a_directed_night_says_who_chose_and_why_it_handed_over():
    nights = _directed()
    night = nights[-1]
    assert night.chosen_by == "director" and nights[0].chosen_by == "fixed"
    assert night.fell_back == "a check-in ran past 15 minutes"
    assert night.fell_back_at == dt.datetime(2026, 11, 6, 19, 0)
    assert [p.name for p in night.rounds[0].phases] == ["news", "duplicates", "audit", "settle"]
    assert night.rounds[0].phases[1].ended == dt.datetime(2026, 11, 6, 19, 0, 5), (
        "the director's line ends no phase"
    )
    assert len(night.referee) == 2 and night.referee[1].startswith("added audit 30")
    assert night.accuracy.startswith("answer key: 1 became right")


def test_the_mornings_line_on_rules_for_a_place_is_read_and_shown():
    """Pages read, rules kept (new), campuses newly affected: one plain line."""
    morning = (
        DIRECTED
        + "[2026-11-06 19:30:00] overnight complete — 89m, ¥5.00 on models\n"
        + "[2026-11-06 19:30:05] how the news came in\n"
        + "[2026-11-06 19:30:09] rules that apply to a place\n"
        + "    rules     38 saved page(s) read: 4 rule(s) kept (1 new); 23 project(s) newly affected\n"
    )
    nights = loopstatus.parse(line for line in io.StringIO(morning) if loopstatus.wanted(line))
    night = nights[-1]
    assert night.rules == (
        "38 saved page(s) read: 4 rule(s) kept (1 new); 23 project(s) newly affected"
    )
    assert night.complete and night.stop is None, "the line ends nothing and stops nothing"
    page = _draw(nights, loopstatus.Live(running=False), dt.datetime(2026, 11, 6, 20))
    assert "Rules for a place  38 saved page(s) read: 4 rule(s) kept (1 new); 23" in page
    assert "Rules for a place" not in _draw(
        _nights(), loopstatus.Live(running=False), dt.datetime(2026, 11, 3, 9)
    ), "a night before the rules shows no such line"


def test_a_director_that_stops_the_night_says_why():
    stopped = (
        DIRECTED
        + "[2026-11-06 19:21:00] the director stopped the night: nothing left worth the money\n"
    )
    night = loopstatus.parse(line for line in io.StringIO(stopped) if loopstatus.wanted(line))[-1]
    assert night.stop == "director stopped" and night.stop_why == "nothing left worth the money"


def test_render_shows_the_director_its_spend_steps_and_referee(tmp_path):
    from tracker.night.record import StepRecord

    steps = [
        StepRecord(night="20261106-180100", mode="director", round=1, index=1, kind="audit",
                   origin="floor", size=30, started="", minutes=4.0, cny=0.4, result=6,
                   expect={"result": 4}),
        StepRecord(night="20261106-180100", mode="director", round=1, index=2, kind="enrich",
                   origin="director", size=20, started="", minutes=30.0, cny=3.1, searches=120,
                   result=0, exits=[1]),
    ]  # fmt: skip
    state = loopstatus.Live(running=True, cny=5.0, director_cny=0.8, steps=steps)
    page = _draw(_directed(), state, dt.datetime(2026, 11, 6, 19, 30))
    assert "Steps by  the director until 19:00 · then fixed" in page
    assert "it failed: a check-in ran past 15 minutes" in page
    assert "Director  " in page and "¥0.80 / ¥5" in page
    assert "Step by step" in page and "+6 below" in page
    assert "(expected +4)" in page and "failed (exit 1)" in page
    assert "The referee" in page and "2 change(s)" in page
    assert "Accuracy" in page and "answer key: 1 became right" in page
    assert "director, fell back" in page, "the history says who chose each night"


def test_the_record_is_matched_to_its_night_by_the_start(tmp_path):
    from tracker.night import record

    night = _directed()[-1]
    for stamp in ("20261106-180058", "20261105-180100"):
        record.append(
            tmp_path / record.FILENAME,
            record.StepRecord(
                night=stamp,
                mode="director",
                round=1,
                index=1,
                kind="audit",
                origin="director",
                size=30,
                started="",
            ),
        )
    assert [r.night for r in loopstatus.night_steps(night, tmp_path)] == ["20261106-180058"]
