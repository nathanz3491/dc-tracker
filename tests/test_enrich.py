"""All-out single-project enrichment, entirely offline.

No network and no LLM: the harvesters take injected fetchers and the extractor is a
`FakeLLM`, so a fresh clone runs this without an API key.

The assertions that carry the design:

* :func:`test_the_loop_stops_when_a_round_fills_nothing` — the actual stop
  condition. "Cost no object" has to mean *diminishing returns*, not unbounded.
* :func:`test_dry_run_does_not_fetch_or_extract` — a preview of the most expensive
  command in the tool must not bill you.
* :func:`test_queries_are_anchored_on_the_project` — an unanchored gap query
  returns the industry, not the project.
* :func:`test_a_field_a_null_is_correct_for_is_not_counted_as_failure`.
* :func:`test_the_agent_pass_only_sees_rows_the_harvest_reached` — the expensive
  rung must never run on a row the cheap one never opened.
* :func:`test_the_token_budget_stops_between_rows_and_never_inside_one` — a cap
  that aborts mid-row spends the tokens and stores nothing.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from sqlalchemy import select

from tracker.dedup import dedup_key
from tracker.gaps import MISSING, NOT_APPLICABLE
from tracker.ingest import enrich
from tracker.ingest.fetch import FetchResult
from tracker.llm import LLMReply
from tracker.models import IngestUrl, Project, Source, utcnow

NOW = dt.datetime(2026, 3, 1, 12, 0, 0)
ARTICLE = (
    "STACK Infrastructure has begun construction on its Hillsboro campus in Oregon. "
    "The company said the site will draw 230 megawatts at full buildout and represents "
    "an investment of $1.2 billion. The first phase is expected online in 2027. "
    "STACK announced the project on March 4, 2024."
)


class FakeFetcher:
    """Returns the same article for any URL, and records what was asked for."""

    def __init__(self, markdown: str = ARTICLE) -> None:
        self.markdown = markdown
        self.calls: list[str] = []

    async def fetch(self, url: str) -> FetchResult:
        self.calls.append(url)
        return FetchResult(
            url=url, ok=True, markdown=self.markdown, status=200, fetched_at=NOW, via="httpx"
        )


class FakeLLM:
    """Returns a canned extraction. Records how many times it was called."""

    def __init__(self, payload: dict | None = None) -> None:
        self.payload = payload if payload is not None else _extraction()
        self.calls = 0

    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMReply:
        self.calls += 1
        return LLMReply(json.dumps(self.payload), "stop", 900, 300, "fake-model")


class EmptyLLM(FakeLLM):
    def __init__(self) -> None:
        super().__init__({"projects": []})


def _extraction() -> dict:
    return {
        "projects": [
            {
                "name": "STACK Infrastructure Hillsboro Campus",
                "company": "STACK Infrastructure",
                "city": "Hillsboro",
                "state": "OR",
                "country": "US",
                "mw_planned": 230,
                "investment_usd": 1_200_000_000,
                "phase": "construction",
                "expected_online": "2027-01-01",
                "first_announced": "2024-03-04",
                "evidence": [
                    {"field": "mw_planned", "quote": "the site will draw 230 megawatts"},
                    {"field": "investment_usd", "quote": "an investment of $1.2 billion"},
                    {"field": "phase", "quote": "has begun construction on its Hillsboro campus"},
                    {"field": "expected_online", "quote": "expected online in 2027"},
                    {"field": "first_announced", "quote": "announced the project on March 4, 2024"},
                ],
            }
        ]
    }


class FakeSearch:
    """A SearchProvider that returns a fixed URL list and logs the queries."""

    def __init__(self, urls: list[str]) -> None:
        self.urls = urls
        self.queries: list[str] = []

    def search(self, query: str, *, limit: int = 10):
        from tracker.ingest.search import SearchHit

        self.queries.append(query)
        return [SearchHit(url=u, title="STACK Hillsboro", snippet="") for u in self.urls[:limit]]


def add_project(session, **kwargs) -> Project:
    defaults = {
        "name": "STACK Infrastructure Hillsboro Campus",
        "company": "STACK Infrastructure",
        "city": "Hillsboro",
        "state": "OR",
        "country": "US",
        "phase": "announced",
        "confidence": 1,
    }
    merged = {**defaults, **kwargs}
    merged.setdefault(
        "dedup_key",
        dedup_key(merged["company"], merged.get("city"), merged.get("county"), merged["state"]),
    )
    project = Project(**merged)
    session.add(project)
    session.flush()
    return project


def add_source(session, project_id: int, url: str, **kwargs) -> Source:
    source = Source(
        project_id=project_id,
        url=url,
        source_type=kwargs.pop("source_type", "trade_press"),
        fetched_at=kwargs.pop("fetched_at", utcnow()),
        **kwargs,
    )
    session.add(source)
    session.flush()
    return source


def add_queued(session, url: str, title: str, status: str = "discovered") -> IngestUrl:
    row = IngestUrl(url=url, title=title, status=status, run_id="test")
    session.add(row)
    session.flush()
    return row


def run(session, project_id, **kwargs):
    """`enrich.run` with offline defaults."""
    kwargs.setdefault("fetcher", FakeFetcher())
    kwargs.setdefault("extractor", FakeLLM())
    kwargs.setdefault("skip_archive", True)
    kwargs.setdefault("skip_search", True)
    return enrich.run(session, project_id, **kwargs)


# --- query construction -----------------------------------------------------


def test_queries_are_anchored_on_the_project(session):
    """An unanchored gap query returns the industry, not this project."""
    project = add_project(session)
    queries = enrich.search_queries(project, enrich.for_project(project))

    assert queries, "a project with gaps must produce queries"
    for query in queries:
        assert '"STACK Infrastructure"' in query
        assert '"Hillsboro"' in query


def test_queries_target_the_missing_fields_only(session):
    project = add_project(session, mw_planned=230.0, investment_usd=1)
    queries = " ".join(enrich.search_queries(project, enrich.for_project(project)))

    assert "megawatts capacity" not in queries, "mw_planned is filled; do not search for it"
    assert "investment billion" not in queries, "investment is filled; do not search for it"
    assert "expected online date" in queries, "expected_online is missing; search for it"


def test_a_county_only_project_still_anchors_its_queries(session):
    project = add_project(session, city=None, county="Washington County")
    queries = enrich.search_queries(project, enrich.for_project(project))
    assert queries and all('"Washington County"' in q for q in queries)


def test_a_project_with_no_locality_yields_no_queries():
    """Guards the contract, not a real row.

    `ck_project_locality` makes a city-less, county-less project impossible to
    store, so this builds a detached object: `search_queries` is pure and must not
    emit an unanchored query if it is ever handed one.
    """
    detached = Project(name="Nowhere", company="Acme", state="OR", country="US", phase="announced")
    assert enrich.search_queries(detached, enrich.for_project(detached)) == []


def test_queries_are_capped(session):
    project = add_project(session)
    assert len(enrich.search_queries(project, enrich.for_project(project), limit=3)) == 3


# --- harvesters -------------------------------------------------------------


def test_the_queue_harvester_finds_only_this_projects_candidates(session):
    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-expansion", "STACK Hillsboro expansion")
    add_queued(session, "https://x.com/google-council-bluffs", "Google Council Bluffs")

    harvest = enrich.harvest_queue(session, project.id)
    assert harvest.urls == ["https://x.com/stack-hillsboro-expansion"]


def test_the_queue_harvester_ignores_already_crawled_rows(session):
    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-a", "STACK Hillsboro", status="ok")
    assert enrich.harvest_queue(session, project.id).urls == []


def test_the_retry_harvester_picks_up_this_projects_failures(session):
    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-b", "STACK Hillsboro", status="fetch_error")
    add_queued(session, "https://x.com/other-project", "Somebody Else", status="fetch_error")

    assert enrich.harvest_retry(session, project.id).urls == ["https://x.com/stack-hillsboro-b"]


def test_the_retry_harvester_leaves_a_url_that_keeps_failing_the_same_way(session):
    from tracker.ingest.discover import MAX_SAME_FAILURES

    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-b", "STACK Hillsboro", status="parse_error")
    gave_up = add_queued(
        session, "https://x.com/stack-hillsboro-c", "STACK Hillsboro", status="parse_error"
    )
    gave_up.failures = MAX_SAME_FAILURES
    session.flush()

    assert enrich.harvest_retry(session, project.id).urls == ["https://x.com/stack-hillsboro-b"]


def test_refresh_excludes_placeholder_and_derived_citations(session):
    """Neither is a fetchable article, so re-reading them is wasted budget."""
    project = add_project(session)
    add_source(session, project.id, "https://real.example/article")
    add_source(session, project.id, "https://news.example/PLACEHOLDER-replace-me/")
    add_source(
        session,
        project.id,
        "https://www2.census.gov/geo/reference.txt",
        source_type="government_doc",
        extractor="derived:census-place-2020",
    )

    assert enrich.harvest_refresh(session, project.id).urls == ["https://real.example/article"]


def test_search_is_skipped_with_an_actionable_message(session, monkeypatch):
    from tracker.config import Settings

    monkeypatch.setitem(Settings.model_config, "env_file", None)
    settings = Settings(deepseek_api_key="x")
    project = add_project(session)

    harvest = enrich.harvest_search(
        session, project, enrich.for_project(project), settings=settings
    )
    assert harvest.urls == []
    assert harvest.skipped and "TRACKER_GOOGLE_API_KEY" in harvest.skipped


def test_search_harvester_uses_the_provider(session, monkeypatch):
    from tracker.config import Settings

    monkeypatch.setitem(Settings.model_config, "env_file", None)
    settings = Settings(deepseek_api_key="x")
    project = add_project(session)
    provider = FakeSearch(["https://trade.example/stack-hillsboro"])

    harvest = enrich.harvest_search(
        session, project, enrich.for_project(project), settings=settings, provider=provider
    )
    assert harvest.urls == ["https://trade.example/stack-hillsboro"]
    assert provider.queries, "the provider must actually be queried"


def test_the_search_harvest_names_the_backend_it_used(session, monkeypatch):
    """Which engine answered is load-bearing, not trivia.

    This project ran `enrich` against Bocha's Chinese-web index for weeks while
    looking for US trade press, and nothing on screen said so — the harvest read
    as a method that found nothing rather than one pointed at the wrong index.
    """
    from tracker.config import Settings
    from tracker.ingest.search import provider_name

    monkeypatch.setitem(Settings.model_config, "env_file", None)
    settings = Settings(deepseek_api_key="x")
    project = add_project(session)

    class NamedSearch(FakeSearch):
        NAME = "serper"

    harvest = enrich.harvest_search(
        session,
        project,
        enrich.for_project(project),
        settings=settings,
        provider=NamedSearch(["https://trade.example/stack-hillsboro"]),
    )
    assert harvest.note and "via serper" in harvest.note
    assert provider_name(NamedSearch([])) == "serper"


def test_every_real_backend_can_name_itself(session):
    """A provider with no NAME would report as a class name in the run log."""
    from tracker.ingest.search import PROVIDERS, provider_name

    for expected, cls in PROVIDERS.items():
        assert expected == cls.NAME, f"{cls.__name__} must call itself {expected!r}"
        assert expected == provider_name(cls.__new__(cls))


def test_search_harvester_mines_wikipedia_hits(session, monkeypatch):
    """A Wikipedia hit is worth more than its own page: its references name the
    primary sources — the operator's IR release above all."""
    from tracker.config import Settings
    from tracker.ingest import wiki

    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setattr(
        wiki,
        "external_links",
        lambda url, settings=None: [
            "https://investor.example/press/stack-hillsboro-data-center-expansion",
            "https://opencorporates.example/companies/123",
        ],
    )
    settings = Settings(deepseek_api_key="x")
    project = add_project(session)
    provider = FakeSearch(["https://en.wikipedia.org/wiki/STACK_Hillsboro"])

    harvest = enrich.harvest_search(
        session, project, enrich.for_project(project), settings=settings, provider=provider
    )
    assert "https://investor.example/press/stack-hillsboro-data-center-expansion" in harvest.urls
    assert not any("opencorporates" in u for u in harvest.urls), "no keyword in the slug"
    assert harvest.note and "wikipedia reference" in harvest.note


