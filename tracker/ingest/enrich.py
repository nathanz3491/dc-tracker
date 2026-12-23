"""All-out enrichment of a single project: every retrieval method, until it stops paying.

`tracker sync` spreads a fixed budget across the whole database, which is right for
keeping it current and wrong when you want one row *complete*. This module inverts
that: pick one project, recruit every source of URLs the system has, and keep going
while rounds are still filling fields.

Six harvesters, cheapest and most certain first, so an expensive one never runs
for a field a free one would have filled:

1. **derive** — county/lat/lon from Census reference data. No LLM, no network.
2. **queue** — candidates already discovered whose slug names this project.
3. **retry** — this project's URLs that previously failed to fetch.
4. **archive** — sitemap sweep, filtered to this project. Key-free, reaches back
   years, and is the main reason this works without a search API.
5. **search** — the configured web-search backend (Serper recommended), with
   queries built from the project's *own* gaps, and Wikipedia hits mined for
   their references. Skipped with a clear message when no key is configured.
6. **refresh** — re-read the project's existing citations. Articles get edited,
   and a re-read under the current gate can lift a value the old one dropped.

Then extract, re-measure, and repeat. The loop stops when a round fills nothing new
or no harvester has anything left, not at a fixed article count — "cost no object"
means bounded by *diminishing returns*, and the caps exist only so a bug cannot
spend without limit.

What it does not do is claim success it cannot have. `mw_built` on an announced
project is correctly null; `blocker` and `customer` are frequently absent because
there is nothing to report. Those are reported as such, separately from fields that
were genuinely attempted and missed.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from dataclasses import field as dc_field
from pathlib import Path
from typing import TYPE_CHECKING, Final

from sqlalchemy import literal, select
from sqlalchemy.orm import Session

from tracker import attempts
from tracker.config import Settings, get_settings
from tracker.gaps import FILLED, NOT_APPLICABLE, FieldState, for_project
from tracker.llm import LLMUnavailable, spend_about, spend_stage
from tracker.llm import judgement_extractor as _judgement_extractor
from tracker.models import IngestUrl, Project, Source, utcnow
from tracker.spend import CEILING_REACHED, ceiling_reached
from tracker.vocab import TRACKED_FIELDS

if TYPE_CHECKING:
    from tracker.ingest.discover import Refusing
    from tracker.ingest.fetch import Fetcher
    from tracker.llm import Extractor

log = logging.getLogger(__name__)

#: Rounds to run before stopping regardless of progress. Generous, because the
#: loop's real stop condition is "a round filled nothing"; this is the backstop
#: against a harvester that keeps returning URLs that never extract.
MAX_ROUNDS = 6

#: Articles per round. High: the point of this command is completeness, not
#: economy. Still finite so a bad archive match cannot spend unbounded budget.
MAX_ARTICLES_PER_ROUND = 25

#: Search queries per run, when a key is configured. Google's free tier allows 100
#: queries a day, and one project asking for more than this is a sign the templates
#: are wrong rather than that the project is unusually obscure.
MAX_QUERIES = 12

#: Search phrases per missing field. Deliberately templates rather than an LLM
#: call: the project is already known, so there is nothing to infer -- the model
#: would only paraphrase what the row already says, at the cost of a call and the
#: risk of drifting onto a different project.
_FIELD_QUERIES: dict[str, tuple[str, ...]] = {
    "mw_planned": ("megawatts capacity", "MW data center campus"),
    "mw_built": ("energized operational first phase", "now online megawatts"),
    "investment_usd": ("investment billion", "capital investment cost"),
    "expected_online": ("expected online date", "operational by 2027 completion"),
    "first_announced": ("announced plans", "announcement date"),
    "customer": ("tenant lease anchor customer", "leased to"),
    "blocker": ("opposition lawsuit zoning denied moratorium", "delayed rezoning appeal"),
    "phase": ("under construction groundbreaking", "opened operational"),
    "county": ("county board data center", "county planning commission"),
}


@dataclass
class Harvest:
    """URLs one harvester produced, and whether it could run at all."""

    name: str
    urls: list[str] = dc_field(default_factory=list)
    skipped: str | None = None
    note: str | None = None
    #: The day a search gave each of `urls` it gave one for (`crawl.run(dates=)`).
    dates: dict[str, dt.datetime] = dc_field(default_factory=dict)


@dataclass
class Round:
    """One pass: what was harvested, what was read, what it filled."""

    number: int
    harvests: list[Harvest] = dc_field(default_factory=list)
    #: Pages actually put to the model.
    articles_read: int = 0
    #: Pages harvested but not sent: they hash the same as their last read under
    #: this prompt. See `run(reread=)`.
    unchanged: int = 0
    #: Projects a focused reading named that matched no existing row, and so were not
    #: created. See `run(focus=)`.
    refused_new: int = 0
    fields_filled: tuple[str, ...] = ()

    @property
    def urls(self) -> list[str]:
        """Every URL this round harvested, best first, minus the ignored publishers and
        the files.

        **One place, five harvesters.** Only `harvest_search` filters hosts today;
        the queue, retry, archive and refresh harvesters apply nothing. Doing it
        here rather than in each of them means one call covers all five and a sixth
        harvester inherits it for free.

        **Before the batch slice, not after.** `run()` takes `fresh[:max_articles]`,
        so an ignored host filtered later would still have eaten the round's budget
        and `articles_read` would count pages that were never read. A PDF did just that:
        nothing takes text from one, and 24 to 48 a night took a place among the pages
        research reads (`screen.file_kind`).
        """
        from tracker import policy as policy_mod
        from tracker.ingest import screen

        seen: list[str] = []
        for harvest in self.harvests:
            for url in harvest.urls:
                if url not in seen:
                    seen.append(url)
        kept, _ignored = policy_mod.load().partition(seen)
        return [url for url in kept if not screen.file_kind(url)]


@dataclass
class EnrichReport:
    """Everything one all-out run did, for a report the operator can audit."""

    project_id: int
    label: str = ""
    before: list[FieldState] = dc_field(default_factory=list)
    after: list[FieldState] = dc_field(default_factory=list)
    rounds: list[Round] = dc_field(default_factory=list)
    derived: tuple[str, ...] = ()
    sources_before: int = 0
    sources_after: int = 0
    confidence_before: int = 0
    confidence_after: int = 0
    stopped_because: str = ""
    skipped: list[tuple[str, str]] = dc_field(default_factory=list)
    #: What the settle step decided, one line each.
    settled: list[str] = dc_field(default_factory=list)
    #: Fields it looked at and refused, with the reason. Reported as loudly as the
    #: settlements: a refusal is the *answer* on a field two publishers genuinely
    #: disagree about, and burying it would leave an operator thinking the step had
    #: nothing to say about a value it deliberately declined to move.
    refused: list[str] = dc_field(default_factory=list)
    settle_calls: int = 0
    #: Disputes not asked because the same question, on the same claims, was
    #: refused before. See `_settle`.
    settle_held: int = 0
    #: Fields the agent pass filled after the harvest (`cli.enrich._gapfill_batch`),
    #: kept apart from what the harvest found so a report can say which rung found
    #: what: the query templates at a few hundred tokens, or the agent at ~77,000 a row.
    agent_gained: tuple[str, ...] = ()

    @property
    def articles_read(self) -> int:
        return sum(r.articles_read for r in self.rounds)

    @property
    def articles_unchanged(self) -> int:
        return sum(r.unchanged for r in self.rounds)

    @property
    def rows_refused(self) -> int:
        return sum(r.refused_new for r in self.rounds)

    @property
    def gained(self) -> tuple[str, ...]:
        """Fields that were empty before and hold a value now."""
        was = {s.field for s in self.before if s.status != FILLED}
        return tuple(s.field for s in self.after if s.field in was and s.status == FILLED)

    @property
    def harvested(self) -> tuple[str, ...]:
        """The gains the harvest made, without the agent pass's."""
        return tuple(f for f in self.gained if f not in self.agent_gained)

    def remeasure(self, session: Session, project: Project, agent_gained=()) -> None:
        """Measure the row again after the agent pass, noting what that pass filled.

        `after` is taken when the harvest ends, and the agent pass runs after it, so the
        batch table showed nothing the agent found: on 2026-10-19 it listed 13 rows
        gaining 15 fields while the agent pass, printed just above it, had filled six
        more on six rows (#780's built megawatts, #879's investment among them) — and
        the night's "projects at 9 of 12" line was measured without them.
        """
        self.after = for_project(project)
        self.sources_after = len(project_urls(session, project.id))
        self.confidence_after = project.confidence or 0
        self.agent_gained = tuple(agent_gained)

    def tracked_score(self) -> tuple[int, int]:
        """(filled, attemptable) over the 12 PRD fields, after the run."""
        return report_score(self.after)

    def score_before(self) -> tuple[int, int]:
        """The same, before the run — so a batch report can show movement."""
        return report_score(self.before)


