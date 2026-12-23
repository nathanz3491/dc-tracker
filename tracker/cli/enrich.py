"""`tracker enrich` and `tracker point` — going after what a row does not have yet.

Both start from a gap rather than from an article. `enrich` works the thinnest rows
we hold; `point` goes and gets one named campus on demand. `enrich` is a staged
pipeline and is drawn in `docs/workflows/enrich.md` (`CLAUDE.md` §7).
"""

from __future__ import annotations

import atexit
from typing import Annotated

import typer
from rich.markup import escape
from rich.table import Table

from tracker import attempts as attempts_mod
from tracker.cli._shared import (
    NA,
    TABLE_BOX,
    _db_path,
    _explain_db_locks,
    _fail,
    _print_ceiling,
    _print_report,
    _print_report_rows,
    _print_tally,
    _use_llm,
    _workers,
    app,
    console,
    err,
)
from tracker.config import cache_dir as article_cache
from tracker.config import get_settings
from tracker.db import AlreadyRunning, acquire_write_lock, init_db, session_scope
from tracker.models import Project, utcnow


@app.command()
def enrich(
    project_ids: Annotated[
        list[int] | None,
        typer.Argument(help="Project ids to complete. Omit and use --select to choose for you."),
    ] = None,
    select: Annotated[
        int,
        typer.Option("--select", help="Choose this many projects automatically, best first."),
    ] = 0,
    enrich_all: Annotated[
        bool,
        typer.Option(
            "--all",
            help="Every project still below --target. --budget is the actual bound.",
        ),
    ] = False,
    target: Annotated[
        int,
        typer.Option(
            "--target",
            help=(
                "Stop a project once it holds this many of the 12 fields. Default: no "
                "target when you name project ids (exhaust them), 9 with --select/--all "
                "(spread the budget). 0 also means no target."
            ),
        ),
    ] = -1,
    budget: Annotated[
        int,
        typer.Option("--budget", help="Total articles for the whole run, shared across projects."),
    ] = 200,
    max_rounds: Annotated[
        int, typer.Option("--max-rounds", help="Stop after this many harvest+extract passes.")
    ] = 6,
    max_articles: Annotated[int, typer.Option("--max-articles", help="Articles per round.")] = 25,
    skip_search: Annotated[
        bool, typer.Option("--skip-search", help="Do not use the web-search backend.")
    ] = False,
    agent: Annotated[
        bool,
        typer.Option(
            "--agent/--no-agent",
            help=(
                "Default. After the harvest rounds, a model goes after whatever is "
                "STILL missing: it picks its own searches, reads the pages, and cites "
                "what it finds. It is the expensive rung — ~77,000 tokens a row — so "
                "it runs last, only on the residue. `--no-agent` for the cheap pass "
                "alone."
            ),
        ),
    ] = True,
    skip_archive: Annotated[
        bool, typer.Option("--skip-archive", help="Do not sweep the sitemap archives.")
    ] = False,
    skip_settle: Annotated[
        bool,
        typer.Option(
            "--skip-settle",
            help="Do not put the disagreements this run created to a model.",
        ),
    ] = False,
    basics: Annotated[
        bool,
        typer.Option(
            "--basics",
            help=(
                "Go after the eight fields that say what a project IS — who, where, "
                "what stage, how big, when live. Works the whole database when no "
                "rows are named. Cheap: it is the narrowest question the agent can "
                "be asked."
            ),
        ),
    ] = False,
    fields: Annotated[
        str | None,
        typer.Option(
            "--fields",
            help=(
                "Comma-separated fields the agent pass may go after, instead of "
                "every empty one. Narrowing is the cheapest saving there is."
            ),
            show_default=False,
        ),
    ] = None,
    token_budget: Annotated[
        int,
        typer.Option(
            "--token-budget",
            help=(
                "Stop the agent pass once this many tokens are spent. Checked "
                "BETWEEN rows, never mid-row. 0 means no limit."
            ),
        ),
    ] = 0,
    max_attempts: Annotated[
        int,
        typer.Option(
            "--max-attempts",
            help=(
                "Stop asking about a field after this many fruitless attempts, "
                "until a wait of a month or more is over and the row has gained a "
                "citation published since the last one. 0 asks every time."
            ),
        ),
    ] = attempts_mod.DEFAULT_MAX_ATTEMPTS,
    t2: Annotated[
        bool,
        typer.Option(
            "--t2",
            help=(
                "With --select/--all: choose the rows `tracker clean` holds below T2 "
                "for missing fields, fewest missing first, and only for the fields that "
                "tier counts. What the overnight loop uses."
            ),
        ),
    ] = False,
    pipeline: Annotated[
        bool,
        typer.Option(
            "--pipeline",
            help=(
                "With --select/--all: choose campuses under construction or in "
                "permitting that lack an online date or planned capacity, largest "
                "first, and ask only for those two fields — what the supply and "
                "delay views read. The overnight loop's first enrich pass."
            ),
        ),
    ] = False,
    fresh: Annotated[
        bool,
        typer.Option(
            "--fresh",
            help=(
                "With --select/--all: pass over rows already asked about today (UTC), "
                "so a second pass the same night takes new rows instead of searching "
                "the same pages again. The overnight loop's later enrich rounds."
            ),
        ),
    ] = False,
    group: Annotated[
        str | None,
        typer.Option(
            "--group",
            help=(
                "With --select/--all and --draw: choose only rows in this test group, A "
                "or B. The overnight loop runs each search pass once per group, so a "
                "change to a pass can be measured on one group against the other."
            ),
            show_default=False,
        ),
    ] = None,
    draw: Annotated[
        str | None,
        typer.Option(
            "--draw",
            help="The test groups' draw that --group refers to (its salt, from groups.json).",
            show_default=False,
        ),
    ] = None,
    rank: Annotated[
        str | None,
        typer.Option(
            "--rank",
            help=(
                "With --group and --pipeline or --t2: `table` takes the group's rows in "
                "order of the values rows like them have yielded per yuan (the ranking "
                "table, `tracker director ranking`), a third of the picks kept for rows no "
                "search pass has worked on and a tenth drawn at random. Without it, the "
                "pass's own order."
            ),
            show_default=False,
        ),
    ] = None,
    segment: Annotated[
        list[str] | None,
        typer.Option(
            "--segment",
            help=(
                "With --rank table, repeatable: weigh the table's order by one of the "
                "morning analyst's segments, ACTION:KEY=VALUE,... `exclude` leaves out "
                "the rows it names and `boost` doubles their score; the keys are stage, "
                "field, company_type and state. The overnight loop gives group A's ranked "
                "passes the segments in force (`tracker analyst changes`)."
            ),
            show_default=False,
        ),
    ] = None,
    reread: Annotated[
        bool,
        typer.Option(
            "--reread",
            help=(
                "Send every harvested page to the model, even one whose text is "
                "unchanged since it was last read under the same prompt. Off by "
                "default: those pages are skipped for free."
            ),
        ),
    ] = False,
    focus: Annotated[
        bool,
        typer.Option(
            "--focus/--no-focus",
            help=(
                "Default. Ask the model about the row being enriched only, not every "
                "campus an article names — a roundup page is the dearest read there "
                "is. `--no-focus` reads the whole article, updating other rows too."
            ),
        ),
    ] = True,
    browser: Annotated[
        bool,
        typer.Option(
            "--browser",
            help="Require a headless browser for pages that need JavaScript. Used automatically once the 'browser' extra is installed.",
        ),
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Harvest and report without writing or extracting.")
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
    """Throw every retrieval method at one or more projects until rounds stop paying.

    `tracker sync` spreads a budget across the database and, because the queue is
    mostly new-project candidates, it grows sideways. This does the opposite: it
    derives what can be derived, drains the queue and the failed URLs, sweeps the
    sitemap archives, runs gap-targeted web searches if a key is configured,
    re-reads the project's own citations, then extracts and repeats.

        tracker enrich 90 93            two projects by id
        tracker enrich --select 30      the 30 worth finishing, chosen for you
        tracker enrich --all            everything below --target, best first
        tracker enrich --basics         every row short of a field that defines it

    `--basics` is a modifier rather than a fourth way of choosing rows, so it
    composes with all three above. Alone it also picks the rows: every one missing
    part of who / where / what stage / how big / when live, fewest gaps first. It is
    the cheap mode — the agent is asked about four fields instead of eight, and
    `tracker clean` reports the same condition for free, so you can see the size of
    the job before paying for any of it.

    `--select` orders by how close a project already is to `--target`, because
    taking one project from 8 fields to 9 costs a single article while taking
    another from 4 to 9 may not get there at all. `--budget` is shared across the
    whole run, and a project stops at `--target` so the rest goes to the next one.
    The archives are swept ONCE for the batch.

    `--all` is `--select` with no cap: every project still below the target, in
    the same closest-first order. It is not unbounded spend — `--budget` is the
    real ceiling, and the ordering decides who gets the articles before it runs
    dry, so raise `--budget` when the point is genuinely the whole database.
    """
    _use_llm(llm_provider)
    from tracker import clean as clean_mod
    from tracker.ingest import enrich as enrich_mod
    from tracker.ingest.fetch import (
        MissingDependency,
        ensure_browser_available,
        escalation_ladder,
    )
    from tracker.vocab import TRACKED_FIELDS

    chosen_ways = [
        name
        for name, given in (
            ("project ids", bool(project_ids)),
            ("--select", bool(select)),
            ("--all", enrich_all),
        )
        if given
    ]
    if len(chosen_ways) > 1:
        _fail(f"pass only one of project ids, --select or --all (got {' and '.join(chosen_ways)})")
        return
    if t2 and not (select or enrich_all):
        _fail("--t2 is a way of choosing rows; pass it with --select N or --all")
        return
    if pipeline and not (select or enrich_all):
        _fail("--pipeline is a way of choosing rows; pass it with --select N or --all")
        return
    if fresh and not (select or enrich_all):
        _fail("--fresh is a way of choosing rows; pass it with --select N or --all")
        return
    if group is not None:
        if not (select or enrich_all) or basics:
            _fail("--group is a way of choosing rows; pass it with --select N or --all")
            return
        if group not in ("A", "B") or not draw:
            _fail("--group takes A or B, with the draw it refers to: --group A --draw SALT")
            return
    if rank is not None:
        if rank != "table":
            _fail("--rank takes `table`: the order of the values rows like each have yielded")
            return
        if group is None or not (pipeline or t2):
            _fail(
                "--rank table orders a test group's --pipeline or --t2 pass: pass it with "
                "--select N, one of those, and --group A --draw SALT"
            )
            return
    segments: list[dict[str, str]] = []
    if segment:
        if rank is None:
            _fail("--segment weighs the ranking table's order: pass it with --rank table")
            return
        from tracker.night import powers

        try:
            segments = [powers.parse_segment(text) for text in segment]
        except powers.Refused as exc:
            _fail(f"--segment: {exc}")
            return
    if pipeline and (t2 or basics or fields):
        _fail(
            "--pipeline chooses its own rows and fields; pass it without --t2, --basics or --fields"
        )
        return
    # `--basics` is a modifier, not a fourth selector: it changes which FIELDS are
    # chased, not how rows are picked, so it composes with all three. On its own it
    # also implies the rows — every row whose defining fields are short — because
    # "check the whole database" is the reason the mode exists.
    if not chosen_ways and not basics:
        _fail(
            "give at least one project id, use --select N, --all for every project, "
            "or --basics for every row missing a field that defines it"
        )
        return

    # The field target is a budget-sharing rule, not a definition of done: its own
    # docstring says it leaves "the rest of a shared budget for the next project".
    # When you name a project there IS no next project, and applying 9 there turned
    # `enrich 10` into a no-op on any row already holding 10 of 12 fields — it
    # printed "reached the 9-field target" without harvesting, searching or reading
    # anything, having first fetched all 22 archive sitemaps. Naming a row is an
    # instruction to work on it.
    if target < 0:
        target = 0 if project_ids else enrich_mod.DEFAULT_TARGET_FIELDS
    target_fields = target or None
    # `--basics` names rows that are short of a *defining* field, which is a
    # different question from "9 of the 12 tracked". Enforcing both would stop a row
    # at nine tracked fields while the phase nobody sourced was the thing that put
    # it on the list, so the field target steps aside and `--budget` does the
    # bounding — as it does when ids are named, and for the same reason.
    if basics:
        target_fields = None
    # `--t2` is the same kind of question: the rows it picks are defined by the
    # fields that tier measures, and a 9-field target would both leave out a row at
    # ten fields that still fails it and stop a chosen row before its gap is filled.
    if t2 or pipeline:
        target_fields = None

    # What the agent pass may go after. Narrowing it is the cheapest saving
    # available: the receiving end of `gapfill.fill(gaps=...)` has existed all
    # along and nothing ever passed it.
    agent_fields: tuple[str, ...] | None = None
    if fields and basics:
        _fail("pass --fields or --basics, not both — they are two ways to say the same thing")
        return
    if fields:
        from tracker.gapfill import FILLABLE_FIELDS

        agent_fields = tuple(name.strip() for name in fields.split(",") if name.strip())
        unknown = [name for name in agent_fields if name not in FILLABLE_FIELDS]
        if unknown:
            _fail(
                f"the agent cannot fill {', '.join(unknown)} — "
                f"choose from {', '.join(sorted(FILLABLE_FIELDS))}"
            )
            return
    elif basics:
        agent_fields = clean_mod.basic_fillable()
    elif pipeline:
        agent_fields = enrich_mod.PIPELINE_FIELDS

    if browser:
        # Checked here rather than caught around the constructor: the import
        # lives in `__aenter__`, so building the fetcher never raises and the
        # friendly message below was unreachable.
        try:
            ensure_browser_available()
        except MissingDependency as exc:
            _fail(str(exc))
            return
    # Cheapest rung first; curl_cffi needs no flag. See fetch.escalation_ladder.
    escalate = escalation_ladder(get_settings(), browser=browser)

    engine, _ = init_db(_db_path())
    try:
        release_lock = acquire_write_lock(_db_path())
    except AlreadyRunning as exc:
        _fail(str(exc))
        raise
    atexit.register(release_lock)

    # The day `tracker.attempts` stamps its lines with, so "today" means the same day.
    asked_since = utcnow().date() if fresh else None
    keep = None
    if group is not None and draw:
        from tracker.night.groups import group_of

        def keep(project_id: int) -> bool:
            return group_of(project_id, draw) == group

    # Which fields a query may be sent for. The same narrowing the agent pass gets, one
    # rung earlier: a query is an API call and every hit it returns is an article to
    # read, so a field nobody has published costs money every round until it stops being
    # asked about.
    want_fields = (
        tuple(clean_mod.BASIC_FIELDS)
        if basics
        else enrich_mod.PIPELINE_FIELDS
        if pipeline
        else None
    )
    # A run that chose its own rows is a run to search for them: it passes over a row owed
    # no look that has nothing new to search for, and stops once no search can be sent.
    searching = bool(select or enrich_all) and not skip_search

    def searchable(project) -> bool:
        new = enrich_mod.new_queries(project, want_fields=want_fields, max_attempts=max_attempts)
        return new != 0  # None: nothing can say, so the row is taken

    # The kind of search pass this is, as the outcome log knows it
    # (`tracker.night.outcomes`); None for a run that chose its rows another way.
    kind = "pipeline" if pipeline else "enrich" if t2 else "rows" if project_ids else None
    chosen_rows: dict = {}
    #: With `--rank table`: each pick, chosen by the table or at random, and the values
    #: the table expected of it (`ranking.choose`).
    picks: dict = {}

    census = _db_path().parent / "raw" / "census"
    try:
        with _explain_db_locks(), session_scope(engine, commit=not dry_run) as session:
            wanted = list(project_ids or [])
            if basics and not project_ids:
                # Rows whose defining fields are short, fewest gaps first. Not the
                # full `clean` sweep: that also runs logic, audit, quality and the
                # duplicate detector for ten conditions this question never asks.
                wanted = clean_mod.basics_worklist(session, limit=select or None)
                if not wanted:
                    console.print(
                        "[green]nothing to do[/green] — every row holds all "
                        f"{len(clean_mod.BASIC_FIELDS)} fields that define it"
                    )
                    return
                console.print(
                    f"selected {len(wanted)} row(s) short of a defining field, fewest gaps first"
                )
            elif pipeline:
                chosen = enrich_mod.select_pipeline(
                    session,
                    # Ranked, every candidate the filters leave: the table picks from them.
                    None if enrich_all or rank else select,
                    max_attempts=max_attempts,
                    skip_asked_since=asked_since,
                    keep=keep,
                    searchable=searchable if searching else None,
                )
                if rank:
                    chosen, picks = _ranked(
                        session,
                        chosen,
                        kind,
                        None if enrich_all else select,
                        group,
                        segments,
                        keep_order=not dry_run,
                    )
                wanted += [p for p in chosen if p not in wanted]
                if not wanted:
                    console.print(
                        "[green]nothing to do[/green] — no campus being built or "
                        "permitted is missing a date or capacity worth asking about"
                    )
                    return
                console.print(
                    f"selected {len(chosen)} campus(es) being built or permitted with no "
                    "online date or capacity, "
                    + (_ranked_words(picks) if rank else "largest first")
                )
            elif select or enrich_all:
                # --all is --select with no cap: same query, same ordering, and
                # `select_projects` already excludes projects at or past the
                # target, so "all" never wastes budget on finished rows.
                chosen = enrich_mod.select_projects(
                    session,
                    None if enrich_all or rank else select,
                    # `--target 0` means "no target", which for *selection* means
                    # every project short of all twelve rather than none of them.
                    target=target_fields or len(TRACKED_FIELDS),
                    # The same cap the agent pass honours, so a row it would ask
                    # nothing of is not handed to the harvest either.
                    max_attempts=max_attempts,
                    toward_t2=t2,
                    skip_asked_since=asked_since,
                    keep=keep,
                    searchable=searchable if searching else None,
                )
                if rank:
                    chosen, picks = _ranked(
                        session,
                        chosen,
                        kind,
                        None if enrich_all else select,
                        group,
                        segments,
                        keep_order=not dry_run,
                    )
                wanted += [p for p in chosen if p not in wanted]
                if not wanted:
                    console.print(
                        "[green]nothing to do[/green] — no row below T2 has a missing "
                        "field left worth asking about"
                        if t2
                        else f"[green]nothing to do[/green] — every project already holds "
                        f"{target_fields or len(TRACKED_FIELDS)} of the 12 tracked fields"
                    )
                    return
                console.print(
                    f"selected {len(chosen)} project(s) below T2, "
                    + (_ranked_words(picks) if rank else "fewest missing fields first")
                    if t2
                    else f"selected {len(chosen)} project(s), closest to target first"
                )

            # What each row was like before the run touched it: the half of the
            # outcome log the run cannot reconstruct afterwards, since a fruitless
            # look moves the row's attempt count.
            if kind and not dry_run:
                chosen_rows = _chosen(session, wanted, kind, agent_fields)

            batch = enrich_mod.run_many(
                session,
                wanted,
                target_fields=target_fields,
                max_articles=budget,
                max_articles_per_round=max_articles,
                max_rounds=max_rounds,
                # Without this, every article `enrich` reads is thrown away. It was
                # missing here and passed at all ten sibling call sites, so a
                # 36-hour `--all` run read ~3,000 articles and cached none of them,
                # and the newest file in the cache predated the run by two days.
                # Three later steps read that cache and not the network:
                # `ingest crawl --stale-prompt` (re-extract with a better prompt),
                # `backfill blocks`, and `riskcheck.article_for` — which reports
                # `no_article` and settles nothing without it.
                cache_dir=article_cache("articles"),
                census_dir=census if census.exists() else None,
                escalate=escalate,
                skip_search=skip_search,
                skip_archive=skip_archive,
                skip_settle=skip_settle,
                dry_run=dry_run,
                needs_search=searching,
                want_fields=want_fields,
                max_attempts=max_attempts,
                reread=reread,
                focus=focus,
            )
    except LookupError as exc:
        _fail(str(exc))
        raise

    if batch.ceiling:
        # The harvest stopped between projects; the agent pass would stop before
        # its first row, so it is not started at all.
        from tracker.spend import CEILING_REACHED

        console.print(
            f"[yellow]{CEILING_REACHED}[/yellow] [dim]— {escape(batch.ceiling)}; "
            f"{len(wanted) - len(batch.reports)} project(s) not started, everything "
            "before them kept.[/dim]"
        )
    if batch.unsearched:
        # The agent looks for pages too, so its pass is not started either.
        console.print(
            f"[yellow]stopped: {escape(batch.unsearched)}[/yellow] [dim]— a search pass "
            f"without searches finds almost nothing; {len(wanted) - len(batch.reports)} "
            "project(s) not started, everything before them kept.[/dim]"
        )
    if agent and not dry_run and not batch.ceiling and not batch.unsearched:
        # After the cheap rung, not instead of it. `_FIELD_QUERIES` finds the
        # fields somebody wrote a query template for, and finds them for a few
        # hundred tokens; the agent costs ~77,000 a row. So it is pointed only at
        # what the templates could not reach — "where it is needed" literally.
        #
        # **Only the rows the harvest actually reached.** `run_many` stops when the
        # article budget runs out and leaves the rest of `wanted` untouched, so
        # handing it `wanted` pointed the most expensive rung in the tool at rows
        # that had received no cheap rung at all. Measured on the shape that
        # prompted this: `--all` over 403 rows with `--budget 200` gives each row
        # one article a round, exhausts the budget after roughly fifty of them, and
        # then billed the agent for all 403 — about 85% of ~31M tokens spent on
        # rows the harvest never opened.
        with _explain_db_locks(), session_scope(engine) as session:
            landed = _gapfill_batch(
                session,
                [report.project_id for report in batch.reports],
                only_fields=agent_fields,
                token_budget=token_budget,
                max_attempts=max_attempts,
                t2_only=t2,
            )
            # Measured again, so the table below counts what the agent found as well
            # as what the harvest did. It was measured when the harvest ended, and
            # showed none of the agent's facts.
            for report in batch.reports:
                project = session.get(Project, report.project_id)
                if project is not None:
                    report.remeasure(session, project, landed.get(report.project_id, ()))

    if chosen_rows:
        _record_outcomes(kind, group or "", chosen_rows, batch.reports, picks)

    if len(batch.reports) == 1:
        _render_enrich(batch.reports[0], dry_run=dry_run)
        return
    # With no target enforced, still measure against the PRD's nine: it is the bar
    # a reader cares about even when the run was told not to stop there.
    _render_batch(batch, target=target_fields or enrich_mod.DEFAULT_TARGET_FIELDS, dry_run=dry_run)


def _chosen(session, wanted: list[int], kind: str, fields: tuple[str, ...] | None) -> dict:
    """Each wanted row as the pass chose it (`outcomes.chosen`), or nothing at all when
    that cannot be read: the outcome log is never worth the run."""
    from tracker.night import outcomes

    try:
        return {
            project.id: outcomes.chosen(session, project, kind, fields=fields)
            for project in (session.get(Project, pid) for pid in wanted)
            if project is not None
        }
    except Exception as exc:
        err.print(f"[yellow]the outcome log is skipped: {escape(str(exc))}[/yellow]")
        return {}


def _ranked(
    session,
    candidates: list[int],
    kind: str,
    limit: int | None,
    group: str,
    segments: list[dict[str, str]] | None = None,
    *,
    keep_order: bool = True,
) -> tuple[list[int], dict]:
    """`--rank table`: the candidates the pass's filters left, in the table's order.

    With `segments` (`--segment`, the morning analyst's), a row one of them excludes is
    left out, and each one that boosts a row doubles its score (`powers.segment_score`).

    The table is read from the shipped history, the outcome log and the survival verdicts
    beside the night's step record, the cost per row from the record itself
    (`tracker.night.ranking`). The random tenth is seeded by the night, the group and the
    pass, so the night draws the same rows if it runs again. The whole order is kept with
    its night (`ranking.ORDERS`), unless this is a dry run (`keep_order`). Returns the ids
    to work, and for each what chose it, with the values the table expected of it.

    A table that cannot be read or applied leaves the pass its own order and says so:
    the ranking is an experiment on half the rows, never worth the night's pass.
    """
    from tracker.night import outcomes, powers, ranking

    try:
        ledger = get_settings().spend_ledger
        where = outcomes.directory(_db_path(), ledger)
        rows, weights, left_out = [], {}, 0
        for project in (session.get(Project, pid) for pid in candidates):
            if project is None:
                continue
            row = outcomes.chosen(session, project, kind)
            if segments:
                weight = powers.segment_score(
                    {
                        "stage": row.stage,
                        "missing": row.missing,
                        "company_type": row.company,
                        "state": project.state,
                    },
                    segments,
                )
                if weight is None:
                    left_out += 1
                    continue
                weights[row.project_id] = weight
            rows.append(row)
        night = outcomes.night_of(ledger)
        table, cost = ranking.load(where), ranking.cost_per_row(where, kind)
        picked = ranking.choose(
            rows,
            kind=kind,
            limit=limit,
            seed=f"{night}:{group}:{kind}",
            table=table,
            cost=cost,
            weights=weights,
        )
        if keep_order:
            line = ranking.ranked_line(
                rows, picked, night=night, kind=kind, group=group, table=table, cost=cost
            )
            outcomes.append(where, ranking.ORDERS, [line], keep=ranking.ORDERS_KEPT)
    except Exception as exc:
        err.print(
            f"[yellow]the ranking table could not be applied ({escape(str(exc))}); "
            "the pass keeps its own order[/yellow]"
        )
        return (candidates if limit is None else candidates[:limit]), {}
    if segments:
        moved = sum(1 for w in weights.values() if w > 1)
        console.print(
            f"the analyst's {len(segments)} segment(s): {left_out} row(s) left out, "
            f"{moved} moved up"
        )
    return (
        [got.project_id for got, _ in picked],
        {got.project_id: (how, got.expected) for got, how in picked},
    )


def _ranked_words(picks: dict) -> str:
    if not picks:
        return "in its own order, the ranking table being unreadable"
    drawn = sum(1 for how, _ in picks.values() if how == "random")
    new = sum(1 for how, _ in picks.values() if how == "unsearched")
    return (
        f"in the ranking table's order, {new} of them kept for rows never searched and "
        f"{drawn} drawn at random"
    )


def _record_outcomes(kind: str, group: str, rows: dict, reports: list, picks: dict) -> None:
    """One line per row the run worked on, beside the night's step record
    (`fill-outcomes.jsonl`): what it lacked when chosen and what it held at the end.

    Measured on each row's report, which the agent pass has measured again, so a field
    either rung filled counts. Never fails the run.
    """
    from tracker.gaps import FILLED
    from tracker.night import outcomes

    try:
        ledger = get_settings().spend_ledger
        held = {
            report.project_id: {s.field: s.value for s in report.after if s.status == FILLED}
            for report in reports
        }
        lines = outcomes.outcome_lines(
            night=outcomes.night_of(ledger),
            kind=kind,
            group=group,
            rows=rows,
            held=held,
            picks=picks,
        )
        outcomes.append(outcomes.directory(_db_path(), ledger), outcomes.OUTCOMES, lines)
    except Exception as exc:
        err.print(f"[yellow]could not write the outcome log: {escape(str(exc))}[/yellow]")


def _gapfill_batch(
    session,
    project_ids: list[int],
    *,
    only_fields: tuple[str, ...] | None = None,
    token_budget: int = 0,
    max_attempts: int = attempts_mod.DEFAULT_MAX_ATTEMPTS,
    t2_only: bool = False,
) -> dict[int, tuple[str, ...]]:
    """Let a model find and cite what the harvest rounds left empty.

    Returns the fields that reached each row, by project id, for the batch table.

    `t2_only` (`enrich --t2`) asks each row only about the gaps that hold it below
    T2. The rows were chosen for those gaps, and asking about every empty field too
    is how a self-built Meta campus got Meta written in as its own customer — a field
    the tier deliberately does not demand, because its absence is usually the truth.

    The rows go through `gapfill.fill_rows` (`judged.run`): committed per row, a row
    that raises rolled back while the rest go on, the spend ceiling asked before
    each row starts, and the runs overlapping across rows. Rows with nothing left to fill
    cost nothing at all.

    Three things keep the bill down, and all three work by *not asking*:

    * `only_fields` narrows the question to the fields the caller cares about.
      `gapfill.fill` has taken a `gaps=` list all along and no caller ever passed
      one, so every run asked about all eight fillable fields whatever it wanted.
    * `max_attempts` drops fields this row has already been asked about fruitlessly
      — see `tracker.attempts`. A row with nothing left to ask costs zero tokens.
    * `token_budget` stops the pass **between rows**. Never mid-row: aborting a run
      in flight would spend the tokens and store nothing, which is the waste this
      is here to prevent rather than a way to prevent it.
    """
    from tracker import gapfill
    from tracker.ingest.search import out_of_searches
    from tracker.judged import Tokens
    from tracker.llm import LLMUnavailable, agent_extractor

    try:
        extractor = agent_extractor(get_settings())
    except LLMUnavailable as exc:
        err.print(f"[yellow]--agent skipped: {exc}[/yellow]")
        return {}

    console.print("\n[bold]agent pass[/bold] — what the harvest could not find")
    tally = {"filled": 0, "kept": 0, "nothing": 0, "errored": 0, "asked_nothing": 0}
    tokens = Tokens()
    landed_by_row: dict[int, tuple[str, ...]] = {}

    def announce(row) -> None:
        head = f"#{row.project_id} {escape(row.name[:34])}"
        out = row.filled
        if out is None:
            if row.error:
                tally["errored"] += 1
                console.print(f"  {head}  [red]failed[/red] [dim]— {escape(row.error[:110])}[/dim]")
            else:
                tally["asked_nothing"] += 1
            return
        tokens.add(out)
        if out.verdict == "filled" and row.landed:
            tally["filled"] += 1
            landed_by_row[row.project_id] = tuple(sorted(row.landed))
            for line in out.stored:
                if line.split(" = ", 1)[0].strip() in row.landed:
                    console.print(f"  {head}  [green]{escape(line)}[/green]")
            for field in row.unlanded:
                console.print(
                    f"  {head}  [dim]{field}: found, but an earlier ruling struck that claim — "
                    "not stored[/dim]"
                )
        elif out.verdict == "filled":
            tally["nothing"] += 1
            console.print(
                f"  {head}  [dim]found {', '.join(row.unlanded) or 'a fact'} again, but an "
                "earlier ruling struck that claim — not stored[/dim]"
            )
        elif out.verdict == "kept":
            tally["kept"] += 1
            console.print(f"  {head}  [cyan]found only a figure it may not set[/cyan]")
        elif out.verdict == "nothing":
            tally["nothing"] += 1
            console.print(f"  {head}  [dim]nothing published — {escape(out.note[:90])}[/dim]")
        else:
            tally["errored"] += 1
            console.print(f"  {head}  [yellow]{out.verdict}[/yellow]")
        for line in out.kept:
            console.print(f"      [dim]{escape(line[:160])}[/dim]")
        # Printed even on success: a refusal is the evidence gate working, and a
        # run that quietly dropped four of five facts should look different from
        # one that stored them all.
        for line in out.refused:
            console.print(f"      [dim]refused: {escape(line[:120])}[/dim]")

    got = gapfill.fill_rows(
        session,
        project_ids,
        extractor=extractor,
        only_fields=only_fields,
        token_budget=token_budget,
        max_attempts=max_attempts,
        t2_only=t2_only,
        workers=_workers("agent"),
        on_each=announce,
    )

    _print_ceiling(got)
    _print_tally(
        [
            (tally["filled"], "row(s) gained a cited fact", "bold"),
            (tally["kept"], "found only a figure the agent may not set", "cyan"),
            (tally["nothing"], "had nothing published", "bold"),
            (tally["errored"], "failed", "red"),
        ],
        tokens,
        out=console,
    )
    if tally["asked_nothing"]:
        console.print(
            f"  [dim]{tally['asked_nothing']} row(s) asked nothing — every field either "
            f"filled or already looked for {max_attempts}x without success[/dim]"
        )
    unsearched = out_of_searches() if got.stopped else ""
    if unsearched:
        console.print(
            f"[yellow]stopped: {escape(unsearched)}[/yellow] — {len(got.unreached)} row(s) "
            "not reached, and nothing recorded about them"
        )
    elif got.stopped:
        console.print(
            f"[yellow]token budget spent[/yellow] — {len(got.unreached)} row(s) not "
            f"reached. Raise --token-budget to continue."
            + (
                f"\n[dim]nothing was attempted: a row costs about {gapfill.TYPICAL_ROW_TOKENS:,} "
                f"tokens and the budget is {token_budget:,}[/dim]"
                if not tokens.calls
                else ""
            )
        )
    return landed_by_row


def _render_batch(batch, *, target: int, dry_run: bool) -> None:
    """One row per project, plus what the batch as a whole achieved."""
    if dry_run:
        console.print("[yellow]dry run[/yellow] — nothing written")
    if batch.sweep_note:
        console.print(f"[dim]archive: {batch.sweep_note} (swept once for the batch)[/dim]")

    agent_fields, agent_rows = batch.agent_filled
    table = Table(header_style="bold", box=TABLE_BOX, title_justify="left")
    table.add_column("id", justify="right")
    table.add_column("project")
    table.add_column("fields", justify="right")
    table.add_column("read", justify="right")
    table.add_column("gained")
    if agent_rows:
        table.add_column("agent found")
    for report in batch.reports:
        before, _ = report.score_before()
        after, attemptable = report.tracked_score()
        moved = f"{before} -> {after} of {attemptable}"
        style = "green" if after >= target else "yellow" if after > before else "dim"
        table.add_row(
            str(report.project_id),
            report.label[:46],
            f"[{style}]{moved}[/{style}]",
            str(report.articles_read),
            ", ".join(report.harvested)[:44] or NA,
            *([", ".join(report.agent_gained)[:30] or NA] if agent_rows else []),
        )
    console.print(table)

    hit_before = batch.reached_before(target)
    hit_after = batch.reached(target)
    console.print(
        f"projects at >={target} of 12: [bold]{hit_before} -> {hit_after}[/bold] "
        f"of {len(batch.reports)}   ({batch.articles_read} article(s) read"
        + (
            f"; the agent pass filled {agent_fields} field(s) on {agent_rows} row(s)"
            if agent_rows
            else ""
        )
        + ")"
    )
    unchanged = sum(report.articles_unchanged for report in batch.reports)
    held = sum(report.settle_held for report in batch.reports)
    refused = sum(report.rows_refused for report in batch.reports)
    if unchanged or held or refused:
        console.print(
            "[dim]"
            + "; ".join(
                part
                for part in (
                    f"{unchanged} page(s) unchanged since their last read, not sent again"
                    if unchanged
                    else "",
                    f"{held} dispute(s) refused before on the same claims, not asked again"
                    if held
                    else "",
                    f"{refused} campus(es) a read for one row named but no row matched — "
                    "not created (the log names them)"
                    if refused
                    else "",
                )
                if part
            )
            + "[/dim]"
        )
    if batch.budget_exhausted:
        console.print(
            "[yellow]article budget spent[/yellow] before every project was reached; "
            "raise --budget to continue"
        )


def _render_enrich(report, *, dry_run: bool) -> None:
    """Print an enrichment run so every claim in it can be audited."""
    from tracker.gaps import FILLED, NOT_APPLICABLE

    console.print(f"[bold]#{report.project_id}[/bold] {report.label}")
    if dry_run:
        console.print("[yellow]dry run[/yellow] — nothing written")

    for name, why in report.skipped:
        # A skip reason can be several lines (the search help names every backend
        # and its variable). Lead with the headline, dim the instructions.
        head, _, rest = why.partition("\n")
        console.print(f"[yellow]{name} unavailable[/yellow]: {head}")
        if rest.strip():
            console.print(f"[dim]{rest.strip()}[/dim]")

    if report.rounds:
        table = Table(header_style="bold", box=TABLE_BOX, title_justify="left")
        table.add_column("round", justify="right")
        for column in ("queue", "retry", "archive", "search", "refresh"):
            table.add_column(column, justify="right")
        table.add_column("read", justify="right")
        table.add_column("filled")
        for rnd in report.rounds:
            found = {h.name: len(h.urls) for h in rnd.harvests}
            table.add_row(
                str(rnd.number),
                *[
                    str(found[c]) if c in found else NA
                    for c in ("queue", "retry", "archive", "search", "refresh")
                ],
                str(rnd.articles_read),
                ", ".join(rnd.fields_filled) or NA,
            )
        console.print(table)
        console.print(
            f"[dim]{NA} in a harvester column means it did not run that round. The archive "
            "and the project's own citations are swept once — re-sweeping a fixed corpus "
            "returns the same URLs for thousands of fetches.[/dim]"
        )
        # What each harvester says about itself, once per harvester rather than
        # once per round. Until this printed, `note` was assembled and thrown
        # away — which is how `enrich` searched Bocha's Chinese-web index for US
        # trade press for weeks while reporting only that it found nothing. The
        # engine that answered belongs on screen, not in a debug log.
        for harvest_name in ("queue", "retry", "archive", "search", "refresh"):
            note = next(
                (
                    h.note
                    for rnd in report.rounds
                    for h in rnd.harvests
                    if h.name == harvest_name and h.note
                ),
                None,
            )
            if note:
                console.print(f"[dim]{harvest_name}: {note}[/dim]")

    fields = Table(header_style="bold", box=TABLE_BOX, title_justify="left")
    fields.add_column("field")
    fields.add_column("before")
    fields.add_column("after")
    before = {s.field: s for s in report.before}
    for state in report.after:
        was = before.get(state.field)
        if state.status == FILLED:
            shown = "[green]filled[/green]"
        elif state.status == NOT_APPLICABLE:
            shown = "[dim]n/a[/dim]"
        else:
            shown = "[red]missing[/red]"
        fields.add_row(
            state.field,
            "filled" if was and was.status == FILLED else NA,
            shown
            + (f" [dim]{state.reason}[/dim]" if state.reason and state.status != FILLED else ""),
        )
    console.print(fields)

    filled, attemptable = report.tracked_score()
    console.print(
        f"tracked fields: [bold]{filled} of {attemptable}[/bold] attemptable "
        f"(of the 12; fields a null is correct for are excluded)"
    )
    if report.derived:
        console.print(f"derived from Census: {', '.join(report.derived)}")
    if report.harvested:
        console.print(f"[green]gained[/green]: {', '.join(report.harvested)}")
    if report.agent_gained:
        console.print(f"[green]the agent pass found[/green]: {', '.join(report.agent_gained)}")
    console.print(
        f"citations {report.sources_before} -> {report.sources_after}, "
        f"confidence {report.confidence_before} -> {report.confidence_after}, "
        f"{report.articles_read} article(s) read"
    )

    # The settle step, and the refusals as loudly as the decisions. A field two
    # publishers genuinely disagree about is a *finding*, and printing only the
    # settlements would read as though the run had nothing to say about it.
    if report.settled or report.refused:
        console.print(
            f"\n[bold]settled[/bold] [dim]— every field whose sources disagreed, read "
            f"together rather than sorted. {report.settle_calls} call(s)[/dim]"
        )
        for line in report.settled:
            console.print(f"  [green]•[/green] {escape(line)}")
        for line in report.refused:
            console.print(f"  [yellow]refused[/yellow] {escape(line)}")

    console.print(f"[dim]stopped: {report.stopped_because}[/dim]")


@app.command()
def point(
    name: Annotated[str, typer.Argument(help="The data center to go and get.")],
    url: Annotated[
        list[str] | None,
        typer.Option(
            "--url",
            help="Read this link instead of searching. Repeatable.",
            show_default=False,
        ),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Say what it would do and stop. Costs one call.")
    ] = False,
    max_articles: Annotated[
        int, typer.Option("--max-articles", help="Articles to read when building a new profile.")
    ] = 5,
    llm_provider: Annotated[
        str | None,
        typer.Option(
            "--llm-provider",
            help="Which model answers: 'deepseek' (the API) or 'ollama' (local).",
            show_default=False,
        ),
    ] = None,
) -> None:
    """Go and get one named data center: match it to a row, or build its profile.

    Everything else here works in batches. This is the other direction — you heard
    a name and want that one campus now.

    It first asks whether we already have it. The same building routinely appears
    under three names, because whoever writes about it picks the developer, the
    landowner or the tenant: "Stargate Abilene", "Crusoe Abilene Data Center" and
    "Oracle Stargate — Abilene" are one site, and adding a fourth row makes the
    capex table wrong in exactly the way `tracker duplicates` exists to catch.

    **Matched** — `enrich` runs on that project, throwing every retrieval method
    at it until a round stops paying.

    **Not matched** — it searches for that name specifically, reads what it finds,
    and the ordinary write path creates the row with its citations.

    `--url` replaces the finding step in both branches: you already have the link,
    so read that instead of searching for one. This is the path for a press release
    or a filing that search will not surface — and it works whether or not the
    campus is already tracked, because the write path merges by dedup key either
    way. Repeatable.

    The model chooses from a shortlist and can only answer with an id from it or
    "none"; anything hedged below the confidence floor is treated as "none". That
    asymmetry is deliberate. A wrong "no" makes a duplicate, which is detected and
    fixable; a wrong "yes" folds a real campus into another project's history, and
    nothing detects that.

    Costs one call to identify, then whatever the branch it takes costs.
    """
    _use_llm(llm_provider)
    from tracker import point as point_mod
    from tracker.llm import LLMUnavailable, reasoning_extractor

    settings = get_settings()
    try:
        extractor = reasoning_extractor(settings)
    except LLMUnavailable as exc:
        _fail(str(exc))
        return

    engine, _ = init_db(_db_path())
    with session_scope(engine, commit=False) as session:
        candidates = point_mod.shortlist(session, name)

    console.print(f"[bold]{escape(name)}[/bold]")
    if candidates:
        console.print(f"[dim]{len(candidates)} row(s) share a distinctive word:[/dim]")
        for candidate in candidates[:5]:
            console.print(f"  [dim]#{candidate.project_id:<5} {escape(candidate.label[:66])}[/dim]")
    else:
        console.print("[dim]nothing in the database shares a distinctive word with it[/dim]")

    links = [u.strip() for u in (url or []) if u and u.strip()]

    # **With links in hand, this is the wrong question to pay for.** Identifying
    # from the name typed here answers "which row does this string look like",
    # when the articles are about to say the operator and the town outright.
    # That answer used to be printed and then discarded anyway — `--url` let the
    # dedup key decide alone, which is how one campus became two rows. So the
    # question is deferred to `_article_router`, once per article, on evidence.
    match = None
    if links:
        console.print("[dim]each article is identified from what it says, not from this name[/dim]")
    else:
        match = point_mod.identify(name, candidates, extractor=extractor)
        if match.rejected:
            console.print(f"[yellow]could not identify it:[/yellow] {escape(match.rejected)}")
            console.print("[dim]treating it as new, which is the recoverable mistake[/dim]")
        elif match.matched:
            console.print(
                f"[green]already tracked[/green] as [bold]#{match.project_id}[/bold] "
                f"[dim](confidence {match.confidence:.2f})[/dim]"
            )
        else:
            console.print(
                f"[yellow]not in the database[/yellow] "
                f"[dim](confidence {match.confidence:.2f})[/dim]"
            )
        if match.reason:
            console.print(f"[dim]{escape(match.reason)}[/dim]")

    if dry_run:
        if links:
            plan = (
                f"read the {len(links)} link(s) given and file each one against the row its "
                "own operator and locality name, or a new row"
            )
        elif match.matched:
            plan = f"enrich #{match.project_id}"
        else:
            plan = f"search and read up to {max_articles} article(s)"
        console.print(f"\n[yellow]dry run[/yellow] — would {plan}")
        return

    console.print()
    if links:
        _point_read(name, point_mod, links, extractor=extractor)
    elif match.matched:
        _point_enrich(match.project_id)
    else:
        _point_build(name, point_mod, settings, max_articles, extractor=extractor)


def _article_router(session, point_mod, extractor):
    """Build the per-article identification `crawl.run` calls before each write.

    **This is the step `--url` used to skip.** The links went through `crawl.run`
    like any other article and the dedup key decided alone — correct for a batch
    crawl, where nobody has asked about a particular campus, and wrong here. A
    dedup key cannot express "this town is in that county", so an article naming
    Point Pleasant minted a second row beside the one already stored under Mason
    County, and `tracker duplicates` inherited a pair somebody now has to settle.

    Identifying from the *record* rather than from the typed name is what makes
    acting on the answer safe. The old objection to overriding the key — a
    mistyped name would file a filing under the wrong campus — was about a name
    somebody guessed. This asks about the operator and the locality the article
    itself asserts, which is the same evidence a person would use, and it is asked
    per article so a mixed URL list still lands in several places.

    Returning None means "no confident match", which is the ordinary write path
    and a new row. Every failure lands there too.
    """

    def route(record) -> int | None:
        identity = point_mod.Identity.from_record(record)
        if not identity.company or not identity.locality:
            # The write path will refuse this record anyway — it needs a company,
            # a state and a locality — so spending a call to identify it would buy
            # nothing. Saying so is worth a line: two of the four URLs in the run
            # that prompted all this were dropped exactly here, silently enough
            # that the row ended up without the tenant they named.
            console.print(
                f"  [dim]{escape(identity.name or identity.company or 'a record')}: "
                "no locality in the article, so nothing to identify against[/dim]"
            )
            return None

        candidates = point_mod.shortlist(session, identity.as_query())
        if not candidates:
            console.print(
                f"  [dim]{escape(identity.name)}: nothing similar tracked — new row[/dim]"
            )
            return None

        found = point_mod.identify_extracted(identity, candidates, extractor=extractor)
        where = ", ".join(x for x in (identity.locality, identity.state) if x)
        if found.matched:
            console.print(
                f"  [green]{escape(identity.name)}[/green] [dim]({escape(where)})[/dim] → "
                f"[bold]#{found.project_id}[/bold] [dim](confidence {found.confidence:.2f})[/dim]"
            )
        else:
            console.print(
                f"  [yellow]{escape(identity.name)}[/yellow] [dim]({escape(where)})[/dim] → "
                f"new row [dim]({escape(found.rejected or 'no confident match')})[/dim]"
            )
        if found.reason:
            console.print(f"    [dim]{escape(found.reason)}[/dim]")
        return found.project_id

    return route


def _point_ladder() -> list:
    """The fetch ladder `point` reads with: the one every other reading command climbs.

    It read with the plain client alone, so a page answering 403 was recorded as failed
    without the browser-like client, the browser or DeepSeek's fetch having tried it.
    A refusal recorded counts against its publisher now
    (`discover.refusing_publishers`), so it has to be the ladder's last word.
    """
    from tracker.ingest.fetch import escalation_ladder

    return escalation_ladder(get_settings())


def _point_read(name: str, point_mod, urls: list[str], *, extractor) -> None:
    """`--url`: read exactly these links, and file each where the article says.

    The evidence gate, the merge policies and the write path all apply unchanged;
    the only addition is that identification now happens *after* extraction, per
    article, and its answer is acted on rather than printed. See
    :func:`_article_router` for why that reversal is the whole point of this path.
    """
    from tracker.ingest import crawl as crawl_mod

    engine, _ = init_db(_db_path())
    try:
        release_lock = acquire_write_lock(_db_path(), command="point")
    except AlreadyRunning as exc:
        _fail(str(exc))
        raise
    atexit.register(release_lock)

    console.rule("[bold]read[/bold]", align="left")
    for link in urls:
        console.print(f"  [dim]{escape(link)}[/dim]")

    cache_dir = article_cache("articles")
    with _explain_db_locks(), session_scope(engine) as session:
        report = crawl_mod.run(
            session,
            urls,
            escalate=_point_ladder(),
            cache_dir=cache_dir,
            route=_article_router(session, point_mod, extractor),
        )
    _print_report(report, title="read")

    with session_scope(engine, commit=False) as session:
        fresh = point_mod.shortlist(session, name, limit=3)
    if fresh:
        console.print("\n[green]in the database:[/green]")
        for candidate in fresh:
            console.print(f"  #{candidate.project_id:<5} {escape(candidate.label[:70])}")
    else:
        console.print(
            "\n[yellow]nothing matching that name came out of it[/yellow] "
            "[dim]— the page may be about a different site, or the gate found no "
            "quotable value. `tracker queue` shows what was fetched.[/dim]"
        )


def _point_enrich(project_id: int) -> None:
    """The matched branch: hand it to the enrichment loop already built for this."""
    from tracker.ingest import enrich as enrich_mod

    engine, _ = init_db(_db_path())
    try:
        release_lock = acquire_write_lock(_db_path(), command="point")
    except AlreadyRunning as exc:
        _fail(str(exc))
        raise
    atexit.register(release_lock)

    console.rule("[bold]enrich[/bold]", align="left")
    with _explain_db_locks(), session_scope(engine) as session:
        report = enrich_mod.run(session, project_id, escalate=_point_ladder())
    _print_report(report, title=f"enrich #{project_id}")


def _point_build(name: str, point_mod, settings, max_articles: int, *, extractor) -> None:
    """The unmatched branch: search for this name only, read the hits, file what comes back.

    The queries are hand-built rather than model-written. `search --from-llm` asks
    a model for queries and steers them *away* from projects already tracked,
    which is the right instinct for prospecting and exactly wrong here — the name
    is already the specific thing wanted.
    """
    from tracker.ingest import crawl as crawl_mod
    from tracker.ingest import search as search_mod

    if not settings.has_search_keys():
        console.print(f"[yellow]search is not configured[/yellow]\n{search_mod.SEARCH_KEY_HELP}")
        raise typer.Exit(2)
    try:
        provider = search_mod.build_provider(settings)
    except search_mod.SearchError as exc:
        _fail(str(exc))
        return

    queries = point_mod.queries_for(name)
    console.rule("[bold]search[/bold]", align="left")
    for query in queries:
        console.print(f"  [dim]{escape(query)}[/dim]")

    engine, _ = init_db(_db_path())
    try:
        release_lock = acquire_write_lock(_db_path(), command="point")
    except AlreadyRunning as exc:
        _fail(str(exc))
        raise
    atexit.register(release_lock)

    with _explain_db_locks(), session_scope(engine) as session:
        report, candidates = search_mod.run(session, queries, provider=provider, settings=settings)
    _print_report_rows(report.as_rows(), title="search")

    urls = [c.url for c in candidates][:max_articles]
    if not urls:
        console.print(
            "\n[yellow]nothing readable found[/yellow] [dim]— either the name is wrong, or "
            "nobody has written about it under that name. Try the operator's name with the "
            "town.[/dim]"
        )
        return

    console.rule("[bold]read[/bold]", align="left")
    cache_dir = article_cache("articles")
    with _explain_db_locks(), session_scope(engine) as session:
        # Routed too, for the same reason as `--url`. "Not matched" was decided
        # from the typed name before anything was read; the articles search just
        # found may well name a campus already tracked under another spelling or
        # at county granularity, and the write path cannot see that on its own.
        crawl_report = crawl_mod.run(
            session,
            urls,
            escalate=_point_ladder(),
            cache_dir=cache_dir,
            route=_article_router(session, point_mod, extractor),
        )
    _print_report(crawl_report, title="read")

    with session_scope(engine, commit=False) as session:
        fresh = point_mod.shortlist(session, name, limit=3)
    if fresh:
        console.print("\n[green]now in the database:[/green]")
        for candidate in fresh:
            console.print(f"  #{candidate.project_id:<5} {escape(candidate.label[:70])}")
        console.print(
            "[dim]run `tracker show <id>` for the citations, or `tracker point` again "
            "to deepen it.[/dim]"
        )
    else:
        console.print(
            "\n[yellow]the articles read did not yield a project row[/yellow] "
            "[dim]— the evidence gate drops anything it cannot tie to a quote. "
            "`tracker queue` shows what was fetched.[/dim]"
        )