# --- the loop ---------------------------------------------------------------


def test_it_fills_fields_from_a_harvested_article(session):
    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-c", "STACK Hillsboro campus")

    report = run(session, project.id)

    assert "mw_planned" in report.gained
    assert "investment_usd" in report.gained
    assert "expected_online" in report.gained
    row = session.get(Project, project.id)
    assert row.mw_planned == 230.0
    assert row.investment_usd == 1_200_000_000


def test_the_loop_stops_when_a_round_fills_nothing(session):
    """The real stop condition. An LLM that extracts nothing must end the run."""
    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-d", "STACK Hillsboro")

    report = enrich.run(
        session,
        project.id,
        fetcher=FakeFetcher(),
        extractor=EmptyLLM(),
        skip_archive=True,
        skip_search=True,
        max_rounds=6,
    )
    assert len(report.rounds) == 1, "one barren round is enough to stop"
    assert report.stopped_because == "a full round filled nothing new"


def test_it_stops_when_no_harvester_has_anything_new(session):
    project = add_project(session)
    report = run(session, project.id)
    assert report.articles_read == 0
    assert "not already read" in report.stopped_because


def test_it_stops_once_every_field_is_filled(session):
    project = add_project(
        session,
        customer="A Tenant",
        county="Washington County",
        lat=45.5,
        lon=-122.9,
        mw_planned=230.0,
        mw_built=10.0,
        investment_usd=1,
        phase="construction",
        first_announced=dt.date(2024, 3, 4),
        expected_online=dt.date(2027, 1, 1),
        blocker="something",
    )
    report = run(session, project.id)
    assert report.stopped_because == "every field is filled"
    assert report.articles_read == 0


def test_a_run_asked_about_two_fields_stops_once_they_are_filled(session):
    """Its unspent share passes to the next row; reading on would chase fields
    nobody asked for."""
    project = add_project(
        session, phase="construction", mw_planned=230.0, expected_online=dt.date(2027, 1, 1)
    )
    add_queued(session, "https://x.com/stack-hillsboro-news", "STACK Hillsboro")
    report = run(session, project.id, want_fields=enrich.PIPELINE_FIELDS)
    assert report.stopped_because == "every field it was asked about is filled"
    assert report.articles_read == 0


def test_the_round_ceiling_is_honoured(session):
    """A harvester that keeps yielding new URLs must still terminate."""
    project = add_project(session)
    for i in range(30):
        add_queued(session, f"https://x.com/stack-hillsboro-{i}", "STACK Hillsboro")

    report = enrich.run(
        session,
        project.id,
        fetcher=FakeFetcher(),
        extractor=FakeLLM(),
        skip_archive=True,
        skip_search=True,
        max_rounds=2,
        max_articles=1,
    )
    assert len(report.rounds) <= 2


def test_dry_run_does_not_fetch_or_extract(session):
    """A preview of the most expensive command must cost nothing."""
    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-e", "STACK Hillsboro")
    fetcher, llm = FakeFetcher(), FakeLLM()

    report = enrich.run(
        session,
        project.id,
        fetcher=fetcher,
        extractor=llm,
        skip_archive=True,
        skip_search=True,
        dry_run=True,
    )

    assert fetcher.calls == [], "dry run must not fetch"
    assert llm.calls == 0, "dry run must not pay for extraction"
    assert report.rounds[0].articles_read == 1, "it still reports what it would read"
    assert "dry run" in report.stopped_because
    assert session.get(Project, project.id).mw_planned is None


def test_an_unknown_project_id_is_an_error(session):
    with pytest.raises(LookupError):
        run(session, 9999)


# --- reporting --------------------------------------------------------------


def test_a_field_a_null_is_correct_for_is_not_counted_as_failure(session):
    """`mw_built` on an announced project is right, so it leaves the denominator."""
    project = add_project(session, phase="announced")
    report = run(session, project.id)

    states = {s.field: s for s in report.after}
    assert states["mw_built"].status == NOT_APPLICABLE
    assert states["mw_built"].reason and "nothing is energized" in states["mw_built"].reason

    _, attemptable = report.tracked_score()
    assert attemptable == 11, "mw_built is excluded from the 12 while nothing is built"


def test_a_cancelled_campus_is_not_searched_for_an_online_date(session):
    """It will not open, so no date can be published, and a search for one is a
    search for nothing."""
    project = add_project(session, phase="cancelled")
    report = run(session, project.id)

    states = {s.field: s for s in report.after}
    assert states["expected_online"].status == NOT_APPLICABLE
    assert "will not come online" in states["expected_online"].reason
    _, attemptable = report.tracked_score()
    assert attemptable == 10, "neither built capacity nor an online date can exist"


def test_mw_built_counts_once_the_site_is_operational(session):
    """Not at `construction`: a row any source calls live merges to operational, so
    one still building has nothing energized, and no figure anyone could print."""
    building = add_project(session, phase="construction")
    states = {s.field: s for s in run(session, building.id).after}
    assert states["mw_built"].status == NOT_APPLICABLE

    live = add_project(session, phase="operational", city="Mesa", dedup_key="op|city:mesa|AZ")
    report = run(session, live.id)
    states = {s.field: s for s in report.after}
    assert states["mw_built"].status == MISSING
    _, attemptable = report.tracked_score()
    assert attemptable == 12


def test_often_absent_fields_are_flagged_rather_than_failed(session):
    project = add_project(session)
    report = run(session, project.id)
    states = {s.field: s for s in report.after}
    for name in ("blocker", "customer"):
        assert states[name].status == MISSING
        assert states[name].reason, f"{name} must explain that a null may be correct"


def test_the_report_records_citation_and_confidence_movement(session):
    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-f", "STACK Hillsboro")

    report = run(session, project.id)
    assert report.sources_before == 0
    assert report.sources_after >= 1
    assert report.confidence_after >= report.confidence_before


def test_gained_lists_only_newly_filled_fields(session):
    project = add_project(session, mw_planned=230.0)
    add_queued(session, "https://x.com/stack-hillsboro-g", "STACK Hillsboro")

    report = run(session, project.id)
    assert "mw_planned" not in report.gained, "it was already filled"
    assert "investment_usd" in report.gained


def test_skipped_harvesters_are_reported_once(session, monkeypatch):
    from tracker.config import Settings

    monkeypatch.setitem(Settings.model_config, "env_file", None)
    project = add_project(session)
    for i in range(3):
        add_queued(session, f"https://x.com/stack-hillsboro-s{i}", "STACK Hillsboro")

    report = enrich.run(
        session,
        project.id,
        settings=Settings(deepseek_api_key="x"),
        fetcher=FakeFetcher(),
        extractor=FakeLLM(),
        skip_archive=True,
        skip_search=False,
        max_articles=1,
    )
    names = [n for n, _ in report.skipped]
    assert names.count("search") == 1, "a skip reason must not repeat per round"


# --- derivation -------------------------------------------------------------


def test_derivation_runs_before_any_fetch_and_targets_one_project(session, tmp_path):
    """Free and certain, so it must never be a search target."""
    import zipfile

    from tests.test_geo import COUNTY_ROWS, GAZ_ROWS
    from tracker.ingest import geo

    root = tmp_path / "census"
    root.mkdir()
    (root / geo.COUNTY_FILE).write_text(COUNTY_ROWS, encoding="utf-8")
    with zipfile.ZipFile(root / geo.GAZETTEER_FILE, "w") as archive:
        archive.writestr("2024_Gaz_place_national.txt", GAZ_ROWS)

    target = add_project(session, city="Memphis", state="TN", company="xAI", name="Colossus")
    other = add_project(session, city="Mount Pleasant", state="WI", company="Microsoft")

    report = run(session, target.id, census_dir=root)

    assert "county" in report.derived
    assert session.get(Project, target.id).county == "Shelby County"
    assert session.get(Project, other.id).county is None, "only the named project is touched"


def test_a_missing_census_directory_is_not_an_error(session, tmp_path):
    project = add_project(session)
    report = run(session, project.id, census_dir=tmp_path / "absent")
    assert report.derived == ()


# --- the token-leak regression ---------------------------------------------


def test_a_company_suffix_is_not_a_distinctive_project_token(session):
    """Regression: "STACK Infrastructure Hillsboro Campus" matched every STACK story.

    `company_key` strips corporate suffixes, so "STACK Infrastructure" keys to
    "stack" and left "infrastructure" looking distinctive — while every STACK slug
    contains "stack-infrastructure". Company-wide pieces ("raises $400 million")
    were harvested as evidence about one Hillsboro project.
    """
    from tracker.ingest.discover import matches_known_project, project_identities

    project = add_project(session)
    identity = next(i for i in project_identities(session) if i.project_id == project.id)
    assert "infrastructure" not in identity.name_tokens
    assert identity.name_tokens == ("hillsboro",)

    company_wide = "https://dcf.example/stack-infrastructure-raises-400-million-to-fund-growth"
    assert matches_known_project(company_wide, None, [identity]) is None

    specific = "https://dcf.example/stack-infrastructure-expands-in-hillsboro-oregon"
    assert matches_known_project(specific, None, [identity]) == project.id


def test_an_alias_company_still_matches(session):
    """The raw-name exclusion must not break Facebook -> meta aliasing."""
    from tracker.ingest.discover import matches_known_project, project_identities

    project = add_project(
        session, company="Facebook", name="Facebook Altoona Campus", city="Altoona", state="IA"
    )
    identity = next(i for i in project_identities(session) if i.project_id == project.id)
    url = "https://dcf.example/meta-expands-its-altoona-iowa-data-center"
    assert matches_known_project(url, None, [identity]) == project.id


def test_project_urls_reports_existing_citations(session):
    project = add_project(session)
    add_source(session, project.id, "https://a.example/one")
    add_source(session, project.id, "https://b.example/two")
    assert enrich.project_urls(session, project.id) == {
        "https://a.example/one",
        "https://b.example/two",
    }


def test_harvested_urls_are_deduplicated_across_harvesters(session):
    """The same URL in the queue and the archive must be read once."""
    shared = "https://x.com/stack-hillsboro-shared"
    rnd = enrich.Round(
        number=1,
        harvests=[
            enrich.Harvest("queue", [shared, "https://x.com/a"]),
            enrich.Harvest("archive", [shared, "https://x.com/b"]),
        ],
    )
    assert rnd.urls == [shared, "https://x.com/a", "https://x.com/b"]


def test_source_count_is_distinct_urls(session):
    project = add_project(session)
    add_source(session, project.id, "https://a.example/one")
    assert len(enrich.project_urls(session, project.id)) == 1


def test_report_survives_a_project_with_no_gaps_and_no_sources(session):
    project = add_project(session)
    report = run(session, project.id)
    assert report.project_id == project.id
    assert report.label.startswith("STACK Infrastructure")
    assert Path is not None  # import is used by the module under test
    assert isinstance(report.before, list) and isinstance(report.after, list)
    assert session.scalars(select(Source)).all() == []