def report_score(states: list[FieldState]) -> tuple[int, int]:
    """(filled, attemptable) over the 12 tracked fields for one project's states.

    Attemptable excludes fields a null is *correct* for, so a project with nothing
    built is not marked down for having no `mw_built`.
    """
    tracked = [s for s in states if s.field in TRACKED_FIELDS]
    attemptable = [s for s in tracked if s.status != NOT_APPLICABLE]
    return sum(1 for s in attemptable if s.status == FILLED), len(attemptable)


def will_harvest(project: Project, target: int | None) -> bool:
    """Whether :func:`run` would harvest anything for this project at all.

    Mirrors the two conditions `run` breaks on before its first round, so a
    caller can decide whether the archive sweep is worth paying for. Kept beside
    them deliberately: if they diverge, the sweep is either wasted or skipped
    when it was needed.
    """
    gaps = for_project(project)
    if not any(state.is_gap for state in gaps):
        return False
    return target is None or report_score(gaps)[0] < target


def _label(project: Project) -> str:
    where = project.city or project.county or ""
    return f"{project.company} {project.name}".strip() + (
        f" ({where}, {project.state})" if where else ""
    )


def names_it(project: Project) -> Callable[[str], bool]:
    """Whether a page's text names this campus: its town, its county or its own name.

    Loose on purpose, since the only thing it decides is whether a page the model found
    to hold no campus is worth asking about this one. A row with none of the three to go
    by is taken as named, so it is never the reason a page goes unread.
    """
    county = (project.county or "").removesuffix(" County").removesuffix(" Parish")
    words = [w.lower() for w in (project.city, county, project.name) if w and len(w) >= 4]
    if not words:
        return lambda text: True

    def named(text: str) -> bool:
        low = text.lower()
        return any(word in low for word in words)

    return named


def search_queries(
    project: Project,
    gaps: list[FieldState],
    *,
    limit: int = MAX_QUERIES,
    skip: frozenset[str] | set[str] = frozenset(),
) -> list[str]:
    """Queries aimed at this project's *own* missing fields.

    Every query is anchored on the quoted company and locality, so a hit about a
    different operator in the same town cannot come back. Without that anchor,
    "data center investment billion" returns the industry, not the project.

    `skip` drops fields not worth querying for — ones the caller did not ask about,
    or that `tracker.attempts` records as already looked for without success. Each
    query is an API call and the articles it returns are reads, so a field nobody
    has published costs real money every round until it stops being asked about.
    """
    where = project.city or project.county
    if not project.company or not where:
        return []
    anchor = f'"{project.company}" "{where}"'

    queries: list[str] = [f"{anchor} data center"]
    for state in gaps:
        if not state.is_gap or state.field in skip:
            continue
        for phrase in _FIELD_QUERIES.get(state.field, ()):
            candidate = f"{anchor} {phrase}"
            if candidate not in queries:
                queries.append(candidate)
    return queries[:limit]


def _unasked(
    project: Project,
    gaps: list[FieldState],
    want_fields: Iterable[str] | None,
    max_attempts: int,
) -> set[str]:
    """The fields a harvest sends no query for: ones already looked for without success on
    a row that has gained no news since, ones answered today with nothing usable, and ones
    the run was not asked about."""
    skip = attempts.resting(project, max_attempts=max_attempts)
    if want_fields is not None:
        skip |= {s.field for s in gaps if s.field not in want_fields}
    return skip


def new_queries(
    project: Project,
    *,
    want_fields: Iterable[str] | None = None,
    max_attempts: int,
    settings: Settings | None = None,
) -> int | None:
    """Fixed queries this row's harvest would send that the week's result cache cannot
    already answer, or None when nothing can say. Sends nothing.

    Only the queries built from the row's own gaps, which are known before a pass starts;
    what the agent will search for is its own choice, mid-pass.
    """
    from tracker.ingest.search import CachedProvider, SearchError, build_provider, cached

    settings = settings or get_settings()
    try:
        provider = cached(build_provider(settings), settings)
    except SearchError:
        return None
    if not isinstance(provider, CachedProvider):
        return None
    gaps = for_project(project)
    queries = search_queries(project, gaps, skip=_unasked(project, gaps, want_fields, max_attempts))
    limit = settings.search_results_per_query
    return sum(1 for query in queries if not provider.holds(query, limit=limit))


def focus_route(project: Project):
    """Send a focused read's record to the row it was read for, when it names that row.

    A read focused on one row is told to write that row only, and `existing_only`
    refuses anything that does not land on an existing one — the guard against a
    second "Skybox Austin" beside #552. But landing was decided by an exact key, so
    the article's own spelling of the row lost it: on 2026-10-19 nine reads fetched
    for their own rows were thrown away as "laporte" against "La Porte", "boxminer
    io" three times, "poolside ai" (the identity check had routed that very key two
    hours earlier), and reread and recheck refused ten more the same way.

    So a record that names this row (`keys.names_this_row`: the same operator, in
    the same state, at a matching place or none) is routed to it. Anything else is
    refused exactly as before: an article listing one operator's three Indiana
    campuses still cannot attach the other two to this one.
    """
    from tracker.keys import names_this_row

    def route(record) -> int | None:
        return project.id if names_this_row(record.project, project) else None

    return route


