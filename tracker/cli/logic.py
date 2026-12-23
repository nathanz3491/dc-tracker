"""`tracker logic` — find values that contradict each other, and settle what can be.

Three commands and the three ways a finding can be settled: by a rule, by a model
reading the sources, or by a person at the keyboard. The pipeline these commands
drive is drawn in `docs/workflows/logic.md`; touching a function named in that
page's source map means updating the page in the same commit (`CLAUDE.md` §7).
"""

from __future__ import annotations

import atexit
from dataclasses import dataclass
from dataclasses import field as dc_field
from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape
from sqlalchemy import select

from tracker.cli._shared import (
    _db_path,
    _explain_db_locks,
    _fail,
    _location,
    _print_ceiling,
    _print_held,
    _print_report_rows,
    _print_tally,
    _read_engine,
    _use_llm,
    _workers,
    again_flag,
    console,
    emit,
    err,
    json_mode,
    logic_app,
)
from tracker.config import get_settings
from tracker.db import AlreadyRunning, acquire_write_lock, init_db, session_scope
from tracker.models import Project


@logic_app.command("check")
def logic_check(
    read: Annotated[
        int,
        typer.Option(
            "--read",
            help="Also have a model read this many projects. 0 runs only the free checks.",
        ),
    ] = 0,
    audit: Annotated[
        int,
        typer.Option(
            "--audit",
            help=(
                "Also audit the evidence behind this many rows' values, costliest "
                "first. One LLM call per row; 0 skips it."
            ),
        ),
    ] = 0,
    project_id: Annotated[
        int | None,
        typer.Option("--id", help="Check one project.", show_default=False),
    ] = None,
    severity: Annotated[
        str | None,
        typer.Option("--severity", help="Show only `error` or only `warning`.", show_default=False),
    ] = None,
    code: Annotated[
        str | None,
        typer.Option("--code", help="Show only one kind of finding.", show_default=False),
    ] = None,
    collisions: Annotated[
        bool, typer.Option("--collisions/--no-collisions", help="Show source disagreements.")
    ] = True,
    limit: Annotated[int, typer.Option("--limit", help="Findings to print.")] = 40,
    llm_provider: Annotated[
        str | None,
        typer.Option(
            "--llm-provider",
            help="Which model answers: 'deepseek' (the API) or 'ollama' (local).",
            show_default=False,
        ),
    ] = None,
) -> None:
    """Find values that contradict each other, and say which source wins.

    Every other check asks whether a value is supported. This one asks whether the
    supported values agree: a row can be perfectly cited and still be impossible.
    A campus marked `operational` whose construction track has reached nothing is
    either the wrong phase or a missing milestone, and both citations behind it
    can be sound.

    Three layers, and only the last one costs anything.

    **Rules** run always and are free. They state their reasoning, so you can
    disagree with one without reading any code: energised before operational,
    built above planned, online before announced, a milestone dated next year
    counted as already reached.

    **Collisions** are two sources claiming different values for one field. The
    winner is not decided here — it is read back from the same per-field policy
    the write path used, and the reason is printed with it. That reason is *not*
    always "the better source won": built capacity takes the largest figure,
    `first_announced` the earliest, and the identity fields are never overwritten
    at all. Only the rest are settled by credibility and then recency.

    **Judgement** is `--read N`, costs one LLM call per project, and is off by
    default. It catches what a rule cannot phrase — a blocker describing a problem
    the milestones say is solved. Every finding it returns must name two fields
    and quote its evidence, or it is dropped; it is never allowed to pick a
    collision winner, and nothing it says is written to the database.

    **The evidence audit** is `--audit N`, the same cost, and asks the prior
    question: does each value's own recorded sentence actually state it — or is
    it a programme-wide total quoted as one campus's money, a figure about a
    different building, an aspiration recorded as a schedule? Rows are read
    costliest first. A finding a person confirms is answered by demoting the
    value in `tracker review`; an unconfirmed investment figure already stays
    out of the capex sums, so the repair path exists before the audit runs.
    """
    _use_llm(llm_provider)
    from tracker import logic as logic_mod

    engine = _read_engine()
    extractor = None
    if read > 0 or audit > 0:
        from tracker.llm import LLMUnavailable, reasoning_extractor

        try:
            extractor = reasoning_extractor(get_settings())
        except LLMUnavailable as exc:
            _fail(str(exc))

    def announce(project) -> None:
        console.print(f"[dim]reading #{project.id} {project.company} — {project.name}[/dim]")

    def announce_audit(project) -> None:
        console.print(
            f"[dim]auditing evidence on #{project.id} {project.company} — {project.name}[/dim]"
        )

    # Progress lines share stdout with the payload, so in --json mode they would
    # corrupt it — the very first announce makes `json.load` fail at char 0.
    narrate = not json_mode()
    with session_scope(engine, commit=False) as session:
        report = logic_mod.review(
            session,
            extractor=extractor,
            read_limit=read or None,
            audit_limit=audit or None,
            only=project_id,
            on_examine=announce if read and narrate else None,
            on_audit=announce_audit if audit and narrate else None,
        )

    findings = report.findings
    if severity:
        findings = [f for f in findings if f.severity == severity.lower()]
    if code:
        findings = [f for f in findings if f.code == code]

    if json_mode():
        emit(
            {
                "projects": report.projects,
                "examined": report.examined,
                "audited": report.audited,
                "unreadable": report.unreadable,
                "findings": [f.as_json() for f in findings],
                "collisions": [c.as_json() for c in report.collisions],
            }
        )
        return

    _print_report_rows(report.as_rows(), title="logic")
    console.print()

    # Said out loud, not left in a table row. A truncated reply was paid for and
    # produced nothing, and the one reading it must not take that for "clean".
    if report.unreadable.get("truncated"):
        console.print(
            f"[yellow]{report.unreadable['truncated']} row(s) ran out of room while the "
            f"model was reasoning[/yellow] [dim]— those calls were paid for and returned "
            f"nothing. That is not the same as finding no contradictions; raise "
            f"MAX_TOKENS in tracker/logic.py (currently {logic_mod.MAX_TOKENS}).[/dim]"
        )
    if report.unreadable.get("unusable") or report.unreadable.get("error"):
        console.print(
            f"[yellow]{report.unreadable.get('unusable', 0) + report.unreadable.get('error', 0)} "
            "row(s) could not be read[/yellow] [dim]— run with -v for the reason[/dim]"
        )

    if not findings:
        console.print("[green]no contradictions[/green]")
    else:
        by_project: dict[int, list] = {}
        for finding in findings[:limit]:
            by_project.setdefault(finding.project_id, []).append(finding)
        for pid, group in by_project.items():
            console.print(f"[bold]#{pid}[/bold]")
            for finding in group:
                style = "red" if finding.severity == logic_mod.ERROR else "yellow"
                tag = "model" if finding.inferred else finding.code
                console.print(f"  [{style}]{tag}[/{style}] {escape(finding.summary)}")
                if finding.remedy:
                    console.print(f"    [dim]{escape(finding.remedy)}[/dim]")
        if len(findings) > limit:
            console.print(f"\n[dim]{len(findings) - limit} more; raise --limit[/dim]")

    if collisions and report.collisions:
        console.print(
            f"\n[bold]{len(report.collisions)} field(s) where sources disagree[/bold] "
            "[dim]— the kept value and why[/dim]"
        )
        for collision in report.collisions[:limit]:
            console.print(
                f"  #{collision.project_id} [bold]{collision.field}[/bold]: "
                f"{escape(str(collision.winner)[:44])} "
                f"[dim]over[/dim] {escape(str(collision.loser)[:44])}"
            )
            console.print(f"    [dim]{escape(collision.why)}[/dim]")
            if collision.stored_disagrees:
                console.print(
                    f"    [red]the row holds {escape(str(collision.stored)[:44])}[/red] "
                    "[dim]— run `tracker init` to recompute it from its sources[/dim]"
                )

    console.print(
        "\n[dim]nothing here is written. A contradiction is a question for a person: "
        "confirm the row in `tracker review`, or fold duplicates with `tracker merge`.[/dim]"
    )