# --- Batch enrichment -------------------------------------------------------


def test_the_archive_is_swept_once_for_the_whole_batch(session, monkeypatch):
    """The efficiency that makes a 30-project run possible at all.

    Sweeping inside the per-project loop re-fetches ~1,700 URLs across a dozen
    sitemaps for every project, to obtain identical bytes.
    """
    sweeps = []

    def fake_sweep(settings, fetcher=None):
        sweeps.append(1)
        return enrich.ArchiveSweep(candidates=[], problems=[])

    monkeypatch.setattr(enrich, "sweep_archives", fake_sweep)
    ids = [add_project(session, city=c, company=f"Op {c}").id for c in ("Reno", "Mesa", "Plano")]

    enrich.run_many(
        session, ids, fetcher=FakeFetcher(), extractor=FakeLLM(), skip_search=True, dry_run=True
    )
    assert len(sweeps) == 1, f"swept {len(sweeps)} times for 3 projects"


def test_the_budget_is_shared_across_projects(session):
    """One obscure project must not consume a run aimed at thirty."""
    ids = []
    for city in ("Reno", "Mesa", "Plano"):
        project = add_project(session, city=city, company=f"Op {city}")
        ids.append(project.id)
        for i in range(6):
            add_queued(session, f"https://x.com/op-{city.lower()}-{i}", f"Op {city} {city} campus")

    batch = enrich.run_many(
        session,
        ids,
        fetcher=FakeFetcher(),
        extractor=FakeLLM(),
        skip_search=True,
        skip_archive=True,
        max_articles=4,
        max_articles_per_round=2,
        target_fields=None,
    )
    assert batch.articles_read <= 4, f"read {batch.articles_read}, budget was 4"


def test_projects_beyond_the_budget_are_reported_as_never_run(session):
    """With fewer articles than projects, the shortfall must be visible."""
    ids = []
    for city in ("Reno", "Mesa", "Plano", "Ames", "Provo"):
        project = add_project(session, city=city, company=f"Op {city}")
        ids.append(project.id)
        for i in range(4):
            add_queued(session, f"https://x.com/nb-{city.lower()}-{i}", f"Op {city} {city} campus")

    batch = enrich.run_many(
        session,
        ids,
        fetcher=FakeFetcher(),
        extractor=FakeLLM(),
        skip_search=True,
        skip_archive=True,
        max_articles=2,
        target_fields=None,
    )
    assert batch.articles_read <= 2
    assert batch.budget_exhausted, "three projects never ran; the report must say so"
    assert len(batch.reports) < len(ids)


def test_a_project_stops_at_the_target_leaving_budget_for_the_next(session):
    """Taking a project from 9 to 10 costs the same call as another from 6 to 7."""
    project = add_project(
        session,
        city="Hillsboro",
        customer="A Tenant",
        mw_planned=230.0,
        mw_built=1.0,
        investment_usd=1,
        phase="construction",
        first_announced=dt.date(2024, 3, 4),
        expected_online=dt.date(2027, 1, 1),
    )
    add_queued(session, "https://x.com/stack-hillsboro-t", "STACK Hillsboro campus")

    # name, company, customer, city, state, mw_planned, mw_built, investment_usd,
    # phase, first_announced, expected_online = 11 filled already.
    batch = enrich.run_many(
        session,
        [project.id],
        fetcher=FakeFetcher(),
        extractor=FakeLLM(),
        skip_search=True,
        skip_archive=True,
        target_fields=9,
    )
    assert batch.articles_read == 0, "already past the target; must not spend"
    assert "target" in batch.reports[0].stopped_because


def test_select_prefers_projects_closest_to_the_target(session):
    # name, company, city, state, phase, mw_planned, investment_usd,
    # first_announced = 8 of 12, so one field short of the target.
    near = add_project(
        session,
        city="Reno",
        company="Near Co",
        mw_planned=10.0,
        investment_usd=1,
        phase="construction",
        first_announced=dt.date(2024, 1, 1),
    )
    far = add_project(session, city="Mesa", company="Far Co")  # 5 of 12

    chosen = enrich.select_projects(session, 2, target=9)
    assert chosen[0] == near.id, "the project needing one more field comes first"
    assert far.id in chosen


def test_the_pipeline_pass_takes_campuses_the_forward_views_cannot_place(session):
    """On 10-26, 111 of 258 campuses under construction and 135 of 169 in permitting
    had no online date: invisible to the supply chart and the delay flags."""
    big = add_project(
        session, city="Abilene", company="Big Co", phase="construction", mw_planned=1200.0
    )
    small = add_project(
        session, city="Reno", company="Small Co", phase="permitting", mw_planned=20.0
    )
    unsized = add_project(
        session,
        city="Mesa",
        company="Unsized Co",
        phase="construction",
        expected_online=dt.date(2027, 1, 1),
    )
    placed = add_project(
        session,
        city="Plano",
        company="Placed Co",
        phase="construction",
        mw_planned=300.0,
        expected_online=dt.date(2027, 1, 1),
    )
    running = add_project(
        session, city="Quincy", company="Running Co", phase="operational", mw_planned=90.0
    )
    announced = add_project(
        session, city="Tulsa", company="Early Co", phase="announced", mw_planned=500.0
    )

    chosen = enrich.select_pipeline(session, 10)
    assert chosen == [big.id, small.id, unsized.id], "largest first, size unknown last"
    for left_out in (placed, running, announced):
        assert left_out.id not in chosen
    assert enrich.select_pipeline(session, 1) == [big.id]


def test_select_skips_projects_already_at_the_target(session):
    done = add_project(
        session,
        city="Reno",
        company="Done Co",
        customer="T",
        mw_planned=1.0,
        mw_built=1.0,
        investment_usd=1,
        phase="construction",
        first_announced=dt.date(2024, 1, 1),
        expected_online=dt.date(2027, 1, 1),
        blocker="x",
    )
    todo = add_project(session, city="Mesa", company="Todo Co")

    chosen = enrich.select_projects(session, 10, target=9)
    assert done.id not in chosen, "nothing to gain, so it must not be selected"
    assert todo.id in chosen


def test_select_passes_over_a_row_with_nothing_left_to_ask(session):
    """Closest-first is stable, so the same rows one field short came back every
    round and were re-harvested for the same nothing, although the agent pass had
    already stopped asking about their fields."""
    from tracker import attempts
    from tracker.gapfill import FILLABLE_FIELDS

    stuck = add_project(session, city="Reno", company="Stuck Co", mw_planned=500.0)
    empty = sorted(f for f in FILLABLE_FIELDS if getattr(stuck, f, None) is None)
    for _ in range(attempts.DEFAULT_MAX_ATTEMPTS):
        attempts.record(stuck, empty)
    other = add_project(session, city="Mesa", company="Other Co", mw_planned=10.0)

    assert enrich.select_projects(session, 1, target=12) == [other.id]
    assert stuck.id in enrich.select_projects(session, 5, target=12, max_attempts=0), (
        "0 asks every time, and must select it too"
    )

    add_source(
        session, stuck.id, "https://example.test/old-news", published_at=dt.datetime(2025, 6, 1)
    )
    session.refresh(stuck)
    assert stuck.id not in enrich.select_projects(session, 5, target=12), (
        "an article published before the search gave up is not a reason to search again"
    )

    add_source(session, stuck.id, "https://example.test/new-evidence", published_at=utcnow())
    session.refresh(stuck)
    assert stuck.id not in enrich.select_projects(session, 5, target=12), (
        "nor is a new one, until the wait since the last look is over"
    )
    last_look = str(utcnow().date() - dt.timedelta(days=attempts.WAIT_DAYS))
    stuck.notes = stuck.notes.replace(str(utcnow().date()), last_look)
    assert stuck.id in enrich.select_projects(session, 5, target=12), (
        "then a new citation reopens the row, exactly as it reopens its fields"
    )


def _looked_for(project, field: str, times: int, days_ago: int) -> None:
    day = utcnow().date() - dt.timedelta(days=days_ago)
    project.notes = (
        f"{day} agent found nothing for `{field}`: attempt {times}, 0 citation(s) at the time"
    )


def test_a_row_owed_no_look_is_passed_over_when_it_has_nothing_new_to_search(session):
    """The agent's run failed, so no look was recorded and the row came back the next
    night, with every query answered off the disk: 153 row passes that found nothing. A
    row owed one of its two looks goes through whatever it would search for."""
    over = _full_but_blocker(session, company="Over Co", city="Ames", investment_usd=None)
    _looked_for(over, "investment_usd", 2, days_ago=40)
    owed = _full_but_blocker(session, company="Owed Co", city="Mesa", investment_usd=None)
    _looked_for(owed, "investment_usd", 1, days_ago=1)
    built = add_project(
        session, city="Reno", company="Built Co", phase="construction", mw_planned=900.0
    )
    _looked_for(built, "expected_online", 2, days_ago=40)
    for row in (over, built):
        add_source(session, row.id, f"https://example.test/{row.id}", published_at=utcnow())
        session.refresh(row)

    def t2(searchable):
        return set(
            enrich.select_projects(session, None, target=12, toward_t2=True, searchable=searchable)
        ) & {over.id, owed.id}

    assert t2(None) == t2(lambda project: True) == {over.id, owed.id}
    assert t2(lambda project: False) == {owed.id}
    assert enrich.select_pipeline(session, None, searchable=lambda project: True) == [built.id]
    assert enrich.select_pipeline(session, None, searchable=lambda project: False) == []
    assert over.id in enrich.select_projects(
        session, None, target=12, max_attempts=0, searchable=lambda project: False
    ), "0 asks every time"


def test_only_queries_the_weeks_cache_cannot_answer_count_as_new(session, tmp_path, monkeypatch):
    """Known before a pass starts, unlike what the agent will search for."""
    from tracker.config import Settings
    from tracker.ingest import search

    project = add_project(session, city="Reno", company="Op Reno", phase="construction")
    settings = Settings(serper_api_key="k", search_cache_days=7)
    monkeypatch.setattr("tracker.config.cache_dir", lambda name: tmp_path)
    sent = FakeSearch([])
    sent.NAME = search.SerperProvider.NAME

    def new(**kwargs):
        return enrich.new_queries(project, max_attempts=2, settings=settings, **kwargs)

    both = new(want_fields=enrich.PIPELINE_FIELDS)
    assert both == 5, "the row itself, and two for each of the two fields"
    first = enrich.search_queries(project, enrich.for_project(project))[0]
    search.cached(sent, settings).search(first, limit=settings.search_results_per_query)
    assert new(want_fields=enrich.PIPELINE_FIELDS) == both - 1
    _looked_for(project, "expected_online", 2, days_ago=1)
    assert new(want_fields=enrich.PIPELINE_FIELDS) == both - 3, "a waiting field sends none"

    assert enrich.new_queries(project, max_attempts=2, settings=Settings()) is None, (
        "no backend configured: nothing can say, and the row is not held back for it"
    )


def test_a_pass_that_needs_searches_stops_when_none_can_be_sent(session, monkeypatch):
    """On 11-05 the cap was reached twenty minutes into a pass, which went on for half an
    hour and ¥2.8. Rows a person named are worked with the harvesters that are left."""
    from tracker.ingest import search

    ids = [add_project(session, city=c, company=f"Op {c}").id for c in ("Reno", "Mesa", "Ames")]
    answers = iter(["", "", "the night's 1,700 web searches are spent"])
    monkeypatch.setattr(search, "out_of_searches", lambda settings=None: next(answers))
    ran = {"extractor": FakeLLM(), "fetcher": FakeFetcher(), "skip_archive": True}

    batch = enrich.run_many(session, ids, needs_search=True, skip_search=True, **ran)

    assert [r.project_id for r in batch.reports] == ids[:2]
    assert batch.unsearched == "the night's 1,700 web searches are spent"

    monkeypatch.setattr(search, "out_of_searches", lambda settings=None: "spent")
    named = enrich.run_many(session, ids, skip_search=True, **ran)
    assert len(named.reports) == 3 and not named.unsearched