def project_urls(session: Session, project_id: int) -> set[str]:
    """URLs already cited by this project — the set a harvest must beat."""
    return set(session.scalars(select(Source.url).where(Source.project_id == project_id)))


def _origins(harvests: list[Harvest]) -> dict[str, str]:
    """url -> "enrich:<harvester>", the first harvester that offered it.

    Recorded on the queue row of a URL the queue did not hold, so the night's
    report can say which method found what (`crawl.record_url`).
    """
    out: dict[str, str] = {}
    for harvest in harvests:
        for url in harvest.urls:
            out.setdefault(url, f"enrich:{harvest.name}")
    return out


def harvest_queue(session: Session, project_id: int) -> Harvest:
    """Queued candidates whose slug or headline names this project."""
    from tracker.ingest.discover import (
        matches_known_project,
        newsroom_companies,
        project_identities,
    )

    implied = newsroom_companies()

    identities = project_identities(session, project_id=project_id)
    if not identities:
        return Harvest("queue", skipped="project has no company/locality to match on")

    # Two columns, not the rows: this runs for every row of a pass, over the whole queue.
    rows = session.execute(
        select(IngestUrl.url, IngestUrl.title).where(IngestUrl.status == "discovered")
    ).all()
    hits = [
        url
        for url, title in rows
        if matches_known_project(url, title, identities, implied_companies=implied) == project_id
    ]
    return Harvest("queue", hits, note=f"{len(rows)} candidate(s) in the queue")


def harvest_retry(session: Session, project_id: int) -> Harvest:
    """This project's URLs that previously failed to fetch.

    Worth retrying because a failure may have been transient, and because
    `--browser` can read pages plain HTTP cannot. Not once a URL has failed the same
    way `discover.MAX_SAME_FAILURES` times running: that is a failure retrying
    repeats, and this harvester runs every round of every enrich.
    """
    from tracker.ingest.discover import (
        matches_known_project,
        newsroom_companies,
        project_identities,
        retry_line,
    )

    implied = newsroom_companies()
    identities = project_identities(session, project_id=project_id)
    if not identities:
        return Harvest("retry", skipped="project has no company/locality to match on")

    rows = session.execute(retry_line(IngestUrl.url, IngestUrl.title)).all()
    hits = [
        url
        for url, title in rows
        if matches_known_project(url, title, identities, implied_companies=implied) == project_id
    ]
    return Harvest("retry", hits, note=f"{len(rows)} previously-failed URL(s)")


@dataclass
class ArchiveSweep:
    """One walk of every configured sitemap, reusable across projects.

    Sweeping is the expensive part -- ~1,700 matching URLs over a dozen sitemaps,
    each a fetch. The *matching* is free. So a multi-project run sweeps once and
    filters the same corpus per project; doing it inside the per-project loop
    would have re-fetched every archive thirty times to obtain identical bytes.
    """

    candidates: list = dc_field(default_factory=list)
    problems: list[str] = dc_field(default_factory=list)
    skipped: str | None = None
    #: Sitemaps read from discovery's walk earlier the same night, and fetched.
    from_walk: int = 0
    fetched: int = 0

    @property
    def note(self) -> str:
        note = f"{len(self.candidates)} archived URL(s) swept"
        if self.from_walk:
            note += f"; {self.from_walk} sitemap(s) read from tonight's discovery walk"
        if self.problems:
            note += f"; {len(self.problems)} sitemap problem(s)"
        return note


def sweep_archives(settings: Settings, fetcher: Fetcher | None = None) -> ArchiveSweep:
    """Walk every configured sitemap once.

    **Not again when discovery just did.** A sitemap `tracker discover` fetched within
    `discover.WALK_FRESH` (twelve hours) is read from the copy it kept: on 2026-10-19
    the nightly loop's enrich walked all 28 archives an hour after discovery had, 101
    requests (69 sitemaps, 32 robots.txt files) for the same bytes. Run by hand in the
    daytime, with no walk that recent, it fetches every one as it always did.
    """
    import asyncio

    from tracker.ingest.discover import (
        RecentWalkFetcher,
        _RawFetcher,
        load_config,
        load_sitemaps,
        sweep_sitemaps,
        walk_cache,
    )

    specs = load_sitemaps()
    if not specs:
        return ArchiveSweep(skipped="no [[sitemap]] entries configured")

    _, spec = load_config()
    walker = RecentWalkFetcher(fetcher or _RawFetcher(settings), walk_cache())
    candidates, problems = asyncio.run(sweep_sitemaps(specs, walker, spec))
    return ArchiveSweep(
        candidates=candidates, problems=problems, from_walk=walker.read, fetched=walker.fetched
    )


def harvest_archive(
    session: Session,
    project_id: int,
    *,
    settings: Settings,
    fetcher: Fetcher | None = None,
    sweep: ArchiveSweep | None = None,
) -> Harvest:
    """Sitemap archives, filtered to this project.

    This is the key-free search. The archives hold thousands of URLs going back
    years, and `matches_known_project` reduces them to the handful about this
    project — which is what a search engine would have done, without the API.

    `sweep` supplies an already-walked corpus so a multi-project run pays the
    fetch cost once.
    """
    from tracker.ingest.discover import (
        matches_known_project,
        newsroom_companies,
        project_identities,
    )

    if sweep is None:
        sweep = sweep_archives(settings, fetcher)
    if sweep.skipped:
        return Harvest("archive", skipped=sweep.skipped)

    identities = project_identities(session, project_id=project_id)
    if not identities:
        return Harvest("archive", skipped="project has no company/locality to match on")

    implied = newsroom_companies()
    hits = [
        c.url
        for c in sweep.candidates
        if matches_known_project(c.url, c.title, identities, implied_companies=implied)
        == project_id
    ]
    return Harvest("archive", hits, note=sweep.note)


