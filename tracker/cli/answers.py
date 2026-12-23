"""`tracker answers`: the answer key, and how the database scores against it."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape
from rich.table import Table

from tracker import snapshots
from tracker.cli._shared import (
    TABLE_BOX,
    _db_path,
    _fail,
    _read_engine,
    _writable,
    answers_app,
    console,
    emit,
    json_mode,
)
from tracker.db import session_scope


@answers_app.callback(invoke_without_command=True)
def answers_cmd(
    ctx: typer.Context,
    drafts: Annotated[
        bool,
        typer.Option("--drafts", help="Score draft answers as well, labelled as such."),
    ] = False,
    against: Annotated[
        Path | None,
        typer.Option(
            "--against",
            help="A copy of the database from before a change: score both against the "
            "same answers and list every answer whose outcome moved.",
        ),
    ] = None,
    own: Annotated[
        bool,
        typer.Option(
            "--own",
            help="Also score the loop's own readings: the same answers with everything the "
            "answer key corrected taken back.",
        ),
    ] = False,
) -> None:
    """How the database scores against the verified answers. Reads only.

    Nothing else here says whether a stored value is true — the quote check says a
    sentence exists, the tiers count open questions. Each answer is judged right,
    imprecise (a date that agrees at a coarser precision), wrong, or empty, and each
    field's share right is given with its 95% interval. With `--against`, the same
    answers score a snapshot too, and every answer a change moved is listed: the way
    to weigh a rule before it ships. How an answer earns "verified" is in
    docs/data-quality.md, "The answer key".

    The nightly run puts verified values back on their rows, so this score mostly says
    how well that holds. `--own` says how well the loop reads: it scores the rows as they
    would be had the key corrected nothing, on a copy in memory.
    """
    if ctx.invoked_subcommand is not None:
        return
    from tracker import answer_key

    statuses = ("verified", "draft") if drafts else ("verified",)
    if against is not None and snapshots.find(against) is None:
        _fail(f"no snapshot at {against}")
        return
    with session_scope(_read_engine(), commit=False) as session:
        now = answer_key.score(session, statuses=statuses)
        before = moved = None
        if against is not None:
            rows = answer_key.snapshot_rows(against)
            before = answer_key.score(session, statuses=statuses, rows=rows)
            moved = answer_key.compare(session, rows, statuses=statuses)
        by_itself = None
        if own:
            from tracker import unaided

            by_itself = unaided.score(session, _db_path())
    if json_mode():
        emit(
            {
                "statuses": list(statuses),
                "now": _as_json(now),
                "before": _as_json(before) if before is not None else None,
                "own": _as_json(by_itself) if by_itself is not None else None,
                "moved": [vars(m) for m in moved] if moved is not None else None,
            }
        )
        return
    _print_score(now, title="now" if before is not None else "score", drafts=drafts)
    if by_itself is not None:
        _print_score(by_itself, title="the loop's own readings", drafts=False)
    if before is not None:
        _print_score(before, title=f"before ({against.name})", drafts=drafts)
        better = sum(1 for m in moved if m.now == "right")
        worse = sum(1 for m in moved if m.was == "right")
        console.print(f"{better} answer(s) became right, {worse} stopped being right")
        for m in moved:
            console.print(
                escape(
                    f"  #{m.project_id} {m.field}: {m.was} -> {m.now} ({m.was_value!r} -> {m.now_value!r})"
                )
            )


@answers_app.command("load")
def load_cmd(
    path: Annotated[
        str, typer.Argument(help="A JSON file of answers (a list, or one per line); - reads stdin.")
    ],
    replace: Annotated[
        bool,
        typer.Option(
            "--replace", help="Overwrite an answer already held for the same campus and field."
        ),
    ] = False,
) -> None:
    """Store a batch of answers. Run on the host, where the database is written.

    Every answer is checked before any is stored, so a batch with one bad answer is
    refused whole, naming it. An answer already held is kept unless `--replace`.
    """
    from tracker import answer_key

    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    try:
        records = json.loads(text)
    except json.JSONDecodeError:
        records = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(records, dict):
        records = [records]
    try:
        parsed = [answer_key.parse(r) for r in records]
    except ValueError as exc:
        _fail(str(exc))
        return
    with session_scope(_writable("answers load")) as session:
        report = answer_key.load(session, parsed, replace=replace)
    if json_mode():
        emit(vars(report))
        return
    console.print(
        f"{report.added} added, {report.replaced} replaced, {report.kept} kept as held"
        + (
            f"; no such campus: {', '.join(f'#{i}' for i in report.missing)}"
            if report.missing
            else ""
        )
    )


@answers_app.command("apply")
def apply_cmd(
    write: Annotated[
        bool, typer.Option("--apply", help="Write the corrections; without it, a dry run.")
    ] = False,
    project: Annotated[
        list[int] | None, typer.Option("--project", help="Only these campuses (repeatable).")
    ] = None,
) -> None:
    """Correct the values the answer key proves wrong, through the claims. Dry run by default.

    For each verified answer the row holds wrong: the answer's page and sentence are
    cited on the row, the row's claims the key judges wrong are ruled out as
    misread, as `logic rule-out` does, and a ruling standing on a claim the key judges
    right is lifted; the row is re-derived and judged again. "No figure" answers only
    rule out. Run on the host, where the database is written.
    """
    from tracker import answer_apply

    if not write:
        with session_scope(_read_engine(), commit=False) as session:
            fixes = answer_apply.plan(session, project)
        if json_mode():
            emit({"fixes": [vars(f) for f in fixes]})
            return
        table = Table(header_style="bold", box=TABLE_BOX)
        for column in (
            "row",
            "field",
            "held",
            "answer key",
            "cite",
            "rule out",
            "let back",
            "note",
        ):
            table.add_column(column)
        for f in fixes:
            table.add_row(
                f"#{f.project_id}", f.field, escape(str(f.held)), escape(f.answer),
                "yes" if f.cite else "-", str(len(f.refuted)), str(len(f.lifted)), escape(f.note),
            )  # fmt: skip
        console.print(table)
        doable = sum(1 for f in fixes if not f.note)
        console.print(f"{doable} of {len(fixes)} wrong value(s) would be corrected; dry run, "
                      "nothing written. Re-run with --apply.")  # fmt: skip
        return

    from tracker import training

    with session_scope(_writable("answers apply")) as session:
        # The key's labels as they stand, saved before the key changes the rows they
        # judge: afterwards those rows read "right" and could teach a model nothing.
        kept = training.freeze(session, _db_path())
        if kept and not json_mode():
            console.print(f"froze {kept} training entr(y/ies) before correcting")
        outcomes = answer_apply.apply(session, answer_apply.plan(session, project))
    fixed = [o for o in outcomes if o.verdict == "right"]
    if json_mode():
        emit({"corrected": len(fixed), "outcomes": [
            {"project_id": o.fix.project_id, "field": o.fix.field, "before": str(o.before),
             "after": str(o.after), "verdict": o.verdict} for o in outcomes]})  # fmt: skip
        return
    for o in outcomes:
        mark = "[green]right[/green]" if o.verdict == "right" else f"[yellow]{o.verdict}[/yellow]"
        console.print(f"#{o.fix.project_id} {o.fix.field}: {escape(str(o.before))} -> "
                      f"{escape(str(o.after))}  {mark}")  # fmt: skip
    console.print(f"{len(fixed)} of {len(outcomes)} corrected to the key's answer")


@answers_app.command("show")
def show_cmd(
    project: Annotated[int | None, typer.Option("--project", help="One campus only.")] = None,
    status: Annotated[
        str | None,
        typer.Option("--status", help="verified, unsettled or draft (default: all)."),
    ] = None,
) -> None:
    """Every answer beside what its row holds now, and the verdict. Reads only."""
    from sqlalchemy import select

    from tracker import answer_key
    from tracker.models import AnswerKey, Project

    with session_scope(_read_engine(), commit=False) as session:
        query = select(AnswerKey).order_by(AnswerKey.project_id, AnswerKey.field)
        if project is not None:
            query = query.where(AnswerKey.project_id == project)
        if status is not None:
            query = query.where(AnswerKey.status == status)
        lines = []
        for answer in session.scalars(query):
            row = session.get(Project, answer.project_id)
            value, precision = answer_key.held_values(row)[answer.field] if row else (None, None)
            verdict = (
                answer_key.judge(answer, value, precision) if answer.status != "unsettled" else "-"
            )
            if answer.reopened_on is not None:
                verdict = f"reopened {answer.reopened_on} (s{answer.reopened_by})"
            truth = (
                answer.value
                if answer.low is None and answer.high is None
                else f"{answer.low}..{answer.high}"
            )
            lines.append(
                {
                    "project_id": answer.project_id,
                    "field": answer.field,
                    "status": answer.status,
                    "answer": truth,
                    "precision": answer.precision,
                    "held": None if value is None else str(value),
                    "verdict": verdict,
                    "source_url": answer.source_url,
                    "reopened_on": answer.reopened_on and answer.reopened_on.isoformat(),
                    "reopened_by": answer.reopened_by,
                }
            )
    if json_mode():
        emit({"answers": lines})
        return
    table = Table(header_style="bold", box=TABLE_BOX)
    for column in ("row", "field", "status", "answer", "held", "verdict"):
        table.add_column(column)
    for line in lines:
        table.add_row(
            f"#{line['project_id']}",
            line["field"],
            line["status"],
            escape(str(line["answer"])) + (f" ({line['precision']})" if line["precision"] else ""),
            escape(str(line["held"])),
            line["verdict"],
        )
    console.print(table)


def _as_json(found) -> dict:
    return {
        "fields": {
            name: {
                "outcomes": dict(one.outcomes),
                "accuracy": one.accuracy,
                "interval": one.interval,
            }
            for name, one in found.fields.items()
        },
        "absent": found.absent,
        "reopened": found.reopened,
    }


def _print_score(found, *, title: str, drafts: bool) -> None:
    table = Table(
        title=title + (" — draft answers included" if drafts else ""),
        header_style="bold",
        title_justify="left",
        box=TABLE_BOX,
    )
    for column in (
        "field",
        "answers",
        "right",
        "imprecise",
        "wrong",
        "empty",
        "share right",
        "95% interval",
    ):
        table.add_column(column, justify="left" if column == "field" else "right")
    for name, one in [*found.fields.items(), ("all", found.total)]:
        interval = one.interval
        table.add_row(
            name,
            str(one.judged),
            str(one.outcomes["right"]),
            str(one.outcomes["imprecise"]),
            str(one.outcomes["wrong"]),
            str(one.outcomes["empty"]),
            "-" if one.accuracy is None else f"{one.accuracy:.0%}",
            "-" if interval is None else f"{interval[0]:.0%} to {interval[1]:.0%}",
        )
    console.print(table)
    if found.absent:
        console.print(f"  {len(found.absent)} answer(s) name a campus not in this database")
    if found.reopened:
        console.print(
            f"  {found.reopened} answer(s) reopened by a later report and not scored until "
            "checked again — `tracker answers show` lists them as `reopened`"
        )


@answers_app.command("why")
def why_cmd(
    field: Annotated[
        str | None,
        typer.Option("--field", help="One field only, e.g. investment_usd.", show_default=False),
    ] = None,
) -> None:
    """Why each verified answer the database gets wrong is wrong, and which step wrote it.

    For every stored value the answer key judges not right: the cause — a figure
    whose sentence is a guess or covers more than the campus, the right value read
    and ruled out or read and passed over, nothing found, a date stored too roughly,
    no citation at all — and the step that wrote the citations the value rests on
    (the article reader, the research agent). Then, by step, how often the values it
    alone wrote are right. Reads only.
    """
    from tracker import answer_why

    fields = (field,) if field else None
    with session_scope(_read_engine(), commit=False) as session:
        found = answer_why.diagnose(session, fields=fields)
        steps = answer_why.by_step(session)
    if json_mode():
        emit(
            {
                "cases": [answer_why.as_json(d) for d in found],
                "by_step": {k: {"right": v.right, "judged": v.judged} for k, v in steps.items()},
            }
        )
        return
    causes = answer_why.summary(found)
    table = Table(title="why", title_justify="left", box=TABLE_BOX, header_style="bold")
    table.add_column("cause")
    names = sorted(causes)
    for name in names:
        table.add_column(name.replace("_usd", "").replace("_", " "), justify="right")
    for cause in answer_why.CAUSES:
        counts = [causes[name][cause] for name in names]
        if any(counts):
            table.add_row(cause, *[str(n) if n else "" for n in counts])
    console.print(table)
    console.print(
        f"  {sum(1 for d in found if d.should_be_empty)} of {len(found)} should be empty: "
        "the answer says nothing states this campus's figure"
    )
    table = Table(title="by step", title_justify="left", box=TABLE_BOX, header_style="bold")
    for column in ("step", "right", "judged", "share right"):
        table.add_column(column, justify="left" if column == "step" else "right")
    for name, score in sorted(steps.items(), key=lambda kv: -kv[1].judged):
        table.add_row(
            name, str(score.right), str(score.judged), f"{score.right / score.judged:.0%}"
        )
    console.print(table)
    for d in found:
        console.print(
            f"  #{d.project_id} [bold]{d.field}[/bold] {escape(d.name[:50])}: "
            f"{escape(str(d.stored))} against {escape(str(d.answer))} — {d.cause}"
            + (f" [dim]({', '.join(d.steps)})[/dim]" if d.steps else "")
        )
        if d.quote:
            console.print(f"      [dim]“{escape(d.quote[:200])}”[/dim]")


@answers_app.command("try")
def try_cmd(
    check: Annotated[
        str | None,
        typer.Argument(
            help="A check from the registry, e.g. hedge, kind, per_mw; `--list` alone "
            "names them all.",
            show_default=False,
        ),
    ] = None,
    field: Annotated[
        list[str] | None,
        typer.Option(
            "--field",
            help="A field the rule guards (repeatable). Default: the check's own; "
            "investment for hedge, wide, either, kind and covers.",
            show_default=False,
        ),
    ] = None,
    param: Annotated[
        list[str] | None,
        typer.Option(
            "--param",
            help="One of the check's settings, as key=value (repeatable); `--list` "
            "alone shows each check's.",
            show_default=False,
        ),
    ] = None,
    action: Annotated[
        str,
        typer.Option(
            "--action",
            help="What the rule does to a value it names: empty (refuse its sentences), "
            "hold (set them aside for a person's ruling) or flag (change nothing).",
        ),
    ] = "empty",
    rule: Annotated[
        str | None,
        typer.Option(
            "--rule",
            help='The whole rule as JSON instead: {"check": ..., "params": {...}, '
            '"action": ..., "fields": [...]}.',
            show_default=False,
        ),
    ] = None,
    show: Annotated[
        bool,
        typer.Option(
            "--list",
            help="With a check: every value it would touch, with its sentence. Alone: "
            "every check the registry knows, with its settings.",
        ),
    ] = False,
    sample: Annotated[
        int, typer.Option("--sample", help="How many touched values `--json` draws to read.")
    ] = 10,
) -> None:
    """What a proposed rule would fix, lose and empty, before it is adopted.

    On the answer key: the wrong values it would fix, the right ones it would lose,
    the wrong ones it would leave. Across the database: how many stored values it
    would touch, empty, or let fall to another statement, and an estimate of how many
    of those are right, from the share right among the answer-key values it touches.
    That second count is the one that stopped the first check tried: it fixed 7 of 13
    wrong investment figures and lost none of the right, and would have emptied 86 of
    628, about half of them good. A rule is a check from the registry with its
    settings, its fields and what it does: empty the values it names, hold them for a
    person's ruling, or only flag them. Reads only.
    """
    from tracker import check_registry

    if check is None and rule is None:
        if not show:
            _fail("name a check, give --rule, or ask for --list to see the checks")
        _print_registry()
        return
    if check is not None and rule is not None:
        _fail("give the rule as a check's name with options, or as --rule JSON, not both")
    if rule is not None and (field or param or action != "empty"):
        _fail("--rule carries its own fields, params and action; drop the options")
    try:
        if rule is not None:
            parsed = check_registry.parse_rule(rule)
        else:
            parsed = check_registry.parse_rule(
                {
                    "check": check,
                    "params": dict(_setting(p) for p in param or ()),
                    "action": action,
                    "fields": field or (),
                }
            )
    except ValueError as exc:
        _fail(str(exc))
        return
    with session_scope(_read_engine(), commit=False) as session:
        got = check_registry.evaluate(session, parsed, sample=sample)
    if json_mode():
        emit(got.as_json())
        return
    for result in got.fields.values():
        _print_trial(got.rule, result)
    if len(got.fields) > 1:
        _print_total(got)
    if show:
        several = len(got.fields) > 1
        for result in got.fields.values():
            for label, rows in (
                (("empty", result.emptied), ("change", result.changed))
                if result.changes
                else (("flag", result.touched),)
            ):
                for t in rows:
                    where = f"{t.field} " if several else ""
                    console.print(
                        f"  {label:6} #{t.project_id} {where}{escape(t.value)}  "
                        f"[dim]“{escape(t.quote)}”[/dim]"
                    )


def _setting(text: str) -> tuple[str, str]:
    name, sep, value = text.partition("=")
    if not sep or not name.strip():
        _fail(f"--param takes key=value, not {text!r}")
    return name.strip(), value.strip()


def _print_trial(rule, result) -> None:
    """One field's counts. The first two lines are the ones `answers try` always printed."""
    from tracker import check_registry

    label = escape(rule.label)
    fixes = (
        f"on the answer key it fixes [green]{result.fixed}[/green] wrong, loses "
        f"[red]{result.lost}[/red] right, leaves {result.still_wrong} wrong."
    )
    touched = len(result.touched)
    if rule.action == "empty":
        console.print(f"[bold]{label}[/bold] on {result.field}: {fixes}")
        console.print(
            f"Across the database it would empty {len(result.emptied)} and change "
            f"{len(result.changed)} of {result.held} stored values."
        )
    elif rule.action == "hold":
        console.print(
            f"[bold]{label}[/bold], held for a ruling, on {result.field}: while held, {fixes}"
        )
        console.print(
            f"Across the database {touched} of {result.held} stored values would wait for a "
            f"person's ruling: {len(result.emptied)} read empty meanwhile and "
            f"{len(result.changed)} fall to another statement."
        )
    else:
        keyed = result.keyed
        console.print(
            f"[bold]{label}[/bold] as a flag on {result.field}: it changes nothing. It flags "
            f"{touched} of {result.held} stored values; of those on the answer key, "
            f"{keyed['wrong']} {_is(keyed['wrong'])} wrong and {keyed['right']} right."
        )
    found = check_registry.estimate_of([result])
    if found["answers"]:
        console.print(
            f"Of the {touched} it touches, {found['answers']} {_is(found['answers'])} on the "
            f"answer key and {found['right_answers']} of those {_is(found['right_answers'])} "
            f"right, so {_about(found)}."
        )
    elif touched == 1:
        console.print(
            "The one value it touches is not on the answer key, so nothing says whether it "
            "is right."
        )
    elif touched:
        console.print(
            f"None of the {touched} it touches is on the answer key, so nothing says how many "
            "are right."
        )