def test_no_archive_is_swept_for_a_pass_that_cannot_start(session, monkeypatch):
    from tracker.ingest import search

    monkeypatch.setattr(search, "out_of_searches", lambda settings=None: "spent")
    monkeypatch.setattr(enrich, "sweep_archives", lambda *a, **k: pytest.fail("swept for nothing"))
    ids = [add_project(session, city="Reno").id]
    assert enrich.run_many(session, ids, needs_search=True, target_fields=None).reports == []


def test_select_breaks_ties_toward_larger_projects(session):
    small = add_project(session, city="Reno", company="Small Co", mw_planned=20.0)
    big = add_project(session, city="Mesa", company="Big Co", mw_planned=1000.0)
    chosen = enrich.select_projects(session, 2, target=9)
    assert chosen.index(big.id) < chosen.index(small.id)


def test_select_with_no_limit_returns_every_project_below_target(session):
    """The `--all` case: no cap, same ordering, finished projects still excluded.

    The ordering is not decoration even when everything is selected — the run
    shares one budget, so whoever sorts first gets the articles before it runs
    dry, and closest-first is what converts the most projects.
    """
    ids = [add_project(session, city=c, company=f"Op {c}").id for c in ("Reno", "Mesa", "Ames")]
    done = add_project(
        session,
        city="Provo",
        company="Done Co",
        customer="T",
        mw_planned=1.0,
        mw_built=1.0,
        investment_usd=1,
        phase="construction",
        first_announced=dt.date(2024, 1, 1),
        expected_online=dt.date(2027, 1, 1),
        blocker="x",
    )

    chosen = enrich.select_projects(session, None, target=9)
    assert set(chosen) == set(ids), "everything below the target, nothing above it"
    assert done.id not in chosen
    assert chosen == enrich.select_projects(session, 10, target=9), (
        "None must mean 'no cap', not a different ordering"
    )


def test_the_batch_report_counts_projects_over_the_bar(session):
    ids = [add_project(session, city=c, company=f"Op {c}").id for c in ("Reno", "Mesa")]
    batch = enrich.run_many(
        session,
        ids,
        fetcher=FakeFetcher(),
        extractor=FakeLLM(),
        skip_search=True,
        skip_archive=True,
    )
    assert len(batch.reports) == 2
    assert batch.reached_before(9) == 0
    assert batch.reached(9) >= 0


def test_the_budget_is_divided_fairly_not_first_come_first_served(session):
    """Measured failure: a flat per-round cap let five projects eat a 120 budget.

    Twenty-five selected projects never ran at all. The run is judged on how many
    projects clear the target, so every one selected has to get a turn.
    """
    ids = []
    for city in ("Reno", "Mesa", "Plano", "Ames"):
        project = add_project(session, city=city, company=f"Op {city}")
        ids.append(project.id)
        for i in range(10):
            add_queued(session, f"https://x.com/op-{city.lower()}-{i}", f"Op {city} {city} campus")

    batch = enrich.run_many(
        session,
        ids,
        fetcher=FakeFetcher(),
        extractor=FakeLLM(),
        skip_search=True,
        skip_archive=True,
        max_articles=8,
        max_articles_per_round=25,
        target_fields=None,
    )
    assert len(batch.reports) == 4, "every selected project must get a turn"
    assert all(r.articles_read <= 2 for r in batch.reports), (
        f"one project took more than its share: {[r.articles_read for r in batch.reports]}"
    )


def _endless_harvest(session, monkeypatch, ids, *, starved=frozenset()):
    """Every round finds 40 unread URLs and every read fills one more field, so the
    round loop keeps going — the shape a real `--all` run has and the fakes above
    do not: their one article fills everything in round 1 and the loop stops.

    Projects in `starved` find nothing in the queue."""
    import itertools

    counter = itertools.count()
    current = {"pid": None}
    read_by: dict[int, int] = {}

    def fake_queue(session, project_id):
        current["pid"] = project_id
        if project_id in starved:
            return enrich.Harvest("queue", [])
        return enrich.Harvest("queue", [f"https://x.test/{next(counter)}" for _ in range(40)])

    def fake_crawl(session, urls, **_kw):
        pid = current["pid"]
        read_by[pid] = read_by.get(pid, 0) + len(urls)
        project = session.get(Project, pid)
        for name in ("mw_planned", "mw_built", "investment_usd", "customer"):
            if getattr(project, name) is None:
                setattr(project, name, "x" if name == "customer" else 1)
                break
        else:
            project.expected_online = dt.date(2027, 1, 1) + dt.timedelta(days=len(read_by))
        session.flush()
        from tracker.ingest.records import IngestReport

        return IngestReport()

    from tracker.ingest import crawl

    monkeypatch.setattr(enrich, "harvest_queue", fake_queue)
    monkeypatch.setattr(enrich, "harvest_retry", lambda s, pid: enrich.Harvest("retry", []))
    monkeypatch.setattr(enrich, "harvest_refresh", lambda s, pid: enrich.Harvest("refresh", []))
    monkeypatch.setattr(crawl, "run", fake_crawl)
    return read_by


def test_the_budget_is_a_ceiling_across_rounds_not_only_between_projects(session, monkeypatch):
    """Measured: `--budget 120` over ten projects read 144 articles and reached two
    of them. The per-project share was applied per ROUND, and the budget was only
    checked between projects, so the first project read its share six times over."""
    ids = [
        add_project(session, city=c, company=f"Op {c}").id
        for c in (
            "Reno",
            "Mesa",
            "Plano",
            "Ames",
            "Provo",
            "Boise",
            "Waco",
            "Tyler",
            "Erie",
            "Utica",
        )
    ]
    read_by = _endless_harvest(session, monkeypatch, ids)

    batch = enrich.run_many(
        session,
        ids,
        max_articles=120,
        max_articles_per_round=25,
        target_fields=None,
        skip_archive=True,
        skip_search=True,
        skip_settle=True,
    )

    assert batch.articles_read <= 120, f"read {batch.articles_read} on a budget of 120"
    assert len(batch.reports) == 10, f"only {len(batch.reports)} of 10 projects got a turn"
    assert max(read_by.values()) <= 13, f"one project took more than a fair share: {read_by}"


def test_a_share_a_project_leaves_unspent_goes_to_the_next(session, monkeypatch):
    """Dividing up front would strand what an early finisher did not use."""
    finished = add_project(session, city="Reno", company="Op Reno")
    hungry = add_project(session, city="Mesa", company="Op Mesa")
    read_by = _endless_harvest(
        session, monkeypatch, [finished.id, hungry.id], starved={finished.id}
    )

    enrich.run_many(
        session,
        [finished.id, hungry.id],
        max_articles=40,
        max_articles_per_round=10,
        target_fields=None,
        skip_archive=True,
        skip_search=True,
        skip_settle=True,
    )
    assert read_by.get(hungry.id) == 40


def test_a_query_is_sent_once_per_run_however_many_rounds_ask_it(session, monkeypatch):
    """Measured: four rounds on one project sent 22 queries, 14 of them distinct.
    Each is an API call against a daily quota, and the anchor query alone was being
    re-sent every round. What an earlier round found is still offered to the next."""
    project = add_project(session)
    _endless_harvest(session, monkeypatch, [project.id])

    class Recording(FakeSearch):
        def search(self, query, *, limit=10):
            super().search(query, limit=limit)
            return []

    provider = Recording([])
    report = enrich.run(
        session,
        project.id,
        search_provider=provider,
        skip_archive=True,
        skip_settle=True,
        max_rounds=4,
    )
    assert len(report.rounds) >= 3, "the loop has to run for the test to mean anything"
    assert len(provider.queries) == len(set(provider.queries)), (
        f"re-sent {len(provider.queries) - len(set(provider.queries))} identical queries"
    )


def test_hits_a_round_could_not_read_are_offered_again_without_a_second_query(session, monkeypatch):
    project = add_project(session)
    _endless_harvest(session, monkeypatch, [project.id], starved={project.id})
    provider = FakeSearch([f"https://news.test/hillsboro-{i}" for i in range(8)])
    report = enrich.run(
        session,
        project.id,
        search_provider=provider,
        skip_archive=True,
        skip_settle=True,
        max_rounds=3,
        max_articles=5,
    )
    assert report.rounds[0].articles_read == 5
    assert report.rounds[1].articles_read >= 1, "the unread hits from round 1 were lost"
    assert len(provider.queries) == len(set(provider.queries))


# --- the target must not silently refuse to work ----------------------------


def test_a_project_past_the_target_reports_that_it_did_nothing(session):
    """The old message read as an accomplishment.

    `enrich 10` on a row holding 10 of 12 fields printed "reached the 9-field
    target" without harvesting, searching or extracting anything — and had
    already fetched all 22 archive sitemaps to get there.
    """
    project = add_project(
        session,
        mw_planned=230.0,
        mw_built=100.0,
        investment_usd=1,
        expected_online=dt.date(2027, 1, 1),
        first_announced=dt.date(2024, 3, 4),
        customer="Someone",
        county="Washington",
        phase="construction",
    )
    report = run(session, project.id, target_fields=9)

    assert report.rounds == [], "no round may run once the target is already met"
    assert "nothing harvested" in report.stopped_because
    assert "--target" in report.stopped_because, "must say how to override it"


def test_no_target_means_the_harvesters_actually_run(session):
    """Naming a project is an instruction to work on it, not a suggestion."""
    project = add_project(session, mw_planned=230.0, investment_usd=1)
    add_queued(session, "https://x.com/stack-hillsboro-target", "STACK Hillsboro campus")

    report = run(session, project.id, target_fields=None)
    assert report.rounds, "with no target the loop must reach its harvesters"


def test_will_harvest_mirrors_the_loops_own_break_conditions(session):
    project = add_project(session)
    assert enrich.will_harvest(project, None) is True
    assert enrich.will_harvest(project, 1) is False, "already past a target of 1"
    assert enrich.will_harvest(project, 12) is True


def test_the_archive_is_not_swept_for_projects_that_will_not_harvest(session, monkeypatch):
    """The sweep is ~30 requests over 22 sitemaps. It used to run before anything
    asked whether any project needed it."""
    swept: list[bool] = []

    def spy(settings, fetcher=None):
        swept.append(True)
        return enrich.ArchiveSweep(candidates=[])

    monkeypatch.setattr(enrich, "sweep_archives", spy)
    project = add_project(
        session,
        mw_planned=230.0,
        mw_built=100.0,
        investment_usd=1,
        expected_online=dt.date(2027, 1, 1),
        first_announced=dt.date(2024, 3, 4),
        customer="Someone",
        county="Washington",
        phase="construction",
    )

    batch = enrich.run_many(
        session,
        [project.id],
        target_fields=9,
        fetcher=FakeFetcher(),
        extractor=FakeLLM(),
        skip_archive=False,
    )
    assert swept == [], "nothing needed the archive, so it must not be fetched"
    assert batch.sweep_note and "not swept" in batch.sweep_note