def harvest_search(
    session: Session,
    project: Project,
    gaps: list[FieldState],
    *,
    settings: Settings,
    provider: object | None = None,
    skip: frozenset[str] | set[str] = frozenset(),
    memo: dict[str, list] | None = None,
) -> Harvest:
    """The configured search backend (Serper/Google/Brave/Bocha), aimed at this
    project's gaps. Needs one key in .env.

    A Wikipedia article among the hits is mined for its references too — the
    campus article's bibliography names the operator's own announcements and
    the local coverage, which is precisely what a gap-filling read wants.

    `memo` holds the hits of every query already sent this run, keyed by the query,
    and a query found there is answered from it rather than sent again. `run` asks
    for this harvest every round, and the queries are built from the gaps, which
    change slowly: measured on four rounds of one project, 22 were sent and 14 were
    distinct, the anchor query alone every round — each an API call against a daily
    quota. Answered from the memo, a hit an earlier round had no room to read is
    still offered to this one, which re-sending the query was the only way to get.
    """
    from tracker.ingest import wiki
    from tracker.ingest.discover import load_config, result_date
    from tracker.ingest.search import (
        QuotaExhausted,
        SearchError,
        build_provider,
        cached,
        is_useful_host,
        provider_name,
    )

    if provider is None:
        try:
            # `memo` remembers a query for one run; the on-disk cache for a week,
            # because each overnight round is a new process and asked every query
            # again — 487 of them on one night. An injected provider is left bare.
            provider = cached(build_provider(settings), settings)
        except SearchError as exc:
            # Not configured is not a failure: every other harvester still runs.
            # The full message is kept rather than a one-line summary, because it
            # names each backend and its variable — this is the single most useful
            # thing the report can tell an operator whose enrich run came up short.
            return Harvest("search", skipped=str(exc).strip())

    queries = search_queries(project, gaps, skip=skip)
    if not queries:
        return Harvest("search", skipped="project has no company/locality to anchor a query")

    urls: list[str] = []
    dates: dict[str, dt.datetime] = {}
    now = utcnow()
    ran = reused = 0
    note = ""
    for query in queries:
        if memo is not None and query in memo:
            hits = memo[query]
            reused += 1
        else:
            try:
                with spend_about(projects=[project.id]):
                    hits = provider.search(query, limit=settings.search_results_per_query)
            except QuotaExhausted as exc:
                log.warning("%s", exc)
                note = f"quota exhausted after {ran} quer(ies): {exc}"
                break
            except SearchError as exc:
                log.warning("query %r failed: %s", query, exc)
                continue
            ran += 1
            if memo is not None:
                memo[query] = list(hits)
        for hit in hits:
            if is_useful_host(hit.url) and hit.url not in urls:
                urls.append(hit.url)
                if (day := result_date(hit.date, now)) is not None:
                    dates[hit.url] = day

    wiki_urls = [u for u in urls if wiki.is_wikipedia(u)]
    mined = 0
    if wiki_urls:
        try:
            _, spec = load_config()
        except Exception as exc:  # a broken feeds.toml should not kill the harvest
            log.warning("skipping wikipedia mining: %s", exc)
        else:
            for candidate in wiki.mine(wiki_urls, spec, settings=settings):
                if candidate.url not in urls:
                    urls.append(candidate.url)
                    mined += 1

    # Naming the engine is the point of this note, not decoration. `enrich` ran
    # against Bocha — an index with almost no US trade press in it — for weeks,
    # and nothing it printed said so, so a misconfiguration read as a harvester
    # that simply found nothing.
    if not note:
        note = f"{ran} quer(ies) run"
    if reused:
        note += f", {reused} answered from earlier rounds"
    note += f" via {provider_name(provider)}"
    if mined:
        note += f"; {mined} wikipedia reference(s)"
    return Harvest("search", urls, note=note, dates=dates)


def harvest_refresh(session: Session, project_id: int) -> Harvest:
    """The project's own citations, to be re-read.

    Not redundant: articles are edited after publication, and a re-read under the
    current evidence gate can keep a value the gate at the time discarded.
    """
    from tracker.confidence import PLACEHOLDER_MARKER, SourceView, is_derived

    urls = []
    for source in session.scalars(select(Source).where(Source.project_id == project_id)):
        if PLACEHOLDER_MARKER in (source.url or ""):
            continue  # unfetchable by definition
        if is_derived(SourceView.from_row(source)):
            continue  # reference data, not an article
        urls.append(source.url)
    return Harvest("refresh", urls, note=f"{len(urls)} existing citation(s)")


def _settle(
    session: Session,
    project: Project,
    report: EnrichReport,
    *,
    extractor: object,
    dry_run: bool,
) -> None:
    """Put this project's contested fields to a model, and record the answers.

    **Why here.** Harvesting sources is what *creates* disagreement — two
    publishers, two figures, both quoted — and until now the run ended by handing
    that to a sort: quote-backed first, then source weight, then date. A sort
    cannot tell a superseded figure from a rival one. This is the moment the
    question arises, the claims are in hand, and the operator is already paying
    for calls.

    **It settles everything still contested, not only what this run added**, and
    that is deliberate. `enrich` exists to leave one row finished; a version that
    settled only its own additions would walk past a disagreement the project has
    carried for months and report success.

    **It does not re-ask a settled field, and needs no bookkeeping to avoid it.**
    Applying an answer marks the losing claims `superseded`, which demotes them out
    of `confirmed` — and a dispute requires two *quote-backed* claims. So a settled
    field stops being contested, and the next run does not see it.

    **A refusal is remembered, keyed on the claims it was shown** (`tracker.declines`,
    kind `settle`). It writes nothing to the row, so without a record the same
    question came back every round — the overnight loop re-selected the same fifteen
    rows each time and re-asked every dispute they carried. A new claim, a superseded
    one or a re-read that changes a quote is a different question and is asked; so is
    anything after the cooldown. A failed look — the request failed, or the reply
    was unusable — is held for the night only (`declines.ERROR`): it says nothing
    about the question, and an unusable reply used to be held for a month as though
    the model had refused.

    **It writes**, unlike `tracker logic conflicts`, which proposes. That is the
    command's nature rather than an inconsistency: `enrich` exists to change the
    row, and a proposal produced mid-run with nothing to surface it is worse than
    not asking. `--dry-run` suppresses the write with everything else.

    Bounded by construction: at most seven tracked fields can be contested once
    identity is excluded, so at most fourteen calls for one project.

    **Each answer is committed as it is applied** (`judged.run`, which also rolls
    back a dispute that raises and goes on, and stops at the spend ceiling). It was flushed and left for the
    caller, and the caller is not always the next thing to touch the session: `sync`
    hands the same session to the agent pass, which rolls back on its first error —
    and took the paid-for decisions with it (measured on a copy of production: 36
    superseded marks, 39 after the settle, 36 again after one agent error). Holding
    it open was also a lock: the next field's question is a model call, and it ran
    with the last answer's writes still holding SQLite's single write lock.
    """
    from tracker import conflicts, declines, judged

    def ask(dispute: object, _db: object) -> object:
        return conflicts.solve(dispute, extractor=extractor)

    def settle(dispute: object, _same: object, outcome: object) -> judged.Done:
        report.settle_calls += outcome.calls
        if outcome.verdict == "resolved" and outcome.chosen is not None:
            report.settled.append(
                f"{dispute.field}: {dispute.stored} -> {outcome.chosen.value} — {outcome.reason}"
            )
            if not dry_run:
                conflicts.apply_outcome(session, project, outcome)
            return judged.Done(outcome, forget=True)
        if outcome.verdict == "refused":
            report.refused.append(f"{dispute.field}: {outcome.reason}")
            return judged.Done(outcome, decline="refused", reason=outcome.reason)
        log.warning("settle failed on #%d %s: %s", project.id, dispute.field, outcome.reason)
        return judged.Done(outcome, decline=declines.ERROR, reason=outcome.reason)

    got = judged.run(
        session,
        conflicts.disputes(project),
        kind="settle",
        subject=lambda dispute: settle_key(dispute)[0],
        fingerprint=lambda dispute: settle_key(dispute)[1],
        projects=lambda dispute: [dispute.project_id],
        prepare=lambda dispute: dispute,
        ask=ask,
        apply=settle,
        # One project's disputes all name that project, so no two share a wave and
        # a second worker would never be used.
        workers=1,
        commit=not dry_run,
        stage="settle",
        label="settle",
    )
    report.settle_held += got.held
    if got.ceiling:
        report.skipped.append(("settle", f"{CEILING_REACHED} — {got.ceiling}"))


