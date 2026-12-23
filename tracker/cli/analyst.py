"""`tracker analyst`: the morning review of the night just finished.

A model reads one night's record, the accuracy check, the audit's findings and the
spot checks, and writes a note, a fixed number of flags and its proposals
(`tracker.night.analyst`, `docs/morning-analyst.md`). It reads the database read-only
and changes nothing. `run` and `backtest` spend, each from a ledger of its own beside
the nights' (`data/runs/analyst-*.spend`); `show` only reads.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape

from tracker import snapshots
from tracker.cli._shared import _db_path, _fail, _use_llm, analyst_app, console, emit, json_mode
from tracker.config import get_settings
from tracker.night import analyst

NO_KEY = (
    "no model key is configured for the API (TRACKER_DEEPSEEK_API_KEY, or the plan's key "
    "with TRACKER_RESERVE_WHEN=always); the review calls tools, which the local model cannot"
)


def _runs() -> Path:
    return _db_path().parent / "runs"


def _print(lines: list[str]) -> None:
    for line in lines:
        console.print(escape(line))


@analyst_app.command("run")
def run_cmd(
    night: Annotated[
        str | None,
        typer.Option("--night", help="The night's stamp (YYYYMMDD-HHMMSS); default the latest."),
    ] = None,
    against: Annotated[
        Path | None,
        typer.Option(
            "--against",
            help="The snapshot the night began with; default found among the nightly backups.",
        ),
    ] = None,
    budget: Annotated[
        float, typer.Option("--budget", help="Yuan its calls may spend.")
    ] = analyst.BUDGET_CNY,
    flags: Annotated[int, typer.Option("--flags", help="Values to flag, exactly.")] = analyst.FLAGS,
    max_tokens: Annotated[
        int | None,
        typer.Option(
            "--max-tokens", help="Tokens one reply may use; default the provider's maximum."
        ),
    ] = None,
) -> None:
    """Have a model review one night: a note, flags for a person, proposals. Read-only.

    It reads what the night ran and cost, the accuracy check against the night's first
    snapshot, the audit's open findings, the spot checks a person judged, its own last
    three notes and today's counts, and may look up rows, a value's history and the
    answer key's diagnosis. Nothing it says is applied. Its calls go to their own ledger,
    `data/runs/analyst-<night>.spend`, and stop at `--budget`. The nightly loop runs this
    after its morning report; saved to `data/runs/analyst-<night>.json`.
    """
    _use_llm(None)
    from tracker.llm import LLMUnavailable

    if flags < 1:
        _fail("--flags must be at least 1")
    runs = _runs()
    stamp = night or analyst.latest_night(runs)
    if not stamp:
        _fail("no night is recorded yet (data/runs/steps.jsonl); name one with --night")
        return
    if against is not None and snapshots.find(against) is None:
        _fail(f"no snapshot at {against}")
    settings = analyst.own_settings(get_settings(), analyst.ledger_path(runs, stamp), budget)
    if not analyst.key_configured(settings):
        _fail(NO_KEY)
    try:
        review = analyst.review_night(
            db=_db_path(),
            runs=runs,
            night=stamp,
            settings=settings,
            against=against,
            budget=budget,
            flags=flags,
            max_tokens=max_tokens,
        )
    except LLMUnavailable as exc:
        _fail(str(exc))
        return
    path = analyst.save(runs, review)
    if json_mode():
        emit(review.as_json())
        return
    _print(analyst.report_lines(review, path))


@analyst_app.command("show")
def show_cmd(
    night: Annotated[
        str | None, typer.Option("--night", help="A night's stamp; default the latest review.")
    ] = None,
) -> None:
    """A saved review: its note, flags and proposals, and how its flags fare now. Reads only."""
    runs = _runs()
    review = analyst.load(runs, night)
    if review is None:
        if night:
            _fail(f"no morning review saved for {night}")
        console.print("no morning review saved yet")
        return
    try:
        now = analyst.score(runs, _db_path()).line()
    except Exception as exc:  # a score that cannot be read costs the line, not the review
        now = f"the flags could not be scored: {type(exc).__name__}: {exc}"
    if json_mode():
        emit({**review.as_json(), "score_now": now})
        return
    _print(analyst.report_lines(review, analyst.review_path(runs, review.night)))
    _print([f"    now: {now}"])


@analyst_app.command("backtest")
def backtest_cmd(
    budget: Annotated[
        float, typer.Option("--budget", help="Yuan each incident's calls may spend.")
    ] = analyst.BUDGET_CNY,
    max_tokens: Annotated[
        int | None,
        typer.Option(
            "--max-tokens", help="Tokens one reply may use; default the provider's maximum."
        ),
    ] = None,
) -> None:
    """Three past incidents its prompt never mentions, for a person to judge its diagnosis.

    A 50 MW figure no sentence stated (Bridgefield, 11-17), a campus's $600M replaced by a
    statewide "$20 billion+" (New Albany, 09-30), and 22,500 MW running on a 22.5 MW
    campus (Denver-Parker). For each it finds the row, is told only that the value is
    doubtful, and writes its diagnosis; printed beside what really happened. It passes
    when it names the cause and the fix in at least two of the three. Spends up to
    `--budget` per incident, from `data/runs/analyst-backtest-<stamp>.spend`.
    """
    _use_llm(None)
    from tracker.llm import LLMUnavailable

    runs = _runs()
    stamp = f"backtest-{dt.datetime.now():%Y%m%d-%H%M%S}"
    ceiling = budget * len(analyst.INCIDENTS)
    settings = analyst.own_settings(get_settings(), analyst.ledger_path(runs, stamp), ceiling)
    if not analyst.key_configured(settings):
        _fail(NO_KEY)
    try:
        trials = analyst.backtest(
            db=_db_path(), runs=runs, settings=settings, budget=budget, max_tokens=max_tokens
        )
    except LLMUnavailable as exc:
        _fail(str(exc))
        return
    path = analyst.save_backtest(runs, stamp, trials)
    if json_mode():
        emit(
            {
                "saved": str(path),
                "trials": [t.review.as_json() if t.review else None for t in trials],
            }
        )
        return
    _print([*analyst.backtest_lines(trials), f"saved to {path}"])


# --- the three changes, and the person's hand on them ---------------------------------------


@analyst_app.command("review")
def review_cmd(
    switch: Annotated[
        str | None, typer.Argument(help="on or off; omit to show the setting.", show_default=False)
    ] = None,
) -> None:
    """Whether you review the analyst's work weekly, which switches its three changes on.

    The analyst may change three small things on its own word (group A's search order,
    upkeep sizes, a note from your library), and none of it applies unless you have
    said you review weekly: a change nobody looks at is a change nobody can catch. Off,
    it still flags values and proposes; nothing it proposes runs.
    """
    from tracker.night import powers

    runs = _runs()
    if switch is None:
        state = "on" if powers.review_weekly(runs) else "off"
        console.print(f"weekly review: {state}")
        return
    if switch not in ("on", "off"):
        _fail("say on or off")
        return
    powers.set_review(runs, switch == "on", dt.datetime.now(dt.UTC).date())
    console.print(
        "weekly review on: the analyst's changes apply from the next night"
        if switch == "on"
        else "weekly review off: the analyst's changes stop applying"
    )


@analyst_app.command("changes")
def changes_cmd() -> None:
    """Every change the analyst has made: in force, expired, confirmed or reverted."""
    from tracker.night import powers

    runs = _runs()
    today = dt.datetime.now(dt.UTC).date()
    changes = powers.load(runs)
    if not changes:
        console.print("no changes")
        return
    on = powers.review_weekly(runs)
    for c in changes:
        state = (
            "in force"
            if on and c.live(today)
            else ("would apply" if c.live(today) else "not in force")
        )
        console.print(escape(f"[{state}] {c.line()}"))
    if not on:
        console.print(
            "weekly review is off, so none of these applies (`tracker analyst review on`)"
        )


@analyst_app.command("confirm")
def confirm_cmd(change: Annotated[str, typer.Argument(help="The change's id.")]) -> None:
    """Keep a change past its three nights."""
    from tracker.night import powers

    try:
        console.print(escape(f"confirmed: {powers.confirm(_runs(), change).line()}"))
    except KeyError:
        _fail(f"no change {change}")


@analyst_app.command("revert")
def revert_cmd(change: Annotated[str, typer.Argument(help="The change's id.")]) -> None:
    """Stop a change now."""
    from tracker.night import powers

    try:
        console.print(escape(f"reverted: {powers.revert(_runs(), change, 'by a person').line()}"))
    except KeyError:
        _fail(f"no change {change}")


@analyst_app.command("notes")
def notes_cmd(
    add: Annotated[
        str | None,
        typer.Option(
            "--add", help="A note for the search agents (300 characters).", show_default=False
        ),
    ] = None,
) -> None:
    """The library of notes the analyst may attach to group A's search passes.

    It can only choose from these, by number, never write its own: web text it read
    could otherwise travel through a note into the search agents' prompts.
    """
    from tracker.night import powers

    runs = _runs()
    if add:
        console.print(f"added note {powers.add_note(runs, add)}")
    notes = powers.library(runs)
    for number, text in sorted(notes.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0):
        console.print(escape(f"{number}: {text}"))
    if not notes:
        console.print("the library is empty")