def test_the_archive_is_still_swept_when_a_project_needs_it(session, monkeypatch):
    swept: list[bool] = []

    def spy(settings, fetcher=None):
        swept.append(True)
        return enrich.ArchiveSweep(candidates=[])

    monkeypatch.setattr(enrich, "sweep_archives", spy)
    project = add_project(session)

    enrich.run_many(
        session,
        [project.id],
        target_fields=None,
        fetcher=FakeFetcher(),
        extractor=FakeLLM(),
        skip_archive=False,
    )
    assert swept == [True]


def test_a_zero_budget_does_not_sweep_the_archives(session, monkeypatch):
    """`enrich --budget 0` and `sync --enrich-budget 0` read nothing: the loop spends
    the whole budget before its first project. The sweep ran before that check, so
    a run that could not read a single article still fetched every sitemap first."""
    swept: list[bool] = []

    def spy(settings, fetcher=None):
        swept.append(True)
        return enrich.ArchiveSweep(candidates=[])

    monkeypatch.setattr(enrich, "sweep_archives", spy)
    project = add_project(session)

    batch = enrich.run_many(
        session,
        [project.id],
        target_fields=None,
        max_articles=0,
        fetcher=FakeFetcher(),
        extractor=FakeLLM(),
        skip_archive=False,
    )
    assert swept == [], "a budget of nothing must not fetch the archives"
    assert batch.sweep_note and "not swept" in batch.sweep_note
    assert batch.budget_exhausted and not batch.reports


# --- the settle step: what the harvest disagreed about ----------------------


class SettleLLM:
    """The judgement tier, answering from a queue. Records what it was asked."""

    def __init__(self, *replies: str) -> None:
        self._replies = list(replies)
        self.calls = 0

    def complete(self, *, system, user, max_tokens=None):
        self.calls += 1
        return LLMReply(text=self._replies.pop(0) if self._replies else "{}", finish_reason="stop")


def _contested(session):
    """A project whose two citations quote different capacities."""
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.upsert import upsert_record

    def cite(url, source_type, mw, when):
        return SourceRecord(
            url=url,
            source_type=source_type,
            excerpt="e",
            claims={"mw_planned": mw},
            quotes={"mw_planned": f"the campus will draw {mw} megawatts"},
            fetched_at=when,
        )

    result = upsert_record(
        session,
        IngestRecord(
            project={
                "company": "STACK Infrastructure",
                "name": "Hillsboro",
                "city": "Hillsboro",
                "state": "OR",
            },
            sources=[
                cite("https://a.test/x", "company_filing", 230.0, NOW),
                cite("https://b.test/y", "government_doc", 90.0, NOW + dt.timedelta(days=1)),
            ],
        ),
    )
    session.flush()
    return session.get(Project, result.project_id)


def _key_for(project, field, value):
    """The option key carrying `value`, so a test never hardcodes the sort order."""
    from tracker import conflicts

    dispute = next(d for d in conflicts.disputes(project) if d.field == field)
    return next(o.key for o in dispute.options if o.value == value)


def test_the_settle_step_decides_what_the_harvest_put_in_dispute(session):
    """Adding sources is what CREATES contested fields, so this is where the
    question arises and the cheapest moment to ask it.

    The stored 90 MW is the later-CRAWLED figure winning a tie on two weight-3
    sources — the exact failure the solver exists for.
    """
    project = _contested(session)
    assert project.mw_planned == 90.0

    settle = SettleLLM(
        json.dumps(
            {
                "pick": _key_for(project, "mw_planned", 230.0),
                "confidence": 0.9,
                "reason": "the filing states the buildout",
            }
        ),
        json.dumps({"stands": True, "reason": "nothing rivals it"}),
    )
    report = run(session, project.id, settle_extractor=settle, target_fields=0)

    assert report.settle_calls == 2
    assert any("mw_planned" in line for line in report.settled)
    assert project.mw_planned == 230.0


def test_skip_settle_asks_nothing(session):
    project = _contested(session)
    settle = SettleLLM()
    report = run(session, project.id, settle_extractor=settle, skip_settle=True, target_fields=0)

    assert settle.calls == 0
    assert report.settled == [] and report.settle_calls == 0


def test_a_refusal_is_reported_and_writes_nothing(session):
    """A field two publishers genuinely disagree about is a finding, not a silence."""
    project = _contested(session)
    settle = SettleLLM(json.dumps({"pick": "r", "confidence": 0.9, "reason": "different scopes"}))
    report = run(session, project.id, settle_extractor=settle, target_fields=0)

    assert report.settled == []
    assert any("different scopes" in line for line in report.refused)
    assert project.mw_planned == 90.0


def test_a_settled_field_is_never_asked_about_twice(session):
    """And it needs no bookkeeping to achieve that.

    Applying an answer marks the losing claims `superseded`, which demotes them out
    of `confirmed` — and a dispute requires two QUOTE-BACKED claims. So the field
    stops being contested and the next run simply does not see it.
    """
    project = _contested(session)
    first = run(
        session,
        project.id,
        settle_extractor=SettleLLM(
            json.dumps(
                {
                    "pick": _key_for(project, "mw_planned", 230.0),
                    "confidence": 0.9,
                    "reason": "the filing",
                }
            ),
            json.dumps({"stands": True, "reason": "stands"}),
        ),
        target_fields=0,
    )
    assert first.settle_calls == 2

    again = SettleLLM()
    second = run(session, project.id, settle_extractor=again, target_fields=0)
    assert again.calls == 0
    assert second.settled == []


def test_a_settled_field_outlives_a_later_rollback_in_the_same_session(session):
    """What `sync` does next, in the same session: the agent pass, which rolls back
    on its first error. Settle decisions that were paid for and only flushed went
    with it — measured on a copy of production, 36 superseded marks became 39 and
    then 36 again."""
    project = _contested(session)
    session.commit()
    settle = SettleLLM(
        json.dumps(
            {
                "pick": _key_for(project, "mw_planned", 230.0),
                "confidence": 0.9,
                "reason": "the filing",
            }
        ),
        json.dumps({"stands": True, "reason": "stands"}),
    )
    report = run(session, project.id, settle_extractor=settle, target_fields=0)
    assert any("mw_planned" in line for line in report.settled)

    session.rollback()  # an agent-pass error, as `_gapfill_batch` handles one

    loser = session.scalar(select(Source).where(Source.url == "https://b.test/y"))
    assert json.loads(loser.unconfirmed_reasons or "{}").get("mw_planned") == "superseded"
    assert session.get(Project, project.id).mw_planned == 230.0


def _another_writer_can_write(db_path) -> bool:
    import sqlite3

    other = sqlite3.connect(db_path, timeout=0)
    try:
        other.execute("BEGIN IMMEDIATE")
        other.execute("ROLLBACK")
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        other.close()


def test_the_next_settle_call_does_not_wait_on_the_last_ones_write(session, db_path):
    """Two contested fields, so the second is put to the model after the first was
    applied. That call used to run with the first answer's writes still open."""
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.upsert import upsert_record

    def cite(url, source_type, mw, usd, when):
        return SourceRecord(
            url=url,
            source_type=source_type,
            excerpt="e",
            claims={"mw_planned": mw, "investment_usd": usd},
            quotes={
                "mw_planned": f"the campus will draw {mw} megawatts",
                "investment_usd": f"an investment of {usd} dollars",
            },
            fetched_at=when,
        )

    result = upsert_record(
        session,
        IngestRecord(
            project={
                "company": "STACK Infrastructure",
                "name": "H",
                "city": "Hillsboro",
                "state": "OR",
            },
            sources=[
                cite("https://a.test/x", "company_filing", 230.0, 1_200_000_000, NOW),
                cite(
                    "https://b.test/y",
                    "government_doc",
                    90.0,
                    400_000_000,
                    NOW + dt.timedelta(days=1),
                ),
            ],
        ),
    )
    session.commit()
    project = session.get(Project, result.project_id)

    free: list[bool] = []

    class Probing(SettleLLM):
        def complete(self, **kwargs):
            free.append(_another_writer_can_write(db_path))
            return super().complete(**kwargs)

    picks = []
    for field, value in (("investment_usd", 1_200_000_000), ("mw_planned", 230.0)):
        picks += [
            json.dumps({"pick": _key_for(project, field, value), "confidence": 0.9, "reason": "r"}),
            json.dumps({"stands": True, "reason": "stands"}),
        ]
    report = run(session, project.id, settle_extractor=Probing(*picks), target_fields=0)

    assert len(report.settled) == 2
    assert free and all(free), f"a settle call ran while the last answer held the lock: {free}"


def test_the_census_derivation_is_committed_before_anything_is_searched(session, tmp_path, db_path):
    """Derivation writes; searching is a network call. Held open across it, the
    derivation's writes locked every other writer out for the length of the query."""
    import zipfile

    from tests.test_geo import COUNTY_ROWS, GAZ_ROWS
    from tracker.ingest import geo

    root = tmp_path / "census"
    root.mkdir()
    (root / geo.COUNTY_FILE).write_text(COUNTY_ROWS, encoding="utf-8")
    with zipfile.ZipFile(root / geo.GAZETTEER_FILE, "w") as archive:
        archive.writestr("2024_Gaz_place_national.txt", GAZ_ROWS)
    target = add_project(session, city="Memphis", state="TN", company="xAI", name="Colossus")
    session.commit()

    free: list[bool] = []

    class ProbingSearch(FakeSearch):
        def search(self, query, *, limit=10):
            free.append(_another_writer_can_write(db_path))
            return []

    report = run(
        session,
        target.id,
        census_dir=root,
        skip_search=False,
        search_provider=ProbingSearch([]),
        skip_settle=True,
    )
    assert "county" in report.derived
    assert free and all(free), "the derivation's writes held the lock through a search"


def test_a_dry_run_asks_but_never_writes(session):
    project = _contested(session)
    settle = SettleLLM(
        json.dumps(
            {
                "pick": _key_for(project, "mw_planned", 230.0),
                "confidence": 0.9,
                "reason": "the filing",
            }
        ),
        json.dumps({"stands": True, "reason": "stands"}),
    )
    report = run(session, project.id, settle_extractor=settle, dry_run=True, target_fields=0)

    assert any("mw_planned" in line for line in report.settled)
    assert project.mw_planned == 90.0


# --- what the agent pass is allowed to cost -----------------------------------
#
# Three separate savings, all of which work by not asking: the pass only sees rows
# the harvest reached, it asks about the fields the caller named, and it stops
# between rows rather than in the middle of one.


class CountingGapfill:
    """Stands in for `gapfill.fill`, recording what it was asked and charging for it."""

    def __init__(self, *, tokens=77_000, verdict="nothing"):
        self.calls: list[tuple[int, list[str] | None]] = []
        self.tokens = tokens
        self.verdict = verdict

    def __call__(self, session, project, *, extractor, gaps=None, **kwargs):
        from tracker.gapfill import Filled

        self.calls.append((project.id, list(gaps) if gaps is not None else None))
        if gaps is not None and not gaps:
            return Filled(verdict="nothing", note="nothing asked")
        return Filled(
            verdict=self.verdict,
            note="nobody published it",
            missed=tuple(sorted(gaps or ())),
            prompt_tokens=self.tokens,
        )


def _agent_ready(monkeypatch, fake):
    """Point `_gapfill_batch` at a fake model and a fake filler."""
    from tracker import gapfill
    from tracker.cli import enrich as cli_enrich

    # The pass runs a row in two steps -- the agent run (`investigate`, which may be
    # off the main thread) and storing what it found (`conclude`) -- so a fake
    # `fill` stands in for both: the run hands back its question, and concluding
    # asks the fake with the fields that question named.
    monkeypatch.setattr(gapfill, "investigate", lambda asked, **kw: asked)
    monkeypatch.setattr(
        gapfill,
        "conclude",
        lambda session, project, asked, result: fake(
            session, project, extractor=None, gaps=list(asked.wanted)
        ),
    )
    monkeypatch.setattr(cli_enrich, "get_settings", lambda: object())
    monkeypatch.setattr("tracker.llm.agent_extractor", lambda settings: object())
    return cli_enrich