def settle_key(dispute: object) -> tuple[str, str]:
    """`(subject, fingerprint)` for one dispute: the row and field, and what was shown."""
    from tracker import declines

    subject = f"{dispute.project_id}:{dispute.field}"
    shown = [option.render() for option in dispute.options]
    return subject, declines.fingerprint(dispute.field, dispute.stored, shown)


def run(
    session: Session,
    project_id: int,
    *,
    settings: Settings | None = None,
    census_dir: Path | None = None,
    extractor: Extractor | None = None,
    fetcher: Fetcher | None = None,
    escalate: Fetcher | None = None,
    search_provider: object | None = None,
    cache_dir: Path | None = None,
    max_rounds: int = MAX_ROUNDS,
    max_articles: int = MAX_ARTICLES_PER_ROUND,
    skip_search: bool = False,
    skip_archive: bool = False,
    skip_settle: bool = False,
    settle_extractor: Extractor | None = None,
    dry_run: bool = False,
    sweep: ArchiveSweep | None = None,
    target_fields: int | None = None,
    want_fields: tuple[str, ...] | None = None,
    max_attempts: int = 0,
    budget: int | None = None,
    reread: bool = False,
    focus: bool = True,
    publishers: tuple[Callable[[str], bool], dict[str, Refusing]] | None = None,
) -> EnrichReport:
    """Recruit every method against one project until rounds stop paying.

    `reread` sends every harvested page to the model, including one whose text has
    not changed since it was last read under the same prompt; by default those are
    skipped for free. `focus` asks the model about this project only, rather than
    for every campus an article names (`crawl.focus_note`).

    `target_fields` stops once this many of the 12 tracked fields are filled,
    leaving the rest of a shared budget for the next project. The PRD's bar is 9;
    pushing a project from 9 to 10 costs the same call as pushing another from 6
    to 7, and the second is worth more.

    `max_articles` is the most one ROUND reads; `budget` is the most this project
    reads across all of them, None for no ceiling beyond the rounds. They are two
    numbers because `run_many` used to hand its per-project share over as the
    per-round cap, and a project then read that share once a round, up to six
    times over — see `run_many`.

    `publishers` is `discover.unreadable_now`'s answer, for a caller that works several
    rows and asks once: which pages nothing can read, and the refusing publishers behind
    that. It is kept up to date here as pages are read (`discover.relearn`).

    **A last stage settles what the sources disagree about.** Adding sources is
    what creates contested fields — two publishers, two figures, both quoted — and
    until now the run ended by handing that disagreement to a sort: quote-backed
    first, then source weight, then date. That cannot tell a superseded figure
    from a rival one. So every still-contested field goes to a model that reads
    all the claims about it at once, with their publication dates, and either
    picks one with a reason or refuses. `skip_settle` turns it off.
    """
    from tracker.ingest import crawl, pagescore
    from tracker.ingest.discover import readable_first, relearn, unreadable_now

    settings = settings or get_settings()
    project = session.get(Project, project_id)
    if project is None:
        raise LookupError(f"no project with id {project_id}")

    report = EnrichReport(
        project_id=project_id,
        label=_label(project),
        before=for_project(project),
        sources_before=len(project_urls(session, project_id)),
        confidence_before=project.confidence or 0,
    )

    # Stage 1: derivation. Free and certain, so it runs before anything is fetched
    # and its fields are never searched for.
    report.derived = _derive(session, project_id, census_dir=census_dir, dry_run=dry_run)
    # Committed before the first harvest, because the harvests are network calls —
    # a search query, a sitemap — and held open across them these writes kept every
    # other writer out of the database for as long as the query took.
    if dry_run:
        session.flush()
    else:
        session.commit()
    project = session.get(Project, project_id)
    assert project is not None

    tried: set[str] = project_urls(session, project_id)
    unreadable, refusing = publishers or unreadable_now(session, cache_dir)
    #: Every query this run has sent, with its hits. See `harvest_search`.
    searched: dict[str, list] = {}
    spent = 0
    for number in range(1, max_rounds + 1):
        if budget is not None and spent >= budget:
            report.stopped_because = f"read its share of the article budget ({budget})"
            break
        gaps = for_project(project)
        if not any(s.is_gap for s in gaps):
            report.stopped_because = "every field is filled"
            break
        # A run asked about a few fields is done when they are: what it would read
        # next goes after fields nobody asked for, and the share it leaves passes to
        # the rows after it (`run_many`).
        if want_fields is not None and not any(s.is_gap and s.field in want_fields for s in gaps):
            report.stopped_because = "every field it was asked about is filled"
            break
        if target_fields is not None:
            filled, _ = report_score(gaps)
            if filled >= target_fields:
                # Say that nothing was done, not just why. On the first round this
                # is a refusal to work, and "reached the N-field target" reads as an
                # accomplishment — which is how `enrich 10` looked successful while
                # never searching, reading the queue, or extracting anything.
                report.stopped_because = (
                    f"reached the {target_fields}-field target"
                    if number > 1
                    else (
                        f"nothing harvested — already holds {filled} of the 12 tracked "
                        f"fields, at or past the {target_fields}-field target. "
                        f"Raise it (--target 12) or drop it (--target 0) to keep going."
                    )
                )
                break

        current = Round(number=number)
        current.harvests.append(harvest_queue(session, project_id))
        current.harvests.append(harvest_retry(session, project_id))
        if not skip_archive and number == 1:
            # The archive is a fixed corpus: sweeping it twice returns the same
            # URLs at the cost of thousands of fetches, so it runs once.
            current.harvests.append(
                harvest_archive(
                    session, project_id, settings=settings, fetcher=fetcher, sweep=sweep
                )
            )
        if not skip_search:
            # Fields not worth a query. Recomputed each round because a round can add
            # the citation that reopens one.
            current.harvests.append(
                harvest_search(
                    session,
                    project,
                    gaps,
                    settings=settings,
                    provider=search_provider,
                    skip=_unasked(project, gaps, want_fields, max_attempts),
                    memo=searched,
                )
            )
        if number == 1:
            current.harvests.append(harvest_refresh(session, project_id))

        for harvest in current.harvests:
            if harvest.skipped and not any(n == harvest.name for n, _ in report.skipped):
                report.skipped.append((harvest.name, harvest.skipped))

        # `refresh` URLs are deliberately re-read, so they bypass the tried set.
        refreshing = {u for h in current.harvests if h.name == "refresh" for u in h.urls}
        fresh = [u for u in current.urls if u in refreshing or u not in tried]
        if not fresh:
            report.stopped_because = "no harvester found an article we have not already read"
            report.rounds.append(current)
            break

        room = max_articles if budget is None else min(max_articles, budget - spent)
        # A page on a publisher closed to us or refusing every read, with no body
        # cached, goes after every page that can be read: a fetch that fails still
        # spends the budget, which is this row's share of the night's.
        batch = readable_first(fresh, unreadable)[:room]
        spent += len(batch)
        tried.update(batch)
        before_state = {s.field for s in for_project(project) if s.status == FILLED}

        if dry_run:
            # Harvest only. `crawl.run(dry_run=True)` still fetches every page and
            # still pays for every LLM call -- it merely declines to commit. On the
            # most expensive command in the tool, a preview that bills you is a
            # trap, so extraction is skipped outright and the round reports what it
            # *would* have read.
            current.articles_read = len(batch)
            report.rounds.append(current)
            report.stopped_because = "dry run — harvested only, nothing fetched or extracted"
            break

        with spend_stage("extract"), spend_about(projects=[project_id]):
            ingest = crawl.run(
                session,
                batch,
                fetcher=fetcher,
                escalate=escalate,
                extractor=extractor,
                settings=settings,
                cache_dir=cache_dir,
                dry_run=False,
                # A URL already extracted may support a field the gate dropped at
                # the time, and refresh URLs are cited already, so neither is
                # filtered out as done...
                force=True,
                # ...but one whose page hashes the same as its last good read under
                # this same prompt is not put to the model again. That read already
                # answered it: on the night of 2026-09-29, 359 of the 420 articles
                # enrich extracted came from the local cache unchanged, most of the
                # ¥12 the phase spent on reading. `reread` (`--reread`) asks anyway,
                # for when the gate in code has changed and the prompt has not.
                skip_unchanged=not reread,
                focus=_label(project) if focus else None,
                # A page found to hold no campus is asked again only for one it names.
                about=names_it(project) if focus else None,
                row=project_id if focus else None,
                # A read focused on one row must not found another. Asked about this
                # project alone, the model writes this project — under the article's
                # own name for it, which is how "Nebius AI / Highridge Business Park"
                # and "Skybox Datacenters Austin" became second rows beside #1299 and
                # #552 on 2026-09-30, both counted twice in the totals until merged.
                # The reading still lands wherever it routes to an existing row.
                existing_only=focus,
                route=focus_route(project) if focus else None,
                origins=_origins(current.harvests),
                dates={url: day for h in current.harvests for url, day in h.dates.items()},
                # A new page that does not name this campus and looks unlikely to give
                # anything is set aside unread.
                gate=pagescore.gate(session, batch, by="enrich", focus=project if focus else None),
            )
        relearn(session, refusing, batch)
        # A page skipped as unchanged, or set aside unread, cost nothing and is not
        # counted against the article budget, so the share it would have taken goes to a
        # page that is new.
        current.unchanged = ingest.skipped_unchanged
        current.refused_new = ingest.refused_new
        unpaid = ingest.skipped_unchanged + ingest.set_aside
        current.articles_read = len(batch) - unpaid
        spent -= unpaid

        session.flush()
        project = session.get(Project, project_id)
        assert project is not None
        after_state = {s.field for s in for_project(project) if s.status == FILLED}
        current.fields_filled = tuple(sorted(after_state - before_state))
        report.rounds.append(current)

        if not current.fields_filled:
            report.stopped_because = "a full round filled nothing new"
            break
    else:
        report.stopped_because = f"reached the {max_rounds}-round ceiling"

    project = session.get(Project, project_id)
    assert project is not None

    # Last, and only on what the harvest put into dispute. After the rounds so it
    # sees every claim they added; before `report.after` so a settled value is the
    # one reported, rather than the one the sort had picked a moment earlier.
    if not skip_settle:
        try:
            _settle(
                session,
                project,
                report,
                # The JUDGEMENT tier, deliberately not the `extractor` above: that
                # one reads articles and is the high-volume path. This is one call
                # per contested field and is where the heavier model earns its cost.
                extractor=settle_extractor or _judgement_extractor(settings),
                dry_run=dry_run,
            )
        except LLMUnavailable:
            # The harvest is done and written. Losing it because the judgement tier
            # has no key would throw away every article this run paid to read.
            report.skipped.append(("settle", "no API key for the reasoning model"))
        project = session.get(Project, project_id)
        assert project is not None

    report.after = for_project(project)
    report.sources_after = len(project_urls(session, project_id))
    report.confidence_after = project.confidence or 0
    return report