@logic_app.command("conflicts")
def logic_conflicts(
    project_ids: Annotated[
        list[int] | None,
        typer.Argument(help="Only these projects. Default: every project.", show_default=False),
    ] = None,
    field: Annotated[
        str | None,
        typer.Option("--field", help="Settle one field only, e.g. investment_usd."),
    ] = None,
    limit: Annotated[int, typer.Option("--limit", help="Fields to settle. 0 for all.")] = 20,
    apply: Annotated[
        bool, typer.Option("--apply", help="Write. Without it, proposes and writes nothing.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Skip the confirmation for a large run.")] = (
        False
    ),
    llm_provider: Annotated[
        str | None,
        typer.Option(
            "--llm-provider",
            help="Which model answers: 'deepseek' (the API) or 'ollama' (local).",
            show_default=False,
        ),
    ] = None,
) -> None:
    """Let one model read every source about a contested field and settle it.

    **Costs one to two LLM calls per contested field.** Reasoning tier, because
    this is the hardest question the tool asks.

    Every other value in this database was extracted from one article in
    isolation, and the disagreements between articles are then settled by a sort:
    quote-backed first, then source weight, then date. That is the right default
    and it cannot tell a superseded figure from a rival one. Hyperion (#10) held
    Meta's 2024 $10B over its 2026 $50B because both come from the same publisher
    at the same weight, and crawl order decided it.

    So this is the one path where a model compares two contradicting sentences.
    It sees every quote-backed claim about one field at once — the value, the
    verbatim sentence, the publisher, and when they published — and answers with
    one key from a closed list.

    **It cannot type a value.** The options are figures publishers actually
    printed, already stored with their quotes; the model picks among them. A
    sentence nobody published has nowhere to enter by this path.

    **Refusing is a real answer.** Two credible publishers stating two figures
    with nothing to separate them is refused, not guessed at, and the
    disagreement stays disclosed in the row's notes. A second, adversarial call
    tries to knock every answer down before it is kept.

    **What `--apply` writes is not the field.** It marks the losing claims
    `superseded` on their own citations and re-derives the row, so the value still
    equals what its citations imply. Run `tracker backfill dates` first — the
    tiebreak, and this model, both reason from publication dates.
    """
    _use_llm(llm_provider)
    from typing import Any as _Any

    from tracker import conflicts as conflicts_mod

    engine, _ = init_db(_db_path()) if apply else (_read_engine(), None)

    with session_scope(engine, commit=False) as session:
        query = select(Project).order_by(Project.id.asc())
        if project_ids:
            query = query.where(Project.id.in_(project_ids))
        found: list[tuple[int, _Any]] = []
        for project in session.scalars(query).all():
            for dispute in conflicts_mod.disputes(project):
                if field and dispute.field != field:
                    continue
                found.append((project.id, dispute))

    chosen = found[:limit] if limit else found
    _print_report_rows(
        [
            ("contested fields", len(found)),
            ("will settle now", len(chosen)),
            ("LLM calls at most", len(chosen) * conflicts_mod.MAX_CALLS_PER_FIELD),
        ],
        title="logic conflicts",
    )
    if not chosen:
        console.print(
            "[green]nothing contested[/green] [dim]— no field has two quote-backed claims "
            "that genuinely disagree.[/dim]"
        )
        return

    if len(chosen) > 20 and not yes and not json_mode():
        console.print(
            f"\n[yellow]up to {len(chosen) * conflicts_mod.MAX_CALLS_PER_FIELD} LLM calls."
            "[/yellow] [dim]Re-run with --yes, or use --limit to go in tranches.[/dim]"
        )
        raise typer.Exit(1)

    from tracker.llm import LLMUnavailable, judgement_extractor

    try:
        extractor = judgement_extractor(get_settings())
    except LLMUnavailable as exc:
        _fail(str(exc))
        return

    if apply:
        try:
            release_lock = acquire_write_lock(_db_path(), command="logic conflicts")
        except AlreadyRunning as exc:
            _fail(str(exc))
            raise
        atexit.register(release_lock)

    report = conflicts_mod.SolveReport(disputes=len(chosen))
    console.rule("[bold]settle[/bold]", align="left")
    with _explain_db_locks(), session_scope(engine, commit=apply) as session:
        for project_id, dispute in chosen:
            outcome = conflicts_mod.solve(dispute, extractor=extractor)
            report.calls += outcome.calls
            report.outcomes.append(outcome)
            if outcome.verdict == "resolved":
                report.resolved += 1
                if apply:
                    project = session.get(Project, project_id)
                    report.written += conflicts_mod.apply_outcome(session, project, outcome)
                    # Per field, so a run that dies partway keeps what it settled.
                    session.commit()
            elif outcome.verdict == "refused":
                report.refused += 1
            else:
                report.errors += 1
            console.print(f"  {escape(outcome.render())}")

    if json_mode():
        emit({"rows": dict(report.as_rows()), "outcomes": [o.render() for o in report.outcomes]})
        return

    _print_report_rows(
        report.as_rows(),
        title="logic conflicts" + ("" if apply else " (proposal)"),
        warn={"errors"},
    )
    if not apply and report.resolved:
        console.print(
            f"\n[yellow]Nothing written.[/yellow] [dim]--apply supersedes the losing claims "
            f"on {report.resolved} field(s) and re-derives the rows.[/dim]"
        )
    if report.refused:
        console.print(
            f"[dim]{report.refused} refused. That is a recorded answer, not a failure — the "
            f"disagreement stays in the row's notes with both citations intact.[/dim]"
        )