def test_the_agent_pass_only_sees_rows_the_harvest_reached(session, monkeypatch):
    """The measured waste this whole change started from.

    `run_many` stops when the article budget runs out and leaves the rest of the
    list untouched, but the agent pass was handed every id that had been SELECTED.
    On the shape that prompted it — `--all` over 403 rows at `--budget 200` — that
    billed ~77,000 tokens each for roughly 350 rows the harvest never opened.
    """
    reached = add_project(session, city="Reno", company="Op Reno")
    skipped = add_project(session, city="Mesa", company="Op Mesa")
    fake = CountingGapfill()
    cli_enrich = _agent_ready(monkeypatch, fake)

    # What the CLI now passes: the ids `run_many` actually reported on.
    cli_enrich._gapfill_batch(session, [reached.id], max_attempts=0)

    assert [pid for pid, _ in fake.calls] == [reached.id]
    assert skipped.id not in [pid for pid, _ in fake.calls], (
        "a row the budget never reached must not be billed the expensive rung"
    )


def test_the_agent_is_asked_only_about_the_fields_requested(session, monkeypatch):
    """`gapfill.fill(gaps=...)` existed, was documented and tested, and no caller
    ever passed it — so every run asked about all eight fillable fields."""
    project = add_project(session, mw_planned=None, mw_built=None, customer=None)
    fake = CountingGapfill()
    cli_enrich = _agent_ready(monkeypatch, fake)

    cli_enrich._gapfill_batch(
        session, [project.id], only_fields=("mw_planned", "mw_built"), max_attempts=0
    )

    assert fake.calls, "the row should have been asked about"
    _pid, asked = fake.calls[0]
    assert asked == ["mw_built", "mw_planned"], f"asked about {asked}"
    assert "customer" not in (asked or []), "a field nobody asked for costs money"


def test_a_field_already_looked_for_is_not_asked_about_again(session, monkeypatch):
    """The attempt cap. Two fruitless askings and the field is left alone."""
    from tracker import attempts

    project = add_project(session, mw_built=None)
    attempts.record(project, ["mw_built"])
    attempts.record(project, ["mw_built"])
    session.flush()

    fake = CountingGapfill()
    cli_enrich = _agent_ready(monkeypatch, fake)
    cli_enrich._gapfill_batch(session, [project.id], only_fields=("mw_built",), max_attempts=2)

    assert fake.calls == [], "a row with nothing left to ask must cost nothing at all"


def test_a_fruitless_run_is_recorded_so_the_next_one_skips_it(session, monkeypatch):
    from tracker import attempts

    project = add_project(session, mw_built=None)
    fake = CountingGapfill(verdict="nothing")
    cli_enrich = _agent_ready(monkeypatch, fake)

    cli_enrich._gapfill_batch(session, [project.id], only_fields=("mw_built",), max_attempts=2)

    assert "found nothing for `mw_built`" in (session.get(Project, project.id).notes or "")
    assert attempts.attempts(session.get(Project, project.id))["mw_built"].attempts == 1


def test_the_token_budget_stops_between_rows_and_never_inside_one(session, monkeypatch):
    """A cap that aborted mid-run would spend the tokens and store nothing, which
    is the waste it exists to prevent rather than a way to prevent it."""
    ids = []
    for city in ("Reno", "Mesa", "Plano", "Ames"):
        ids.append(add_project(session, city=city, company=f"Op {city}", mw_built=None).id)

    fake = CountingGapfill(tokens=50_000)
    cli_enrich = _agent_ready(monkeypatch, fake)
    cli_enrich._gapfill_batch(
        session, ids, only_fields=("mw_built",), token_budget=120_000, max_attempts=0
    )

    # Two rows at 50k fit; a third would exceed 120k, so it is never started.
    assert len(fake.calls) == 2, f"{len(fake.calls)} row(s) were charged for"


def test_the_agent_pass_stops_when_no_search_can_be_sent(session, monkeypatch, capsys):
    """An agent whose searches are refused never looked: its answer is thrown away, and
    the money with it. ¥1.6 to ¥2.0 a night on 11-05 and 11-09."""
    from tracker.ingest import search

    ids = [add_project(session, city=c, company=f"Op {c}").id for c in ("Reno", "Mesa", "Ames")]
    fake = CountingGapfill()
    cli_enrich = _agent_ready(monkeypatch, fake)
    monkeypatch.setattr(
        search, "out_of_searches", lambda settings=None: "spent" if fake.calls else ""
    )

    cli_enrich._gapfill_batch(session, ids, max_attempts=0)

    assert [pid for pid, _ in fake.calls] == ids[:1]
    said = " ".join(capsys.readouterr().out.split())
    assert "stopped: spent — 2 row(s) not reached" in said and "token budget" not in said


def test_a_budget_too_small_for_one_row_attempts_nothing(session, monkeypatch):
    """Better to say so than to spend 77,000 tokens proving the budget was wrong."""
    project = add_project(session, mw_built=None)
    fake = CountingGapfill()
    cli_enrich = _agent_ready(monkeypatch, fake)

    cli_enrich._gapfill_batch(
        session, [project.id], only_fields=("mw_built",), token_budget=1_000, max_attempts=0
    )
    assert fake.calls == []


def test_search_skips_a_field_already_looked_for(session):
    """The saving one rung earlier: each query is an API call and every hit is a read."""
    project = add_project(session, mw_built=None, customer=None)
    gaps = enrich.for_project(project)

    # Above MAX_QUERIES deliberately: at the default limit both lists are capped at
    # twelve and the saving is invisible, which would make this assert the cap
    # rather than the narrowing.
    everything = enrich.search_queries(project, gaps, limit=99)
    narrowed = enrich.search_queries(project, gaps, limit=99, skip={"mw_built", "customer"})

    assert len(narrowed) < len(everything)
    assert not any("energized operational" in q for q in narrowed), "mw_built still queried"
    assert not any("anchor customer" in q for q in narrowed), "customer still queried"


def test_a_field_answered_today_with_nothing_usable_is_not_searched_for_again_today(session):
    """The harvest runs before the agent, so without this the row's next pass of the night
    would pay for the same queries and their articles, and then ask the agent nothing."""
    from unittest import mock

    from tracker import attempts

    project = add_project(session, mw_built=None, phase="operational")
    attempts.note_unusable(project, ["mw_built"])
    session.commit()

    def queries() -> list[str]:
        provider = FakeSearch([])
        kwargs = {"skip_archive": True, "skip_settle": True, "max_attempts": 2}
        enrich.run(session, project.id, search_provider=provider, extractor=EmptyLLM(), **kwargs)
        return provider.queries

    assert not any("energized operational" in q for q in queries())
    tomorrow = utcnow() + dt.timedelta(days=1)
    with mock.patch("tracker.models.utcnow", lambda: tomorrow):
        assert any("energized operational" in q for q in queries())


# --- what a night no longer pays for ------------------------------------------------


class PromptLLM(FakeLLM):
    """The canned extraction, recording every prompt it was sent."""

    def __init__(self, payload: dict | None = None) -> None:
        super().__init__(payload)
        self.users: list[str] = []

    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMReply:
        self.users.append(user)
        return super().complete(system=system, user=user, max_tokens=max_tokens)


def test_a_page_unchanged_since_its_last_read_is_not_sent_to_the_model_again(session):
    """On 2026-09-29, 359 of the 420 articles enrich extracted came out of the local
    cache unchanged, re-read under the same prompt for the same answer. The refresh
    harvester still offers a row's own citations; one whose text hashes the same as
    its last good read is skipped for free, and does not use up the article budget."""
    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-u", "STACK Hillsboro campus")
    run(session, project.id)
    session.commit()

    again = PromptLLM()
    report = run(session, project.id, extractor=again, target_fields=None)
    assert again.calls == 0, "the only page on offer is the one already read, unchanged"
    assert report.articles_unchanged == 1
    assert report.articles_read == 0

    forced = PromptLLM()
    run(session, project.id, extractor=forced, target_fields=None, reread=True)
    assert forced.calls == 1, "--reread asks anyway"


def test_an_article_is_read_for_the_row_being_enriched_only(session):
    """A roundup page names many campuses and the model wrote all of them, most to
    be thrown away. The reply is the bill, so enrich asks for its own row alone."""
    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-f", "STACK Hillsboro campus")
    llm = PromptLLM()
    run(session, project.id, extractor=llm)
    assert "ONE project already in the database" in llm.users[0]
    assert "STACK Infrastructure Hillsboro Campus" in llm.users[0]

    other = add_project(session, city="Reno", company="Other Co")
    add_queued(session, "https://x.com/other-co-reno", "Other Co Reno campus")
    whole = PromptLLM({"projects": []})
    run(session, other.id, extractor=whole, focus=False)
    assert whole.users and "ONE project" not in whole.users[0]


def _full_but_blocker(session, **kwargs) -> Project:
    """11 of the 12 tracked fields: everything but `blocker`, which nothing can fill."""
    defaults = {
        "city": "Reno",
        "company": "Full Co",
        "county": "Washoe",
        "customer": "T",
        "mw_planned": 100.0,
        "mw_built": 50.0,
        "investment_usd": 1,
        "phase": "construction",
        "first_announced": dt.date(2024, 1, 1),
        "expected_online": dt.date(2027, 1, 1),
        "lat": 39.5,
        "lon": -119.8,
    }
    return add_project(session, **{**defaults, **kwargs})


def test_select_passes_over_a_row_whose_only_empty_field_the_agent_is_never_asked(session):
    """The check for "nothing left to ask" fired only when a fillable field was empty,
    so a row short of the twelve by `blocker` alone passed it every round. Twelve of
    the fifteen rows the loop chose on 2026-09-29 were that shape, each re-reading
    four articles a round for nothing."""
    full = _full_but_blocker(session)
    thin = add_project(session, city="Mesa", company="Thin Co")

    chosen = enrich.select_projects(session, 5, target=12)
    assert full.id not in chosen
    assert thin.id in chosen
    assert full.id in enrich.select_projects(session, 5, target=12, max_attempts=0), (
        "0 asks every time, and still takes it"
    )


def test_t2_selection_takes_rows_the_tier_fails_fewest_missing_first(session):
    """`--target 0` ranked the fullest rows first. The overnight loop measures rows
    below T2, whose `fields_present` does not demand `blocker` or `customer`."""
    only_customer = _full_but_blocker(session, company="Self Co", customer=None)
    one_short = _full_but_blocker(session, company="One Co", city="Ames", investment_usd=None)
    many_short = add_project(session, city="Mesa", company="Many Co")

    chosen = enrich.select_projects(session, None, target=12, toward_t2=True)
    assert only_customer.id not in chosen, "T2 does not ask for customer, so neither does this"
    assert chosen.index(one_short.id) < chosen.index(many_short.id)
    assert enrich.t2_gaps(one_short) == {"investment_usd"}