#: The PRD's bar: nine of the twelve tracked fields populated.
DEFAULT_TARGET_FIELDS = 9


@dataclass
class BatchReport:
    """A multi-project run: what each project gained, and what the batch cost."""

    reports: list[EnrichReport] = dc_field(default_factory=list)
    sweep_note: str | None = None
    budget_exhausted: bool = False
    #: Why the night's money stopped the batch before every project ran, or "".
    ceiling: str = ""
    #: Why no search could be sent any more, when that stopped it, or "".
    unsearched: str = ""

    @property
    def articles_read(self) -> int:
        return sum(r.articles_read for r in self.reports)

    def reached(self, target: int) -> int:
        return sum(1 for r in self.reports if r.tracked_score()[0] >= target)

    def reached_before(self, target: int) -> int:
        return sum(1 for r in self.reports if r.score_before()[0] >= target)

    @property
    def agent_filled(self) -> tuple[int, int]:
        """(fields, rows) the agent pass filled across the batch."""
        rows = [r for r in self.reports if r.agent_gained]
        return sum(len(r.agent_gained) for r in rows), len(rows)


def select_projects(
    session: Session,
    limit: int | None,
    *,
    target: int = DEFAULT_TARGET_FIELDS,
    max_attempts: int | None = None,
    toward_t2: bool = False,
    skip_asked_since: dt.date | None = None,
    keep: Callable[[int], bool] | None = None,
    searchable: Callable[[Project], bool] | None = None,
) -> list[int]:
    """The projects worth spending a bounded budget on, best first.

    `toward_t2` changes what "best" means to the one the overnight loop measures:
    rows `tracker clean` holds below T2 for missing fields (`fields_present`), fewest
    missing first, and only for the fields that condition counts — so a row whose
    only empty field is `blocker` or `customer`, which the tier deliberately does not
    demand, is never chosen. Without it, `--target 0` sorted the *fullest* rows
    first, and the loop spent its nights on rows already past the bar.

    ``limit=None`` means every project below the target — the `--all` case. The
    ordering still matters there: the run shares one `--budget`, so whichever
    projects sort first get the articles, and closest-first is what converts the
    most projects before the budget runs dry.

    Ordered by how close each already is to `target`, then by planned capacity.
    Two reasons, and the first is the important one:

    * **Closest-first converts the most projects per call.** Taking a project from
      8 fields to 9 costs one article; taking one from 4 to 9 costs several and may
      not get there. The PRD asks for 20-30 projects done properly, so the metric
      is how many clear the bar, not how many fields move in total.
    * **Capacity breaks ties toward the projects that matter.** A 1 GW campus is
      worth completing before a 20 MW one.

    Projects already at or past the target are excluded — they need nothing.

    **So are projects with nothing left to ask.** Closest-first is stable, so the
    same rows came back every round: the ones one or two fields short whose missing
    fields nobody has published. The agent pass already stops asking about those
    (`tracker.attempts`), but the harvest ran first, every round, re-reading the
    row's own citations at full extraction cost to find the same nothing. A row
    whose every empty fillable field is exhausted — asked `max_attempts` times, its wait
    not over or nothing published since — is skipped, and the limit goes to the next
    row. It comes back when its fields reopen (`attempts.exhausted`).

    **And so are rows with no fillable field empty at all.** The check above used to
    fire only when at least one fillable field was empty, so a row short of the
    twelve only by `blocker` or `city` — fields the agent is never asked about and
    `tracker.attempts` never records — passed it every time. On the night of
    2026-09-29 twelve of the fifteen rows enrich chose were that shape, at 11 of 12,
    chosen again every round, each re-reading four articles to gain nothing.
    `max_attempts=0` ("ask every time") still takes them.

    **`skip_asked_since` leaves out rows already asked about since that day.** A
    field gets two attempts, so a row the night's first pass asked about stays
    pursuable, and closest-first would hand the same rows to a second pass to search
    the same pages again. With it, a later pass the same night goes on down the list.

    **`keep` restricts the choice to the rows it accepts**: the overnight loop's test
    groups (`tracker.night.groups`), so each group's pass takes the best of its own rows.

    **`searchable` says whether a row owed no look has anything new to search for**
    (`worth_a_pass`); None asks nobody and takes every row that is pursuable.
    """
    from sqlalchemy import case, desc

    def fresh(project: Project) -> bool:
        return skip_asked_since is None or not attempts.asked_since(project, skip_asked_since)

    filled = sum(
        (case((getattr(Project, f).is_not(None), 1), else_=0) for f in TRACKED_FIELDS),
        start=literal(0),
    )
    stmt = (
        select(Project.id, filled.label("n"))
        .where(filled < target)
        .order_by(desc("n"), desc(Project.mw_planned.is_not(None)), desc(Project.mw_planned))
    )
    ranked = [row[0] for row in session.execute(stmt).all()]
    if keep is not None:
        ranked = [project_id for project_id in ranked if keep(project_id)]
    cap = attempts.DEFAULT_MAX_ATTEMPTS if max_attempts is None else max_attempts

    if toward_t2:
        # Every candidate is scored before any is chosen, because the order is by a
        # count the query cannot compute. `sorted` is stable, so rows missing the
        # same number keep the query's order: the larger campus first.
        missing = {}
        for project_id in ranked:
            project = session.get(Project, project_id)
            short = t2_gaps(project)
            if (
                short
                and fresh(project)
                and worth_a_pass(project, max_attempts=cap, fields=short, searchable=searchable)
            ):
                missing[project_id] = len(short)
        ordered = sorted(missing, key=lambda pid: missing[pid])
        return ordered if limit is None else ordered[:limit]

    chosen: list[int] = []
    for project_id in ranked:
        if limit is not None and len(chosen) >= limit:
            break
        project = session.get(Project, project_id)
        if cap > 0 and not worth_a_pass(project, max_attempts=cap, searchable=searchable):
            continue
        if not fresh(project):
            continue
        chosen.append(project_id)
    return chosen