def _print_total(got) -> None:
    """Every field together, when a rule guards more than one."""
    found = got.estimate
    line = f"In all it touches {len(got.touched)} stored values."
    if found["answers"]:
        line += f" Taking each field's share right on its own, {_about(found)}."
    other = found["touched_without_answers"]
    if other == 1:
        line += " Nothing says whether the other one is right."
    elif other:
        line += f" Nothing says how many of the other {other} are right."
    console.print(line)


def _about(found: dict) -> str:
    """The estimate as a clause: the share right on the key, stretched, with its interval."""
    return (
        f"[bold]about {found['right']:.0f} of the {found['touched']} are right[/bold] "
        f"(95% interval {found['low']:.0f} to {found['high']:.0f}): an estimate from "
        f"{found['answers']} answer{'' if found['answers'] == 1 else 's'}, not a count"
    )


def _is(count: int) -> str:
    return "is" if count == 1 else "are"


def _print_registry() -> None:
    from tracker import check_registry

    if json_mode():
        emit(check_registry.describe())
        return
    for check in check_registry.CHECKS.values():
        console.print(f"[bold]{check.name}[/bold]  {escape(check.description)}")
        fields = ", ".join(check.fields)
        if check.default_fields != check.fields:
            fields += f" (by default {', '.join(check.default_fields)})"
        console.print(f"    fields: {fields}")
        for p in check.params:
            choices = f" [{'|'.join(p.choices)}]" if p.choices else ""
            default = check_registry.shown(p.default)
            console.print(
                f"    --param {p.name}={escape(default)}{escape(choices)}  {escape(p.help)}"
            )
    console.print("Actions (--action):")
    for name, meaning in check_registry.ACTIONS.items():
        console.print(f"    {name:6} {meaning}")