def test_a_later_pass_the_same_night_goes_on_to_rows_not_yet_asked(session):
    """A field gets two attempts, so a row the first pass asked about stays on the
    list; closest-first handed the same rows to a second pass to search the same
    pages again. Since 11-04 the loop's second enrich round passes them over."""
    from tracker import attempts

    asked = _full_but_blocker(session, company="Asked Co", city="Ames", investment_usd=None)
    attempts.record(asked, ["investment_usd"])
    built = add_project(
        session, city="Abilene", company="Built Co", phase="construction", mw_planned=900.0
    )
    attempts.record(built, ["expected_online"])
    waiting = add_project(session, city="Mesa", company="Waiting Co")
    unbuilt = add_project(
        session, city="Reno", company="Unbuilt Co", phase="permitting", mw_planned=20.0
    )
    today = utcnow().date()

    assert asked.id in enrich.select_projects(session, None, target=12, toward_t2=True)
    later = enrich.select_projects(session, None, target=12, toward_t2=True, skip_asked_since=today)
    assert asked.id not in later and waiting.id in later
    assert asked.id not in enrich.select_projects(session, 10, target=12, skip_asked_since=today)
    assert enrich.select_pipeline(session, 10, skip_asked_since=today) == [unbuilt.id]
    assert asked.id in enrich.select_projects(
        session, None, target=12, toward_t2=True, skip_asked_since=today + dt.timedelta(days=1)
    ), "asked yesterday is not asked tonight"


def test_a_refused_dispute_is_not_asked_again_on_the_same_claims(session):
    """A refusal writes nothing to the row, so nothing stopped the same question
    coming back every round. It is remembered against the claims it was shown."""
    from tracker import declines

    project = _contested(session)
    refuse = json.dumps({"pick": "r", "confidence": 0.9, "reason": "different scopes"})
    first = SettleLLM(refuse)
    run(session, project.id, settle_extractor=first, target_fields=0)
    assert first.calls == 1

    second = SettleLLM(refuse)
    report = run(session, project.id, settle_extractor=second, target_fields=0)
    assert second.calls == 0
    assert report.settle_held == 1

    # New evidence is a new question — from the next night (`declines.TONIGHT_HOURS`).
    import datetime as _dt

    from tracker.models import utcnow

    row = declines.load(session, "settle")[f"{project.id}:mw_planned"]
    row.fingerprint = "something-else"
    row.decided_at = utcnow() - _dt.timedelta(hours=declines.TONIGHT_HOURS + 1)
    session.commit()
    third = SettleLLM(refuse)
    run(session, project.id, settle_extractor=third, target_fields=0)
    assert third.calls == 1


def test_a_failed_settle_call_is_held_for_the_night_only(session):
    """Deliberate change: a provider failure was not remembered at all, and an
    unusable reply was held for a month as though the model had refused. Both are a
    failed look now, held for the night as in every other paid pass."""
    from tracker import declines
    from tracker.llm import LLMError

    class Down:
        calls = 0

        def complete(self, **_):
            Down.calls += 1
            raise LLMError("HTTP 503")

    project = _contested(session)
    run(session, project.id, settle_extractor=Down(), target_fields=0)
    row = declines.load(session, "settle")[f"{project.id}:mw_planned"]
    assert row.outcome == declines.ERROR

    report = run(session, project.id, settle_extractor=Down(), target_fields=0)
    assert report.settle_held == 1, "not asked again tonight"


# --- what the 2026-09-30 audit of the night's writes found -----------------------


def test_the_t2_agent_asks_only_about_the_gaps_that_hold_a_row_below_t2(session, monkeypatch):
    """A self-built Meta campus got Meta written in as its own customer: the row was
    chosen for one T2 gap and the agent was asked about every empty field besides."""
    row = _full_but_blocker(session, company="Self Co", customer=None, first_announced=None)
    fake = CountingGapfill()
    cli_enrich = _agent_ready(monkeypatch, fake)

    cli_enrich._gapfill_batch(session, [row.id], max_attempts=0, t2_only=True)
    assert fake.calls == [(row.id, ["first_announced"])], "customer is not a T2 gap"

    fake.calls.clear()
    cli_enrich._gapfill_batch(session, [row.id], max_attempts=0)
    assert fake.calls == [(row.id, ["customer", "first_announced"])], "without --t2, every gap"


class StruckFact(CountingGapfill):
    """Reports a fact as stored that never reaches the row, as COL4's $150M did."""

    def __call__(self, session, project, *, extractor, gaps=None, **kwargs):
        from tracker.gapfill import Filled

        self.calls.append((project.id, list(gaps or ())))
        return Filled(
            verdict="filled",
            stored=["first_announced = 2024-01-01 (https://example.test/struck)"],
            prompt_tokens=self.tokens,
        )


def test_a_fact_an_earlier_ruling_struck_is_not_reported_as_gained(session, monkeypatch, capsys):
    """COL4 re-found a ruled-out $150M on two nights and was counted as a gain both
    times; the field stayed empty and was asked about again the next night."""
    from tracker import attempts

    row = _full_but_blocker(session, company="Col Co", first_announced=None)
    fake = StruckFact()
    cli_enrich = _agent_ready(monkeypatch, fake)

    cli_enrich._gapfill_batch(session, [row.id], max_attempts=0)
    out = capsys.readouterr().out
    assert "0 row(s) gained a cited fact" in out
    assert "earlier ruling struck that claim" in out
    assert "first_announced" in attempts.attempts(row), "recorded, so it is not re-asked forever"


class KeptFind(CountingGapfill):
    """Finds a figure the pass may keep and not set, as Plano Expansion's $11M was."""

    def __call__(self, session, project, *, extractor, gaps=None, **kwargs):
        from tracker.gapfill import Filled

        self.calls.append((project.id, list(gaps or ())))
        return Filled(
            verdict="kept",
            kept=["kept as evidence, not set: investment_usd = 11000000 (https://example.test/x)"],
            missed=("investment_usd",),
            prompt_tokens=self.tokens,
        )


def test_a_find_kept_as_evidence_is_reported_in_words_not_as_a_failure(
    session, monkeypatch, capsys
):
    """72 answered runs printed "unusable" and were counted as failed in five nights."""
    from tracker import attempts

    row = _full_but_blocker(session, company="Plano Co", investment_usd=None)
    cli_enrich = _agent_ready(monkeypatch, KeptFind())

    assert cli_enrich._gapfill_batch(session, [row.id], t2_only=True) == {}, "nothing was gained"
    out = " ".join(capsys.readouterr().out.split())
    assert "found only a figure it may not set" in out
    assert "kept as evidence, not set: investment_usd = 11000000" in out
    assert "1 found only a figure the agent may not set" in out
    assert "unusable" not in out and "failed" not in out
    assert attempts.attempts(row)["investment_usd"].attempts == 1


class ElsewhereLLM(FakeLLM):
    """An extraction of a campus the database does not hold."""

    def __init__(self) -> None:
        payload = _extraction()
        payload["projects"][0].update(
            company="Stranger Co", name="Stranger Campus", city="Ames", state="IA"
        )
        super().__init__(payload)


def test_a_read_for_one_row_does_not_found_another(session):
    """Asked about one project, the model wrote it under the article's own name, and
    two second rows appeared on 2026-09-30, each counted twice in the totals."""
    project = add_project(session)
    add_queued(session, "https://x.com/stack-hillsboro-e", "STACK Hillsboro campus")
    before = session.query(Project).count()

    report = run(session, project.id, extractor=ElsewhereLLM())
    assert session.query(Project).count() == before
    assert report.rows_refused == 1

    other = add_project(session, city="Reno", company="Other Co")
    add_queued(session, "https://x.com/other-co-reno-e", "Other Co Reno campus")
    run(session, other.id, extractor=ElsewhereLLM(), focus=False)
    assert session.query(Project).count() == before + 2, "--no-focus reads every campus, as before"