#: The phases whose campuses make the forward views: the supply by year, the
#: suspected delays, a company's next three years.
PIPELINE_PHASES: Final = ("construction", "permitting")

#: What those views cannot place a campus without: when, and how much.
PIPELINE_FIELDS: Final = ("expected_online", "mw_planned")


def select_pipeline(
    session: Session,
    limit: int | None,
    *,
    max_attempts: int | None = None,
    skip_asked_since: dt.date | None = None,
    keep: Callable[[int], bool] | None = None,
    searchable: Callable[[Project], bool] | None = None,
) -> list[int]:
    """Campuses being built or permitted that lack an online date or planned capacity.

    The forward views read those two fields and nothing else: a campus with no date
    is in no year of the supply chart and can never be a suspected delay, and one
    with no capacity adds nothing to anybody's pipeline. On a copy of production on
    2026-10-26, 111 of 258 campuses under construction and 135 of 169 in permitting
    had no online date, and 133 of the 427 no planned capacity -- while the nightly
    enrich chose by the `T2` tier, which weighs every field alike.

    The largest first, then those whose size is unknown: a gigawatt campus missing
    its date moves the forward views more than a 20 MW one. A campus is skipped when
    both of its missing fields have been asked about to the limit (`pursuable`), and comes
    back when they reopen. `skip_asked_since` passes over campuses asked about since that
    day, `keep` restricts the choice to a test group's rows, and `searchable` passes over
    a campus owed no look that has nothing new to search for, as in `select_projects`.
    """
    from sqlalchemy import desc, or_

    cap = attempts.DEFAULT_MAX_ATTEMPTS if max_attempts is None else max_attempts
    ranked = session.scalars(
        select(Project.id)
        .where(Project.phase.in_(PIPELINE_PHASES))
        .where(or_(Project.expected_online.is_(None), Project.mw_planned.is_(None)))
        .order_by(desc(Project.mw_planned.is_not(None)), desc(Project.mw_planned), Project.id)
    ).all()
    if keep is not None:
        ranked = [project_id for project_id in ranked if keep(project_id)]
    chosen: list[int] = []
    for project_id in ranked:
        if limit is not None and len(chosen) >= limit:
            break
        project = session.get(Project, project_id)
        short = {name for name in PIPELINE_FIELDS if getattr(project, name) is None}
        if cap > 0 and not worth_a_pass(
            project, max_attempts=cap, fields=short, searchable=searchable
        ):
            continue
        if skip_asked_since is not None and attempts.asked_since(project, skip_asked_since):
            continue
        chosen.append(project_id)
    return chosen


def t2_gaps(project: Project) -> set[str]:
    """The fields `tracker clean`'s `fields_present` condition fails this row for.

    Delegates to `gaps.t2_gaps`, which that condition calls too, so a row `--t2`
    chooses is always one the tier counts as short.
    """
    from tracker import gaps

    return gaps.t2_gaps(project)


def pursuable(
    project: Project | None, *, max_attempts: int, fields: set[str] | None = None
) -> set[str]:
    """Empty fields a run could still go after on this row: fillable, and not given up on.

    `fields` narrows the question (the T2 gaps, say); by default it is every gap.
    Empty means there is nothing left worth a harvest or an agent call until a field
    `tracker.attempts` retired reopens (`attempts.exhausted`), or until tomorrow for one
    answered today with nothing usable (`attempts.resting`).
    """
    from tracker.gapfill import FILLABLE_FIELDS

    if project is None:
        return set()
    gaps = {s.field for s in for_project(project) if s.is_gap} if fields is None else fields
    open_ = gaps & FILLABLE_FIELDS
    return open_ - attempts.resting(project, max_attempts=max_attempts)