@logic_app.command("resolve")
def logic_resolve(
    auto_only: Annotated[
        bool,
        typer.Option("--auto", help="Only the repairs needing no decision. No prompts."),
    ] = False,
    apply: Annotated[
        bool, typer.Option("--apply", help="With --auto: write. Otherwise implied.")
    ] = False,
    llm: Annotated[
        bool,
        typer.Option(
            "--llm",
            help="The old fixed-menu path: one call, one letter from a hand-written list.",
        ),
    ] = False,
    agent: Annotated[
        bool,
        typer.Option(
            "--agent/--no-agent",
            help=(
                "Default. A model reads the articles, searches if it must, and rules "
                "wrong claims out of the merge. Suppressed by --auto and --llm."
            ),
        ),
    ] = True,
    min_confidence: Annotated[
        float,
        typer.Option(
            "--min-confidence", help="With --agent: refuse a ruling below this. 0 allows any."
        ),
    ] = 0.75,
    code: Annotated[
        str | None,
        typer.Option("--code", help="Work through one kind of finding only.", show_default=False),
    ] = None,
    limit: Annotated[int, typer.Option("--limit", help="Findings to offer.")] = 30,
    projects: Annotated[
        list[int] | None,
        typer.Option(
            "--project",
            help="Only findings on this row; repeat for several. How the loop director "
            "puts the agent on particular rows.",
            show_default=False,
        ),
    ] = None,
    suspects: Annotated[
        int,
        typer.Option(
            "--suspects",
            help="Instead of the findings, offer the N values the suspicion score ranks "
            "most likely wrong tonight, a fifth of them drawn at random (`tracker suspect`).",
        ),
    ] = 0,
    survival: Annotated[
        int,
        typer.Option(
            "--survival",
            help="Instead of the findings, re-read N of the previous night's search finds "
            "(fill-outcomes.jsonl), drawn at random and split between the test groups, and "
            "file whether each held (survival.jsonl): what the ranking of the search "
            "passes learns from.",
        ),
    ] = 0,
    values: Annotated[
        str | None,
        typer.Option(
            "--values",
            help="Instead of the findings, re-read these values, ID:FIELD,ID:FIELD, as "
            "--survival does. Files nothing.",
            show_default=False,
        ),
    ] = None,
    again: Annotated[
        bool,
        again_flag(
            "Re-offer findings already answered on their row, or put to the agent on the "
            "same evidence."
        ),
    ] = False,
    llm_provider: Annotated[
        str | None,
        typer.Option(
            "--llm-provider",
            help="Which model answers: 'deepseek' (the API) or 'ollama' (local).",
            show_default=False,
        ),
    ] = None,
) -> None:
    """Settle the collisions that can be settled, by re-running the merge policy.

    **Where the winner comes from.** Two sources disagreeing on one field is
    decided by how good each source is and how recently it was read — the more
    credible wins, and recency breaks the tie. That is already applied at write
    time, which is why a healthy database shows nothing to do here: the value on
    the row *is* the winner. This command exists for when it is not, which happens
    after a hand edit or when a source is attached by a path that did not
    re-derive. Re-running the policy is arithmetic, not a judgement.

    **Five fields do not use credibility, and that is deliberate.** Built capacity
    takes the largest cited figure, because energised megawatts only go up and a
    better source describing an earlier state should not walk it back.
    `first_announced` takes the earliest, because that is what "first" means.
    `phase` takes the furthest along unless a source says it stopped. Name,
    company and the location fields are never overwritten once set, because churn
    in an identity field is worse than staleness. `tracker logic check` prints
    which rule settled each collision, so the reason is always on screen.

    **Everything else needs a person and is left alone.** Whether 100 MW built
    against 32 MW planned means the plan was revised or the two figures describe
    different phases of one campus is not in the row; a tool that picked one would
    be inventing a fact. Measured on the live database, 0 of 149 findings were
    mechanically resolvable — which is the honest reason there is no button that
    fixes everything.

    **Then it hands you the rest, one at a time.** With the evidence on screen and
    the answers as single keys, because that is the difference between a report
    and a tool: a person looking at `100 MW built against 32 MW planned` with both
    quotes in front of them settles it in two seconds, and what they lacked was
    somewhere to put the answer. Every edit is written into the row's notes as
    plain prose, which is the one kind of note re-ingesting never erases.

    `--auto` does the no-decision repairs and stops, for scripts and for the
    console, which has no keyboard.

    **`--llm` lets a model choose instead of you**, one call per finding, and it
    skips whenever the evidence does not clearly favour one option. This is
    allowed where `tracker infer` bars a model from 关键数字, and the difference is
    worth understanding: `infer` asks a model to produce a number from general
    knowledge, whereas here every option was written by a person and operates only
    on figures already in the row with citations behind them. The model's whole
    output is one character from a closed set — it cannot type a value.

    Two things it may never do. It cannot mark a row verified, because that means
    "an operator says this is right" and feeds the confidence score. And its edits
    are recorded as `model resolved`, never `operator resolved`, so a reader six
    months later can tell that nobody looked.
    """
    _use_llm(llm_provider)
    import sys as _sys

    from tracker import logic as logic_mod

    if survival or values:
        if survival and values:
            _fail("pass --survival or --values, not both")
        if suspects or code or auto_only or llm or not agent:
            _fail(
                "--survival and --values put values to the agent: pass them without "
                "--suspects, --code, --auto, --llm or --no-agent"
            )
    named = _parse_values(values) if values else []

    path = _db_path()
    if not path.is_file():
        _fail(f"database not found: {path}\nRun `tracker init` first.")

    # `--agent` is the default and the other two paths are the opt-outs, because
    # the menu was the ceiling: `decide` declines 432 of 526 findings before it
    # calls a model at all. `--auto` (mechanical only) and `--llm` (the old menu)
    # both suppress it, so a script pinned to either keeps its behaviour.
    use_agent = agent and not auto_only and not llm

    extractor = None
    if llm or use_agent:
        from tracker.llm import LLMUnavailable, agent_extractor, judgement_extractor

        try:
            # The agent pays its effort per turn across nine to twelve calls, so it
            # gets its own tier. `--llm` is one call per finding, a pick from a
            # closed menu, which is the judgement tier's shape rather than `infer`'s.
            build = agent_extractor if use_agent else judgement_extractor
            extractor = build(get_settings())
        except LLMUnavailable as exc:
            # A bare `logic resolve` used to be the interactive walkthrough, and
            # making the agent the default must not take that away from somebody
            # with no key. Fall back where a person is watching; fail where one is
            # not, because a script that asked for the agent and silently got
            # nothing is worse than a script that stops.
            if not use_agent or not _sys.stdin.isatty() or json_mode():
                _fail(str(exc))
            err.print(f"[yellow]no model available, so answering by hand instead[/yellow]\n{exc}")
            use_agent = False

    interactive = (
        not auto_only and not llm and not use_agent and _sys.stdin.isatty() and not json_mode()
    )
    writing = interactive or apply or llm or use_agent

    if writing:
        engine, _ = init_db(path)
        try:
            release_lock = acquire_write_lock(path, command="logic resolve")
        except AlreadyRunning as exc:
            _fail(str(exc))
            raise
        atexit.register(release_lock)
    else:
        engine = _read_engine()

    with _explain_db_locks(), session_scope(engine, commit=writing) as session:
        repairs = logic_mod.resolve_drift(session, apply=writing)
        rereads = None
        if suspects:
            # The ranking's values, put to the same agent as a finding is: it re-reads
            # the sources and keeps the value or rules out the claims behind it, and
            # what it did lands in the verdict log the score is retrained from.
            from tracker import suspect as suspect_mod

            findings = suspect_mod.suspects(path, suspects, session=session, again=again)
        elif survival or named:
            # Values the search passes found, put to the same agent the same way, so
            # the ranking of those passes learns which finds hold.
            rereads = _rereads(session, path, survival=survival, named=named)
            findings = rereads.findings
        else:
            report = logic_mod.review(session)
            findings = [f for f in report.findings if not code or f.code == code]
        if projects:
            wanted = set(projects)
            findings = [f for f in findings if f.project_id in wanted]

        # Drop what has already been answered on this row. `audit resolve` has
        # skipped settled findings since it was written; `logic resolve` did not,
        # so it re-offered all 1,272 every run — including 384 of one code — and a
        # person or a model had to decline the same question every time. That is
        # also what makes "open findings" a number that can fall.
        if not again:
            from tracker.audit import settled_codes

            settled: dict[int, set[str]] = {}
            kept = []
            for finding in findings:
                if finding.project_id not in settled:
                    row = session.get(Project, finding.project_id)
                    settled[finding.project_id] = settled_codes(row) if row else set()
                if finding.code not in settled[finding.project_id]:
                    kept.append(finding)
            skipped = len(findings) - len(kept)
            findings = kept
            if skipped and not json_mode():
                console.print(
                    f"[dim]skipping {skipped} finding(s) already answered on their row; "
                    "--again to see them[/dim]"
                )
        # Findings something can be done about, first. The list was ordered by
        # project id, so `--limit 30` handed a person — or a model — thirty
        # questions whose only answers were "verify" and "skip", and the ones with
        # a real edit behind them sat at position 190.
        #
        # Then by the suspicion score (`suspect.ranked`): a round is capped (60 a
        # night) and reads in this order, so the findings about values likeliest to be
        # wrong are read before the cap, not wherever their project id falls. Pure
        # ordering — nothing is skipped, and an unscored field sorts as 0.
        suspicion = _suspicion_by_field(path)
        findings.sort(
            key=lambda f: (
                not logic_mod.resolvable(f),
                -_suspicion_of(f, suspicion),
                f.project_id,
            )
        )

        if json_mode():
            emit(
                {
                    "repaired": [
                        {
                            "project_id": r.project_id,
                            "changes": {f: {"was": w, "now": n} for f, (w, n) in r.changes.items()},
                        }
                        for r in repairs
                    ],
                    "left_for_a_person": [f.as_json() for f in findings],
                }
            )
            return

        # Past tense only when it happened. `resolve_drift` computes the same list
        # either way — that is deliberate, so the preview and the change come from
        # identical code — but printing "repaired" on a run that wrote nothing told
        # the reader the opposite of the truth. `--auto` without `--apply` is the
        # preview a person reads before letting it write, so this is the path most
        # likely to be read and believed.
        label = "repaired" if writing else "would repair"
        for repair in repairs:
            console.print(
                f"[green]{label}[/green] #{repair.project_id} {escape(repair.label[:60])}"
            )
            for name, (was, now) in repair.changes.items():
                console.print(f"  {name}: {escape(str(was)[:36])} -> {escape(str(now)[:36])}")
        if repairs:
            console.print()
        if repairs and not writing:
            # Said the way `logic conflicts` says it, because it is the same fact.
            console.print(
                "[yellow]Nothing written.[/yellow] [dim]Re-run with --apply to "
                "re-derive these rows.[/dim]\n"
            )

        # The findings a comparison answers, applied without asking anybody.
        #
        # Held to `audit.free_answer`'s bar: a read of data already stored, never a
        # judgement about which of two sourced figures to believe. Two codes clear
        # it and between them they were 448 of 536 resolvable findings — so this is
        # most of what makes a whole-database pass affordable instead of one model
        # call per finding.
        if writing:
            answered = 0
            # Once per row and code: each of these actions repairs the whole row, so
            # the second finding of a code on one row was being "answered" by an
            # action with nothing left to do, and wrote `closed 0 obstacle(s)`.
            done: set[tuple[int, str]] = set()
            for finding in list(findings):
                choice = logic_mod.free_answer(session.get(Project, finding.project_id), finding)
                if choice is None:
                    continue
                key, why = choice
                row = session.get(Project, finding.project_id)
                action = next(
                    (a for a in logic_mod.ACTIONS.get(finding.code, ()) if a.key == key), None
                )
                if action is None or row is None:
                    continue
                if (row.id, finding.code) not in done:
                    what = action.apply(session, row, finding)
                    logic_mod.record_decision(row, finding.code, what, by="rule", detail=why)
                    done.add((row.id, finding.code))
                findings.remove(finding)
                answered += 1
            if answered:
                session.flush()
                console.print(
                    f"[green]{answered}[/green] finding(s) answered by comparison — "
                    "no model, no decision\n"
                )
            # Committed before a model is asked anything. The agent loop rolls its
            # session back on a refused or failed ruling, and a rollback here used to
            # take the drift repairs and the free answers above with it — after both
            # had been printed as done. It also releases the write lock for the
            # minutes the agent runs take.
            session.commit()

        if not findings:
            console.print("[green]nothing left to decide[/green]")
            return

        if use_agent:
            # Not `logic_mod.resolvable`, which is a property of the fixed menu:
            # `decide` can only answer with a key from `ACTIONS[code]` and most
            # codes have none. An agent rules claims out of the merge instead, so
            # the codes the menu could never touch do reach a model here.
            #
            # But not *every* code, which is what this path assumed for too long.
            # Superseding a claim moves a project scalar, and the tranche findings
            # — the largest group of what the menu could not answer — live in rows
            # it cannot write. `_triage_by_agent` filters those out and says so.
            #
            # The whole list, not `[:limit]`, for the reason spelled out on the
            # path below: the limit is a budget for *calls*, and slicing before the
            # unanswerable ones are removed spends it on findings that will never
            # reach a model.
            got = _triage_by_agent(
                session,
                findings,
                extractor,
                min_confidence=min_confidence,
                limit=limit,
                again=again,
                workers=_workers("agent"),
            )
            if rereads is not None:
                _file_rereads(session, rereads, got)
            return

        if llm:
            # The whole list, not `[:limit]`: the limit is a budget for *calls*,
            # and slicing before the unanswerable ones are filtered out spent it
            # on findings the model can only decline. Ordered by project id, the
            # first thirty were almost all of that kind.
            _triage_by_model(session, findings, logic_mod, extractor, limit=limit)
            return

        if not interactive:
            console.print(
                f"[bold]{len(findings)}[/bold] contradiction(s) need a person.\n"
                "[dim]Run `tracker logic resolve` in a terminal to work through them; "
                "each one offers the edits that answer it.[/dim]"
            )
            return

        _triage(session, findings[:limit], logic_mod)