def test_a_round_reads_the_pages_it_can_before_a_closed_publishers(session, monkeypatch, tmp_path):
    """A fetch that fails still spends the budget, and the budget is this row's share
    of the night's. The publishers closed on 2026-10-02 held 650 queued articles, 22
    of them with a body cached."""
    from tracker.ingest import crawl, discover
    from tracker.ingest.records import IngestReport

    config = tmp_path / "feeds.toml"
    config.write_text(
        '[[feed]]\nname = "refused"\nurl = "https://refused.test/feed/"\n'
        'closed = "2026-10-02: Cloudflare challenge on every page"\n'
        '[filter]\ntopic = ["data cent"]\nsignal = ["campus"]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(discover, "default_feeds_path", lambda: config)

    harvested = ["https://refused.test/1", "https://refused.test/2", "https://open.test/3"]
    monkeypatch.setattr(enrich, "harvest_queue", lambda s, pid: enrich.Harvest("queue", harvested))
    monkeypatch.setattr(enrich, "harvest_retry", lambda s, pid: enrich.Harvest("retry", []))
    monkeypatch.setattr(enrich, "harvest_refresh", lambda s, pid: enrich.Harvest("refresh", []))
    batches: list[list[str]] = []

    def fake_crawl(session, urls, **_kw):
        batches.append(list(urls))
        return IngestReport()

    monkeypatch.setattr(crawl, "run", fake_crawl)
    run(session, add_project(session).id, max_articles=2, max_rounds=1, skip_settle=True)

    assert batches == [["https://open.test/3", "https://refused.test/1"]]


def _offered(monkeypatch, *harvests: list[str]) -> list[list[str]]:
    """Each row in turn is offered the next of `harvests`; returns the batches it reads."""
    from tracker.ingest import crawl
    from tracker.ingest.records import IngestReport

    offers = iter(harvests)
    monkeypatch.setattr(
        enrich, "harvest_queue", lambda s, pid: enrich.Harvest("queue", next(offers))
    )
    monkeypatch.setattr(enrich, "harvest_retry", lambda s, pid: enrich.Harvest("retry", []))
    monkeypatch.setattr(enrich, "harvest_refresh", lambda s, pid: enrich.Harvest("refresh", []))
    batches: list[list[str]] = []

    def fake_crawl(session, urls, **_kw):
        """Every page of `wall.test` is refused, as the real crawl would record it."""
        batches.append(list(urls))
        for url in urls:
            refused = "wall.test" in url
            row = add_queued(session, url, "t", status="fetch_error" if refused else "ok")
            row.via, row.last_tried_at = "httpx", NOW
            row.error, row.http_status = ("HTTP 403", 403) if refused else (None, 200)
        session.flush()
        return IngestReport()

    monkeypatch.setattr(crawl, "run", fake_crawl)
    return batches


def test_a_file_takes_no_place_among_the_pages_a_round_reads(session, monkeypatch):
    """24 to 48 PDFs a night were fetched by research for nothing: no text is taken from
    one, and none of the 1,175 on record was ever read well. Only the queue's rule about
    files is applied: 46 of the 52 ZIP-code listings research asked for are cited, and so
    is the one attachment page."""
    pages = [
        "https://alliance.test/page/9/?attachment_id=emqnfbmugfa",
        "https://morethanjustparks.com/data-center-tracker/near/84052",
        "https://open.test/3",
    ]
    files = ["https://county.test/findings.pdf?rev=2", "https://county.test/tax.XLSX"]
    batches = _offered(monkeypatch, [*files, *pages])
    run(session, add_project(session).id, max_articles=3, max_rounds=1, skip_settle=True)
    assert [sorted(batch) for batch in batches] == [sorted(pages)]


def test_a_pass_learns_the_refusing_publishers_once_and_from_its_own_reads(session, monkeypatch):
    """1.1 seconds over the whole table for each of a night's 200 or so rows. Only the
    pass's own reads change the answer, so only the publishers it asked are looked at
    again: here the first row's read is `wall.test`'s fourth refusal, and the second row
    reads the page it can before it."""
    from tracker.ingest import discover

    for n in range(3):
        row = add_queued(session, f"https://wall.test/{n}", "t", status="fetch_error")
        row.via, row.error, row.http_status = "httpx", "HTTP 403", 403
        row.last_tried_at = NOW - dt.timedelta(days=1)
    session.flush()
    whole, narrow = [], []
    learn = discover.refusing_publishers

    def counted(session, *, hosts=None, **kw):
        (whole if hosts is None else narrow).append(hosts)
        return learn(session, hosts=hosts, **kw)

    monkeypatch.setattr(discover, "refusing_publishers", counted)
    batches = _offered(
        monkeypatch,
        ["https://wall.test/a", "https://open.test/a"],
        ["https://wall.test/b", "https://open.test/b"],
        ["https://wall.test/c", "https://open.test/c"],
    )
    ids = [add_project(session, city=c, company=f"Op {c}").id for c in ("Reno", "Mesa", "Waco")]
    enrich.run_many(session, ids, max_articles=6, max_rounds=1, target_fields=None,
                    skip_archive=True, skip_search=True, skip_settle=True)  # fmt: skip

    assert batches == [
        ["https://wall.test/a", "https://open.test/a"],
        ["https://open.test/b", "https://wall.test/b"],
        ["https://open.test/c", "https://wall.test/c"],
    ]
    assert len(whole) == 1, "worked out once for the pass"
    assert narrow == [{"wall.test", "open.test"}] * 3


def test_a_pass_turns_each_page_into_words_once(session, monkeypatch):
    """Some 23,000 pages, queued, failed and archived, were turned into words again for
    every row: most of the 1.5 seconds a row spent looking for its pages."""
    from tracker.ingest import discover

    discover._page_words.cache_clear()
    turned: list[str] = []
    words = discover.normalize_haystack
    monkeypatch.setattr(
        discover, "normalize_haystack", lambda text: turned.append(text) or words(text)
    )
    for n in range(20):
        status = "discovered" if n % 2 else "fetch_error"
        add_queued(session, f"https://x.test/story-{n}", "A campus", status=status)
    ids = [add_project(session, city=c).id for c in ("Reno", "Mesa", "Waco")]
    for project_id in ids:
        assert enrich.harvest_queue(session, project_id).note == "10 candidate(s) in the queue"
        assert enrich.harvest_retry(session, project_id).note == "10 previously-failed URL(s)"
    assert len(turned) == 20


# --- the date a search gives ------------------------------------------------------


class DatedSearch(FakeSearch):
    """A search that gives each result a date, as Serper's does."""

    def __init__(self, dates: dict[str, str]) -> None:
        super().__init__(list(dates))
        self.dates = dates

    def search(self, query: str, *, limit: int = 10):
        from dataclasses import replace

        return [replace(h, date=self.dates[h.url]) for h in super().search(query, limit=limit)]


class DatedFetcher(FakeFetcher):
    """A page that states when it was published."""

    def __init__(self, published_at: dt.datetime | None) -> None:
        super().__init__()
        self.published_at = published_at

    async def fetch(self, url: str) -> FetchResult:
        from dataclasses import replace

        return replace(await super().fetch(url), published_at=self.published_at)


class ReadingLLM(FakeLLM):
    def __init__(self) -> None:
        super().__init__()
        self.asked: list[str] = []

    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMReply:
        self.asked.append(user)
        return super().complete(system=system, user=user, max_tokens=max_tokens)


STORY = "https://trade.example/stack-hillsboro"
GIVEN = dt.datetime(2026, 2, 20)
OWN = dt.datetime(2026, 2, 3)


@pytest.mark.parametrize(
    ("stated", "kept"), [(None, GIVEN), (OWN, OWN)], ids=["no date of its own", "its own"]
)
def test_the_day_a_search_gives_stands_in_for_a_date_the_page_does_not_state(session, stated, kept):
    """1,759 of the 4,174 pages research found by search and read in December had no date,
    so nothing they say could ever be out of date."""
    project = add_project(session)
    llm = ReadingLLM()
    run(session, project.id, skip_search=False, search_provider=DatedSearch({STORY: "2026-02-20"}),
        fetcher=DatedFetcher(stated), extractor=llm, max_rounds=1, skip_settle=True)  # fmt: skip

    row = session.scalars(select(IngestUrl).where(IngestUrl.url == STORY)).one()
    assert (row.feed, row.published_at) == ("enrich:search", kept)
    assert session.scalars(select(Source.published_at).where(Source.url == STORY)).one() == kept
    assert f"ARTICLE_DATE: {kept:%Y-%m-%d}" in llm.asked[0]


def test_a_date_counted_in_weeks_dates_nothing(session):
    project = add_project(session)
    run(session, project.id, skip_search=False, search_provider=DatedSearch({STORY: "3 weeks ago"}),
        max_rounds=1, skip_settle=True)  # fmt: skip
    row = session.scalars(select(IngestUrl).where(IngestUrl.url == STORY)).one()
    assert row.published_at is None


def test_a_page_read_from_the_cache_is_still_asked_for_its_own_date(session, tmp_path):
    """The cache holds a page's text and not its date, and the search agent caches what it
    reads: by 2026-12-23 the nightly date step had found 269 of research's finds their own
    date, 261 of them pages last read that way. It asks only about an undated row, so a
    day from Google there would have stood in for good."""
    from tracker import dates
    from tracker.ingest.fetch import cache_path

    cache_path(STORY, tmp_path).write_text(ARTICLE, encoding="utf-8")
    project = add_project(session)
    llm = ReadingLLM()
    run(session, project.id, skip_search=False, search_provider=DatedSearch({STORY: "2026-02-20"}),
        extractor=llm, cache_dir=tmp_path, max_rounds=1, skip_settle=True)  # fmt: skip
    cited = select(Source.published_at).where(Source.url == STORY)
    assert "ARTICLE_DATE: 2026-02-20" in llm.asked[0]
    assert session.scalars(cited).one() == GIVEN, "it stands in until the page is asked"

    dates.run(session, refetch=True, apply=True, fetcher=DatedFetcher(OWN))

    row = session.scalars(select(IngestUrl).where(IngestUrl.url == STORY)).one()
    assert (row.feed, row.published_at) == ("enrich:search", OWN)
    assert session.scalars(cited).one() == OWN


def test_a_dated_address_comes_before_the_day_a_search_gives(session, tmp_path):
    """`/2026/02/03/` is the publisher's own date, and all that is left of it in a page read
    from the cache or by DeepSeek: 58 of December's finds were such."""
    from tracker.ingest.fetch import cache_path

    dated = f"https://trade.example/{OWN:%Y/%m/%d}/stack-hillsboro"
    cache_path(dated, tmp_path).write_text(ARTICLE, encoding="utf-8")
    llm = ReadingLLM()
    run(session, add_project(session).id, skip_search=False, extractor=llm, cache_dir=tmp_path,
        search_provider=DatedSearch({dated: "2026-02-20"}), max_rounds=1, skip_settle=True)  # fmt: skip
    assert f"ARTICLE_DATE: {OWN:%Y-%m-%d}" in llm.asked[0]
    assert session.scalars(select(Source.published_at).where(Source.url == dated)).one() == OWN


def test_a_page_refused_at_first_is_read_under_its_own_date_later(session):
    """A failed read says nothing of when the page was published, so the day the search
    gave must not be waiting on the queue row ahead of the page's own."""

    class Refusing(FakeFetcher):
        async def fetch(self, url: str) -> FetchResult:
            return FetchResult(url, False, status=403, error="HTTP 403", fetched_at=NOW)

    project = add_project(session)
    llm = ReadingLLM()
    found = {"search_provider": DatedSearch({STORY: "2026-02-20"}), "skip_search": False}
    for fetcher in (Refusing(), DatedFetcher(OWN)):
        run(session, project.id, fetcher=fetcher, extractor=llm, max_rounds=1,
            skip_settle=True, **found)  # fmt: skip

    assert len(llm.asked) == 1 and f"ARTICLE_DATE: {OWN:%Y-%m-%d}" in llm.asked[0]
    assert session.scalars(select(Source.published_at).where(Source.url == STORY)).one() == OWN


# --- the batch table counts what the agent pass found -----------------------------


class FillingGapfill:
    """Stands in for `gapfill.fill`, finding one fact for one row and nothing else."""

    def __init__(self, project_id: int, field: str, value):
        self.project_id, self.field, self.value = project_id, field, value

    def __call__(self, session, project, *, extractor, gaps=None, **kwargs):
        from tracker.gapfill import Filled

        if project.id != self.project_id or self.field not in (gaps or ()):
            return Filled(verdict="nothing", note="nobody published it", missed=tuple(gaps or ()))
        setattr(project, self.field, self.value)
        return Filled(verdict="filled", stored=[f"{self.field} = {self.value} (https://x.test)"])


def test_the_batch_table_counts_what_the_agent_pass_found(session, monkeypatch):
    """The table was measured when the harvest ended and the agent pass runs after it.
    On 2026-10-19 the table listed 13 rows gaining 15 fields while the agent pass,
    printed just above it, had filled six more on six rows, none of them in it."""
    import io

    from rich.console import Console

    from tracker.gaps import for_project

    found = add_project(session, city="Lordstown", company="SoftBank", state="OH")
    empty = add_project(session, city="Mesa", company="Op Mesa")
    cli_enrich = _agent_ready(monkeypatch, FillingGapfill(found.id, "mw_planned", 300.0))

    reports = [
        enrich.EnrichReport(p.id, label=p.name, before=for_project(p), after=for_project(p))
        for p in (found, empty)
    ]
    landed = cli_enrich._gapfill_batch(session, [found.id, empty.id], max_attempts=0)
    assert landed == {found.id: ("mw_planned",)}

    for report in reports:
        project = session.get(Project, report.project_id)
        report.remeasure(session, project, landed.get(report.project_id, ()))
    assert reports[0].agent_gained == ("mw_planned",)
    assert "mw_planned" in reports[0].gained
    assert reports[0].harvested == (), "the harvest found nothing; the agent did"

    shown = io.StringIO()
    monkeypatch.setattr(cli_enrich, "console", Console(file=shown, width=220))
    cli_enrich._render_batch(enrich.BatchReport(reports=reports), target=9, dry_run=False)
    text = shown.getvalue()
    assert "agent found" in text and "mw_planned" in text
    assert "the agent pass filled 1 field(s) on 1 row(s)" in text


def test_the_archive_sweep_reads_the_walk_discovery_made_that_night(monkeypatch):
    """On 2026-10-19 the loop's enrich walked all 28 archives an hour after discovery
    had: 101 requests for the same bytes. Run alone in the daytime, with no walk that
    recent, it walks them itself (`test_a_walk_older_than_the_night_is_walked_again`)."""
    from tracker.config import get_settings
    from tracker.ingest import discover
    from tracker.ingest.fetch import cache_path

    sitemap = discover.SitemapSpec(
        "op", "https://op.test/sitemap.xml", "company_filing", True, company="Op"
    )
    monkeypatch.setattr(discover, "load_sitemaps", lambda path=None: [sitemap])
    cache_path(sitemap.url, discover.walk_cache()).write_text(
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://op.test/news/op-opens-new-data-center-campus/</loc></url></urlset>",
        encoding="utf-8",
    )

    class NoRequests:
        async def fetch(self, url):
            raise AssertionError(f"asked the site again for {url}")

    sweep = enrich.sweep_archives(get_settings(), NoRequests())
    assert [c.url for c in sweep.candidates] == [
        "https://op.test/news/op-opens-new-data-center-campus/"
    ]
    assert (sweep.from_walk, sweep.fetched) == (1, 0)
    assert "1 sitemap(s) read from tonight's discovery walk" in sweep.note