def worth_a_pass(
    project: Project | None,
    *,
    max_attempts: int,
    fields: set[str] | None = None,
    searchable: Callable[[Project], bool] | None = None,
) -> bool:
    """Whether a search pass on this row can pay: something is left to go after
    (`pursuable`), and it is owed a look or has something new to search for.

    **A row owed one of its looks always goes through**, whatever it would search for: two
    empty looks settle a field as not stated and lift the row's tier, by design. A row
    owed none has waited since its last look (`attempts.Attempt.waiting`), so its queries
    have left the week's cache — unless a pass has worked on it in the last few days and
    recorded no look, because the agent's run failed. The next night then paid for the
    same answers off the disk: 153 row passes from 11-06 to 12-22, which found nothing.
    """
    open_ = pursuable(project, max_attempts=max_attempts, fields=fields)
    if not open_ or project is None:
        return False
    if searchable is None or max_attempts <= 0:
        return True
    return bool(attempts.owed(project, open_, max_attempts=max_attempts)) or searchable(project)


def run_many(
    session: Session,
    project_ids: list[int],
    *,
    settings: Settings | None = None,
    target_fields: int | None = DEFAULT_TARGET_FIELDS,
    max_articles: int = 200,
    max_articles_per_round: int = MAX_ARTICLES_PER_ROUND,
    max_rounds: int = MAX_ROUNDS,
    skip_archive: bool = False,
    skip_settle: bool = False,
    dry_run: bool = False,
    needs_search: bool = False,
    **kwargs,
) -> BatchReport:
    """Enrich several projects under one shared article budget.

    The archive is swept **once** and the same corpus is filtered per project.
    Sweeping inside the per-project loop would re-fetch ~1,700 URLs across a dozen
    sitemaps for every project in the batch, to obtain identical bytes.

    `max_articles` is the budget for the whole batch, not per project, so one
    obscure project cannot consume a run aimed at thirty.

    **Which publishers refuse every read is worked out once as well**, from the last
    answer of every page ever tried: a second over the 44,000 of 2026-12-23, which each of
    a night's 200 or so rows used to spend again.

    `needs_search` stops the batch before a project once no search can be sent any more
    (`search.out_of_searches`): for a run that chose its own rows to look for values on.
    Rows a person named are worked with whatever harvesters are left.
    """
    from tracker.ingest.discover import unreadable_now
    from tracker.ingest.search import out_of_searches

    settings = settings or get_settings()
    batch = BatchReport()

    # Sweep only if some project will actually harvest. The sweep is ~30 HTTP
    # requests across 22 sitemaps and it used to run before anything asked
    # whether it was needed, so `enrich 10` on a project already at `--target`
    # fetched every archive in the config and then declined to do any work —
    # a minute of requests to produce an empty report. A dry run still sweeps,
    # because reporting what it *would* harvest is the whole point of one. A
    # budget of zero does not: the loop below spends it before the first project,
    # so nothing would ever read what the sweep found.
    sweep = None
    if not skip_archive and not (needs_search and out_of_searches(settings)):
        if max_articles <= 0:
            batch.sweep_note = "not swept — the article budget is zero"
        elif any(
            project is None or will_harvest(project, target_fields)
            for project in (session.get(Project, pid) for pid in project_ids)
        ):
            sweep = sweep_archives(settings, kwargs.get("fetcher"))
            batch.sweep_note = sweep.skipped or sweep.note
        else:
            batch.sweep_note = "not swept — every project named already meets the field target"

    # Divide the budget rather than letting the first project take what it likes.
    # Measured: with a flat per-round cap of 25 and a budget of 120, five projects
    # consumed the lot and twenty-five never ran. A fair share means every selected
    # project gets a turn, which matters because the run is judged on how many
    # projects clear the target, not on how much any one of them moves.
    #
    # **The share is a total, not a per-round cap.** It was handed to `run` as the
    # round's slice, so a project read it once a round — six times over — and the
    # budget was only checked between projects: `--budget 120` over ten projects
    # read 144 articles and reached two of them. Now each project may read the
    # budget left divided by the projects still to run, across all its rounds, and
    # never more than `max_articles_per_round` in one; whatever a project does not
    # use passes to the ones after it, so the ceiling holds and nothing is stranded.
    spent = 0
    unreached = list(project_ids)
    publishers = None
    for project_id in project_ids:
        # Every project reads articles through the model, and settles what it
        # finds with another: the night's money is asked about before each one.
        why = ceiling_reached(settings)
        if why:
            batch.ceiling = why
            log.warning("%s (%s): %d project(s) never ran", CEILING_REACHED, why, len(unreached))
            break
        batch.unsearched = out_of_searches(settings) if needs_search else ""
        if batch.unsearched:
            log.warning("%s: %d project(s) never ran", batch.unsearched, len(unreached))
            break
        remaining = max_articles - spent
        if remaining <= 0:
            batch.budget_exhausted = True
            log.info(
                "article budget of %d spent; %d project(s) never ran",
                max_articles,
                len(unreached),
            )
            break
        share = min(remaining, max(1, remaining // len(unreached)))
        unreached.remove(project_id)
        publishers = publishers or unreadable_now(session, kwargs.get("cache_dir"))
        report = run(
            session,
            project_id,
            settings=settings,
            max_articles=max_articles_per_round,
            budget=share,
            max_rounds=max_rounds,
            skip_archive=skip_archive,
            skip_settle=skip_settle,
            dry_run=dry_run,
            sweep=sweep,
            target_fields=target_fields,
            publishers=publishers,
            **kwargs,
        )
        spent += report.articles_read
        batch.reports.append(report)
    return batch


def _derive(
    session: Session, project_id: int, *, census_dir: Path | None, dry_run: bool
) -> tuple[str, ...]:
    """Run the Census derivation, reporting which fields it filled.

    Absent reference data is not an error here: the command's job is to try every
    method, and a missing optional input means one method is unavailable.
    """
    from tracker.ingest.geo import GeoDataMissing
    from tracker.ingest.geo import run as run_geo

    if census_dir is None:
        return ()
    try:
        geo_report = run_geo(
            session, data_dir=census_dir, dry_run=dry_run, only_project_id=project_id
        )
    except GeoDataMissing as exc:
        log.info("skipping Census derivation: %s", exc)
        return ()

    # Read the counts rather than diffing the row: under --dry-run nothing is
    # written, so a diff would report that derivation found nothing when in fact it
    # found values it was told not to store.
    filled: list[str] = []
    if geo_report.county_filled:
        filled.append("county")
    if geo_report.coords_filled:
        filled += ["lat", "lon"]
    return tuple(filled)


__all__ = [
    "DEFAULT_TARGET_FIELDS",
    "MAX_ARTICLES_PER_ROUND",
    "MAX_QUERIES",
    "MAX_ROUNDS",
    "PIPELINE_FIELDS",
    "PIPELINE_PHASES",
    "ArchiveSweep",
    "BatchReport",
    "EnrichReport",
    "Harvest",
    "Round",
    "harvest_archive",
    "harvest_queue",
    "harvest_refresh",
    "harvest_retry",
    "harvest_search",
    "new_queries",
    "project_urls",
    "report_score",
    "run",
    "run_many",
    "search_queries",
    "select_pipeline",
    "select_projects",
    "sweep_archives",
    "will_harvest",
    "worth_a_pass",
]