def _suspicion_by_field(path) -> dict[tuple[int, str], float]:
    """Tonight's suspicion score, `(project id, field) -> p_wrong`, read once per run."""
    from tracker import suspect as suspect_mod

    out: dict[tuple[int, str], float] = {}
    for row in suspect_mod.ranked(path):
        try:
            out[(int(row["project_id"]), str(row["field"]))] = float(row["p_wrong"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _suspicion_of(finding, suspicion: dict[tuple[int, str], float]) -> float:
    """The likeliest-wrong of a finding's fields on its row, or 0 when none is scored."""
    return max(
        (suspicion.get((finding.project_id, name), 0.0) for name in finding.fields or ()),
        default=0.0,
    )


def _triage_by_agent(
    session,
    findings: list,
    extractor,
    *,
    min_confidence: float = 0.75,
    limit: int = 30,
    again: bool = False,
    workers: int = 1,
):
    """Let a model read the sources and rule wrong claims out, one finding at a time.

    Returns the pass's `judged.Run`, whose results say what came of each finding, or
    None when nothing reached the model.

    Prints what each run *looked at* as well as what it concluded. That is not
    decoration: the difference between "declined after reading three articles" and
    "declined after reading nothing" is the difference between a considered answer
    and a broken tool, and only the trail distinguishes them.

    The runs go through `triage.triage_findings`, which commits each finding as it
    lands, rolls back one that fails and goes on, holds back what was already put
    to the agent on the same evidence, and stops at the spend ceiling.

    **Findings no ruling can answer never reach the model**, which is the same
    filter `_triage_by_model` applies below for the same reason and a different
    mechanism. Superseding a claim moves a project scalar; six of the rules are
    about how a campus is split into tranches, and ~250 of those are in the backlog
    naming a project field they cannot be repaired through. They were each costing a
    full agent run — whole articles read at ~45,000-260,000 tokens — to arrive at the
    only answer available. They are counted and reported in one line, which is what
    they are worth.
    """
    from tracker import triage as triage_mod
    from tracker.audit import left_as_it_was
    from tracker.judged import Tokens
    from tracker.models import Project

    unanswerable = [f for f in findings if not triage_mod.can_rule_on(f)]
    findings = [f for f in findings if triage_mod.can_rule_on(f)]
    if unanswerable:
        by_code: dict[str, int] = {}
        for finding in unanswerable:
            by_code[finding.code] = by_code.get(finding.code, 0) + 1
        listed = ", ".join(
            f"{code} x{n}" for code, n in sorted(by_code.items(), key=lambda kv: -kv[1])
        )
        console.print(
            f"[dim]{len(unanswerable)} finding(s) name nothing a ruling can move and were "
            f"not sent to the model — {escape(listed)}.\n"
            "They are still worth reading: `tracker logic check`.[/dim]\n"
        )
    # And no finding whose row has nothing left to rule out: every claim on its
    # fields is already filed `misread`, so the only possible answer is "unusable",
    # known before the call. See `triage.has_live_claim`.
    spent_out = [
        f for f in findings if not triage_mod.has_live_claim(session.get(Project, f.project_id), f)
    ]
    if spent_out:
        findings = [f for f in findings if f not in spent_out]
        console.print(
            f"[dim]{len(spent_out)} finding(s) have nothing left to rule out — every claim "
            "on their fields already is — and were not sent to the model.[/dim]\n"
        )
    if not findings:
        console.print("[yellow]nothing here a ruling could answer[/yellow]")
        return None

    # `stood` is a ruling that struck the citation stating the row's value while
    # another citation states it too, so the value did not move: "construction ->
    # construction". Counted apart from the rulings, which it was not: on 2026-10-19
    # three of the night's nine "ruled" changed nothing a reader of the row could see.
    tally = {"ruled": 0, "stood": 0, "left": 0, "unusable": 0, "errored": 0}
    tokens = Tokens()
    shown = {"index": 0, "total": 0}

    def started(run, chosen) -> None:
        shown["total"] = len(chosen)
        _print_held(run.held, "finding(s)", "already put to the agent", out=console)
        if not chosen:
            console.print("[green]nothing here the agent has not already been asked[/green]")

    def announce(got) -> None:
        shown["index"] += 1
        outcome = got.outcome
        tokens.add(outcome)
        head = f"[dim]{shown['index']}/{shown['total']}[/dim] #{got.project_id} {escape(got.name[:32])}"
        if outcome.verdict == "ruled":
            if all(left_as_it_was(change) for change in outcome.changes):
                tally["stood"] += 1
                console.print(
                    f"{head}  [yellow]{escape(outcome.changes[0])}[/yellow]"
                    "[dim] — value unchanged: another citation still states it[/dim]"
                )
            else:
                tally["ruled"] += 1
                console.print(f"{head}  [green]{escape(outcome.changes[0])}[/green]")
            console.print(f"      [dim]{escape(outcome.note[:150])}[/dim]")
        elif outcome.verdict == "left":
            tally["left"] += 1
            console.print(f"{head}  [dim]left alone[/dim]")
            console.print(f"      [dim]{escape(outcome.note[:200])}[/dim]")
        elif outcome.verdict == "unusable":
            tally["unusable"] += 1
            console.print(f"{head}  [yellow]unusable[/yellow] [dim]— {escape(outcome.note)}[/dim]")
        else:
            tally["errored"] += 1
            console.print(f"{head}  [red]error[/red] [dim]— {escape(outcome.note[:120])}[/dim]")
        trail = " → ".join(outcome.steps) or "nothing"
        console.print(f"      [dim]looked at: {escape(trail)}[/dim]")

    got = triage_mod.triage_findings(
        session,
        findings,
        extractor=extractor,
        min_confidence=min_confidence,
        limit=limit,
        again=again,
        workers=workers,
        on_each=announce,
        on_start=started,
    )
    if not got.results and not got.ceiling:
        return got
    _print_ceiling(got)
    if got.retried:
        console.print(
            f"[dim]{got.retried} finding(s) whose call failed were asked once more after "
            "the rest[/dim]"
        )
    _print_tally(
        [
            (tally["ruled"], "ruled", "bold"),
            (tally["stood"], "struck a citation and left the value as it was", "yellow"),
            (tally["left"], "left alone", "bold"),
            (tally["unusable"], "unusable", "yellow"),
            (tally["errored"], "errored", "red"),
        ],
        tokens,
        beyond=got.beyond,
        out=console,
    )
    if tally["stood"]:
        console.print(
            "  [dim]A citation struck while another states the same value leaves the row "
            "as it was, so those findings stay open and are asked again.[/dim]"
        )
    console.print(
        "\n[dim]A ruling supersedes a claim and re-derives the field, so it survives "
        "the next `backfill derive` — unlike the column assignments `--llm` makes. "
        "Recorded as `agent`, never as `operator`: nobody has read these sources. A "
        "finding left alone is not recorded on the row; it is asked again when its "
        "citations change or a month passes.[/dim]"
    )
    return got


# --- re-reading what the search passes found ----------------------------------------


@dataclass
class _Rereads:
    """What `--survival` or `--values` puts to the agent, and where its verdicts go."""

    #: (project, field) -> the find (`outcomes.Find`) asked about.
    finds: dict = dc_field(default_factory=dict)
    findings: list = dc_field(default_factory=list)
    #: The directory of survival.jsonl, or None to print the verdicts and file nothing.
    where: Path | None = None
    tonight: str = ""


def _parse_values(text: str) -> list[tuple[int, str]]:
    """`--values`: `ID:FIELD` pairs, each field one a ruling can reach."""
    from tracker.triage import RULEABLE_FIELDS

    out = []
    for part in (p.strip() for p in text.split(",")):
        if not part:
            continue
        pid, _, name = part.partition(":")
        if not pid.strip().isdigit() or name.strip() not in RULEABLE_FIELDS:
            _fail(
                f"--values takes ID:FIELD pairs, the field one of "
                f"{', '.join(sorted(RULEABLE_FIELDS))}; got {part!r}"
            )
        out.append((int(pid), name.strip()))
    return out


def _rereads(session, path, *, survival: int, named: list[tuple[int, str]]) -> _Rereads:
    """The values to re-read, as findings for the agent.

    `--survival`: a random `survival` of the previous night's finds, split between the
    test groups (`outcomes.sample`). A find whose value is already gone — emptied, or
    changed to another value since — did not hold, and is filed so now, free; one whose
    row is gone (merged or removed) is not judged at all. `--values`: the named values,
    as they stand.
    """
    from tracker.night import outcomes

    ledger = get_settings().spend_ledger
    where = outcomes.directory(path, ledger)
    out = _Rereads(where=where if survival else None, tonight=outcomes.night_of(ledger))
    if survival:
        finds = outcomes.sample(
            outcomes.read(where),
            outcomes.read(where, outcomes.SURVIVAL),
            tonight=out.tonight,
            n=survival,
        )
        if not finds:
            console.print(
                "[dim]no find from an earlier night's search passes left to re-read[/dim]"
            )
    else:
        finds = []
        for pid, name in named:
            project = session.get(Project, pid)
            value = getattr(project, name, None) if project is not None else None
            if value is None:
                console.print(f"[dim]#{pid} {name}: no value to re-read[/dim]")
                continue
            finds.append(outcomes.Find("", "", "", pid, name, outcomes.plain(value)))
    gone = []
    for find in finds:
        project = session.get(Project, find.project_id)
        if project is None:
            console.print(f"[dim]#{find.project_id}: merged or removed since; not judged[/dim]")
            continue
        now = getattr(project, find.field, None)
        if not outcomes.same(now, find.value):
            how = "emptied since" if now is None else f"changed since, to {outcomes.plain(now)}"
            gone.append(outcomes.verdict(find, held=False, how=how, tonight=out.tonight))
            console.print(
                f"#{find.project_id} {find.field} {escape(str(find.value))}: "
                f"[yellow]did not hold[/yellow] [dim]— {escape(how)}[/dim]"
            )
            continue
        out.finds[(find.project_id, find.field)] = find
        out.findings.append(outcomes.reread_finding(session, find))
    if out.where is not None:
        outcomes.append(out.where, outcomes.SURVIVAL, gone)
    return out


def _file_rereads(session, rereads: _Rereads, got) -> None:
    """What the agent made of each re-read value: held, or ruled out.

    Ruled out when the value moved under the ruling; held when the agent kept it, or
    struck one citation while another still states it. A run that ended without an
    answer, a ruling the rails refused, or a value never asked (held back, past the
    limit, or the money ran out) is no verdict, and is filed as none.
    """
    from tracker.night import outcomes

    asked = {}
    for result in got.results if got is not None else ():
        finding = getattr(result, "finding", None)
        if finding is not None and finding.fields:
            asked[(finding.project_id, finding.fields[0])] = result.outcome
    session.expire_all()
    lines = []
    for key, find in rereads.finds.items():
        outcome = asked.get(key)
        project = session.get(Project, find.project_id)
        if outcome is None or project is None:
            continue
        now = getattr(project, find.field, None)
        if not outcomes.same(now, find.value):
            held, how = False, "ruled out on re-reading"
        elif outcome.verdict == "ruled":
            held, how = True, "one citation struck, another still states it"
        elif outcome.verdict == "left" and outcome.ended == "leave_alone":
            held, how = True, "kept: the sources state it"
        else:
            continue
        lines.append(outcomes.verdict(find, held=held, how=how, tonight=rereads.tonight))
    kept = sum(1 for line in lines if line["verdict"] == outcomes.HELD)
    console.print(
        f"\nof {len(rereads.finds)} value(s) put to the agent: [bold]{kept}[/bold] held, "
        f"[bold]{len(lines) - kept}[/bold] ruled out, {len(rereads.finds) - len(lines)} "
        "not decided"
        + (" — filed in survival.jsonl" if rereads.where is not None and lines else "")
    )
    if rereads.where is not None:
        outcomes.append(rereads.where, outcomes.SURVIVAL, lines)


def _triage_by_model(session, findings: list, logic_mod, extractor, *, limit: int = 30) -> None:
    """Let a model answer each finding. One call per finding; it skips when unsure.

    Prints every decision *and* every skip with the reason, because a run that
    silently resolved 12 of 30 and said nothing about the other 18 would read as
    "the rest were fine". They were not — nobody has looked at them.

    **Findings no edit can answer never reach the model.** Sixteen of the
    twenty-two codes in circulation offer no action — a phase enum arguing with a
    campus that is half energised is a contradiction in the schema, not in the
    data — and `decide` can only ever answer "nothing to choose between" for them. On the live
    database that was 174 of 283 findings, and with the queue ordered by project
    id the first `--limit 30` was almost entirely made of them: twelve lines of
    "left alone" before a single decision. They are counted here and reported in
    one line, which is what they are worth.
    """
    from tracker.models import Project

    unanswerable = [f for f in findings if not logic_mod.resolvable(f)]
    findings = [f for f in findings if logic_mod.resolvable(f)]
    if unanswerable:
        by_code: dict[str, int] = {}
        for finding in unanswerable:
            by_code[finding.code] = by_code.get(finding.code, 0) + 1
        listed = ", ".join(
            f"{code} x{n}" for code, n in sorted(by_code.items(), key=lambda kv: -kv[1])
        )
        console.print(
            f"[dim]{len(unanswerable)} finding(s) have no edit that answers them and were "
            f"not sent to the model — {escape(listed)}.\n"
            "They are still worth reading: `tracker logic check`.[/dim]\n"
        )
    if not findings:
        console.print("[yellow]nothing here a model could act on[/yellow]")
        return

    from tracker import judged

    applied = 0
    declined = 0
    rejected: dict[str, int] = {}
    shown = {"index": 0, "total": min(len(findings), limit)}

    def settle(finding, project, decision):
        # Serial on purpose (one worker): `decide` reads the row while it asks, so
        # the call cannot leave the main thread. This is the old fixed-menu path,
        # kept for scripts pinned to `--llm`; the agent path is the one that overlaps.
        if not decision.acted:
            return judged.Done((finding, project.id, project.name, decision, ""))
        action = next(a for a in logic_mod.ACTIONS[finding.code] if a.key == decision.key)
        changed = action.apply(session, project, finding)
        logic_mod.record_decision(
            project,
            finding.code,
            changed,
            by=f"model ({decision.confidence:.2f})",
            detail=decision.reason,
        )
        return judged.Done((finding, project.id, project.name, decision, changed))

    def announce(got) -> None:
        nonlocal applied, declined
        _finding, project_id, name, decision, changed = got
        shown["index"] += 1
        head = f"[dim]{shown['index']}/{shown['total']}[/dim] #{project_id} {escape(name[:34])}"
        if changed:
            applied += 1
            console.print(f"{head}  [green]{escape(changed)}[/green]")
            console.print(f"      [dim]{escape(decision.reason[:110])}[/dim]")
        elif decision.outcome == "declined":
            # A decline is the model doing what it was told; a rejection is its
            # answer being unusable. Counting them together would hide a broken
            # prompt inside a pile of sensible caution. On its own line and not
            # truncated to 90 characters: a decline is a substantive reading — "the
            # noise complaint was first seen after the permit was approved" is the
            # answer, and clipping it mid-word threw away the most useful line.
            declined += 1
            console.print(f"{head}  [dim]left alone[/dim]")
            console.print(f"      [dim]{escape(decision.note[:220])}[/dim]")
        else:
            reason = decision.note.split(":")[0]
            rejected[reason] = rejected.get(reason, 0) + 1
            console.print(
                f"{head}  [yellow]unusable answer[/yellow] [dim]— {escape(decision.note[:70])}[/dim]"
            )

    def project_of(finding):
        project = session.get(Project, finding.project_id)
        return (project, finding) if project is not None else judged.Done(result=None)

    got = judged.run(
        session,
        findings,
        kind=None,
        subject=lambda f: f"{f.project_id}:{f.code}",
        fingerprint=str,
        projects=lambda f: [f.project_id],
        prepare=project_of,
        ask=lambda pair, _db: logic_mod.decide(pair[0], pair[1], extractor=extractor),
        apply=lambda finding, pair, decision: settle(finding, pair[0], decision),
        failed=lambda finding, error: console.print(
            f"#{finding.project_id}  [red]failed[/red] [dim]— {escape(str(error)[:140])}[/dim]"
        ),
        limit=limit,
        on_each=announce,
        label="logic-llm",
        fields=lambda f: [(f.project_id, name) for name in f.fields],
    )
    over_budget = got.beyond
    _print_ceiling(got)

    from tracker.upsert import recompute_confidence

    recompute_confidence(session)
    session.commit()

    console.print(
        f"\n[bold]{applied}[/bold] resolved, [bold]{declined}[/bold] the model declined"
        + (f", [yellow]{sum(rejected.values())}[/yellow] unusable" if rejected else "")
        + (f", {over_budget} beyond --limit" if over_budget else "")
    )
    for reason, count in sorted(rejected.items(), key=lambda kv: -kv[1]):
        console.print(f"  [yellow]{count:>3}[/yellow]  [dim]{escape(reason)}[/dim]")
    console.print(
        "\n[dim]Each edit is recorded on the project as `model resolved`, never as "
        "`operator resolved` — nobody has read the sources for these. Run "
        "`tracker logic resolve` with no flags to go through the rest yourself.[/dim]"
    )


def _triage(session, findings: list, logic_mod) -> None:
    """Walk an operator through findings, applying the edit they choose.

    Committed after each answer rather than at the end. Somebody triaging forty
    rows will stop partway, and losing the first thirty decisions to a Ctrl-C is
    the kind of thing that stops a tool being used twice.
    """
    from tracker.models import Project

    done = skipped = 0
    total = len(findings)
    for index, finding in enumerate(findings, start=1):
        project = session.get(Project, finding.project_id)
        if project is None:
            continue

        console.rule(f"[dim]{index} of {total}[/dim]", align="left")
        console.print(
            f"[bold]#{project.id}[/bold] {escape(project.company)} — {escape(project.name)}"
            f"  [dim]{escape(_location(project))}[/dim]"
        )
        style = "red" if finding.severity == logic_mod.ERROR else "yellow"
        console.print(f"[{style}]{finding.code}[/{style}] {escape(finding.summary)}")
        if finding.remedy:
            console.print(f"[dim]{escape(finding.remedy)}[/dim]")

        # The values in play, so the decision does not need another command.
        for name in finding.fields or ():
            value = getattr(project, name, None)
            quote = _one_quote(project, name)
            console.print(f"  [bold]{name}[/bold] = {escape(str(value))}")
            if quote:
                console.print(f'    [dim]"{escape(quote[:150])}"[/dim]')

        actions = logic_mod.ACTIONS.get(finding.code, ())
        for action in actions:
            console.print(f"  [bold cyan]{action.key}[/bold cyan]  {action.label}")
        console.print("  [bold cyan]v[/bold cyan]  it is fine as it is — mark the row verified")
        console.print("  [bold cyan]s[/bold cyan]  skip    [bold cyan]q[/bold cyan]  stop here")

        valid = {a.key for a in actions} | {"v", "s", "q"}
        choice = ""
        while choice not in valid:
            choice = typer.prompt("  >", default="s", show_default=False).strip().lower()

        if choice == "q":
            break
        if choice == "s":
            skipped += 1
            continue
        if choice == "v":
            from tracker.models import utcnow

            project.last_verified_at = utcnow()
            logic_mod.record_decision(project, finding.code, "confirmed correct as it stands")
        else:
            action = next(a for a in actions if a.key == choice)
            changed = action.apply(session, project, finding)
            logic_mod.record_decision(project, finding.code, changed)
            console.print(f"  [green]{escape(changed)}[/green]")
        session.commit()
        done += 1

    from tracker.upsert import recompute_confidence

    rescored = recompute_confidence(session)
    session.commit()
    console.print(
        f"\n[bold]{done}[/bold] decided, [bold]{skipped}[/bold] skipped"
        + (f", {rescored} row(s) rescored" if rescored else "")
        + "\n[dim]every decision is written into the project's notes. "
        "Re-run `tracker logic check` to see what is left.[/dim]"
    )


@logic_app.command("rule-out")
def logic_rule_out(
    project_id: Annotated[int, typer.Argument(help="The row.")],
    field: Annotated[
        str, typer.Argument(help="The field the claim is about, e.g. investment_usd.")
    ],
    citation: Annotated[
        list[str],
        typer.Option(
            "--citation",
            help="URL, or source id, of a citation whose claim to take out. Repeat for several.",
        ),
    ],
    why: Annotated[
        str,
        typer.Option("--why", help="What the sentence is really about. Kept in the row's notes."),
    ],
    reason: Annotated[
        str,
        typer.Option(
            "--reason",
            help="misread: the sentence was always about something else (a building, a "
            "programme, the land). superseded: right once, since restated.",
        ),
    ] = "misread",
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Show it; write nothing.")] = False,
) -> None:
    """Take one or more citations' claim about one field out of the merge, by hand.

    For a value a model got wrong — found in `tracker changes`, or on a row's card. It
    does what the audit's own repair does: the claim is marked decided-against on its
    citation (the article still says what it said; it just stops deciding the field),
    the field is emptied and re-derived from the claims left standing, and the decision
    goes into the row's notes as the operator's, with `--why`. Nothing types a value in:
    if another claim survives, the row takes it; if none does, the field stays empty.

    `logic resolve` does the same from a keyboard menu; this is for a person who has
    already read the sources and knows which sentence is wrong.

    **`blocks` takes a citation's tranches out instead** — for an article about a
    different site that named its buildings, such as NTT's 2025 land purchase for a
    216 MW second Hillsboro campus, read onto the existing campus as two planned
    tranches. The ruling outlives a re-read of the same article.
    """
    import json

    from tracker import logic as logic_mod
    from tracker.audit import fmt_value
    from tracker.conflicts import supersede
    from tracker.upsert import DECIDED_REASONS, recompute_confidence, recompute_from_sources

    if reason not in DECIDED_REASONS:
        _fail(f"--reason must be one of {', '.join(sorted(DECIDED_REASONS))} (got {reason!r})")
        return
    if field not in Project.__table__.columns and field != "blocks":
        _fail(f"{field!r} is not a project field (or `blocks`, for a citation's tranches)")
        return

    def claims(source) -> dict:
        try:
            return json.loads(source.claims or "{}")
        except ValueError:
            return {}

    engine, _ = init_db(_db_path())
    if not dry_run:
        try:
            release = acquire_write_lock(_db_path(), command="logic rule-out")
        except AlreadyRunning as exc:
            _fail(str(exc))
            raise
        atexit.register(release)

    with _explain_db_locks(), session_scope(engine, commit=not dry_run) as session:
        project = session.get(Project, project_id)
        if project is None:
            _fail(f"no project with id {project_id}", code=1)
            return
        wanted = set(citation)
        chosen = [s for s in project.sources if s.url in wanted or str(s.id) in wanted]
        missing = wanted - {s.url for s in chosen} - {str(s.id) for s in chosen}
        claiming = [
            s
            for s in project.sources
            if (field in claims(s) if field != "blocks" else bool(s.blocks))
        ]
        if missing or not chosen:
            offered = "\n".join(f"  [{s.id}] {s.url}" for s in claiming) or "  (none)"
            _fail(
                f"not a citation on #{project_id}: {', '.join(sorted(missing)) or '(none given)'}\n"
                f"the citations on this row that claim {field}:\n{offered}"
            )
            return
        if field == "blocks":
            _rule_out_blocks(session, project, chosen, reason=reason, why=why, dry_run=dry_run)
            return
        silent = [s for s in chosen if field not in claims(s)]
        if silent:
            _fail(
                f"these citations make no claim about {field}: {', '.join(s.url for s in silent)}"
            )
            return

        was = getattr(project, field)
        marked = sum(1 for s in chosen if supersede(s, field, by="operator", reason=reason))
        # Emptied first only where the column may be empty. `phase` is NOT NULL, and
        # blanking it made the flush fail, so a phase claim could never be ruled out
        # by hand; the recompute below sets it from what is left standing either way.
        if Project.__table__.columns[field].nullable:
            setattr(project, field, None)
            session.flush()
        recompute_from_sources(session, project)
        now = getattr(project, field)
        what = f"{field} {fmt_value(was)} -> {fmt_value(now)} ({marked} claim(s) ruled out as {reason})"
        logic_mod.record_decision(project, "operator_ruled_out", what, by="operator", detail=why)
        session.flush()
        recompute_confidence(session)

        console.print(f"#{project.id} {escape(project.company)} — {escape(project.name)}")
        console.print(f"  {escape(what)}")
        standing = [
            (s.url, claims(s)[field])
            for s in claiming
            if json.loads(s.unconfirmed_reasons or "{}").get(field) not in DECIDED_REASONS
        ]
        for url, value in standing:
            console.print(f"  [dim]still standing: {escape(str(value))} — {escape(url[:90])}[/dim]")
        if dry_run:
            session.rollback()
            console.print("[yellow]dry run[/yellow] — nothing written")


@logic_app.command("expire")
def logic_expire(
    apply: Annotated[
        bool, typer.Option("--apply", help="Write it. Without, show what would reopen.")
    ] = False,
    project: Annotated[
        list[int] | None, typer.Option("--project", help="Only this row. Repeat for several.")
    ] = None,
) -> None:
    """Reopen the decisions a later report says no longer hold. Free: no model.

    A verified answer reopens when a sentence published after it was recorded reports
    the field changed to something else ("increasing its investment from $12 billion
    to $18 billion", "delayed to 2028", a later stage): it stops being scored or
    applied, and its own citation is set aside, until `answers load --replace` records
    it again. A `superseded` ruling lifts when such a sentence reports a change back to
    the ruled figure. A `misread` never lifts — it is about a sentence. A figure merely
    printed again is not a change: that is how old figures live on in the news. So a
    later citation repeating a capacity or investment figure ruled `misread` on the same
    row is ruled `misread` with it, unless it reports a change or the answer key says
    the figure is right.

    Also dates every claim an answer wrote with the day the answer was recorded, so it
    ages like any other. The night runs this with `--apply` before re-deriving.

    The preview does all of it on a copy in memory: each step acts on what the one before
    it wrote, so what it lists is what `--apply` would do.
    """
    from tracker import expiry
    from tracker.db import memory_copy

    if apply:
        engine, _ = init_db(_db_path())
        try:
            release = acquire_write_lock(_db_path(), command="logic expire")
        except AlreadyRunning as exc:
            _fail(str(exc))
            raise
        atexit.register(release)
    else:
        engine = memory_copy(_db_path())
    with _explain_db_locks(), session_scope(engine, commit=apply) as session:
        found = expiry.expire(session, apply=True, project_ids=project or None)
    if json_mode():
        emit({"applied": apply, **found.as_json()})
        return
    verb = "" if apply else "would be "
    console.print(
        f"{found.dated} answer claim(s) {verb}dated with the day their answer was recorded"
    )
    if found.closed:
        console.print(
            f"{len(found.closed)} reopened answer(s) {verb}back in force: the report that "
            "reopened them no longer stands"
        )
        for item in found.closed:
            console.print(f"  #{item.project_id} {escape(item.name)} | {item.field}: {item.was}")
    console.print(f"{len(found.answers)} answer(s) {verb}reopened by a later report")
    for item in found.answers:
        _print_reopened(item)
    console.print(f"{len(found.rulings)} superseded ruling(s) {verb}lifted by a later report")
    for item in found.rulings:
        _print_reopened(item)
    console.print(f"{len(found.echoes)} repeat(s) of a misread figure {verb}ruled out with it")
    for item in found.echoes:
        console.print(
            f"  #{item.project_id} {escape(item.name)} | {item.field}: "
            f"{escape(str(item.was))} on s{item.report.source_id} {item.report.day} "
            f"repeats s{item.source_id} (misread {item.since})"
        )
        console.print(f"    [dim]{escape(item.report.quote[:200])}[/dim]")
    if found.released:
        console.print(
            f"{len(found.released)} repeat(s) {verb}let back in: the ruling they were struck "
            "with does not reach them"
        )
        for item in found.released:
            console.print(
                f"  #{item.project_id} {escape(item.name)} | {item.field}: "
                f"{escape(str(item.was))} on s{item.report.source_id}"
            )
    console.print(f"{len(found.held)} verified value(s) {verb}put back on their rows")
    for held in found.held:
        fix = held.fix
        did = [
            f"{len(fix.refuted)} older claim(s) ruled out" if fix.refuted else "",
            f"{len(fix.lifted)} ruling(s) lifted" if fix.lifted else "",
            "its sentence cited" if fix.cite else "",
        ]
        console.print(
            f"  #{fix.project_id} {fix.field}: answer {escape(fix.answer)}; "
            + ", ".join(d for d in did if d)
        )
    for project_id, name, before, after in found.moved:
        console.print(f"  [green]#{project_id} {name}: {before} -> {after}[/green]")
    if not apply:
        console.print("[yellow]preview[/yellow] — nothing written; --apply to write")


def _print_reopened(item) -> None:
    what = f"answer {item.was}" if item.kind == "answer" else f"s{item.source_id} {item.was}"
    console.print(
        f"  #{item.project_id} {escape(item.name)} | {item.field}: {escape(str(what))} "
        f"(since {item.since}) <- s{item.report.source_id} {item.report.day} "
        f"= {escape(str(item.report.value))}"
    )
    console.print(f"    [dim]{escape(item.report.quote[:200])}[/dim]")


def _rule_out_blocks(
    session, project, chosen: list, *, reason: str, why: str, dry_run: bool
) -> None:
    """`logic rule-out ID blocks`: take the chosen citations' tranches off the row."""
    from tracker import blocks as blocks_mod
    from tracker import logic as logic_mod
    from tracker.upsert import recompute_confidence, recompute_from_sources

    silent = [s for s in chosen if not s.blocks]
    if silent:
        _fail(f"these citations name no tranche: {', '.join(s.url for s in silent)}")
        return
    before = {b.block_key: b.label for b in project.blocks}
    marked = sum(1 for s in chosen if blocks_mod.rule_out(s, by="operator", reason=reason))
    session.flush()
    blocks_mod.rebuild(session, project)
    recompute_from_sources(session, project)
    session.refresh(project)
    after = {b.block_key for b in project.blocks}
    gone = sorted(label for key, label in before.items() if key not in after)
    what = (
        f"blocks: {len(gone)} tranche(s) taken off ({', '.join(gone) or 'none'}); "
        f"{marked} citation(s) ruled out as {reason}"
    )
    logic_mod.record_decision(project, "operator_ruled_out", what, by="operator", detail=why)
    session.flush()
    recompute_confidence(session)

    console.print(f"#{project.id} {escape(project.company)} — {escape(project.name)}")
    console.print(f"  {escape(what)}")
    if dry_run:
        session.rollback()
        console.print("[yellow]dry run[/yellow] — nothing written")


def _one_quote(project, field: str) -> str | None:
    """The sentence behind a value, when there is one, for the triage screen."""
    from tracker.gaps import provenance

    try:
        prov = provenance(project, field)
    except Exception:
        return None
    return (prov.quote or "").strip() if prov else None
