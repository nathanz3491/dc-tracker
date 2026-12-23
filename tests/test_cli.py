"""CLI behaviour, including the PRD's Phase 0 exit criterion as an assertion.

Uses typer's CliRunner so no subprocess is spawned and exit codes are checked
directly. Every invocation passes an explicit `--db` under tmp_path, so a test
run can never touch the operator's real database.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tracker.cli import app

runner = CliRunner()

#: The seed files ship inside the package, so a wheel carries them and an installed
#: CLI can find them. See `tracker.config.seed_path`.
SEED = Path(__file__).resolve().parent.parent / "tracker" / "seed" / "sample-projects.json"


def invoke(db: Path, *args: str):
    return runner.invoke(app, ["--db", str(db), *args])


def set_key(monkeypatch, value: str = "test-key") -> None:
    """Make an API key visible to a command invoked later in this test.

    Setting the environment variable is not enough on its own: `get_settings` is
    lru_cached, and any earlier command in the test (the `initialized` fixture runs
    `init`) has already cached a keyless Settings.
    """
    from tracker.config import get_settings

    monkeypatch.setenv("TRACKER_DEEPSEEK_API_KEY", value)
    get_settings.cache_clear()


def hide_crawl4ai(monkeypatch) -> None:
    """Make the `[crawl]` extra look absent, whether or not it is installed.

    A test about the *missing-dependency* message must not depend on the developer
    happening not to have installed it — that is a suite whose result changes with
    the machine. `sys.modules[name] = None` makes `import name` raise ImportError,
    so `ensure_available` takes its real failure path rather than being stubbed.
    """
    import sys

    monkeypatch.setitem(sys.modules, "crawl4ai", None)


@pytest.fixture
def initialized(tmp_path: Path, migrated_copy) -> Path:
    """A database `tracker init` has run on, starting from the migrated template so
    the command has no migrations left to apply; `test_init_creates_the_database`
    is the one that builds from nothing."""
    db = migrated_copy(tmp_path / "t.db")
    assert invoke(db, "init").exit_code == 0
    return db


@pytest.fixture
def seeded(initialized: Path) -> Path:
    result = invoke(initialized, "ingest", "manual", "--json", str(SEED), "--allow-placeholders")
    assert result.exit_code == 0, result.output
    return initialized


@pytest.fixture
def with_risks(tmp_path: Path, initialized: Path) -> Path:
    """Two projects carrying obstacles, curated so the test needs no LLM."""
    curated = tmp_path / "risky.json"
    curated.write_text(
        json.dumps(
            {
                "projects": [
                    {
                        "name": "Fairwater",
                        "company": "Microsoft",
                        "city": "Mount Pleasant",
                        "state": "WI",
                        "mw_planned": 900,
                        "sources": [{"url": "https://news.microsoft.com/fairwater/"}],
                        "risks": [
                            {
                                "category": "transmission",
                                "severity": "material",
                                "summary": "Two 345-kilovolt upgrades outstanding.",
                                "quote": "must complete two 345-kilovolt upgrades",
                            },
                            {
                                "category": "water",
                                "severity": "watch",
                                "summary": "Cooling draw questioned locally.",
                            },
                        ],
                    },
                    {
                        "name": "Ashburn Campus",
                        "company": "Sabey",
                        "city": "Ashburn",
                        "state": "VA",
                        "mw_planned": 70,
                        "sources": [{"url": "https://www.datacenterfrontier.com/sabey/"}],
                        "risks": [
                            {
                                "category": "transmission",
                                "severity": "blocking",
                                "summary": "Substation energization slipped.",
                                "quote": "the on-site substation is not yet energized",
                            }
                        ],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    result = invoke(initialized, "ingest", "manual", "--json", str(curated))
    assert result.exit_code == 0, result.output
    return initialized


# --- init -------------------------------------------------------------------


def test_init_creates_the_database(tmp_path: Path):
    db = tmp_path / "nested" / "t.db"
    result = invoke(db, "init")
    assert result.exit_code == 0
    assert db.exists(), "init must create parent directories"
    # Derived, so adding a migration does not require editing this test.
    from tracker.db import discover_migrations

    latest = max(m.version for m in discover_migrations())
    assert f"schema version: {latest}" in result.output


def test_init_is_idempotent(initialized: Path):
    result = invoke(initialized, "init")
    assert result.exit_code == 0
    assert "already current" in result.output


def test_version_prints_a_version():
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "dc-tracker" in result.output


# --- read commands against a missing database -------------------------------


@pytest.mark.parametrize("command", [["list"], ["stats"], ["show", "1"]])
def test_read_commands_say_run_init(tmp_path: Path, command):
    result = invoke(tmp_path / "absent.db", *command)
    assert result.exit_code == 2
    assert "tracker init" in result.output


# --- The PRD Phase 0 exit criterion -----------------------------------------


def test_prd_phase_0_exit_criterion(tmp_path: Path):
    """init -> ingest manual -> list produces a non-empty table.

    Verbatim from the PRD's definition of done, minus the `pip install -e .`
    step which the test environment has already performed.
    """
    db = tmp_path / "t.db"
    assert invoke(db, "init").exit_code == 0
    ingest = invoke(db, "ingest", "manual", "--json", str(SEED), "--allow-placeholders")
    assert ingest.exit_code == 0, ingest.output

    listing = invoke(db, "list")
    assert listing.exit_code == 0
    for company in ("Microsoft", "xAI", "Crusoe"):
        assert company in listing.output
    assert "3 project(s)" in listing.output


# --- The placeholder guard --------------------------------------------------


def test_seed_file_is_refused_while_it_holds_placeholders(initialized: Path):
    """The shipped sample must not be able to become data by accident."""
    result = invoke(initialized, "ingest", "manual", "--json", str(SEED))
    assert result.exit_code == 2
    assert "PLACEHOLDER" in result.output
    assert "--allow-placeholders" in result.output


def test_shipped_seed_still_has_placeholders():
    """If this fails, someone filled in the sample with unverified numbers.

    The seed file's contract is that its names are real and its figures are not.
    """
    assert "PLACEHOLDER" in SEED.read_text(encoding="utf-8")


def test_placeholders_become_null_not_zero(seeded: Path):
    """A placeholder is an absence of data, so it must store as NULL."""
    result = invoke(seeded, "show", "1")
    assert result.exit_code == 0
    assert "MW planned       -" in result.output


# --- ingest reporting -------------------------------------------------------


def test_reingest_reports_unchanged(seeded: Path):
    result = invoke(seeded, "ingest", "manual", "--json", str(SEED), "--allow-placeholders")
    assert result.exit_code == 0
    assert "| unchanged          |     3 |" in result.output


def test_invalid_seed_file_is_rejected_with_the_field_named(tmp_path: Path, initialized: Path):
    """A typo'd key must be an error, not a silently dropped value."""
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps(
            {
                "projects": [
                    {
                        "name": "X",
                        "company": "Y",
                        "city": "Z",
                        "state": "WI",
                        "mw_plannned": 900,
                        "sources": [{"url": "https://example.com/a"}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    result = invoke(initialized, "ingest", "manual", "--json", str(bad))
    assert result.exit_code == 2
    assert "mw_plannned" in result.output


def test_event_citing_an_unlisted_source_is_rejected(tmp_path: Path, initialized: Path):
    bad = tmp_path / "dangling.json"
    bad.write_text(
        json.dumps(
            {
                "projects": [
                    {
                        "name": "X",
                        "company": "Y",
                        "city": "Z",
                        "state": "WI",
                        "sources": [{"url": "https://example.com/a"}],
                        "events": [
                            {
                                "event_date": "2025-01-01",
                                "event_type": "announced",
                                "description": "d",
                                "source_url": "https://elsewhere.example/b",
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    result = invoke(initialized, "ingest", "manual", "--json", str(bad))
    assert result.exit_code == 2
    assert "not listed in this record's sources" in result.output


def test_missing_seed_file_is_a_usage_error(initialized: Path):
    result = invoke(initialized, "ingest", "manual", "--json", "no-such-file.json")
    assert result.exit_code != 0


# --- list filters and sorting ----------------------------------------------


def test_list_filters_by_company(seeded: Path):
    result = invoke(seeded, "list", "--company", "microsoft")
    assert result.exit_code == 0
    assert "Microsoft" in result.output
    assert "xAI" not in result.output


def test_list_filters_by_state(seeded: Path):
    result = invoke(seeded, "list", "--state", "tx")
    assert "Crusoe" in result.output
    assert "Microsoft" not in result.output


def test_list_filters_by_phase(seeded: Path):
    result = invoke(seeded, "list", "--phase", "operational")
    assert "xAI" in result.output
    assert "Microsoft" not in result.output


def test_list_filters_by_min_confidence(seeded: Path):
    # The seed ships with placeholder URLs, which are not citations, so every
    # seeded row scores 0 until a real source is ingested for it.
    assert "no projects match" in invoke(seeded, "list", "--min-confidence", "1").output
    assert "3 project(s)" in invoke(seeded, "list", "--min-confidence", "0").output


def test_list_rejects_an_unknown_phase(seeded: Path):
    result = invoke(seeded, "list", "--phase", "bogus")
    assert result.exit_code == 2
    assert "must be one of" in result.output


def test_list_rejects_an_unknown_sort(seeded: Path):
    result = invoke(seeded, "list", "--sort", "sideways")
    assert result.exit_code == 2


@pytest.mark.parametrize("key", ["mw", "investment", "date", "confidence", "name"])
def test_every_documented_sort_key_works(seeded: Path, key):
    assert invoke(seeded, "list", "--sort", key).exit_code == 0


# --- show -------------------------------------------------------------------


def test_show_displays_citations_and_the_confidence_rationale(seeded: Path):
    result = invoke(seeded, "show", "3")
    assert result.exit_code == 0
    assert "Stargate Abilene" in result.output
    assert "OpenAI" in result.output, "customer must be distinguished from company"
    assert "why confidence" in result.output
    assert "datacenterfrontier.com" in result.output
    assert "supports:" in result.output


def test_show_reports_the_dedup_key(seeded: Path):
    """The dedup key is how an operator reasons about a suspected duplicate."""
    assert "crusoe|city:abilene|TX" in invoke(seeded, "show", "3").output


def test_show_missing_project_exits_one(seeded: Path):
    result = invoke(seeded, "show", "9999")
    assert result.exit_code == 1
    assert "no project with id" in result.output


# --- stats ------------------------------------------------------------------


def test_stats_on_an_empty_database_says_so(initialized: Path):
    result = invoke(initialized, "stats")
    assert result.exit_code == 0
    assert "empty" in result.output


def test_stats_summarizes_and_qualifies_its_sums(seeded: Path):
    result = invoke(seeded, "stats")
    assert result.exit_code == 0
    assert "3" in result.output
    assert "by phase" in result.output
    assert "by state" in result.output
    # Sums over partially-cited data are a floor, and must say so rather than
    # implying they are a total.
    assert "floor, not a total" in result.output


# --- risks ------------------------------------------------------------------


def test_risks_groups_by_category_with_the_capacity_behind_each(with_risks: Path):
    """The query one free-text `blocker` column could not answer."""
    result = invoke(with_risks, "risks")
    assert result.exit_code == 0
    assert "transmission" in result.output
    assert "water" in result.output
    # Two projects are obstructed on transmission, 900 + 70 MW between them.
    assert "970" in result.output


def test_risks_shows_the_quote_not_just_the_summary(with_risks: Path):
    """The summary may be a paraphrase; the quote is the evidence."""
    result = invoke(with_risks, "risks")
    assert "Two 345-kilovolt upgrades outstanding." in result.output
    assert "must complete two 345-kilovolt upgrades" in result.output


def test_risks_marks_an_uncited_obstacle(with_risks: Path):
    """The water risk was curated without a quote and must not read as evidenced."""
    result = invoke(with_risks, "risks", "--category", "water")
    assert "uncited" in result.output


def test_risks_filters_by_category_and_severity(with_risks: Path):
    blocking = invoke(with_risks, "risks", "--severity", "blocking")
    assert "Sabey" in blocking.output
    assert "Microsoft" not in blocking.output

    water = invoke(with_risks, "risks", "--category", "water")
    assert "Microsoft" in water.output
    assert "Sabey" not in water.output


def test_risks_rejects_an_unknown_category(with_risks: Path):
    result = invoke(with_risks, "risks", "--category", "traffic")
    assert result.exit_code == 2
    assert "must be one of" in result.output


def test_risks_reports_nothing_rather_than_an_empty_table(seeded: Path):
    result = invoke(seeded, "risks")
    assert result.exit_code == 0
    assert "no open risks match" in result.output


def test_list_filters_by_open_risk(with_risks: Path):
    result = invoke(with_risks, "list", "--risk", "water")
    assert result.exit_code == 0
    assert "Microsoft" in result.output
    assert "Sabey" not in result.output


def test_list_filters_by_risk_severity(with_risks: Path):
    result = invoke(with_risks, "list", "--severity", "blocking")
    assert "Sabey" in result.output
    assert "Microsoft" not in result.output


def test_list_counts_a_multi_risk_project_once(with_risks: Path):
    """EXISTS, not a join: Microsoft carries two risks and is still one row."""
    result = invoke(with_risks, "list", "--company", "Microsoft")
    assert "1 project(s)" in result.output


def test_list_rejects_an_unknown_risk_category(with_risks: Path):
    result = invoke(with_risks, "list", "--risk", "traffic")
    assert result.exit_code == 2
    assert "must be one of" in result.output


def test_show_renders_risks_with_their_evidence(with_risks: Path):
    result = invoke(with_risks, "show", "1")
    assert result.exit_code == 0
    assert "risks" in result.output
    assert "transmission" in result.output
    assert "must complete two 345-kilovolt upgrades" in result.output


def test_the_blocker_is_the_most_severe_open_risk(with_risks: Path):
    """Sabey's only risk is blocking; Microsoft's worst is material."""
    assert "Substation energization slipped." in invoke(with_risks, "show", "2").output
    assert "Two 345-kilovolt upgrades outstanding." in invoke(with_risks, "show", "1").output


def test_stats_breaks_down_by_open_risk(with_risks: Path):
    result = invoke(with_risks, "stats")
    assert "by open risk" in result.output
    assert "MW at risk" in result.output
    # A project appears under every category obstructing it, and that is disclosed
    # rather than left for the reader to discover by adding the column up.
    assert "every category obstructing it" in result.output


# --- exposure ---------------------------------------------------------------


def test_exposure_splits_capacity_by_severity(with_risks: Path):
    result = invoke(with_risks, "exposure")
    assert result.exit_code == 0
    assert "blocking MW" in result.output
    assert "material MW" in result.output
    assert "watch MW" in result.output


def test_exposure_does_not_invent_a_single_number_by_default(with_risks: Path):
    """Collapsing severities needs a weighting, and a weighting is a judgement."""
    assert "weighted MW" not in invoke(with_risks, "exposure").output


def test_exposure_prints_the_weights_when_asked_for_one(with_risks: Path):
    result = invoke(with_risks, "exposure", "--weighted")
    assert "weighted MW" in result.output
    assert "blocking=1.0" in result.output
    assert "not anything a source stated" in result.output


def test_exposure_counts_a_multi_risk_project_once_per_company(with_risks: Path):
    """Microsoft has two open risks; its capacity must not be double counted."""
    result = invoke(with_risks, "exposure", "--by", "company")
    line = next(ln for ln in result.output.splitlines() if "Microsoft" in ln)
    cells = [c.strip() for c in line.strip("|").split("|")]
    assert cells[1] == "1", f"expected one project, got {cells}"
    # Counted in its most severe open category, which is material, not watch.
    assert cells[2] == "0" and cells[3] == "900"


def test_exposure_by_category_discloses_the_double_count(with_risks: Path):
    """Microsoft legitimately appears under both transmission and water, so the
    column cannot be added up — and must say so rather than let a reader try."""
    result = invoke(with_risks, "exposure")
    assert "does not add up to a fleet total" in result.output


def test_exposure_reports_uncosted_projects_separately(tmp_path: Path, initialized: Path):
    """A project with no cited MW is not zero MW at risk."""
    curated = tmp_path / "nomw.json"
    curated.write_text(
        json.dumps(
            {
                "projects": [
                    {
                        "name": "Unknown Size",
                        "company": "Acme",
                        "city": "Reno",
                        "state": "NV",
                        "sources": [{"url": "https://a.test/x"}],
                        "risks": [{"category": "water", "summary": "Aquifer contested."}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    assert invoke(initialized, "ingest", "manual", "--json", str(curated)).exit_code == 0
    result = invoke(initialized, "exposure")
    assert "no MW" in result.output
    assert "rather than treated as zero" in result.output


def test_exposure_rejects_an_unknown_grouping(with_risks: Path):
    result = invoke(with_risks, "exposure", "--by", "nonsense")
    assert result.exit_code == 2
    assert "must be one of" in result.output


def test_exposure_says_nothing_is_obstructed_when_nothing_is(seeded: Path):
    result = invoke(seeded, "exposure")
    assert result.exit_code == 0
    assert "no open risks" in result.output


# --- the read-only guarantee -----------------------------------------------


# --- discovery queue --------------------------------------------------------


def with_real_source(db: Path) -> int:
    """Insert a project cited by a genuine (non-placeholder) URL. Returns its id."""
    from tracker.db import init_db, session_scope
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.models import utcnow
    from tracker.upsert import upsert_record

    claims = {
        "name": "Real Campus",
        "company": "Verified Corp",
        "city": "Ames",
        "state": "IA",
        "mw_planned": 300.0,
        "investment_usd": 1_000_000_000,
        "phase": "construction",
    }
    engine, _ = init_db(db)
    with session_scope(engine) as session:
        result = upsert_record(
            session,
            IngestRecord(
                project={
                    "company": "Verified Corp",
                    "name": "Real Campus",
                    "city": "Ames",
                    "state": "IA",
                },
                sources=[
                    SourceRecord(
                        url="https://news.example.com/real-campus/",
                        source_type="company_filing",
                        fetched_at=utcnow(),
                        excerpt="A real quote.",
                        claims=claims,
                    )
                ],
            ),
        )
        return result.project_id


def queue_one(db: Path, url: str = "https://a.test/one/", status: str = "discovered") -> None:
    """Insert a queued candidate directly, without polling any feed."""
    from tracker.db import init_db, session_scope
    from tracker.models import IngestUrl

    engine, _ = init_db(db)
    with session_scope(engine) as session:
        session.add(
            IngestUrl(
                url=url,
                run_id="t",
                status=status,
                title="A 900MW data center campus",
                feed="dcd",
                published_at=dt.datetime(2026, 7, 20),
            )
        )


def test_queue_is_empty_on_a_fresh_database(initialized: Path):
    result = invoke(initialized, "queue")
    assert result.exit_code == 0
    assert "queue is empty" in result.output
    assert "tracker discover" in result.output, "must say how to fill it"


def test_queue_lists_a_candidate_with_its_headline(initialized: Path):
    queue_one(initialized)
    result = invoke(initialized, "queue")
    assert result.exit_code == 0
    assert "900MW data center campus" in result.output, "the headline is what makes it triageable"
    assert "dcd" in result.output
    assert "tracker ingest queue" in result.output


def test_queue_excludes_already_crawled_urls(initialized: Path):
    queue_one(initialized, status="ok")
    assert "queue is empty" in invoke(initialized, "queue").output


def test_queue_drop_removes_a_candidate(initialized: Path):
    queue_one(initialized)
    result = invoke(initialized, "queue", "--drop", "--url", "https://a.test/one/")
    assert result.exit_code == 0
    assert "dropped 1" in result.output
    assert "queue is empty" in invoke(initialized, "queue").output


def test_queue_aside_names_pages_no_campus_story_can_be_in_and_sets_them_aside(
    initialized: Path,
):
    queue_one(initialized, url="https://county.test/findings-report.pdf")
    queue_one(initialized, url="https://a.test/campus-approved/")
    report = invoke(initialized, "queue", "aside")
    assert report.exit_code == 0, report.output
    assert "1 queued page(s) no campus story can be in" in " ".join(report.output.split())
    assert "PDFs" in report.output and "findings-report.pdf" in report.output
    assert "queue aside --drop" in report.output, "a report writes nothing and says how"

    result = invoke(initialized, "queue", "aside", "--drop")
    assert result.exit_code == 0, result.output
    assert "set aside 1 page(s)" in result.output
    listing = invoke(initialized, "queue").output
    assert "campus-approved" in listing and "findings-report" not in listing


def test_crawl_sources_are_mutually_exclusive(initialized: Path, tmp_path: Path):
    """A file of links or links named one by one, never both at once.

    The message names which two were given rather than saying "not both".
    """
    urls = tmp_path / "u.txt"
    urls.write_text("https://a.test/x\n", encoding="utf-8")
    result = invoke(
        initialized, "ingest", "crawl", "--urls", str(urls), "--url", "https://a.test/x"
    )
    assert result.exit_code == 2
    assert "only one of" in result.output


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # The nightly loop's three reads, exactly as it ran them before the split.
        (["--from-queue", "--new-first", "--limit", "900", "--screen"], "tracker ingest queue"),
        (["--from-queue", "--new-first", "--limit", "900"], "tracker ingest queue"),
        (
            ["--stale-prompt", "--cached-only", "--existing-only", "--limit", "60"],
            "tracker ingest reread",
        ),
        (
            ["--refused-before-gate", "--cached-only", "--existing-only", "--limit", "60"],
            "tracker ingest recheck",
        ),
    ],
)
def test_the_old_crawl_forms_fail_naming_the_command_that_replaced_them(
    initialized: Path, old, new
):
    """`ingest crawl --from-queue` and its siblings are commands of their own now. The
    old spelling must stop, loudly and pointing at the new one -- not run some other
    job, and not die on Click's "no such option" with no idea where the job went."""
    result = invoke(initialized, "ingest", "crawl", *old)
    assert result.exit_code == 2, result.output
    assert new in " ".join(result.output.split())


@pytest.mark.parametrize(
    ("args", "owner"),
    [
        (["--url", "https://a.test/x", "--limit", "5"], "tracker ingest queue"),
        (["--url", "https://a.test/x", "--new-first"], "tracker ingest queue"),
        (["--url", "https://a.test/x", "--no-screen"], "tracker ingest queue"),
        (["--url", "https://a.test/x", "--cached-only"], "tracker ingest reread"),
        (["--url", "https://a.test/x", "--existing-only"], "tracker ingest recheck"),
    ],
)
def test_crawl_refuses_the_flags_of_the_other_reads(initialized: Path, args, owner):
    """`--limit` beside `--url` used to be accepted and ignored; now it is refused, and
    the refusal says which command it belongs to."""
    result = invoke(initialized, "ingest", "crawl", *args)
    assert result.exit_code == 2, result.output
    assert owner in " ".join(result.output.split())


@pytest.mark.parametrize(
    ("command", "foreign"),
    [
        ("queue", ["--cached-only"]),
        ("queue", ["--existing-only"]),
        ("queue", ["--url", "https://a.test/x"]),
        ("queue", ["--force"]),
        ("reread", ["--new-first"]),
        ("reread", ["--screen"]),
        ("reread", ["--urls", "u.txt"]),
        ("recheck", ["--new-first"]),
        ("recheck", ["--no-screen"]),
        ("recheck", ["--check"]),
    ],
)
def test_each_read_takes_only_its_own_flags(initialized: Path, command, foreign):
    result = invoke(initialized, "ingest", command, *foreign)
    assert result.exit_code == 2, result.output
    assert "No such option" in result.output


def test_crawl_accepts_a_single_url_without_a_file(initialized: Path):
    """The Queue's Crawl button needs this; so does anyone with one link to read.

    No API key in the test environment, so it fails at the extractor — after
    argument handling, which is the part under test. What must NOT happen is a
    complaint about --urls.
    """
    result = invoke(initialized, "ingest", "crawl", "--url", "https://a.test/x")
    assert "--urls" not in result.output
    assert "no such file" not in result.output


def test_crawl_rejects_a_url_that_is_not_one(initialized: Path):
    result = invoke(initialized, "ingest", "crawl", "--url", "not-a-url")
    assert result.exit_code == 2
    assert "not an http(s) URL" in result.output


def test_crawl_with_neither_source_explains_the_options(initialized: Path):
    result = invoke(initialized, "ingest", "crawl")
    assert result.exit_code == 2
    assert "tracker ingest queue" in " ".join(result.output.split())
    assert "--check" in result.output


def test_queue_read_from_an_empty_queue_exits_cleanly(initialized: Path):
    """Nothing to do is not an error, and must not need an API key to discover that."""
    result = invoke(initialized, "ingest", "queue")
    assert result.exit_code == 0
    assert "queue is empty" in result.output


def test_queue_read_needs_a_key_and_says_so(initialized: Path):
    """The key is checked before any fetching, so a missing one costs nothing."""
    queue_one(initialized)
    result = invoke(initialized, "ingest", "queue")
    assert result.exit_code == 2
    assert "DEEPSEEK_API_KEY" in result.output
    assert "api.deepseek.com" in result.output, "must name the host the key has to work against"
    assert "MiniMax" in result.output, (
        "must say the old provider's key will not work, or the first thing an "
        "operator tries after the migration is pasting it back in"
    )


def test_queue_read_sets_aside_a_refusing_publisher_but_checks_one_page(
    initialized: Path, monkeypatch
):
    """A publisher whose last pages were all refused, on two days, has its queued pages
    set aside before the limit is cut -- except one, read first once a week: how one
    that relents, or that DeepSeek's fetch can read again, is noticed."""
    from sqlalchemy import select

    from tracker.db import init_db, session_scope
    from tracker.ingest import crawl, discover
    from tracker.ingest.records import IngestReport
    from tracker.models import IngestUrl, utcnow

    engine, _ = init_db(initialized)
    long_ago = utcnow() - dt.timedelta(days=10)
    with session_scope(engine) as session:
        for n in range(4):
            when = long_ago + dt.timedelta(days=n // 2, minutes=n)
            session.add(
                IngestUrl(
                    url=f"https://refuses.test/old/{n}/",
                    run_id="r",
                    status="fetch_error",
                    http_status=403,
                    via="httpx",
                    error="HTTP 403",
                    attempts=1,
                    first_seen_at=when,
                    last_tried_at=when,
                )
            )
        for url in (
            "https://refuses.test/2026/10/older/",
            "https://refuses.test/2026/10/newer/",
            "https://reads.test/2026/10/story/",
        ):
            session.add(
                IngestUrl(
                    url=url,
                    run_id="w",
                    status="discovered",
                    title="A 900MW data center campus",
                    feed="watch:#1",
                    attempts=0,
                )
            )
    asked: list[list[str]] = []

    def fake_run(session, urls, **_kw):
        asked.append(list(urls))
        return IngestReport()

    monkeypatch.setattr(crawl, "run", fake_run)
    set_key(monkeypatch)
    result = invoke(initialized, "ingest", "queue", "--limit", "10")

    assert result.exit_code == 0, result.output
    assert asked == [["https://refuses.test/2026/10/newer/", "https://reads.test/2026/10/story/"]]
    assert "1 publisher(s) refused every read lately" in result.output
    assert "weekly check" in result.output
    with session_scope(engine, commit=False) as session:
        older = session.scalar(
            select(IngestUrl).where(IngestUrl.url == "https://refuses.test/2026/10/older/")
        )
        assert (older.status, older.error) == ("skipped", discover.DISCARDED_REFUSING)


def test_the_nightly_queue_read_takes_back_what_an_earlier_night_lost(
    initialized: Path, monkeypatch
):
    """A page whose read failed at the model was never read again by the nightly read."""
    from tracker.db import init_db, session_scope
    from tracker.models import IngestUrl, utcnow

    engine, _ = init_db(initialized)
    with session_scope(engine) as session:
        session.add(
            IngestUrl(
                url="https://a.test/lost/",
                run_id="r",
                status="llm_error",
                error="provider unreachable for 0s; not asking again for 300s",
                attempts=1,
                failures=1,
                last_tried_at=utcnow() - dt.timedelta(days=22),
            )
        )
    seen = _capture_reads(monkeypatch)
    dry = invoke(initialized, "ingest", "queue", "--new-first", "--limit", "20", "--dry-run")
    assert "1 page(s) an earlier night lost because the model failed would be" in dry.output
    assert "queue is empty" in dry.output, "a dry run reports the queue as it stood"

    result = invoke(initialized, "ingest", "queue", "--new-first", "--limit", "20")
    assert result.exit_code == 0, result.output
    assert seen["urls"] == ["https://a.test/lost/"]
    assert "1 page(s) an earlier night lost because the model failed were" in result.output


def test_sync_and_the_queue_read_tidy_the_queue_with_one_function(initialized: Path, monkeypatch):
    """`tracker sync` and `tracker ingest queue` once each carried their own copy of the
    queue's preparation, and the copies had drifted in how they were sequenced. Both
    call `discover.prepare_queue` now; only the nightly read makes the weekly check. Each
    says how much it may read, which is what bounds the lost pages it puts back."""
    from tracker.ingest import discover

    real = discover.prepare_queue
    calls: list[dict] = []

    def spy(session, cache_dir, **kwargs):
        calls.append(kwargs)
        return real(session, cache_dir, **kwargs)

    monkeypatch.setattr(discover, "prepare_queue", spy)
    set_key(monkeypatch)
    assert invoke(initialized, "ingest", "queue", "--limit", "20").exit_code == 0
    result = invoke(
        initialized, "sync", "--skip-discover", "--skip-refresh", "--skip-derive", "--search", "0"
    )
    assert result.exit_code == 0, result.output
    assert calls == [{"probe": True, "limit": 20}, {"limit": 15}]


def _capture_reads(monkeypatch) -> dict:
    """Swap the crawl for a recorder of what it was asked to read, and how."""
    from tracker.ingest import crawl
    from tracker.ingest.records import IngestReport

    seen: dict = {}

    def fake_run(session, urls, **kwargs):
        seen.update(kwargs, urls=list(urls))
        return IngestReport()

    monkeypatch.setattr(crawl, "run", fake_run)
    set_key(monkeypatch)
    return seen


def test_the_nightly_queue_read_screens_then_reads_the_news_first(initialized: Path, monkeypatch):
    """`ingest queue --new-first --limit N --screen` is the loop's call: the queue in its
    news-first order, unlimited, to the headline screen, which keeps the first N."""
    from tracker.cli import ingest as ingest_cli
    from tracker.ingest import discover

    queue_one(initialized)
    asked: dict = {}
    real_pending = discover.pending

    def pending(session, **kwargs):
        asked.update(kwargs)
        return real_pending(session, **kwargs)

    def screen(session, queued, *, want, apply):
        asked.update(screened=[row.url for row in queued], want=want, apply=apply)
        return queued[:want]

    monkeypatch.setattr(discover, "pending", pending)
    monkeypatch.setattr(ingest_cli, "_screen_headlines", screen)
    seen = _capture_reads(monkeypatch)
    result = invoke(initialized, "ingest", "queue", "--new-first", "--limit", "3", "--screen")

    assert result.exit_code == 0, result.output
    assert (asked["limit"], asked["new_first"]) == (None, True)
    assert (asked["want"], asked["apply"]) == (3, True)
    assert seen["urls"] == ["https://a.test/one/"]
    assert seen["force"] is True
    assert (seen["cached_only"], seen["existing_only"], seen["route"]) == (False, False, None)
    assert "ingest queue: queue" in result.output


@pytest.mark.parametrize(
    ("command", "selector"), [("reread", "stale_by_prompt"), ("recheck", "refused_before_gate")]
)
def test_the_nightly_rereads_choose_from_the_cache_and_create_nothing(
    initialized: Path, monkeypatch, command, selector
):
    """`ingest reread|recheck --cached-only --existing-only --limit N`, as the loop runs
    them: only what the cache holds is chosen, before the limit is cut, and the crawl
    is told to fetch nothing and found no row."""
    from tracker.ingest import crawl

    chosen: dict = {}

    def select(session, **kwargs):
        chosen.update(kwargs)
        return ["https://a.test/read-before/"]

    monkeypatch.setattr(crawl, selector, select)
    seen = _capture_reads(monkeypatch)
    result = invoke(
        initialized, "ingest", command, "--cached-only", "--existing-only", "--limit", "7"
    )

    assert result.exit_code == 0, result.output
    assert chosen["limit"] == 7
    assert chosen["readable_in"] is not None and chosen["policy"] is not None
    assert seen["urls"] == ["https://a.test/read-before/"]
    assert (seen["force"], seen["cached_only"], seen["existing_only"]) == (True, True, True)
    assert seen["route"] is not None


@pytest.mark.parametrize("command", ["reread", "recheck"])
def test_a_reread_refuses_cached_only_beside_no_cache(initialized: Path, command):
    result = invoke(initialized, "ingest", command, "--cached-only", "--no-cache")
    assert result.exit_code == 2
    assert "opposite things" in result.output


def test_point_reads_a_link_through_the_whole_fetch_ladder(initialized: Path, monkeypatch):
    """`point` read with the plain client alone, so a page answering 403 was recorded as
    failed with no other rung having tried it -- and a refusal recorded counts against
    its publisher now (`discover.refusing_publishers`)."""
    from tracker.ingest import crawl, fetch
    from tracker.ingest.records import IngestReport

    ladder = [object()]
    monkeypatch.setattr(fetch, "escalation_ladder", lambda *_args, **_kw: ladder)
    seen: dict = {}

    def fake_run(session, urls, **kwargs):
        seen.update(kwargs, urls=list(urls))
        return IngestReport()

    monkeypatch.setattr(crawl, "run", fake_run)
    set_key(monkeypatch)
    result = invoke(initialized, "point", "Some Campus", "--url", "https://a.test/story/")

    assert result.exit_code == 0, result.output
    assert seen["urls"] == ["https://a.test/story/"]
    assert seen["escalate"] is ladder


def test_discover_reports_a_broken_feed_config(initialized: Path, tmp_path: Path):
    bad = tmp_path / "feeds.toml"
    bad.write_text('[[feed]]\nurl = "https://a.test/rss"\n', encoding="utf-8")
    result = invoke(initialized, "discover", "--feeds", str(bad))
    assert result.exit_code == 2
    assert "topic" in result.output and "signal" in result.output


def test_discover_missing_feed_config_is_actionable(initialized: Path, tmp_path: Path):
    result = invoke(initialized, "discover", "--feeds", str(tmp_path / "absent.toml"))
    assert result.exit_code == 2
    assert "feeds.toml" in result.output


@pytest.mark.network
def test_discover_against_the_real_feeds(initialized: Path):
    """Deselected by default. Run with `-m network` to check the feeds still work.

    Matched on the row rather than on its padding: the label column is as wide as
    the longest label, so this had stopped matching any output at all as rows were
    added, and would have failed with every feed working.
    """
    import re

    result = invoke(initialized, "discover", "--since-days", "45", "--dry-run", "--no-show")
    assert result.exit_code == 0
    assert re.search(r"\| feeds failed +\| +0 \|", result.output), (
        f"a feed URL has gone stale, or a publisher now refuses us:\n{result.output}"
    )


# --- sync: the one-command pipeline -----------------------------------------


def test_sync_needs_a_key_before_touching_the_network(initialized: Path):
    """Every phase needs the LLM, so failing here costs nothing.

    Checked before polling feeds specifically so a missing key does not waste a
    round of HTTP requests first.
    """
    result = invoke(initialized, "sync")
    assert result.exit_code == 2
    assert "TRACKER_DEEPSEEK_API_KEY" in result.output


def test_sync_reports_an_empty_queue_rather_than_failing(initialized: Path, monkeypatch):
    set_key(monkeypatch)
    result = invoke(initialized, "sync", "--skip-discover", "--skip-refresh")
    assert result.exit_code == 0
    assert "queue is empty" in result.output


def test_sync_reports_nothing_stale_rather_than_failing(seeded: Path, monkeypatch):
    """Placeholder sources are excluded from refresh, so a seeded-only DB is 'current'."""
    set_key(monkeypatch)
    result = invoke(seeded, "sync", "--skip-discover", "--refresh-days", "0")
    assert result.exit_code == 0
    assert "all current" in result.output


def test_sync_ends_with_the_project_table(seeded: Path, monkeypatch):
    set_key(monkeypatch)
    result = invoke(seeded, "sync", "--skip-discover", "--skip-refresh")
    assert "Microsoft" in result.output
    assert "project(s)" in result.output


def test_sync_retry_failed_leaves_a_url_that_keeps_failing_the_same_way(
    initialized: Path, monkeypatch
):
    """`--retry-failed` (and `--full`) used to re-read every failed URL every run,
    however many times it had failed identically. It is still listed, and an explicit
    `ingest crawl --url` still reads it."""
    from tracker.db import init_db, session_scope
    from tracker.ingest import crawl
    from tracker.ingest.discover import MAX_SAME_FAILURES
    from tracker.ingest.records import IngestReport
    from tracker.models import IngestUrl

    engine, _ = init_db(initialized)
    with session_scope(engine) as session:
        for url, failures in (
            ("https://a.test/given-up", MAX_SAME_FAILURES),
            ("https://a.test/one-more", 1),
        ):
            session.add(
                IngestUrl(
                    url=url, run_id="r", status="parse_error", attempts=failures, failures=failures
                )
            )
    asked: list[list[str]] = []

    def fake_run(session, urls, **_kw):
        asked.append(list(urls))
        return IngestReport()

    monkeypatch.setattr(crawl, "run", fake_run)
    set_key(monkeypatch)
    result = invoke(
        initialized, "sync", "--skip-discover", "--skip-refresh", "--skip-derive", "--retry-failed"
    )
    assert result.exit_code == 0, result.output
    assert asked == [["https://a.test/one-more"]]
    assert "no longer retried automatically" in result.output


def test_sync_does_not_send_googles_redirect_links_to_the_retry(initialized: Path, monkeypatch):
    """On production on 2026-12-23, 6,437 of the 19,739 failed pages were such links. The
    list was headed by google.com and ended by advising a retry that never touches them."""
    from tracker.db import init_db, session_scope
    from tracker.ingest.discover import MAX_SAME_FAILURES
    from tracker.models import IngestUrl

    engine, _ = init_db(initialized)
    with session_scope(engine) as session:
        for url, failures in (
            ("https://www.google.com/goto?url=1", 1),
            ("https://www.google.com/goto?url=2", MAX_SAME_FAILURES),
            ("https://www.google.com/url?q=3", 1),
            ("https://busy.test/a", 1),
        ):
            session.add(
                IngestUrl(
                    url=url, run_id="r", status="fetch_error", attempts=failures, failures=failures
                )
            )
    set_key(monkeypatch)
    result = invoke(initialized, "sync", "--skip-discover", "--skip-refresh", "--skip-derive")
    assert result.exit_code == 0, result.output
    said = " ".join(result.output.split())
    assert "1 URL(s) previously failed and were never read" in said and "1 busy.test" in said
    assert "google.com" not in said and "no longer retried automatically" not in said
    assert "3 failed Google redirect link(s) are not listed" in said
    assert "`tracker ingest queue` asks what page each recent one leads to" in said


def test_sync_hands_the_agent_only_the_rows_its_harvest_reached(seeded: Path, monkeypatch):
    """`tracker enrich` was fixed for this in f63e353 and `sync` still handed the
    agent every *chosen* row: at `--enrich-budget 0` the harvest reads nothing and
    reaches no row, and the ~77,000-token agent was still asked about each one."""
    from tracker.ingest import enrich as enrich_mod

    monkeypatch.setattr(
        enrich_mod,
        "sweep_archives",
        lambda settings, fetcher=None: enrich_mod.ArchiveSweep(skipped="not in a test"),
    )
    handed: list[list[int]] = []
    monkeypatch.setattr(
        "tracker.cli.sync._gapfill_batch", lambda session, ids, **_kw: handed.append(list(ids))
    )
    set_key(monkeypatch)
    result = invoke(
        seeded,
        "sync",
        "--skip-discover",
        "--skip-refresh",
        "--skip-derive",
        "--enrich",
        "2",
        "--enrich-budget",
        "0",
    )
    assert result.exit_code == 0, result.output
    assert all(ids == [] for ids in handed), f"the agent was pointed at {handed}"


def test_sync_suggests_browser_only_when_fetches_failed(seeded: Path, monkeypatch):
    set_key(monkeypatch)
    result = invoke(seeded, "sync", "--skip-discover", "--skip-refresh")
    assert "crawl4ai-setup" not in result.output, "nothing failed, so do not suggest it"


def test_the_extras_name_survives_rich_markup():
    """Rich reads "[crawl]" as a style tag and deletes it.

    That silently stripped the extra's name out of the very message telling the
    operator what to install, leaving `pip install -e "."`.
    """
    import io

    from rich.console import Console

    from tracker.cli import BROWSER_HINT

    buffer = io.StringIO()
    Console(file=buffer, width=200, no_color=True).print(BROWSER_HINT)
    assert '".[browser]"' in buffer.getvalue()


def test_list_limit_shows_the_total(seeded: Path):
    result = invoke(seeded, "list", "--limit", "2")
    assert result.exit_code == 0
    assert "2 of 3 project(s)" in result.output, "a capped list must say what it hid"


# --- refresh selection ------------------------------------------------------


def test_stale_sources_excludes_placeholders(seeded: Path):
    """A placeholder URL is not fetchable, so refresh must never queue it."""
    from tracker.db import open_db, session_scope
    from tracker.ingest.crawl import stale_sources

    with session_scope(open_db(seeded), commit=False) as session:
        assert stale_sources(session, older_than_days=0) == []


def test_stale_sources_returns_oldest_first(initialized: Path):
    from tracker.db import init_db, session_scope
    from tracker.ingest.crawl import stale_sources
    from tracker.models import Source

    pid = with_real_source(initialized)
    engine, _ = init_db(initialized)
    with session_scope(engine) as session:
        # Explicit timestamps rather than "now": with older_than_days=0 the cutoff
        # is the current instant, and a source written microseconds ago may or may
        # not be strictly older than it.
        for url, when in (
            ("https://news.example.com/older/", dt.datetime(2020, 1, 1)),
            ("https://news.example.com/newer/", dt.datetime(2024, 1, 1)),
        ):
            session.add(
                Source(
                    project_id=pid,
                    url=url,
                    source_type="trade_press",
                    fetched_at=when,
                )
            )
    with session_scope(engine, commit=False) as session:
        urls = stale_sources(session, older_than_days=0)
        assert urls[:2] == [
            "https://news.example.com/older/",
            "https://news.example.com/newer/",
        ]


# --- the claim envelope on screen -------------------------------------------
#
# The axes must not become five more columns. Both of these make the output
# *shorter* while claiming less, which is the test that they are qualifiers on a
# value rather than values of their own.


def _envelope_project(db: Path) -> int:
    """A project whose winning claim carries a hedge and a year-only date."""
    from tracker.db import init_db, session_scope
    from tracker.models import Source

    pid = with_real_source(db)
    engine, _ = init_db(db)
    with session_scope(engine) as session:
        session.add(
            Source(
                project_id=pid,
                url="https://www.datacenterfrontier.com/envelope/",
                # Same weight as the fixture's own citation, so the tiebreak falls
                # to recency and this is the claim the row holds. A lower weight
                # would lose outright and the test would be asserting on the other
                # source's envelope, which is no envelope at all.
                source_type="company_filing",
                claims=json.dumps({"mw_planned": 300.0, "first_announced": "2024-01-01"}),
                fields="mw_planned,first_announced",
                quotes=json.dumps(
                    {
                        "mw_planned": "more than 300 megawatts at full buildout",
                        "first_announced": "at the initial announcement of the projects in 2024",
                    }
                ),
                claim_meta=json.dumps(
                    {
                        "mw_planned": {"bound": "at_least", "scope": "this_site"},
                        "first_announced": {"date_precision": "year"},
                    }
                ),
                extractor="crawl:extract-v1@test:m:httpx",
                # Later than the fixture's own citation, so this is the claim that
                # wins the merge. `provenance` reports the envelope of the *winning*
                # source, which is the point: two sources can state the same figure
                # with different hedges and the row must show the one it holds.
                fetched_at=dt.datetime(2027, 6, 1),
            )
        )
    with session_scope(engine) as session:
        from tracker.models import Project
        from tracker.upsert import recompute_from_sources

        recompute_from_sources(session, session.get(Project, pid))
    return pid


def test_a_hedged_figure_shows_the_hedge(initialized: Path):
    """ "more than 300 MW" is not 300 MW, and the row used to say it was.

    A floor renders as a **suffix** — `300+`, not `≥300` — because that is how a
    reader outside this codebase writes "or more". The console shares the two
    affix tables, so the CLI and the page cannot drift apart on notation.
    """
    pid = _envelope_project(initialized)
    result = invoke(initialized, "show", str(pid))
    assert result.exit_code == 0, result.output
    assert "300+" in result.output
    assert "≥300" not in result.output


def test_a_year_only_date_prints_as_a_year(initialized: Path):
    """The article said "in 2024". Printing 2024-01-01 asserts a day nobody gave.

    This is the rare display change that is both shorter and more honest — four
    characters instead of ten, claiming less.
    """
    pid = _envelope_project(initialized)
    result = invoke(initialized, "show", str(pid))
    assert "first announced  2024\n" in result.output or "first announced  2024 " in result.output
    assert "2024-01-01" not in result.output


# --- enrich: choosing what to spend on ----------------------------------------
#
# Three ways to pick projects — explicit ids, --select N, --all — and exactly one
# must be given. The guard runs before the write lock and before any LLM setup,
# so these tests are free.


def test_enrich_requires_a_selection(initialized: Path):
    result = invoke(initialized, "enrich")
    assert result.exit_code == 2
    assert "--all" in result.output, "the failure must advertise every way to select"
    assert "--basics" in result.output, "including the one that needs no ids"


def test_enrich_basics_is_a_selection_on_its_own(initialized: Path):
    """`--basics` is a modifier, but alone it also says which rows: every one short
    of a field that defines it. So it must not trip the "give me a selection" guard.
    """
    result = invoke(initialized, "enrich", "--basics")
    assert result.exit_code == 0, result.output
    assert "nothing to do" in result.output, "an empty database has no rows to fix"


def test_enrich_basics_composes_with_a_selector(initialized: Path):
    """It changes which FIELDS are chased, not how rows are picked, so unlike the
    three selectors it is not mutually exclusive with them."""
    result = invoke(initialized, "enrich", "--basics", "--select", "5")
    assert result.exit_code == 0, result.output
    assert "only one of" not in result.output


def test_enrich_t2_is_a_way_of_choosing_rows(initialized: Path):
    """It picks rows by what T2 measures, so it needs `--select` or `--all` to pick
    from; with one, an empty database simply has nothing below T2."""
    refused = invoke(initialized, "enrich", "1", "--t2")
    assert refused.exit_code == 2
    assert "--select" in refused.output

    result = invoke(initialized, "enrich", "--select", "5", "--t2")
    assert result.exit_code == 0, result.output
    assert "nothing to do" in result.output and "T2" in result.output


def test_enrich_pipeline_is_a_way_of_choosing_rows_and_its_own_target(initialized: Path):
    """`--pipeline` picks campuses being built or permitted that lack a date or a
    size, and asks only for those two; mixing it with another target is refused."""
    refused = invoke(initialized, "enrich", "1", "--pipeline")
    assert refused.exit_code == 2
    assert "--select" in refused.output

    mixed = invoke(initialized, "enrich", "--select", "5", "--pipeline", "--t2")
    assert mixed.exit_code == 2

    result = invoke(initialized, "enrich", "--select", "5", "--pipeline")
    assert result.exit_code == 0, result.output
    assert "nothing to do" in result.output


def test_enrich_refuses_fields_and_basics_together(initialized: Path):
    result = invoke(initialized, "enrich", "--basics", "--fields", "mw_planned", "--select", "1")
    assert result.exit_code == 2
    assert "not both" in result.output


def test_enrich_refuses_a_field_the_agent_cannot_write(initialized: Path):
    """`name` is identity — never overwritten once set, so a citation claiming it
    changes nothing and would only look as though it had. Saying so beats a run
    that quietly fills none of what was asked for."""
    result = invoke(initialized, "enrich", "--select", "1", "--fields", "name")
    assert result.exit_code == 2
    assert "cannot fill" in result.output
    assert "mw_planned" in result.output, "the refusal must name the choices"


@pytest.mark.parametrize(
    "args",
    [
        ("enrich", "1", "--all"),
        ("enrich", "--select", "5", "--all"),
        ("enrich", "1", "--select", "5"),
    ],
)
def test_enrich_refuses_two_selection_methods_at_once(initialized: Path, args):
    """Ids, --select and --all answer the same question; two answers is a typo.

    Silently unioning them would make `enrich 90 --all` spend the whole budget
    while reading as though it targeted one project.
    """
    result = invoke(initialized, *args)
    assert result.exit_code == 2
    assert "only one of" in result.output


def test_enrich_all_on_a_finished_database_spends_nothing(initialized: Path):
    """--all with nothing below the target must say so and stop.

    An empty database is the degenerate case of "every project is done", and it
    must exit cleanly before acquiring an API key, a fetcher, or a single
    article of budget.
    """
    result = invoke(initialized, "enrich", "--all")
    assert result.exit_code == 0, result.output
    assert "nothing to do" in result.output


def test_enrich_keeps_the_articles_it_reads(seeded: Path, monkeypatch):
    """The regression that cost ~3,000 uncached articles over a 36-hour run.

    `enrich` accepted `cache_dir`, forwarded it to `crawl.run`, and was the one
    caller of ten that never passed it — so every article it read was thrown away.
    Three later steps read that cache rather than the network: `ingest crawl
    --stale-prompt`, `backfill blocks`, and `riskcheck.article_for`, which settles
    nothing without it. A silent omission, because filling fields is what `enrich`
    is judged on and it did that perfectly.
    """
    from tracker.ingest import enrich as enrich_mod

    seen: dict[str, object] = {}

    def spy(session, project_ids, **kwargs):
        seen.update(kwargs)
        return enrich_mod.BatchReport()

    monkeypatch.setattr(enrich_mod, "run_many", spy)
    result = invoke(seeded, "enrich", "--all")

    assert result.exit_code == 0, result.output
    assert seen.get("cache_dir") is not None, "enrich must keep what it reads"
    assert seen["cache_dir"].name == "articles"


def test_enrich_stops_at_once_when_no_web_search_can_be_sent(seeded: Path, monkeypatch):
    """A pass that chose its own rows to search for them: without a search it found next
    to nothing, and on 2026-12-22 took 53 minutes to. The agent searches too."""
    from tracker.cli import enrich as cli_enrich
    from tracker.ingest import search

    monkeypatch.setattr(
        search, "out_of_searches", lambda settings=None: "the night's 1,700 web searches are spent"
    )
    monkeypatch.setattr(cli_enrich, "_gapfill_batch", lambda *a, **k: pytest.fail("agent started"))

    result = invoke(seeded, "enrich", "--all")

    assert result.exit_code == 0, result.output
    said = " ".join(result.output.split())
    assert "stopped: the night's 1,700 web searches are spent" in said
    assert "not started, everything before them kept" in said


@pytest.mark.parametrize(
    ("args", "needs"),
    [(("--all",), True), (("--all", "--skip-search"), False), (("1",), False)],
    ids=["chose its rows", "told not to search", "rows named by a person"],
)
def test_enrich_needs_searches_only_when_it_chose_its_rows_to_search_for_them(
    seeded: Path, monkeypatch, args, needs
):
    from tracker.ingest import enrich as enrich_mod

    seen: dict[str, object] = {}

    def spy(session, project_ids, **kwargs):
        seen.update(kwargs)
        return enrich_mod.BatchReport()

    monkeypatch.setattr(enrich_mod, "run_many", spy)
    assert invoke(seeded, "enrich", *args).exit_code == 0
    assert seen["needs_search"] is needs


@pytest.mark.parametrize("way", ["--t2", "--pipeline"])
def test_enrich_asks_whether_a_row_has_anything_new_to_search(seeded: Path, monkeypatch, way):
    from tracker.ingest import enrich as enrich_mod

    given = {}
    chooser = "select_projects" if way == "--t2" else "select_pipeline"
    monkeypatch.setattr(enrich_mod, chooser, lambda *a, **kwargs: given.update(kwargs) or [])

    assert invoke(seeded, "enrich", "--select", "3", way).exit_code == 0
    for new, taken in ((0, False), (3, True), (None, True)):
        monkeypatch.setattr(enrich_mod, "new_queries", lambda project, new=new, **kwargs: new)
        assert given["searchable"](object()) is taken, "None: nothing can say, so it is taken"


# --- prompt-vintage selection -----------------------------------------------
#
# `stale_sources` asks whether the article may have changed. These ask whether
# *we* have: every gate improvement applies only to rows written after it landed,
# and nothing had ever compared `source.extractor` to the current prompt stamp.


def _extracted(session, pid: int, url: str, extractor: str, when: dt.datetime) -> None:
    from tracker.models import Source

    session.add(
        Source(
            project_id=pid,
            url=url,
            source_type="trade_press",
            extractor=extractor,
            fetched_at=when,
        )
    )


def test_stale_by_prompt_selects_only_superseded_vintages(initialized: Path):
    """A row written by an older prompt is stale; one on the current stamp is not."""
    from tracker.db import init_db, session_scope
    from tracker.ingest.crawl import stale_by_prompt

    pid = with_real_source(initialized)
    engine, _ = init_db(initialized)
    with session_scope(engine) as session:
        _extracted(
            session,
            pid,
            "https://news.example.com/old/",
            "crawl:extract-v1@old:m:httpx",
            dt.datetime(2020, 1, 1),
        )
        _extracted(
            session,
            pid,
            "https://news.example.com/current/",
            "crawl:extract-v1@new:m:httpx",
            dt.datetime(2024, 1, 1),
        )

    with session_scope(engine, commit=False) as session:
        assert stale_by_prompt(session, stamp="extract-v1@new") == ["https://news.example.com/old/"]


def test_half_the_reread_goes_to_articles_behind_rows_short_of_t2(initialized: Path, monkeypatch):
    """Every other place goes to an article a row short of T2 cites on a field a reader
    acts on, the oldest of those first; the rest stay oldest first (2026-12-20). A row
    short only on investment does not count: no reader acts on it."""
    from tests.test_enrich import add_project
    from tracker import gaps
    from tracker.db import init_db, session_scope
    from tracker.ingest.crawl import stale_by_prompt

    engine, _ = init_db(initialized)
    with session_scope(engine) as session:
        full = add_project(session, city="Ames", company="Verified Corp", phase="construction")
        short = add_project(session, city="Boone", company="Verified Corp", phase="construction")
        session.flush()
        ids = (full.id, short.id)
    with session_scope(engine) as session:
        for day in range(1, 6):
            _extracted(
                session,
                ids[0] if day <= 3 else ids[1],
                f"https://news.example.com/{day}/",
                "crawl:extract-v1@old:m:httpx",
                dt.datetime(2020, 1, day),
            )
    short_on = {ids[0]: {"investment_usd"}, ids[1]: {"expected_online"}}
    monkeypatch.setattr(gaps, "t2_gaps", lambda project: short_on.get(project.id, set()))

    def url(day: int) -> str:
        return f"https://news.example.com/{day}/"

    with session_scope(engine, commit=False) as session:
        assert stale_by_prompt(session, stamp="extract-v1@new", limit=4) == [
            url(1),
            url(2),
            url(3),
            url(4),
        ]
        assert stale_by_prompt(session, stamp="extract-v1@new", limit=4, half_for_gaps=True) == [
            url(4),
            url(1),
            url(5),
            url(2),
        ]
        every = stale_by_prompt(session, stamp="extract-v1@new", half_for_gaps=True)
        assert sorted(every) == [url(d) for d in range(1, 6)], "each URL once, none lost"


def test_stale_by_prompt_ignores_rows_no_prompt_produced(initialized: Path):
    """A Census lookup has no vintage, so it can never be stale against one.

    Without this it would be re-queued on every run and cost an LLM call to
    re-derive a county from a coordinate table.
    """
    from tracker.db import init_db, session_scope
    from tracker.ingest.crawl import stale_by_prompt

    pid = with_real_source(initialized)
    engine, _ = init_db(initialized)
    with session_scope(engine) as session:
        _extracted(
            session,
            pid,
            "https://census.example.com/x/",
            "derived:census-place-2020",
            dt.datetime(2020, 1, 1),
        )

    with session_scope(engine, commit=False) as session:
        assert stale_by_prompt(session, stamp="extract-v1@new") == []


def test_a_cache_only_reread_does_not_spend_its_limit_on_refusals(initialized: Path, tmp_path):
    """The oldest stale URLs were taken first and refused after — no cached copy, an
    ignored publisher, a page not in English — and a refusal is never re-stamped, so
    the same 24 of 60 nightly slots were wasted from 2026-10-11 on."""
    from tracker.db import init_db, session_scope
    from tracker.ingest.crawl import stale_by_prompt
    from tracker.ingest.fetch import cache_path
    from tracker.policy import Entry, Policy

    english = "Acme Data Centers announced a 300 MW campus in Racine County, Wisconsin. " * 5
    pid = with_real_source(initialized)
    engine, _ = init_db(initialized)
    pages = {
        "https://news.example.com/uncached/": None,
        "https://ignored.example.org/cached/": english,
        "https://news.example.com/chinese/": "数据中心项目在威斯康星州宣布建设规模为三百兆瓦。"
        * 20,
        "https://news.example.com/readable-1/": english,
        "https://news.example.com/readable-2/": english,
    }
    with session_scope(engine) as session:
        for year, (url, text) in enumerate(pages.items(), start=2015):
            _extracted(session, pid, url, "crawl:extract-v1@old:m:httpx", dt.datetime(year, 1, 1))
            if text is not None:
                cache_path(url, tmp_path).write_text(text, encoding="utf-8")

    policy = Policy(entries=(Entry(domain="example.org", rank="ignore", why="test"),))
    with session_scope(engine, commit=False) as session:
        assert stale_by_prompt(
            session, stamp="extract-v1@new", limit=1, readable_in=tmp_path, policy=policy
        ) == ["https://news.example.com/readable-1/"]
        # Without the filters the oldest URL still comes first, as before.
        assert stale_by_prompt(session, stamp="extract-v1@new", limit=1) == [
            "https://news.example.com/uncached/"
        ]


def test_refused_before_gate_takes_each_reversible_refusal_once(initialized: Path):
    """A gate change does not move the prompt's stamp, so `stale_by_prompt` never sees
    it. This picks what a later gate may reverse — most refusals first — and drops an
    article as soon as any crawl has tried it since the revision."""
    from tracker.db import init_db, session_scope
    from tracker.ingest.crawl import GATE_REVISED_AT, refused_before_gate
    from tracker.models import Event, IngestUrl, Source

    pid = with_real_source(initialized)
    engine, _ = init_db(initialized)
    after = GATE_REVISED_AT + dt.timedelta(hours=1)
    with session_scope(engine) as session:

        def source(url, reasons, when, extractor="crawl:extract-v1@x:m:httpx"):
            row = Source(
                project_id=pid,
                url=url,
                source_type="trade_press",
                extractor=extractor,
                fetched_at=when,
                unconfirmed_reasons=json.dumps(reasons) if reasons else None,
            )
            session.add(row)
            session.flush()
            return row

        two = {"mw_planned": "quote_off_target", "first_announced": "quote_unverified"}
        source("https://news.example.com/two/", two, dt.datetime(2024, 1, 1))
        source(
            "https://news.example.com/one/", {"phase": "quote_off_target"}, dt.datetime(2019, 1, 1)
        )
        source(
            "https://news.example.com/nothing-offered/",
            {"phase": "no_quote"},
            dt.datetime(2018, 1, 1),
        )
        source(
            "https://news.example.com/tried/",
            {"phase": "quote_off_target"},
            dt.datetime(2017, 1, 1),
        )
        session.add(
            IngestUrl(
                url="https://news.example.com/tried/",
                run_id="r",
                status="ok",
                attempts=1,
                failures=0,
                first_seen_at=dt.datetime(2017, 1, 1),
                last_tried_at=after,
            )
        )
        source(
            "https://census.example.com/derived/",
            {"county": "quote_off_target"},
            dt.datetime(2016, 1, 1),
            extractor="derived:census-place-2020",
        )
        milestone = source("https://news.example.com/milestone/", None, dt.datetime(2021, 1, 1))
        session.add(
            Event(
                project_id=pid,
                event_date=dt.date(2018, 11, 28),
                event_type="announced",
                description="Announced.",
                source_id=milestone.id,
                unconfirmed="quote_unverified",
            )
        )

    with session_scope(engine, commit=False) as session:
        assert refused_before_gate(session) == [
            "https://news.example.com/two/",
            "https://news.example.com/one/",
            "https://news.example.com/milestone/",
        ]
        assert refused_before_gate(session, limit=1) == ["https://news.example.com/two/"]


def test_refused_before_gate_rereads_announcements_filed_as_forecasts_first(initialized: Path):
    """The tense check ran on announcements and threw their quotes away, so only a
    second reading confirms them. Those articles go first, even if re-read since
    `GATE_REVISED_AT`; a completion milestone's forecast is the check working."""
    from tracker.db import init_db, session_scope
    from tracker.ingest.crawl import GATE_REVISED_AT, TENSE_CHECK_REVISED_AT, refused_before_gate
    from tracker.models import Event, IngestUrl, Source

    pid = with_real_source(initialized)
    engine, _ = init_db(initialized)
    with session_scope(engine) as session:

        def source(url, when, *, reasons=None, tried=None, event=None):
            row = Source(
                project_id=pid,
                url=url,
                source_type="trade_press",
                extractor="crawl:extract-v1@x:m:httpx",
                fetched_at=when,
                unconfirmed_reasons=json.dumps(reasons) if reasons else None,
            )
            session.add(row)
            session.flush()
            if tried is not None:
                session.add(
                    IngestUrl(
                        url=url,
                        run_id="r",
                        status="ok",
                        attempts=1,
                        failures=0,
                        first_seen_at=when,
                        last_tried_at=tried,
                    )
                )
            if event is not None:
                session.add(
                    Event(
                        project_id=pid,
                        # One milestone per (project, type, date): dated by the article.
                        event_date=when.date(),
                        event_type=event,
                        description="Plans were announced.",
                        source_id=row.id,
                        unconfirmed="forecast",
                    )
                )

        two = {"mw_planned": "quote_off_target", "phase": "quote_off_target"}
        source("https://news.example.com/two/", dt.datetime(2019, 1, 1), reasons=two)
        source(
            "https://news.example.com/announced/",
            dt.datetime(2025, 1, 1),
            tried=GATE_REVISED_AT + dt.timedelta(hours=1),
            event="announced",
        )
        source(
            "https://news.example.com/reread-since/",
            dt.datetime(2024, 1, 1),
            tried=TENSE_CHECK_REVISED_AT + dt.timedelta(hours=1),
            event="announced",
        )
        source("https://news.example.com/energized/", dt.datetime(2018, 1, 1), event="energized")

    with session_scope(engine, commit=False) as session:
        assert refused_before_gate(session) == [
            "https://news.example.com/announced/",
            "https://news.example.com/two/",
        ]


def test_a_reread_that_wrote_nothing_is_not_read_again(initialized: Path):
    """A re-read that writes no citation re-stamps nothing, and the URL used to stay
    at the head of the line: 45 of the nightly 60 on 2026-10-17 had been read the
    night before. `ingest_url.read_by` records the read itself."""
    from tracker.db import init_db, session_scope
    from tracker.ingest.crawl import ExtractionOutcome, record_url, stale_by_prompt

    pid = with_real_source(initialized)
    engine, _ = init_db(initialized)
    old = "crawl:extract-v1@old:m:httpx"
    with session_scope(engine) as session:
        for year, url in enumerate(
            ("https://news.example.com/no-campus/", "https://news.example.com/failed/"), 2019
        ):
            _extracted(session, pid, url, old, dt.datetime(year, 1, 1))
        # Read by the current prompt, which found no campus it could write.
        record_url(
            session,
            "r1",
            ExtractionOutcome(
                url="https://news.example.com/no-campus/",
                status="no_project",
                prompt="extract-v1@new",
            ),
        )
        # Not read: the model call failed. It stays in the line.
        record_url(
            session,
            "r1",
            ExtractionOutcome(
                url="https://news.example.com/failed/", status="llm_error", prompt="extract-v1@new"
            ),
        )

    with session_scope(engine, commit=False) as session:
        assert stale_by_prompt(session, stamp="extract-v1@new") == [
            "https://news.example.com/failed/"
        ]
        # A newer prompt still re-reads both.
        assert len(stale_by_prompt(session, stamp="extract-v1@newer")) == 2


def test_stale_by_prompt_excludes_placeholders(seeded: Path):
    """Same reason refresh excludes them: a placeholder URL is not fetchable."""
    from tracker.db import open_db, session_scope
    from tracker.ingest.crawl import stale_by_prompt

    with session_scope(open_db(seeded), commit=False) as session:
        assert stale_by_prompt(session, stamp="extract-v1@nothing-matches-this") == []


# --- export -----------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["md", "csv", "json"])
def test_export_to_stdout(seeded: Path, fmt):
    result = invoke(seeded, "export", fmt)
    assert result.exit_code == 0
    assert "Microsoft" in result.output


def test_export_rejects_an_unknown_format(seeded: Path):
    result = invoke(seeded, "export", "yaml")
    assert result.exit_code == 2
    assert "format must be one of" in result.output


def test_export_to_file_is_byte_stable(seeded: Path, tmp_path: Path):
    """The PRD wants a Markdown table to paste; regenerating must not churn."""
    a, b = tmp_path / "a.md", tmp_path / "b.md"
    assert invoke(seeded, "export", "md", "--out", str(a)).exit_code == 0
    assert invoke(seeded, "export", "md", "--out", str(b)).exit_code == 0
    assert a.read_bytes() == b.read_bytes()


def test_export_stamp_adds_a_timestamp(seeded: Path):
    assert "_Generated" not in invoke(seeded, "export", "md").output
    assert "_Generated" in invoke(seeded, "export", "md", "--stamp").output


def test_export_respects_filters(seeded: Path):
    out = invoke(seeded, "export", "csv", "--company", "microsoft").output
    assert "Microsoft" in out
    assert "xAI" not in out


# --- review -----------------------------------------------------------------


def test_placeholder_seeded_rows_are_routed_to_review(seeded: Path):
    """A placeholder URL earns no trust, so the row must land in the review queue.

    This is the point of the guard: smoke-test data in a real database has to look
    untrustworthy rather than quietly claiming a confident score.
    """
    result = invoke(seeded, "review")
    assert result.exit_code == 0
    assert "need review" in result.output
    assert "placeholder" in result.output.lower()


def test_review_is_empty_once_rows_are_confident(initialized: Path):
    with_real_source(initialized)
    result = invoke(initialized, "review")
    assert result.exit_code == 0
    assert "nothing to review" in result.output


def test_review_lists_low_confidence_rows_with_reasons(seeded: Path):
    result = invoke(seeded, "review", "--max-confidence", "2")
    assert result.exit_code == 0
    assert "need review" in result.output
    assert "why:" in result.output
    assert "tracker review --verify" in result.output, "must say how to act on it"


def test_verify_sets_last_verified_at_and_lifts_confidence(initialized: Path):
    """Needs a real citation: verification asserts the facts are right, it does not
    conjure evidence for a row that has none."""
    pid = with_real_source(initialized)
    assert "last verified    never" in invoke(initialized, "show", str(pid)).output

    result = invoke(initialized, "review", "--verify", str(pid))
    assert result.exit_code == 0
    assert "is verified" in result.output
    assert "confidence is now 3" in result.output

    after = invoke(initialized, "show", str(pid)).output
    assert "last verified    never" not in after
    assert "operator verified" in after


def test_unverify_reverses_it(initialized: Path):
    pid = with_real_source(initialized)
    invoke(initialized, "review", "--verify", str(pid))
    result = invoke(initialized, "review", "--unverify", str(pid))
    assert result.exit_code == 0
    assert "no longer verified" in result.output
    assert "last verified    never" in invoke(initialized, "show", str(pid)).output


def test_verify_rejects_a_missing_project(seeded: Path):
    result = invoke(seeded, "review", "--verify", "9999")
    assert result.exit_code == 1


def test_verify_and_unverify_are_mutually_exclusive(seeded: Path):
    result = invoke(seeded, "review", "--verify", "1", "--unverify", "2")
    assert result.exit_code == 2


# --- verify coverage --------------------------------------------------------


def test_verify_reports_progress_toward_the_target(seeded: Path):
    result = invoke(seeded, "verify")
    assert result.exit_code == 0
    assert "projects in database: 3" in result.output
    assert "target 30" in result.output
    assert "27 short" in result.output


def test_verify_reports_present_and_missing_against_a_list(seeded: Path, tmp_path: Path):
    """Turns an unmeasurable definition-of-done item into a measurable one."""
    listing = tmp_path / "required.txt"
    listing.write_text(
        "# comment\nMicrosoft | Fairwater\nxAI | Colossus\nSomeone | Nonexistent Site\n",
        encoding="utf-8",
    )
    result = invoke(seeded, "verify", "--required", str(listing))
    assert result.exit_code == 0
    assert "2/3 present" in result.output
    assert "missing Someone | Nonexistent Site" in result.output


def test_verify_explains_itself_when_no_list_exists(seeded: Path, tmp_path: Path):
    result = invoke(seeded, "verify", "--required", str(tmp_path / "absent.txt"))
    assert result.exit_code == 0
    assert "no required-project list" in result.output


def test_shipped_required_list_is_a_template_not_invented_data():
    """A fabricated list of 30 projects would look exactly like the deliverable."""
    path = SEED.parent / "required-projects.txt"
    active = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert active == [], "the required list must ship empty for the operator to fill in"


def test_read_commands_do_not_modify_the_database(seeded: Path, logical_snapshot):
    """PRD: only init, ingest and review may write."""
    before = logical_snapshot(seeded)
    for command in (["list"], ["stats"], ["show", "1"]):
        assert invoke(seeded, *command).exit_code == 0
    assert logical_snapshot(seeded) == before


# --- machine-readable output -------------------------------------------------


def parse_json_output(result):
    """The payload a --json run wrote to stdout."""
    import json

    return json.loads(result.stdout)


def test_json_version():
    result = runner.invoke(app, ["--json", "version"])
    assert result.exit_code == 0
    assert parse_json_output(result)["name"] == "dc-tracker"


def test_json_show_carries_the_tier_and_the_standing(seeded):
    """A consumer must be able to tell a quoted figure from a 待确认 one.

    Without `basis`, a web page would render a guess identically to a fact — the
    exact conflation the PRD forbids.
    """
    result = invoke(seeded, "--json", "show", "1")
    assert result.exit_code == 0
    payload = parse_json_output(result)

    assert "basis" in payload, "the tier of every value must be machine-readable"
    assert payload["basis"]["name"] in {"reported", "derived", "unconfirmed", "inferred"}
    assert "standing" in payload
    assert {t["track"] for t in payload["standing"]["tracks"]} == {
        "site_control",
        "permits",
        "power",
        "construction",
        "commercial",
    }


def test_json_list_matches_the_export_shape(seeded):
    """One object shape, whichever command produced it."""
    listed = parse_json_output(invoke(seeded, "--json", "list"))
    shown = parse_json_output(invoke(seeded, "--json", "show", "1"))
    assert listed["projects"], "expected at least one project"
    assert set(shown) == set(listed["projects"][0])


def test_json_gaps_reports_measurability(seeded):
    payload = parse_json_output(invoke(seeded, "--json", "gaps"))
    by_field = {f["field"]: f for f in payload["fields"]}
    assert by_field["blocker"]["measurable"] is False, "absence is usually the truth"
    assert by_field["name"]["pct"] == 100


def test_json_stats_names_the_sums_as_a_floor(seeded):
    """The key names must stop a consumer reading a floor as an industry total."""
    payload = parse_json_output(invoke(seeded, "--json", "stats"))
    assert "mw_planned_cited_sum" in payload
    assert "mw_planned_cited_projects" in payload


def test_json_errors_are_json_too(seeded):
    """A script piping stdout to a parser must not get prose on the failure path."""
    result = invoke(seeded, "--json", "show", "9999")
    assert result.exit_code != 0
    assert "error" in parse_json_output(result)


def test_json_output_is_deterministic(seeded):
    first = invoke(seeded, "--json", "list").stdout
    second = invoke(seeded, "--json", "list").stdout
    assert first == second


def test_an_error_message_is_not_eaten_by_rich_markup(initialized: Path, monkeypatch):
    """Error text is data, and Rich reads `[...]` as a style tag.

    The crawl4ai message tells you to run `pip install -e ".[crawl]"`. Rich did
    not recognise `[crawl]` as a style, dropped it, and printed
    `pip install -e "."` — the instruction for fixing the problem, broken by the
    same mechanism it was describing.
    """
    set_key(monkeypatch)
    hide_crawl4ai(monkeypatch)
    result = invoke(initialized, "ingest", "crawl", "--url", "https://a.test/x", "--browser")
    assert result.exit_code == 2
    assert '".[browser]"' in result.output


def test_browser_without_the_extra_fails_on_the_flag(initialized: Path, monkeypatch):
    """Not twenty pages in.

    The crawl4ai import lives in `__aenter__`, so building the fetcher never
    raised and the friendly message was unreachable — the run got as far as the
    first page that needed escalating before anything noticed.
    """
    set_key(monkeypatch)
    hide_crawl4ai(monkeypatch)
    result = invoke(initialized, "ingest", "crawl", "--url", "https://a.test/x", "--browser")
    assert "Playwright is not installed" in result.output
    assert "context manager" not in result.output


@pytest.fixture
def bracketed(tmp_path: Path, initialized: Path) -> Path:
    """A project whose name and obstacle contain brackets Rich will eat.

    The contents matter. Rich only swallows a bracket group it can attempt to
    parse as a style, so `[Phase 2]`, `[345kV]` and `[Holdings]` all survive
    untouched — an earlier version of this fixture used those and proved nothing.
    A single lowercase word does get eaten, and `[redacted]`, `[sic]` and
    `[updated]` are all things that turn up in real press copy.
    """
    curated = tmp_path / "brackets.json"
    curated.write_text(
        json.dumps(
            {
                "projects": [
                    {
                        "name": "Stargate [redacted]",
                        "company": "Acme [updated]",
                        "city": "Abilene",
                        "state": "TX",
                        "mw_planned": 900,
                        "sources": [{"url": "https://example.test/a"}],
                        "risks": [
                            {
                                "category": "transmission",
                                "severity": "material",
                                "summary": "Blocked on the [north] interconnect.",
                                "quote": "the [north] line is not built",
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    assert invoke(initialized, "ingest", "manual", "--json", str(curated)).exit_code == 0
    return initialized


@pytest.mark.parametrize(
    ("command", "must_contain"),
    [
        (["list"], "Stargate [redacted]"),
        (["list"], "Acme [updated]"),
        (["show", "1"], "Stargate [redacted]"),
        (["show", "1"], "[north]"),
        (["risks"], "[north]"),
    ],
)
def test_brackets_in_data_survive_rich_markup(bracketed: Path, command, must_contain):
    """Rich reads `[...]` as a style tag and drops what it does not recognise.

    Same mechanism that turned `pip install -e ".[crawl]"` into
    `pip install -e "."`, but here it silently mangles the operator's own data:
    a project called `Stargate [redacted]` printed as `Stargate`.
    """
    result = invoke(bracketed, *command)
    assert result.exit_code == 0, result.output
    assert must_contain in result.output


def test_a_bracketed_name_is_not_silently_truncated(bracketed: Path):
    """The failure mode is deletion, not corruption, which is why it hid."""
    out = invoke(bracketed, "list").output
    assert "Stargate [redacted]" in out and "Stargate  " not in out


# --- capex ---------------------------------------------------------------------


@pytest.fixture
def dated_pipeline(tmp_path: Path, initialized: Path) -> Path:
    """Two dated projects with a year gap between them, no LLM needed."""
    curated = tmp_path / "dated.json"
    curated.write_text(
        json.dumps(
            {
                "projects": [
                    {
                        "name": "Fairwater",
                        "company": "Microsoft",
                        "city": "Mount Pleasant",
                        "state": "WI",
                        "mw_planned": 900,
                        "expected_online": "2028-06-01",
                        "sources": [{"url": "https://news.microsoft.com/fairwater/"}],
                    },
                    {
                        "name": "Prairie",
                        "company": "Meta",
                        "city": "Cheyenne",
                        "state": "WY",
                        "mw_planned": 400,
                        "expected_online": "2030-01-01",
                        "sources": [{"url": "https://about.fb.com/prairie/"}],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    assert invoke(initialized, "ingest", "manual", "--json", str(curated)).exit_code == 0
    return initialized


def test_capex_renders_a_continuous_year_grid(dated_pipeline: Path):
    """A year nothing is dated for appears as an empty column, not a silent gap.

    2028 and 2030 have capacity; 2029 must still get a column, because a grid
    that skips it reads as "nothing lands in 2029" when the truth is "nothing is
    dated 2029".
    """
    result = invoke(dated_pipeline, "capex")
    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())
    assert "MW 2029" in flat
    assert flat.index("MW 2028") < flat.index("MW 2029") < flat.index("MW 2030")


def test_capex_json_is_parseable(dated_pipeline: Path):
    """Regression: the payload read a field `Position` does not have and crashed."""
    result = invoke(dated_pipeline, "--json", "capex")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["year_columns"] == [2028, 2029, 2030]
    position = payload["positions"][0]
    for key in (
        # Two restatements, each named for the megawatts it converts. The project
        # column's `h200_equivalent` prefers built capacity per row, which is a
        # per-site judgement that does not survive being summed, so a position
        # reports the linear ones instead.
        "h200_equivalent_planned",
        "h200_equivalent_built",
        "investment_excluded_usd",
        "duplicate_rows_skipped",
        "mw_duplicate_skipped",
        "investment_duplicate_skipped_usd",
    ):
        assert key in position, key
    assert "h200_equivalent" not in position, "the ambiguous name is gone"


# --- what `--help` says about a command group ---------------------------------
#
# Four commands became groups when they grew an answer to the report they print:
# `duplicates park`, `audit resolve`, `risks confirm`, `queue prune`. A group
# takes its help text from `Typer(help=...)` when that is given and from the
# callback's docstring when it is not — so passing one silently replaces a full
# explanation with a single line, and leaves those four as the only commands in
# this CLI whose `--help` will not tell you what they do.

#: (group, a phrase only the callback's docstring contains, its subcommands)
_GROUPS = [
    ("duplicates", "builder, a landlord and an occupier", ("park", "unpark", "parked", "mixed")),
    ("audit", "wrong by a thousandfold", ("check", "resolve")),
    ("risks", "single `blocker` column could not answer", ("confirm",)),
    ("queue", "the whole URL", ("check", "prune")),
]


@pytest.mark.parametrize(("group", "phrase", "subcommands"), _GROUPS)
def test_a_group_help_explains_itself(group, phrase, subcommands):
    result = runner.invoke(app, [group, "--help"])
    assert result.exit_code == 0
    # Rich wraps the help, so compare on collapsed whitespace.
    flat = " ".join(result.stdout.split())
    assert phrase in flat, f"`tracker {group} --help` lost its explanation"
    for name in subcommands:
        assert name in flat, f"`{name}` is missing from `tracker {group} --help`"


@pytest.mark.parametrize(("group", "phrase", "subcommands"), _GROUPS)
def test_a_group_says_what_its_bare_form_does(group, phrase, subcommands):
    """The usage line reads `[OPTIONS] COMMAND [ARGS]...`, which implies a
    subcommand is required. For these four it is not — the bare form is the
    listing they have always printed — so the prose has to say so."""
    flat = " ".join(runner.invoke(app, [group, "--help"]).stdout.split())
    assert f"Bare `tracker {group}`" in flat


@pytest.mark.parametrize(("group", "phrase", "subcommands"), _GROUPS)
def test_every_subcommand_help_is_more_than_its_summary(group, phrase, subcommands):
    """A subcommand explains itself, not just names itself.

    Asserted against the docstring rather than the rendered box, so the check is
    about what was written and not about how wide the terminal was. Two
    paragraphs is the bar every other command in this CLI clears: a summary line,
    then why the command exists.
    """
    import typer.main

    root = typer.main.get_command(app)
    for name in subcommands:
        command = root.commands[group].commands[name]
        paragraphs = [p for p in (command.help or "").split("\n\n") if p.strip()]
        assert len(paragraphs) >= 2, f"`tracker {group} {name}` has no explanation"


# --- the watchlist and the digest ------------------------------------------


def _account(db: Path, email="alice@example.com") -> None:
    """One account in `db`, so there is somebody for a watch to belong to."""
    from tracker import accounts
    from tracker.db import open_db, session_scope

    with session_scope(open_db(db, readonly=False)) as session:
        accounts.create(session, email, "correct horse")


def test_watch_add_list_and_remove(seeded: Path):
    """One list per account, and `tracker watch` reads across all of them."""
    _account(seeded)
    assert invoke(seeded, "watch").exit_code == 0
    assert "nothing is being watched" in invoke(seeded, "watch").output

    added = invoke(
        seeded, "watch", "add", "xAI", "--note", "Memphis", "--user", "alice@example.com"
    )
    assert added.exit_code == 0, added.output
    listing = invoke(seeded, "watch")
    assert "xAI" in listing.output and "Memphis" in listing.output
    assert "alice@example.com" in listing.output, "the whole-database view names the owner"

    payload = json.loads(invoke(seeded, "--json", "watch").output)
    assert payload["watching"][0]["entry"] == "xAI"
    assert payload["watching"][0]["project_ids"], "the seed has an xAI project"
    assert payload["watching"][0]["owner"] == "alice@example.com"

    assert invoke(seeded, "watch", "rm", "xai", "--user", "alice@example.com").exit_code == 0
    assert "nothing is being watched" in invoke(seeded, "watch").output


def test_a_watch_write_refuses_to_guess_whose_list_it_is(seeded: Path):
    """Reading across everybody is useful; writing without an owner is not.

    There is no shared list to fall back on, so a default here would put an entry
    on somebody's page that they did not ask for — invisibly, from their end.
    """
    _account(seeded, "alice@example.com")
    _account(seeded, "bob@example.com")
    result = invoke(seeded, "watch", "add", "xAI")
    assert result.exit_code != 0
    assert "--user" in result.output


def test_a_watch_write_with_no_accounts_says_to_make_one(seeded: Path):
    result = invoke(seeded, "watch", "add", "xAI")
    assert result.exit_code != 0
    assert "tracker users add" in result.output


def test_an_unknown_user_names_the_ones_that_exist(seeded: Path):
    """A silent miss looks exactly like an empty watchlist."""
    _account(seeded, "alice@example.com")
    result = invoke(seeded, "watch", "--user", "nobody@example.com")
    assert result.exit_code != 0
    assert "alice@example.com" in result.output


def test_watch_add_refuses_an_entry_with_no_company(seeded: Path):
    _account(seeded)
    result = invoke(seeded, "watch", "add", " | Colossus", "--user", "alice@example.com")
    assert result.exit_code != 0
    assert "names no company" in result.output


def test_watch_add_is_idempotent_on_the_normalized_key(seeded: Path):
    _account(seeded)
    user = ["--user", "alice@example.com"]
    assert invoke(seeded, "watch", "add", "Microsoft Corporation", *user).exit_code == 0
    again = json.loads(invoke(seeded, "--json", "watch", "add", "Microsoft", *user).output)
    assert again["created"] is False
    assert len(json.loads(invoke(seeded, "--json", "watch").output)["watching"]) == 1


def test_two_accounts_can_watch_the_same_company_from_the_cli(seeded: Path):
    """Per-account uniqueness, from the side an operator actually types."""
    _account(seeded, "alice@example.com")
    _account(seeded, "bob@example.com")
    assert invoke(seeded, "watch", "add", "xAI", "--user", "alice@example.com").exit_code == 0
    assert invoke(seeded, "watch", "add", "xAI", "--user", "bob@example.com").exit_code == 0

    everyone = json.loads(invoke(seeded, "--json", "watch").output)["watching"]
    assert len(everyone) == 2
    assert {w["owner"] for w in everyone} == {"alice@example.com", "bob@example.com"}

    hers = json.loads(invoke(seeded, "--json", "watch", "--user", "alice@example.com").output)
    assert len(hers["watching"]) == 1


def test_digest_scopes_to_one_account(seeded: Path):
    """`digest --user` is what reproduces the page that person sees."""
    _account(seeded, "alice@example.com")
    _account(seeded, "bob@example.com")
    invoke(seeded, "watch", "add", "xAI", "--user", "alice@example.com")

    hers = json.loads(
        invoke(seeded, "--json", "digest", "--days", "36500", "--user", "alice@example.com").output
    )
    assert hers["watching_everything"] is False
    assert hers["projects_watched"] == 1

    # Bob is watching nothing, so his page is empty. It used to be the whole
    # database, which made two people who had both named nothing look identical —
    # indistinguishable from a list leaking between them. Migration 0022 inverted
    # it; `tracker watch all --on` is how somebody asks for all of it.
    his = json.loads(
        invoke(seeded, "--json", "digest", "--days", "36500", "--user", "bob@example.com").output
    )
    assert his["watching_everything"] is False
    assert his["projects_watched"] == 0


# --- accounts ---------------------------------------------------------------


def test_users_lists_nothing_and_says_what_that_means(seeded: Path):
    """Zero accounts is the state a fresh install is in, not a warning."""
    result = invoke(seeded, "users")
    assert result.exit_code == 0
    assert "no accounts" in result.output
    assert "tracker users add" in result.output


def test_users_lists_who_exists_and_how_much_they_watch(seeded: Path):
    _account(seeded, "alice@example.com")
    invoke(seeded, "watch", "add", "xAI", "--user", "alice@example.com")

    payload = json.loads(invoke(seeded, "--json", "users").output)
    assert [a["email"] for a in payload["accounts"]] == ["alice@example.com"]
    assert payload["accounts"][0]["watches"] == 1
    assert payload["accounts"][0]["last_seen_at"] is None, "created, never signed in"


def test_users_rm_takes_the_watchlist_with_it(seeded: Path):
    _account(seeded, "alice@example.com")
    invoke(seeded, "watch", "add", "xAI", "--user", "alice@example.com")

    removed = invoke(seeded, "users", "rm", "alice@example.com", "--yes")
    assert removed.exit_code == 0
    assert "last account" in removed.output, "and it says what that changed"
    assert json.loads(invoke(seeded, "--json", "watch").output)["watching"] == []


def test_users_rm_names_the_accounts_that_exist(seeded: Path):
    _account(seeded, "alice@example.com")
    result = invoke(seeded, "users", "rm", "nobody@example.com", "--yes")
    assert result.exit_code != 0
    assert "alice@example.com" in result.output


def test_an_invite_prints_a_code_once_and_stores_only_its_hash(seeded: Path):
    payload = json.loads(invoke(seeded, "--json", "users", "invite", "--note", "carol").output)
    code = payload["code"]
    assert code and payload["expires_at"]

    from sqlalchemy import select

    from tracker.db import open_db, session_scope
    from tracker.models import Invite

    with session_scope(open_db(seeded), commit=False) as session:
        row = session.scalars(select(Invite)).one()
        stored, note = row.code_hash, row.note
    assert code not in stored, "the code itself is never written down"
    assert note == "carol"

    # And it shows up as outstanding, so a fortnight later it is still findable.
    listed = json.loads(invoke(seeded, "--json", "users").output)
    assert [i["note"] for i in listed["invites_outstanding"]] == ["carol"]


def test_the_password_is_never_a_flag(seeded: Path):
    """It would land in shell history and in `ps`. `users add` prompts instead."""
    from tracker.webui import catalog

    for name in ("users add", "users passwd"):
        command = catalog.by_name()[name]
        assert not any("password" in flag.name for flag in command.flags), name


def test_managing_accounts_is_blocked_from_the_console_and_the_tui(seeded: Path):
    """`getpass` with no stdin would hold the single run slot until the timeout.

    And the other reason: a page that can widen its own audience is a page that
    decides who may read it, which is the same argument `cloudflare` makes.
    """
    from tracker.webui import catalog

    for name in (
        "users",
        "users add",
        "users passwd",
        "users rm",
        "users invite",
        "users show",
        "users edit",
        "users disable",
        "users enable",
        "users signout",
        "users admin",
        "users notify",
    ):
        assert catalog.by_name()[name].blocked, f"{name} is runnable from a browser"


def test_digest_reads_the_whole_database_with_no_watchlist(seeded: Path):
    payload = json.loads(invoke(seeded, "--json", "digest", "--days", "36500").output)
    assert payload["watching_everything"] is True
    assert payload["projects_watched"] == 3


def test_digest_refuses_a_since_it_cannot_parse(seeded: Path):
    result = invoke(seeded, "digest", "--since", "last tuesday")
    assert result.exit_code != 0
    assert "ISO date" in result.output


def test_digest_notify_prints_nothing_and_exits_1_on_a_quiet_night(seeded: Path):
    """A nightly job pipes this into a mailer, so silence has to be the default.

    The seed carries no milestone anywhere near the notification bar, so this is
    also the assertion that the bar is not accidentally letting everything past.
    """
    result = invoke(seeded, "digest", "--notify", "--whole-database", "--days", "36500")
    assert result.exit_code == 1
    assert result.output.strip() == ""


def test_digest_notify_prints_what_crosses_the_bar(initialized: Path):
    """An energisation is one of the five things worth interrupting somebody for."""
    import datetime as when

    from tracker.db import open_db, session_scope
    from tracker.models import Event, Project

    with session_scope(open_db(initialized, readonly=False)) as session:
        project = Project(name="Colossus", company="xAI", city="Memphis", state="TN", dedup_key="k")
        session.add(project)
        session.flush()
        session.add(
            Event(
                project_id=project.id,
                event_date=when.date.today() - when.timedelta(days=1),
                event_type="energized",
                description="Site energized.",
                quote="The site was energized on Friday.",
                created_at=when.datetime.now(),
            )
        )

    result = invoke(initialized, "digest", "--notify", "--whole-database", "--days", "2")
    assert result.exit_code == 0
    assert "energized" in result.output

    as_markdown = invoke(
        initialized, "digest", "--notify", "--whole-database", "--markdown", "--days", "2"
    )
    assert as_markdown.exit_code == 0
    assert as_markdown.output.startswith("# 1 update(s) worth telling you about")
    # A notification says the thing and gets out of the way: no scope line, no
    # tallies, none of the page's furniture.
    assert "Watching:" not in as_markdown.output


def test_digest_markdown_carries_both_dates(initialized: Path):
    """The window is on when it was reported; the line says when it happened too."""
    import datetime as when

    from tracker.db import open_db, session_scope
    from tracker.models import Event, Project, Source

    with session_scope(open_db(initialized, readonly=False)) as session:
        project = Project(name="Colossus", company="xAI", city="Memphis", state="TN", dedup_key="k")
        session.add(project)
        session.flush()
        session.add(
            Source(
                project_id=project.id,
                url="https://trade.example/late",
                source_type="trade_press",
                fetched_at=when.datetime.now(),
                published_at=when.datetime.now() - when.timedelta(days=1),
            )
        )
        session.flush()
        happened = when.date.today() - when.timedelta(days=40)
        session.add(
            Event(
                project_id=project.id,
                source_id=project.sources[0].id,
                event_date=happened,
                event_type="land_acquired",
                description="Bought the land.",
                quote="The company bought the site in August.",
                created_at=when.datetime.now(),
            )
        )

    out = invoke(initialized, "digest", "--markdown", "--days", "2").output
    assert happened.isoformat() in out and "reported" in out


# --- duplicates resolve ----------------------------------------------------


def test_duplicates_resolve_refuses_when_nothing_can_decide(seeded: Path):
    """No key, no keyboard: say so rather than reporting "0 pairs settled"."""
    result = invoke(seeded, "duplicates", "resolve", "--no-llm", "--no-ask")
    assert result.exit_code != 0
    assert "nothing can decide" in result.output


def test_duplicates_resolve_dry_run_writes_nothing(initialized: Path, monkeypatch):
    """The calls are still paid for; the database is not touched."""
    import json as _json

    from tracker import dupresolve
    from tracker.db import open_db, session_scope
    from tracker.models import CapacityBlock, NotDuplicate, Project, Source

    with session_scope(open_db(initialized, readonly=False)) as session:
        for i, company in enumerate(("Crusoe", "Oracle")):
            project = Project(
                name="Stargate Abilene",
                company=company,
                city="Abilene",
                state="TX",
                dedup_key=f"k{i}",
            )
            session.add(project)
            session.flush()
            session.add(
                Source(
                    project_id=project.id,
                    url=f"https://trade.example/{i}",
                    source_type="trade_press",
                    excerpt="One campus in Abilene.",
                )
            )
            session.add(
                CapacityBlock(
                    project_id=project.id, label="Building 1", block_key="stingray", mw=70.0
                )
            )

    reply = _json.dumps({"verdict": "different", "confidence": 0.95, "reason": "two builds"})

    class _Model:
        def complete(self, **_kwargs):
            class R:
                text = reply
                model = "test-model"

            return R()

    monkeypatch.setattr("tracker.llm.judgement_extractor", lambda *a, **k: _Model())

    # `--no-agent` names the path this test exercises. `_Model` offers only
    # `complete`, which is the fixed-menu judge; the agent path needs `converse`
    # and is covered by the test below.
    result = invoke(initialized, "duplicates", "resolve", "--dry-run", "--no-agent")
    assert result.exit_code == 0, result.output
    assert "ruled out" in result.output
    assert "nothing was written" in result.output

    with session_scope(open_db(initialized), commit=False) as session:
        assert session.query(NotDuplicate).count() == 0, "--dry-run must not park anything"
        assert session.query(Project).count() == 2, "--dry-run must not merge anything"

    # That the write path writes is `tests/test_dupresolve.py`'s job — a second
    # writing command in this process would trip the single-writer lock, which
    # `atexit` only releases when the process ends.
    assert dupresolve.MERGE_CONFIDENCE > dupresolve.MIN_CONFIDENCE


# --- coverage: the operators we should hold ---------------------------------


def test_coverage_on_an_empty_database_calls_everything_absent(initialized: Path):
    result = invoke(initialized, "coverage")
    assert result.exit_code == 0, result.output
    assert "with no row at all" in result.output
    assert "Nebius" in result.output, "the roster is read even with nothing to compare against"


def test_coverage_finds_the_seeded_operators(seeded: Path):
    result = invoke(seeded, "coverage", "--covered")
    assert result.exit_code == 0, result.output
    assert "Microsoft" in result.output
    assert "Crusoe" in result.output


def test_coverage_names_the_absent_operators_in_the_next_hint(seeded: Path):
    result = invoke(seeded, "coverage")
    assert "tracker prospect" in result.output


def test_coverage_json_is_parseable_on_an_empty_database(initialized: Path):
    result = invoke(initialized, "--json", "coverage")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["projects"] == 0
    assert payload["unrostered"] == []
    assert {"name", "kind", "status", "projects"} <= set(payload["operators"][0])


def test_coverage_kind_filter_still_reports_the_whole_unrostered_tail(seeded: Path):
    """The reverse gap does not depend on --kind.

    Measuring it against a filtered roster reported every landlord we hold as
    unrostered the moment somebody asked to see the neoclouds.
    """
    result = invoke(seeded, "--json", "coverage", "--kind", "neocloud")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert {row["kind"] for row in payload["operators"]} == {"neocloud"}
    assert payload["unrostered"] == [], (
        "Microsoft and xAI are rostered as a hyperscaler and an ai_lab; asking to see "
        "the neoclouds must not reclassify them as operators nobody claims"
    )


def test_coverage_rejects_an_unknown_kind(initialized: Path):
    result = invoke(initialized, "coverage", "--kind", "hyperscalar")
    assert result.exit_code == 2
    assert "hyperscaler" in result.output


def test_coverage_rejects_an_unknown_status(initialized: Path):
    result = invoke(initialized, "coverage", "--status", "missing")
    assert result.exit_code == 2
    assert "absent" in result.output


def test_coverage_reports_a_broken_roster(initialized: Path, tmp_path: Path):
    bad = tmp_path / "operators.toml"
    bad.write_text('[[operator]]\nname = "X"\nkind = "nonsense"\n', encoding="utf-8")
    result = invoke(initialized, "coverage", "--roster", str(bad))
    assert result.exit_code == 2
    assert "nonsense" in result.output


def test_coverage_does_not_write(initialized: Path, logical_snapshot):
    before = logical_snapshot(initialized)
    assert invoke(initialized, "coverage").exit_code == 0
    assert logical_snapshot(initialized) == before


# --- prospect ---------------------------------------------------------------


def test_prospect_refuses_an_operator_not_in_the_roster(initialized: Path, monkeypatch):
    set_key(monkeypatch)
    result = invoke(initialized, "prospect", "Wintermute Compute", "--skip-archive")
    assert result.exit_code == 2
    assert "operators.toml" in result.output


def test_prospect_with_no_backend_at_all_says_so(initialized: Path):
    """No search key and no archives is the one configuration it cannot work in."""
    result = invoke(initialized, "prospect", "--skip-archive")
    assert result.exit_code == 2
    assert "no search backend" in result.output or "nothing to prospect with" in result.output


def test_prospect_without_a_key_still_runs_the_templated_half(
    initialized: Path, monkeypatch, tmp_path
):
    """A keyless install prospects the archives, and says that is what it is doing."""
    from tracker.ingest import enrich as enrich_mod

    monkeypatch.setattr(
        enrich_mod, "sweep_archives", lambda *a, **k: enrich_mod.ArchiveSweep(candidates=[])
    )
    result = invoke(initialized, "prospect", "--limit", "1")
    assert result.exit_code == 0, result.output
    # "no LLM available", not "no API key": since providers became plural the
    # message stopped claiming to know which half is missing.
    assert "no LLM available" in result.output
    assert "no search backend" in result.output


# --- sync as the master command --------------------------------------------


def test_sync_numbers_the_phases_it_actually_runs(initialized: Path, monkeypatch):
    """Labels are 1/5..5/5 so a long run is legible while it happens."""
    set_key(monkeypatch)
    result = invoke(initialized, "sync", "--skip-discover", "--skip-refresh", "--limit", "1")
    assert result.exit_code == 0, result.output
    assert "1/5 discover" in result.output
    assert "2/5 extract new" in result.output
    assert "3/5 refresh existing" in result.output
    assert "4/5 settle" in result.output
    assert "5/5 projects" in result.output
    assert "sync complete" in result.output


def test_a_phase_not_asked_for_is_absent_from_the_count(initialized: Path, monkeypatch):
    """Rather than shown as skipped on every ordinary run.

    "2/7 prospect — skipped" every time would train a reader to ignore the labels,
    and the point of numbering is that somebody watching knows what is left.
    """
    set_key(monkeypatch)
    result = invoke(initialized, "sync", "--skip-discover", "--skip-refresh")
    assert "prospect" not in result.output.split("sync complete")[0].replace("tracker prospect", "")
    assert "/5 " in result.output


def test_sync_skipping_derive_drops_the_settle_phase(initialized: Path, monkeypatch):
    set_key(monkeypatch)
    result = invoke(initialized, "sync", "--skip-discover", "--skip-refresh", "--skip-derive")
    assert result.exit_code == 0, result.output
    assert "1/4 discover" in result.output
    assert "settle" not in result.output


def test_sync_settles_what_the_citations_imply(seeded: Path, monkeypatch):
    set_key(monkeypatch)
    result = invoke(seeded, "sync", "--skip-discover", "--skip-refresh")
    assert result.exit_code == 0, result.output
    assert "4/5 settle" in result.output
    assert "citations imply" in result.output


def test_sync_asks_for_the_enrich_phase_by_number(seeded: Path, monkeypatch):
    """--enrich N adds a phase; without it the phase does not exist.

    The numbering is the subject, so the two things in that phase that go outside
    are kept from going: the archive sweep, which walked every configured sitemap
    for real and took 117 s of the suite, and the agent pass, which is on by
    default and asked the provider about the chosen row with a fake key.
    """
    from tracker.ingest import enrich as enrich_mod

    set_key(monkeypatch)
    monkeypatch.setattr(
        enrich_mod, "sweep_archives", lambda *a, **k: enrich_mod.ArchiveSweep(candidates=[])
    )
    result = invoke(
        seeded,
        "sync",
        "--skip-discover",
        "--skip-refresh",
        "--enrich",
        "1",
        "--enrich-budget",
        "0",
        "--no-agent",
    )
    assert result.exit_code == 0, result.output
    assert "4/6 enrich" in result.output


def test_sync_prospect_phase_reports_a_broken_roster_without_dying(initialized: Path, monkeypatch):
    """One phase's bad config must not lose the work of the phases before it."""
    set_key(monkeypatch)
    from tracker import roster as roster_mod

    def boom(*_a, **_k):
        raise roster_mod.RosterError("no operator roster at nowhere/operators.toml")

    monkeypatch.setattr(roster_mod, "load", boom)
    result = invoke(initialized, "sync", "--skip-discover", "--skip-refresh", "--prospect", "2")
    assert result.exit_code == 0, result.output
    assert "prospect skipped" in result.output
    assert "sync complete" in result.output


def test_the_search_phase_leaves_the_phase_plan_intact(initialized: Path, monkeypatch):
    """A later phase must still know its own number after search has run.

    This is a regression test for a real production failure, and for the reason
    the whole suite missed it. Every other `sync` test runs keyless, so `--search`
    resolves to 0 and the search block never executes at all; the bug therefore
    sat behind 2,954 passing tests and only appeared on the host, after the run
    had already paid for sixty searches.

    What broke: the search block named its list of planned queries `plan`, which
    is also the name of the phase list built before the run starts and read by
    `step()` for every phase afterwards. Prospect then died with
    "'prospect' is not in list" and took extract, refresh, enrich and settle with
    it.

    So this asserts the thing that actually matters -- the run completes and the
    phases after search are still numbered -- rather than asserting the absence of
    one variable name.
    """
    from tracker.config import get_settings
    from tracker.ingest import search as srch

    set_key(monkeypatch)
    monkeypatch.setenv("TRACKER_SERPER_API_KEY", "test-search-key")
    get_settings.cache_clear()

    # No network, and no dependency on what the roster or the templates hold.
    monkeypatch.setattr(srch, "build_provider", lambda *a, **k: object())
    monkeypatch.setattr(
        srch,
        "plan_queries",
        lambda *a, **k: (
            [
                srch.PlannedQuery(
                    text="Loudoun County Virginia data center rezoning application",
                    template="rezoning",
                    place=srch.Place(
                        slug="loudoun-va",
                        phrase="Loudoun County Virginia",
                        state="VA",
                        kind="county",
                        projects=3,
                    ),
                )
            ],
            [],
        ),
    )
    monkeypatch.setattr(srch, "run", lambda *a, **k: (srch.SearchReport(), []))

    # Prospect itself is stubbed for the same reason: this test is about the phase
    # numbering surviving, not about what prospect finds, and the real one spends
    # an LLM call that the fake key cannot answer. So is the archive sweep the
    # phase runs before it, which otherwise walks every configured sitemap for
    # real — 106 s of the suite.
    from tracker import prospect as prospect_mod
    from tracker.ingest import enrich as enrich_mod

    monkeypatch.setattr(prospect_mod, "run", lambda *a, **k: prospect_mod.ProspectReport())
    monkeypatch.setattr(
        enrich_mod, "sweep_archives", lambda *a, **k: enrich_mod.ArchiveSweep(candidates=[])
    )

    result = invoke(
        initialized, "sync", "--skip-discover", "--skip-refresh", "--prospect", "1", "--search", "1"
    )

    assert result.exit_code == 0, result.output
    assert "prospect" in result.output
    assert "sync complete" in result.output
    assert "is not in list" not in result.output


def test_sync_points_at_coverage_when_it_did_not_prospect(initialized: Path, monkeypatch):
    """The gap `sync` cannot otherwise see: operators never in the database at all."""
    set_key(monkeypatch)
    result = invoke(initialized, "sync", "--skip-discover", "--skip-refresh")
    assert "tracker coverage" in result.output


def test_full_sets_the_phases_that_are_otherwise_off(initialized: Path, monkeypatch):
    set_key(monkeypatch)
    from tracker.ingest import enrich as enrich_mod

    monkeypatch.setattr(
        enrich_mod, "sweep_archives", lambda *a, **k: enrich_mod.ArchiveSweep(candidates=[])
    )
    result = invoke(initialized, "sync", "--full", "--skip-discover", "--skip-refresh")
    assert result.exit_code == 0, result.output
    assert "prospect" in result.output
    assert "/7 " in result.output, "seven phases with everything on"


def test_full_does_not_overrule_a_number_given_beside_it(initialized: Path, monkeypatch):
    """`--full --prospect 1` means one operator, not five."""
    set_key(monkeypatch)
    from tracker.ingest import enrich as enrich_mod

    monkeypatch.setattr(
        enrich_mod, "sweep_archives", lambda *a, **k: enrich_mod.ArchiveSweep(candidates=[])
    )
    result = invoke(
        initialized,
        "sync",
        "--full",
        "--prospect",
        "1",
        "--skip-discover",
        "--skip-refresh",
        "--enrich",
        "1",
        "--enrich-budget",
        "0",
    )
    assert result.exit_code == 0, result.output
    assert "chasing 1 operator(s)" in result.output


def test_digest_notify_refuses_an_empty_watchlist(seeded: Path):
    """The fallback that makes the page useful makes the mail a firehose.

    A page is opened deliberately, so showing everything until somebody configures
    a list teaches them what it is for. Mail arrives uninvited. Measured on the live
    database at the time this was written: two accounts, zero watch rows, 193
    projects that had moved in the window.

    Nothing may reach stdout, or a cron piped into a mailer sends the refusal.
    """
    result = invoke(seeded, "digest", "--notify", "--days", "36500")
    assert result.exit_code == 2
    assert result.stdout.strip() == "", "a refusal must not become the mail"


def test_digest_notify_caps_a_burst_and_says_how_many_it_held(initialized: Path):
    """Ingest arrives in bursts by nature — one sync produced 135 notifiable
    signals in a night — so the recency gate reduces the worst night without
    flattening it. What the cap holds back is counted, never silently dropped: a
    cap that hides its own effect reads as "that was everything"."""
    import datetime as when

    from tracker import feed
    from tracker.db import open_db, session_scope
    from tracker.models import Event, Project

    over = feed.NOTIFY_MAX_ITEMS + 5
    with session_scope(open_db(initialized, readonly=False)) as session:
        for n in range(over):
            project = Project(
                name=f"Site {n}",
                company=f"Operator {n}",
                city="Memphis",
                state="TN",
                dedup_key=f"k{n}",
            )
            session.add(project)
            session.flush()
            session.add(
                Event(
                    project_id=project.id,
                    event_date=when.date.today() - when.timedelta(days=1),
                    event_type="energized",
                    description=f"Site {n} energized.",
                    quote=f"Site {n} was energized on Friday.",
                    created_at=when.datetime.now(),
                )
            )

    result = invoke(initialized, "digest", "--notify", "--whole-database", "--days", "2")
    assert result.exit_code == 0
    assert result.output.count("energized") >= feed.NOTIFY_MAX_ITEMS
    assert f"and {over - feed.NOTIFY_MAX_ITEMS} more this window" in result.output
    assert "tracker digest --days" in result.output, "and it has to say how to see them"


# --- notify: the commands exist, and reach the template ------------------------


def _seed_watcher(db: Path, *, email: str = "reader@example.com", events: int = 3) -> None:
    """One account watching Nscale, with `events` energisations on its projects."""
    import datetime as when

    from tracker import accounts, watchlist
    from tracker.db import open_db, session_scope
    from tracker.models import Event, Project, utcnow

    with session_scope(open_db(db, readonly=False)) as session:
        account = accounts.create(session, email, "correct horse battery", name="Reader")
        watchlist.add(session, "Nscale", account_id=account.id)
        for n in range(events):
            project = Project(
                name=f"Monarch {n}",
                company="Nscale",
                city=f"Town{n}",
                state="WV",
                dedup_key=f"nscale|city:town{n}|WV",
                phase="construction",
                confidence=2,
            )
            session.add(project)
            session.flush()
            session.add(
                Event(
                    project_id=project.id,
                    event_date=when.date.today() - when.timedelta(days=1),
                    event_type="energized",
                    description=f"Monarch {n} energized.",
                    quote=f"Monarch {n} was energized on Friday.",
                    created_at=utcnow(),
                    recorded_at=utcnow(),
                )
            )


def test_notify_commands_are_registered(initialized: Path):
    """The gap that let a broken build pass: `tracker/notify.py` was fully tested
    while `tracker notify send` did not exist as a command at all — the functions
    had been defined below `if __name__ == "__main__"`, so `python -m tracker.cli`
    ran `main()` before the decorators had executed. Module tests cannot see that;
    only invoking the CLI can.
    """
    result = invoke(initialized, "notify", "--help")
    assert result.exit_code == 0, result.output
    assert "preview" in result.output
    assert "send" in result.output
    assert "status" in result.output


def test_notify_preview_renders_every_update_and_sends_nothing(initialized: Path, tmp_path: Path):
    _seed_watcher(initialized, events=3)
    out = tmp_path / "mail.html"

    result = invoke(initialized, "notify", "preview", "--out", str(out))

    assert result.exit_code == 0, result.output
    body = out.read_text(encoding="utf-8")
    for n in range(3):
        assert f"Monarch {n}" in body
    assert "not listed" not in body, "the email is never truncated"


def test_notify_send_dry_run_names_the_recipient_and_sends_nothing(initialized: Path):
    """A dry run needs no key, opens no socket and records nothing — the ways a
    "safe" preview stops being safe."""
    _seed_watcher(initialized, events=2)

    result = invoke(initialized, "notify", "send", "--dry-run")

    assert result.exit_code == 0, result.output
    assert "reader@example.com" in result.output
    assert "would send updates" in result.output
    again = invoke(initialized, "notify", "send", "--dry-run")
    assert "would send updates" in again.output, "a dry run used nobody's updates up"


def test_notify_send_still_accepts_the_old_days_flag(initialized: Path):
    """A scheduler written before the ledger passes `--days`; it must keep working."""
    _seed_watcher(initialized, events=1)
    result = invoke(initialized, "notify", "send", "--dry-run", "--days", "3")
    assert result.exit_code == 0, result.output


def test_notify_send_without_a_key_says_which_variable(initialized: Path):
    _seed_watcher(initialized, events=1)
    result = invoke(initialized, "notify", "send")
    assert result.exit_code == 2
    assert "TRACKER_RESEND_API_KEY" in result.output


def test_notify_send_records_what_it_sent_and_status_shows_it(initialized: Path, monkeypatch):
    """The whole path from the command to the ledger and back, with a fake Resend."""
    from tracker import notify

    sent: list[str] = []

    class Fake:
        def __init__(self, settings=None) -> None:
            pass

        def send(self, *, to, subject, html_body, text_body, idempotency_key=None):
            sent.append(to)
            return "msg_1"

    monkeypatch.setattr(notify, "ResendTransport", Fake)
    _seed_watcher(initialized, events=2)

    result = invoke(initialized, "notify", "send")
    assert result.exit_code == 0, result.output
    assert sent == ["reader@example.com"]

    status = invoke(initialized, "notify", "status")
    assert status.exit_code == 0, status.output
    assert "reader@example.com" in status.output
    assert "sent" in status.output

    again = invoke(initialized, "notify", "send")
    assert sent == ["reader@example.com"], "one email a day"
    assert "already emailed today" in again.output


def test_notify_send_exits_2_when_anybody_failed(initialized: Path, monkeypatch):
    from tracker import notify

    class Refuses:
        def __init__(self, settings=None) -> None:
            pass

        def send(self, *, to, subject, html_body, text_body, idempotency_key=None):
            raise notify.EmailError("Resend returned HTTP 422: invalid recipient")

    monkeypatch.setattr(notify, "ResendTransport", Refuses)
    _seed_watcher(initialized, events=1)

    result = invoke(initialized, "notify", "send")
    assert result.exit_code == 2
    assert "FAILED" in result.output


def test_notify_status_lists_the_consoles_account_emails(initialized: Path):
    from tracker.db import open_db, session_scope
    from tracker.models import AccountMail, utcnow

    with session_scope(open_db(initialized, readonly=False)) as session:
        session.add(
            AccountMail(
                email="new@example.com",
                purpose="confirm",
                status="failed",
                attempts=4,
                error="Resend returned HTTP 503",
                created_at=utcnow(),
            )
        )

    result = invoke(initialized, "notify", "status")

    assert result.exit_code == 0, result.output
    assert "account emails" in result.output
    assert "new@example.com" in result.output and "HTTP 503" in result.output
    data = json.loads(invoke(initialized, "--json", "notify", "status").output)
    assert data["account_mail"][0]["purpose"] == "confirm"


def test_notify_preview_is_quiet_for_an_account_watching_nothing(initialized: Path):
    """Exit 1, not a refusal: an account with no watchlist gets no email, and there
    is simply nothing to preview."""
    from tracker import accounts
    from tracker.db import open_db, session_scope

    with session_scope(open_db(initialized, readonly=False)) as session:
        accounts.create(session, "nolist@example.com", "correct horse battery")

    result = invoke(initialized, "notify", "preview")
    assert result.exit_code == 1
    assert "no watchlist" in result.output


def test_notify_preview_refuses_an_account_watching_everything(initialized: Path):
    """Wanting the whole database on a page is a reasonable thing to turn on;
    having it rendered as mail every morning is a firehose, so `preview` says so
    rather than building a message about every project that moved.
    """
    from tracker import accounts
    from tracker.db import open_db, session_scope

    with session_scope(open_db(initialized, readonly=False)) as session:
        account = accounts.create(session, "all@example.com", "correct horse battery")
        account.watch_all = True

    result = invoke(initialized, "notify", "preview", "--user", "all@example.com")
    assert result.exit_code == 2
    assert "watches the whole database" in result.output


def test_backfill_dates_does_not_count_filings_among_the_pages_it_would_request(
    initialized: Path,
):
    """A filing is dated from SEC's record a company at a time and never fetched, so 250
    of them are not "250 pages across third-party hosts" and must not stop a run for
    want of `--yes`. The shipped placeholder User-Agent keeps the lookup itself offline,
    so this also runs the SEC rung through the command, as the nightly loop does."""
    from tracker.db import init_db, session_scope
    from tracker.models import IngestUrl

    engine, _ = init_db(initialized)
    with session_scope(engine) as session:
        for n in range(250):
            session.add(
                IngestUrl(
                    url=f"https://www.sec.gov/Archives/edgar/data/1326801/000162828026{n:06d}/x.htm",
                    run_id="t",
                    status="discovered",
                )
            )

    result = invoke(initialized, "backfill", "dates", "--refetch", "--limit", "0")

    assert result.exit_code == 0, result.output
    assert "would be requested" not in result.output
    assert "dated from SEC's filing record" in result.output
    assert "SEC filings it gave no date for" in result.output
