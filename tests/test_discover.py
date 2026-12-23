"""Feed discovery: parsing, two-tier filtering, and queueing.

Entirely offline — feeds come from fixture XML through an injected fetcher.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import tomllib
from pathlib import Path

import pytest
from sqlalchemy import select

from tracker.ingest import discover
from tracker.ingest.discover import (
    Candidate,
    DiscoverError,
    DiscoverReport,
    FeedSpec,
    FilterSpec,
    default_feeds_path,
    drop_pending,
    load_config,
    parse_feed,
    pending,
    queue_candidates,
    select_candidates,
)
from tracker.ingest.fetch import FetchResult, cache_path
from tracker.models import IngestUrl, utcnow
from tracker.vocab import PENDING_URL_STATUS

FIXTURES = Path(__file__).parent / "fixtures"
NOW = dt.datetime(2026, 7, 25, 12, 0, 0)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeFeedFetcher:
    """Serves fixture XML for whatever URL is asked for."""

    def __init__(self, mapping: dict[str, str | None]) -> None:
        self.mapping = mapping
        self.calls: list[str] = []

    async def fetch(self, url: str) -> FetchResult:
        self.calls.append(url)
        body = self.mapping.get(url)
        if body is None:
            return FetchResult(url, False, error="HTTP 404", status=404, fetched_at=NOW, via="feed")
        return FetchResult(url, True, markdown=body, status=200, fetched_at=NOW, via="feed")


# --- Shipped configuration --------------------------------------------------


def test_shipped_feeds_toml_is_valid():
    feeds, spec = load_config()
    assert feeds, "seed/feeds.toml defines no feeds"
    assert all(f.url.startswith("https://") for f in feeds)
    assert spec.topic and spec.signal


def test_shipped_feeds_have_unique_names():
    feeds, _ = load_config()
    names = [f.name for f in feeds]
    assert len(names) == len(set(names))


def test_only_specialist_feeds_imply_the_topic():
    """A general outlet must still prove an article is about data centers.

    Deliberately an exact allowlist rather than a rule. `topic_implied` switches
    off half the filter, so every addition should be an argued decision that fails
    this test until someone writes the argument down — which is what the comments
    below are. A rule-shaped assertion would let a general outlet in silently.
    """
    feeds, _ = load_config()
    implied = {f.name for f in feeds if f.topic_implied}
    assert implied == {
        # Publications that cover nothing but data centers. The first two are
        # closed, and listed anyway: re-opening one restores exactly this setting.
        "datacenterdynamics",
        "datacenterfrontier",
        "datacenterknowledge",
        # Pure-play operators' own newsrooms, like the [[sitemap]] entries.
        "qts-newsroom",
        "flexential-news",
        # Not `bisnow-latest`: Bisnow's data-center vertical had a feed of its own,
        # and the feed that replaced it carries every property type.
    }


def test_shipped_feeds_cover_both_trade_press_and_company_sources():
    """Corroboration needs independent domains, so one kind of feed is not enough."""
    feeds, _ = load_config()
    kinds = {f.source_type for f in feeds}
    assert "trade_press" in kinds
    assert "company_filing" in kinds


def test_feeds_path_is_independent_of_cwd(tmp_path, monkeypatch):
    before = default_feeds_path()
    monkeypatch.chdir(tmp_path)
    assert default_feeds_path() == before


def test_missing_config_says_what_is_expected(tmp_path: Path):
    with pytest.raises(DiscoverError, match="\\[\\[feed\\]\\]"):
        load_config(tmp_path / "nope.toml")


def test_invalid_toml_is_reported(tmp_path: Path):
    bad = tmp_path / "bad.toml"
    bad.write_text("[[feed]\nurl = ", encoding="utf-8")
    with pytest.raises(DiscoverError, match="not valid TOML"):
        load_config(bad)


def test_config_without_both_filter_tiers_is_refused(tmp_path: Path):
    """An empty tier would discard everything, since both must match."""
    partial = tmp_path / "partial.toml"
    partial.write_text(
        '[[feed]]\nurl = "https://a.test/rss"\n[filter]\ntopic = ["data cent"]\n',
        encoding="utf-8",
    )
    with pytest.raises(DiscoverError, match="both `topic` and `signal`"):
        load_config(partial)


# --- Closed feeds -----------------------------------------------------------
#
# Measured 2026-10-02: thirteen feeds answered every client with a Cloudflare
# challenge, whatever its User-Agent or TLS fingerprint. `closed` keeps them in the
# file — so `tracker feeds` does not propose them back, and re-opening is one line —
# without a request that can only fail, or a failure line that would always be lit.

_CLOSED_CONFIG = """
[[feed]]
name = "open"
url = "https://a.test/rss"

[[feed]]
name = "refused"
url = "https://refused.test/feed/"
closed = "2026-10-02: Cloudflare challenge on every page"

[[feed]]
name = "reopened"
url = "https://b.test/feed/"
closed = false

[[feed]]
name = "unexplained"
url = "https://c.test/feed/"
closed = true

[filter]
topic = ["data cent*"]
signal = ["campus*"]

[[sitemap]]
name = "refused-archive"
url = "https://refused.test/sitemap.xml"
closed = "2026-10-02: Cloudflare challenge on every page"

[[sitemap]]
name = "open-archive"
url = "https://a.test/sitemap.xml"
"""


def _closed_config(tmp_path: Path) -> Path:
    path = tmp_path / "feeds.toml"
    path.write_text(_CLOSED_CONFIG, encoding="utf-8")
    return path


def test_closed_carries_its_reason_and_false_means_open(tmp_path: Path):
    feeds = {f.name: f for f in load_config(_closed_config(tmp_path))[0]}
    assert feeds["open"].closed is None
    assert feeds["refused"].closed == "2026-10-02: Cloudflare challenge on every page"
    assert feeds["reopened"].closed is None, "`closed = false` re-opens, like deleting it"
    assert feeds["unexplained"].closed == discover.UNEXPLAINED_CLOSURE

    sitemaps = {s.name: s for s in discover.load_sitemaps(_closed_config(tmp_path))}
    assert sitemaps["refused-archive"].closed
    assert sitemaps["open-archive"].closed is None


def test_a_closed_feed_is_not_polled_and_not_counted_as_failed(session, tmp_path: Path):
    """Thirteen failures a night that everybody expects teach a reader to stop
    reading the line — and then the fourteenth, which nobody expected, is missed.
    (The weekly check does ask a closed feed; it is turned off here and tested on
    its own below.)"""
    fetcher = FakeFeedFetcher(
        {
            "https://a.test/rss": fixture("feed_rss.xml"),
            "https://b.test/feed/": fixture("feed_atom.xml"),
        }
    )
    report, _ = discover.run(
        session,
        feeds_path=_closed_config(tmp_path),
        fetcher=fetcher,
        since_days=None,
        probe=False,
        sitemaps=False,
    )

    assert "https://refused.test/feed/" not in fetcher.calls
    assert "https://c.test/feed/" not in fetcher.calls
    assert set(fetcher.calls) == {"https://a.test/rss", "https://b.test/feed/"}
    assert report.feeds_polled == 2
    assert report.feeds_failed == 0
    assert report.closed == [
        ("refused", "2026-10-02: Cloudflare challenge on every page"),
        ("unexplained", discover.UNEXPLAINED_CLOSURE),
    ]
    assert ("feeds closed", 2) in report.as_rows()


async def test_a_closed_archive_is_not_walked(tmp_path: Path):
    fetcher = FakeFeedFetcher({"https://a.test/sitemap.xml": fixture("feed_sitemap.xml")})
    specs = discover.load_sitemaps(_closed_config(tmp_path))
    _, problems = await discover.sweep_sitemaps(specs, fetcher, load_config()[1])

    assert fetcher.calls == ["https://a.test/sitemap.xml"]
    assert problems == [], "a closed archive is a known state, not a problem to report"


def test_every_shipped_closure_says_when_it_was_measured():
    """A closure is a measurement that goes stale, so the date is the point of it:
    it is what tells the next reader whether checking again is overdue."""
    feeds, _ = load_config()
    closed = {f.name: f.closed for f in feeds if f.closed}
    closed |= {s.name: s.closed for s in discover.load_sitemaps() if s.closed}
    assert closed, "the shipped file has closed entries; this test guards their reasons"
    for name, reason in closed.items():
        assert reason != discover.UNEXPLAINED_CLOSURE, f"{name} is closed without saying why"
        assert re.match(r"\d{4}-\d{2}-\d{2}: \S", reason), f"{name}: {reason!r} has no date"


def test_the_shipped_closed_feeds_are_not_polled(session):
    fetcher = FakeFeedFetcher({})
    report, _ = discover.run(
        session, fetcher=fetcher, since_days=None, dry_run=True, probe=False, sitemaps=False
    )

    feeds, _ = load_config()
    closed_urls = {f.url for f in feeds if f.closed}
    searched = [f for f in feeds if f.news_search and not f.closed]
    assert closed_urls.isdisjoint(fetcher.calls)
    assert len(fetcher.calls) == len(feeds) - len(closed_urls) - len(searched)
    # Every open feed 404s in this fake, and the news searches have no key here.
    assert report.feeds_failed == len(fetcher.calls) + len(searched)


# --- Pages nothing can read -------------------------------------------------
#
# A closed publisher's articles answer the same challenge as its feed. On
# 2026-10-02 six of the nightly crawl's next ten slots, and all fifteen of a sync
# extract, were such pages, each one taken from a page that could have been read.


def test_closed_domains_are_every_closed_feed_and_archive(tmp_path: Path):
    """`refused` and its archive share a domain; `unexplained` is closed without a
    reason and counts all the same; `reopened` says `closed = false`."""
    assert discover.closed_domains(_closed_config(tmp_path)) == {"refused.test", "c.test"}


def test_a_broken_config_closes_nothing(tmp_path: Path):
    """The ordering is an optimisation. A file discover cannot read must leave the
    crawl in its old order, not stop it."""
    bad = tmp_path / "feeds.toml"
    bad.write_text("[[feed]\nurl = ", encoding="utf-8")
    assert discover.closed_domains(bad) == frozenset()


def test_a_closed_publishers_page_is_unreadable_unless_its_body_is_cached(tmp_path: Path):
    from tracker.ingest.fetch import cache_path

    config = _closed_config(tmp_path)
    cache = tmp_path / "cache"
    cache.mkdir()
    cached = "https://www.refused.test/2026/09/cached/"
    cache_path(cached, cache).write_text("syndicated before the block", encoding="utf-8")

    unreadable = discover.unreadable_test(cache, path=config)
    assert unreadable("https://www.refused.test/2026/09/story/"), "any host on the domain"
    assert not unreadable(cached), "a cached body is served without a fetch"
    assert not unreadable("https://a.test/2026/09/story/"), "an open publisher is untouched"

    without_cache = discover.unreadable_test(None, path=config)
    assert without_cache(cached), "with no cache to serve from, nothing on it can be read"


def test_an_unreadable_page_leaves_the_queue_and_returns_when_its_publisher_does(
    session, tmp_path: Path
):
    """Sorted last, 627 of 1,893 queued pages still sat in the queue on 2026-10-14.
    They are discarded now, and a publisher found open again gets them back."""
    from tracker.ingest.fetch import cache_path

    config = _closed_config(tmp_path)
    cache = tmp_path / "cache"
    cache.mkdir()
    blocked = "https://www.refused.test/2026/09/blocked/"
    cached = "https://www.refused.test/2026/09/cached/"
    other = "https://www.refused.test/2026/09/other-skip/"
    readable = "https://a.test/2026/09/story/"
    cache_path(cached, cache).write_text("syndicated before the block", encoding="utf-8")
    queue_candidates(
        session,
        [
            Candidate(url, "A 100MW data center campus", "f")
            for url in (blocked, cached, other, readable)
        ],
        run_id="r",
        report=DiscoverReport(),
    )
    session.scalars(select(IngestUrl).where(IngestUrl.url == other)).one().status = "skipped"

    unreadable = discover.unreadable_test(cache, path=config)
    assert discover.discard_unreadable(session, unreadable) == 1
    status = {row.url: row.status for row in session.scalars(select(IngestUrl))}
    assert status[blocked] == "skipped"
    assert status[cached] == status[readable] == PENDING_URL_STATUS
    assert blocked not in {row.url for row in discover.pending(session)}

    assert discover.requeue_reopened(session, unreadable) == 0
    feed_only = discover.unreadable_test(cache, path=config, reopened=frozenset({"refused"}))
    assert discover.requeue_reopened(session, feed_only) == 0, "its archive is still closed"
    reopened = frozenset({"refused", "refused-archive"})
    assert (
        discover.requeue_reopened(
            session, discover.unreadable_test(cache, path=config, reopened=reopened)
        )
        == 1
    )
    status = {row.url: row.status for row in session.scalars(select(IngestUrl))}
    assert status[blocked] == PENDING_URL_STATUS
    assert status[other] == "skipped", "skipped for another reason, so it stays skipped"


def _queue_dated(session, *pairs: tuple[str, dt.datetime]) -> None:
    queue_candidates(
        session,
        [
            Candidate(url, f"A {100 * (i + 1)}MW data center campus", "f", published_at=when)
            for i, (url, when) in enumerate(pairs)
        ],
        run_id="r",
        report=DiscoverReport(),
    )


def test_the_nightly_order_puts_an_unreadable_page_after_every_readable_one(
    session, tmp_path: Path
):
    """Newest first would read the closed publisher's article first, and fail."""
    _queue_dated(
        session,
        ("https://refused.test/newest-campus/", dt.datetime(2026, 9, 30)),
        ("https://a.test/older-campus/", dt.datetime(2026, 9, 1)),
        ("https://b.test/oldest-campus/", dt.datetime(2026, 8, 1)),
    )
    unreadable = discover.unreadable_test(None, path=_closed_config(tmp_path))

    ordered = [r.url for r in pending(session, new_first=True, unreadable=unreadable)]
    assert ordered == [
        "https://a.test/older-campus/",
        "https://b.test/oldest-campus/",
        "https://refused.test/newest-campus/",
    ], "newest first among the readable pages, and the rest after them"
    two = [r.url for r in pending(session, limit=2, new_first=True, unreadable=unreadable)]
    assert "https://refused.test/newest-campus/" not in two
    assert pending(session, new_first=True)[0].url == "https://refused.test/newest-campus/"


def test_depth_first_does_not_lift_an_unreadable_page(session, tmp_path: Path):
    """A second source for a tracked row is worth more than a new row — if it can be
    read. One that cannot be is worth nothing, however well it ranks."""
    tracked(session, "Sabey Data Centers", "Sabey Ashburn Campus", "Ashburn")
    _queue_dated(
        session,
        ("https://refused.test/sabey-data-centers-ashburn-70mw/", dt.datetime(2026, 9, 1)),
        ("https://a.test/brand-new-campus-500mw/", dt.datetime(2026, 9, 2)),
    )
    unreadable = discover.unreadable_test(None, path=_closed_config(tmp_path))

    assert "sabey" in pending(session, known_first=True)[0].url
    ordered = pending(session, known_first=True, unreadable=unreadable)
    assert ordered[0].url == "https://a.test/brand-new-campus-500mw/"


def test_the_limit_is_cut_after_the_unreadable_pages_move(session, tmp_path: Path):
    """The plain oldest-first order cuts its limit in SQL. With pages to move, the
    cut has to come after the move, or it only reorders the ones already chosen."""
    _queue_dated(
        session,
        ("https://refused.test/oldest/", dt.datetime(2026, 7, 1)),
        ("https://a.test/middle/", dt.datetime(2026, 8, 1)),
        ("https://b.test/newest/", dt.datetime(2026, 9, 1)),
    )
    unreadable = discover.unreadable_test(None, path=_closed_config(tmp_path))
    assert [r.url for r in pending(session, limit=2, unreadable=unreadable)] == [
        "https://a.test/middle/",
        "https://b.test/newest/",
    ]


def test_an_unreadable_page_is_still_queued_and_still_reached(session, tmp_path: Path):
    """Nothing is dropped. With no readable page left the rest are tried — which is
    also how a block that has lifted gets noticed."""
    _queue_dated(session, ("https://refused.test/only/", dt.datetime(2026, 9, 1)))
    unreadable = discover.unreadable_test(None, path=_closed_config(tmp_path))
    assert [r.url for r in pending(session, limit=5, unreadable=unreadable)] == [
        "https://refused.test/only/"
    ]


def test_a_retry_takes_the_readable_failures_first(session, tmp_path: Path):
    _failing(session, "https://refused.test/failed-first", failures=1)
    _failing(session, "https://a.test/failed-second", failures=1)
    unreadable = discover.unreadable_test(None, path=_closed_config(tmp_path))

    assert [r.url for r in discover.retryable(session, limit=1)] == [
        "https://refused.test/failed-first"
    ]
    assert [r.url for r in discover.retryable(session, limit=1, unreadable=unreadable)] == [
        "https://a.test/failed-second"
    ]


def test_priority_publishers_still_lead_among_the_readable_pages(tmp_path: Path):
    """`tracker sync` reads `priority` publishers first, and on 2026-10-02 two of
    them were closed: all fifteen of its slots went to pages that answer a
    challenge. Moving those last must keep the ranking among everything else."""
    from tracker import policy as policy_mod

    ranks = policy_mod.parse(
        '[[source]]\ndomain = "refused.test"\nrank = "priority"\n'
        '[[source]]\ndomain = "p.test"\nrank = "priority"\n'
    )
    kept, _ = ranks.partition(
        ["https://o.test/1", "https://refused.test/2", "https://p.test/3", "https://o.test/4"]
    )
    assert kept[:2] == ["https://refused.test/2", "https://p.test/3"]

    unreadable = discover.unreadable_test(None, path=_closed_config(tmp_path))
    assert discover.readable_first(kept, unreadable) == [
        "https://p.test/3",
        "https://o.test/1",
        "https://o.test/4",
        "https://refused.test/2",
    ]


def test_readable_first_without_a_test_changes_nothing():
    urls = ["https://refused.test/1", "https://a.test/2"]
    assert discover.readable_first(urls, None) == urls


# --- Publishers that refuse every read ----------------------------------------------
#
# On 2026-10-27 a third of the night's reads failed to load, most on publishers no file
# marks closed: bizjournals.com alone refused 63. They are learned from the last answer
# each page gave, after the whole fetch ladder; set aside like a closed publisher's; and
# checked once a week with one of their pages, so one that relents comes back.

DAY = dt.timedelta(days=1)
T0 = dt.datetime(2026, 10, 20, 10, 30)


def _answered(
    session,
    url: str,
    *,
    at: dt.datetime,
    status: str = "fetch_error",
    http_status: int | None = 403,
    via: str | None = "httpx",
    error: str | None = None,
) -> IngestUrl:
    """A page whose last try ended `status` at `at`; a 403 by default."""
    if error is None and status == "fetch_error" and http_status is not None:
        error = f"HTTP {http_status}"
    row = IngestUrl(
        url=url,
        run_id="r",
        status=status,
        http_status=http_status,
        via=via,
        error=error,
        attempts=1,
        failures=0,
        first_seen_at=at,
        last_tried_at=at,
    )
    session.add(row)
    session.flush()
    return row


def _refused(session, host: str, *, days: int, per_day: int = 2, start: dt.datetime = T0) -> None:
    """`per_day` pages of `host` refused on each of `days` days in a row."""
    for day in range(days):
        for n in range(per_day):
            when = start + day * DAY + n * dt.timedelta(minutes=1)
            _answered(session, f"https://{host}/day{day}/page{n}/", at=when)


def _queue_on(session, *urls: str) -> None:
    queue_candidates(
        session,
        [Candidate(url, "A 100MW data center campus", "watch:#1") for url in urls],
        run_id="w",
        report=DiscoverReport(),
    )


def test_four_pages_refused_on_two_days_make_a_refusing_publisher(session):
    """Four pages in a row, on two days: the rule measured to spare the most failed
    reads for the fewest that would have read."""
    _refused(session, "www.refuses.test", days=2)
    _refused(session, "three.test", days=1, per_day=2)
    _answered(session, "https://three.test/next-day/", at=T0 + DAY)
    _refused(session, "one-evening.test", days=1, per_day=6)

    refusing = discover.refusing_publishers(session)

    assert set(refusing) == {"refuses.test"}, "three pages, or one bad evening, are not enough"
    entry = refusing["refuses.test"]
    assert (entry.pages, entry.days) == (4, 2)
    assert entry.last_tried == T0 + DAY + dt.timedelta(minutes=1)


@pytest.mark.parametrize("rung", ["httpx", "curl_cffi", "playwright", "deepseek-fetch"])
def test_a_page_read_by_any_rung_clears_its_publisher(session, rung):
    """A publisher some rung can read is never learned as refusing, however many of its
    pages were refused before: DeepSeek's fetch, topped up, reads where the others are
    refused."""
    _refused(session, "refuses.test", days=3)
    _answered(
        session,
        "https://refuses.test/read/",
        at=T0 + 3 * DAY,
        status="ok",
        http_status=200,
        via=rung,
    )
    assert discover.refusing_publishers(session) == {}


def test_a_read_before_the_refusals_does_not_clear_them(session):
    _answered(session, "https://refuses.test/old/", at=T0 - DAY, status="no_project", via="httpx")
    _refused(session, "refuses.test", days=2)
    assert set(discover.refusing_publishers(session)) == {"refuses.test"}


def test_a_page_too_thin_or_failed_at_the_model_was_still_read(session):
    """The fetch answered: a rung can read the publisher."""
    for status in ("thin_content", "parse_error"):
        host = f"{status}.test"
        _refused(session, host, days=2)
        _answered(session, f"https://{host}/read/", at=T0 + 2 * DAY, status=status, http_status=200)
    assert discover.refusing_publishers(session) == {}


def test_a_cached_read_is_not_a_read_and_a_lost_page_is_not_a_refusal(session):
    """A page served from the cache asked the publisher nothing; a 404, a PDF or a
    timeout is about one page or one evening, not the publisher."""
    _refused(session, "refuses.test", days=2)
    _answered(session, "https://refuses.test/cached/", at=T0 + 2 * DAY, status="ok", via="cache")
    _answered(session, "https://refuses.test/gone/", at=T0 + 2 * DAY, http_status=404)
    assert discover.refusing_publishers(session)["refuses.test"].pages == 4

    _answered(session, "https://lossy.test/a/", at=T0, http_status=404)
    _answered(session, "https://lossy.test/b/", at=T0, http_status=None, error="timed out")
    _answered(
        session,
        "https://lossy.test/c/",
        at=T0 + DAY,
        http_status=200,
        error="a PDF, not a web page: no text is taken from one",
    )
    _answered(session, "https://lossy.test/d/", at=T0 + DAY, http_status=503)
    assert "lossy.test" not in discover.refusing_publishers(session)


def test_every_refusing_answer_counts(session):
    """401, 402 (Gannett's papers), 403, 429 and 451, and robots.txt saying no or not
    answering at all: every rung asks it first, so none can do better."""
    from tracker import robots

    _answered(session, "https://mixed.test/a/", at=T0, http_status=402)
    _answered(session, "https://mixed.test/b/", at=T0, http_status=429)
    _answered(
        session,
        "https://mixed.test/c/",
        at=T0 + DAY,
        http_status=None,
        via="robots",
        error=robots.UNREACHABLE,
    )
    _answered(
        session,
        "https://mixed.test/d/",
        at=T0 + DAY,
        http_status=None,
        via="robots",
        error=robots.REFUSED,
    )
    # The wording of "could not be read" has changed; the start has not.
    _answered(
        session,
        "https://mixed.test/e/",
        at=T0 + DAY,
        http_status=None,
        via="robots",
        error="robots.txt could not be read (no answer, a timeout or a server error), so",
    )
    _answered(session, "https://mixed.test/f/", at=T0 + DAY, http_status=451)
    _answered(session, "https://mixed.test/g/", at=T0 + DAY, http_status=401)
    assert discover.refusing_publishers(session)["mixed.test"].pages == 7


def test_a_failed_reread_of_a_page_read_before_counts_when_refused(session):
    """A failed re-read keeps the good read's status and HTTP status
    (`crawl.record_url`), so the refusal is in its error."""
    _refused(session, "refuses.test", days=1, per_day=3)
    _answered(
        session,
        "https://refuses.test/cited/",
        at=T0 + DAY,
        status="ok",
        http_status=200,
        via="curl_cffi",
        error="HTTP 403",
    )
    assert discover.refusing_publishers(session)["refuses.test"].pages == 4


def test_a_page_queued_again_and_set_aside_is_not_a_read(session):
    """`watch.relist` queues a page read before, keeping its `via`, and the crawl may
    then set it aside, which moves its time: nothing asked the publisher anything."""
    _refused(session, "refuses.test", days=2)
    _answered(
        session,
        "https://refuses.test/listing/",
        at=T0 + 5 * DAY,
        status="skipped",
        http_status=200,
        error=discover.DISCARDED_REFUSING,
    )
    entry = discover.refusing_publishers(session)["refuses.test"]
    assert entry.last_tried == T0 + DAY + dt.timedelta(minutes=1), "not a try either"


def test_a_closed_publisher_is_left_to_its_own_rule(session, tmp_path: Path):
    """Its pages are already discarded, and its weekly check asks the feed."""
    config = _closed_config(tmp_path)
    _refused(session, "www.refused.test", days=2)
    assert discover.refusing_publishers(session, path=config) == {}
    reopened = frozenset({"refused", "refused-archive"})
    assert set(discover.refusing_publishers(session, path=config, reopened=reopened)) == {
        "refused.test"
    }


def test_what_a_run_just_read_is_all_that_is_learned_again(session):
    """Working the list out takes a second over the whole table, and each of a night's 200
    or so researched rows used to pay it. Brought up to date for the publishers just
    asked, it has to be the list worked out afresh."""
    _refused(session, "relents.test", days=2)
    _refused(session, "www.nearly.test", days=1, per_day=3)
    _refused(session, "nearly.test.example", days=2)
    _refused(session, "untouched.test", days=2)
    refusing = discover.refusing_publishers(session)
    assert set(refusing) == {"relents.test", "nearly.test.example", "untouched.test"}

    later = T0 + 5 * DAY
    asked = [
        "https://relents.test/read/",
        "https://nearly.test/fourth/",
        "https://google.com/goto?url=x",
    ]
    _answered(session, asked[0], at=later, status="ok", http_status=200, via="deepseek-fetch")
    _answered(session, asked[1], at=later)
    _answered(session, asked[2], at=later)

    discover.relearn(session, refusing, asked)

    assert set(refusing) == {"nearly.test", "nearly.test.example", "untouched.test"}
    assert refusing == discover.refusing_publishers(session)
    assert set(discover.refusing_publishers(session, hosts={"nearly.test"})) == {"nearly.test"}


def test_a_round_that_asked_hundreds_of_publishers_is_learned_from_as_well(session):
    """`--max-articles` has no top. Asked for by address, 250 publishers are a condition
    deeper than SQLite takes, and the pass died with every page it had just read."""
    _refused(session, "refuses.test", days=2)
    asked = [f"https://paper{n}.test/story/" for n in range(400)] + ["https://refuses.test/x/"]
    refusing: dict = {}
    discover.relearn(session, refusing, asked)
    assert set(refusing) == {"refuses.test"}


def test_one_rows_identity_is_the_one_the_whole_list_gives(session):
    from tracker.ingest.discover import project_identities

    for city in ("Boydton", "Kuna", "Ashburn"):
        tracked(session, "Microsoft", f"Microsoft {city} Fairwater", city)
    for identity in project_identities(session):
        assert project_identities(session, project_id=identity.project_id) == [identity]
    assert project_identities(session, project_id=10**6) == []


def test_a_publisher_is_its_host_not_its_registrable_domain(session):
    """investors.ironmountain.com reads while ironmountain.com answers 429."""
    _refused(session, "ironmountain.test", days=2)
    _answered(session, "https://investors.ironmountain.test/release/", at=T0 + 3 * DAY, status="ok")
    assert set(discover.refusing_publishers(session)) == {"ironmountain.test"}
    assert discover.publisher_of("https://WWW.Ironmountain.test:443/x") == "ironmountain.test"


def test_a_refusing_publishers_queued_pages_are_set_aside_but_a_cached_one_is_kept(
    session, tmp_path: Path
):
    cache = tmp_path / "cache"
    cache.mkdir()
    blocked = "https://refuses.test/2026/10/blocked/"
    cached = "https://refuses.test/2026/10/cached/"
    readable = "https://reads.test/2026/10/story/"
    cache_path(cached, cache).write_text("a body cached before", encoding="utf-8")
    _refused(session, "refuses.test", days=2)
    _queue_on(session, blocked, cached, readable)

    refusing = discover.refusing_publishers(session)
    unreadable = discover.unreadable_test(cache, refusing=refusing)
    assert discover.discard_unreadable(session, unreadable, refusing=refusing) == 1

    rows = {row.url: row for row in session.scalars(select(IngestUrl))}
    assert (rows[blocked].status, rows[blocked].error) == ("skipped", discover.DISCARDED_REFUSING)
    assert rows[cached].status == rows[readable].status == PENDING_URL_STATUS, (
        "a cached page is read from the cache"
    )


def test_a_refusing_publisher_comes_back_when_one_of_its_pages_is_read(session):
    """The weekly check's page reads -- the publisher relented, or DeepSeek's fetch has a
    balance again -- and the next time the queue is read its pages are back."""
    _refused(session, "refuses.test", days=2)
    _queue_on(session, "https://refuses.test/2026/10/a/", "https://refuses.test/2026/10/b/")
    session.add(
        IngestUrl(
            url="https://refuses.test/2026/10/copy/",
            run_id="r",
            status="skipped",
            error=f"{discover.SAME_STORY}https://reads.test/x",
            attempts=0,
        )
    )
    refusing = discover.refusing_publishers(session)
    unreadable = discover.unreadable_test(None, refusing=refusing)
    assert discover.discard_unreadable(session, unreadable, refusing=refusing) == 2
    assert discover.requeue_reopened(session, unreadable) == 0, "still refusing"

    _answered(
        session,
        "https://refuses.test/2026/10/check/",
        at=T0 + 9 * DAY,
        status="ok",
        http_status=200,
        via="deepseek-fetch",
    )
    refusing = discover.refusing_publishers(session)
    assert refusing == {}
    assert (
        discover.requeue_reopened(session, discover.unreadable_test(None, refusing=refusing)) == 2
    )
    status = {row.url: row.status for row in session.scalars(select(IngestUrl))}
    assert status["https://refuses.test/2026/10/a/"] == PENDING_URL_STATUS
    assert status["https://refuses.test/2026/10/copy/"] == "skipped", "set aside for another reason"


def test_the_weekly_check_puts_one_page_first(session, tmp_path: Path):
    """The newest page with nothing cached, back in the queue and read before anything
    else, through every rung: what notices a publisher that relents."""
    cache = tmp_path / "cache"
    cache.mkdir()
    _refused(session, "refuses.test", days=2)
    _queue_on(
        session,
        "https://refuses.test/2026/10/older/",
        "https://refuses.test/2026/10/newer/",
        "https://refuses.test/2026/10/report.pdf",
        "https://refuses.test/2026/10/cached/",
    )
    cache_path("https://refuses.test/2026/10/cached/", cache).write_text("x", encoding="utf-8")
    _queue_dated(session, ("https://reads.test/news/", dt.datetime(2026, 10, 27)))
    refusing = discover.refusing_publishers(session)
    unreadable = discover.unreadable_test(cache, refusing=refusing)
    discover.discard_unreadable(session, unreadable, refusing=refusing)

    soon = T0 + 3 * DAY
    assert discover.probe_refusing(session, refusing, cache, now=soon) == [], "not due yet"
    week = T0 + DAY + discover.PROBE_EVERY
    probes = discover.probe_refusing(session, refusing, cache, now=week)

    assert probes == ["https://refuses.test/2026/10/newer/"], "newest, uncached, not a PDF"
    row = session.scalar(select(IngestUrl).where(IngestUrl.url == probes[0]))
    assert (row.status, row.error) == (PENDING_URL_STATUS, None)
    checking = discover.unreadable_test(cache, refusing=refusing, probing=frozenset(probes))
    ordered = [r.url for r in pending(session, new_first=True, unreadable=checking, probes=probes)]
    assert ordered[0] == probes[0], "a check that sat behind the limit would not be made"
    assert set(ordered) == {
        probes[0],
        "https://refuses.test/2026/10/cached/",
        "https://reads.test/news/",
    }
    assert [r.url for r in pending(session, limit=1, probes=probes)] == probes


def test_the_weekly_check_is_due_by_the_calendar_day():
    """A page refused at 10:48 is checked by the crawl that starts at 10:30 a week on."""
    entry = discover.Refusing("refuses.test", 4, 2, dt.datetime(2026, 10, 21, 10, 48))
    assert entry.due(dt.datetime(2026, 10, 28, 10, 30))
    assert not entry.due(dt.datetime(2026, 10, 27, 23, 59))


def test_a_refused_check_moves_the_clock_a_week(session):
    _refused(session, "refuses.test", days=2)
    later = T0 + 9 * DAY
    _answered(session, "https://refuses.test/check/", at=later)
    entry = discover.refusing_publishers(session)["refuses.test"]
    assert entry.pages == 5
    assert not entry.due(later + DAY)
    assert entry.due(later + discover.PROBE_EVERY)


def test_the_weekly_checks_are_capped_longest_unchecked_first(session):
    """A small crawl is not all checks; the rest are due again the next run."""
    _refused(session, "earlier.test", days=2, start=T0)
    _refused(session, "later.test", days=2, start=T0 + DAY)
    _refused(session, "nothing-queued.test", days=2, start=T0 - DAY)
    _queue_on(session, "https://earlier.test/x/", "https://later.test/y/")
    refusing = discover.refusing_publishers(session)
    now = T0 + 30 * DAY

    assert discover.probe_refusing(session, refusing, None, now=now, limit=1) == [
        "https://earlier.test/x/"
    ], "a publisher with nothing queued has nothing to check"
    assert discover.probe_refusing(session, refusing, None, now=now) == [
        "https://earlier.test/x/",
        "https://later.test/y/",
    ]


# --- Parsing ----------------------------------------------------------------


def test_parses_rss():
    entries = parse_feed(fixture("feed_rss.xml"), FeedSpec("dcd", "https://a.test/rss"))
    assert len(entries) == 6
    first = entries[0]
    assert first.url.endswith("/microsoft-fairwater-wisconsin/")
    assert "Fairwater" in first.title
    assert first.published_at == dt.datetime(2026, 7, 20, 9, 15, 0)
    assert first.feed == "dcd"


def test_parses_atom_and_picks_the_alternate_link():
    entries = parse_feed(
        fixture("feed_atom.xml"), FeedSpec("ms", "https://a.test/atom", "company_filing")
    )
    assert len(entries) == 2
    assert entries[0].url == "https://news.microsoft.com/2026/07/mount-pleasant-investment/"
    assert entries[0].published_at == dt.datetime(2026, 7, 19, 11, 0, 0)
    assert entries[0].source_type == "company_filing"


def test_parses_sitemap_and_recovers_a_title_from_the_slug():
    """Sitemaps carry no titles, so the slug has to serve as the headline."""
    entries = parse_feed(fixture("feed_sitemap.xml"), FeedSpec("dcf", "https://a.test/sitemap.xml"))
    assert len(entries) == 2
    assert entries[0].title == "crusoe abilene campus expansion 1200mw"
    assert entries[0].published_at == dt.datetime(2026, 7, 22, 0, 0, 0)


def test_unparseable_xml_raises_a_named_error():
    with pytest.raises(DiscoverError, match="not parseable XML"):
        parse_feed(fixture("feed_broken.xml"), FeedSpec("x", "https://a.test/rss"))


# --- Syndicated article bodies ----------------------------------------------
#
# Several outlets serve the feed freely and answer 403 to any non-browser request
# for the article, while syndicating the whole article inside the feed. Caching
# that body is what makes them readable; see discover.cache_feed_text.

_FULL_TEXT_RSS = """<?xml version="1.0"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <item>
      <title>County rejects the Fairwater rezoning</title>
      <link>https://blocked.test/2026/07/fairwater-rezoning/</link>
      <description>A 300-word teaser that is not the article.</description>
      <content:encoded><![CDATA[<p>%s</p>]]></content:encoded>
    </item>
    <item>
      <title>Summary only, no body</title>
      <link>https://blocked.test/2026/07/summary-only/</link>
      <description>Teaser.</description>
    </item>
  </channel>
</rss>
"""


def _full_text_feed(body: str) -> str:
    return _FULL_TEXT_RSS % body


def test_rss_content_encoded_is_captured_as_the_body():
    entries = parse_feed(_full_text_feed("The board voted 5-2."), FeedSpec("x", "https://a.test/f"))
    assert "The board voted 5-2." in entries[0].content
    assert entries[1].content == "", "an item without content:encoded has no body"


def test_description_is_never_used_as_the_body():
    """A teaser read as the article would make the gate reject real values.

    `description` holds a summary. If it were cached as the body, the evidence
    gate would verify the handful of quotes that happen to appear in the teaser
    and mark everything else unsupported — worse than having no body at all,
    because the result looks like a successful extraction.
    """
    entries = parse_feed(_full_text_feed("Body."), FeedSpec("x", "https://a.test/f"))
    assert "teaser" not in entries[0].content.lower()


def test_cache_feed_text_writes_a_body_the_crawl_path_will_find(tmp_path):
    from tracker.ingest.fetch import cache_path

    body = "The county board voted to reject the rezoning application. " * 12
    entries = parse_feed(_full_text_feed(body), FeedSpec("x", "https://a.test/f"))
    assert discover.cache_feed_text(entries, tmp_path) == 1

    written = cache_path(entries[0].url, tmp_path)
    assert written.is_file()
    text = written.read_text(encoding="utf-8")
    assert "voted to reject the rezoning" in text
    # The headline leads, as it would in the fetched page.
    assert text.startswith("County rejects the Fairwater rezoning")


def test_cache_feed_text_skips_bodies_too_short_to_be_an_article(tmp_path):
    entries = parse_feed(_full_text_feed("Three words here."), FeedSpec("x", "https://a.test/f"))
    assert discover.cache_feed_text(entries, tmp_path) == 0
    assert not list(tmp_path.iterdir())


def test_cache_feed_text_never_overwrites_a_real_fetch(tmp_path):
    """A fetched page is the more complete artefact; feeds truncate."""
    from tracker.ingest.fetch import cache_path

    body = "The county board voted to reject the rezoning application. " * 12
    entries = parse_feed(_full_text_feed(body), FeedSpec("x", "https://a.test/f"))
    existing = cache_path(entries[0].url, tmp_path)
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_text("the genuinely fetched article", encoding="utf-8")

    assert discover.cache_feed_text(entries, tmp_path) == 0
    assert existing.read_text(encoding="utf-8") == "the genuinely fetched article"


def test_cache_feed_text_is_a_no_op_without_a_cache_dir():
    body = "The county board voted to reject the rezoning application. " * 12
    entries = parse_feed(_full_text_feed(body), FeedSpec("x", "https://a.test/f"))
    assert discover.cache_feed_text(entries, None) == 0


def test_feed_dates_are_stored_naive_utc():
    """Every timestamp in this schema is naive UTC; feeds arrive with offsets."""
    entries = parse_feed(fixture("feed_rss.xml"), FeedSpec("dcd", "https://a.test/rss"))
    assert all(e.published_at is None or e.published_at.tzinfo is None for e in entries)


def test_per_feed_entry_cap(monkeypatch):
    """One prolific outlet must not crowd out the others."""
    monkeypatch.setattr(discover, "MAX_PER_FEED", 2)
    entries = parse_feed(fixture("feed_rss.xml"), FeedSpec("dcd", "https://a.test/rss"))
    assert len(entries) == 2


# --- Two-tier filtering -----------------------------------------------------


@pytest.fixture
def spec() -> FilterSpec:
    return load_config()[1]


def test_a_project_announcement_matches(spec):
    keep, reason = spec.matches(
        "Microsoft breaks ground on 900MW Fairwater data center campus in Wisconsin"
    )
    assert keep
    assert "data cent" in reason


def test_industry_commentary_is_rejected_for_lacking_a_project(spec):
    """Passes the topic tier, fails the signal tier -- nothing to extract."""
    keep, reason = spec.matches("The data center industry faces a reckoning")
    assert not keep
    assert "no project or risk signal" in reason


def test_unrelated_news_is_rejected_for_lacking_the_topic(spec):
    keep, reason = spec.matches("Microsoft Teams adds new meeting features")
    assert not keep
    assert "topic" in reason


@pytest.mark.parametrize(
    "headline",
    [
        "Opinion: why the data center boom will not last",
        "Podcast: building a 500MW data center campus",
        "Quarterly results beat analyst expectations at data center REIT campus",
    ],
)
def test_excluded_headline_shapes_are_dropped(spec, headline):
    keep, reason = spec.matches(headline)
    assert not keep
    assert "excluded" in reason


# --- The risk tier ----------------------------------------------------------
#
# Every headline below was measured as REJECTED by the two-tier filter, all with
# "no project signal", because the signal vocabulary is announcement-shaped. That
# meant the extractor only ever saw articles about projects going well, so an
# obstacle could not be recorded however good the schema.


@pytest.mark.parametrize(
    "headline",
    [
        "Loudoun supervisors reject data center rezoning application",
        "Residents sue to block Prince William data center project",
        "Georgia Power says transmission upgrades delay data center energization",
        "Transformer shortage pushes back hyperscale data center timelines",
        "Moratorium halts new data center development in Fayetteville",
        "Water use concerns stall Tucson data center vote",
        "Ohio regulators approve tariff for large data center loads",
    ],
)
def test_obstacle_headlines_are_kept(spec, headline):
    keep, reason = spec.matches(headline)
    assert keep, f"{headline!r} was dropped: {reason}"
    assert spec.risk_term(headline), "an obstacle term is what reads it ahead in the queue"


def test_the_topic_tier_still_gates_an_obstacle_headline(spec):
    """A risk term alone is not enough: the article must be about data centers.

    Otherwise every transformer shortage and every utility lawsuit in the country
    enters the queue.
    """
    keep, reason = spec.matches("Transformer shortage delays Ohio steel mill expansion")
    assert not keep
    assert "topic" in reason


def test_exclusions_win_over_a_risk_term(spec):
    """The exclude tier runs first, so commentary and finance coverage stay out."""
    for headline in (
        "Opinion: the data center backlash is overdue",
        "Analyst pegs data center transformer shortage as 2027 risk",
        "Nvidia shares fall on data center delay fears",
    ):
        keep, reason = spec.matches(headline)
        assert not keep, headline
        assert "excluded" in reason


def test_an_announcement_signal_is_still_reported_as_such(spec):
    """Precedence: a plain signal term is preferred, so reasons stay comparable."""
    keep, reason = spec.matches("Microsoft breaks ground on 900MW data center campus")
    assert keep
    assert "risk" not in reason


def test_risk_tier_is_optional_in_the_config(tmp_path: Path):
    """A feeds.toml predating this tier must keep working, unchanged."""
    older = tmp_path / "older.toml"
    older.write_text(
        '[[feed]]\nurl = "https://a.test/rss"\n'
        '[filter]\ntopic = ["data cent"]\nsignal = ["campus"]\n',
        encoding="utf-8",
    )
    _, spec = load_config(older)
    assert spec.risk_signal == ()
    assert not spec.matches("Loudoun rejects data center rezoning")[0]


def test_risk_term_ignores_the_other_tiers(spec):
    """`risk_term` is for ordering the queue, not for deciding what enters it."""
    assert (spec.risk_term("data center construction delayed again") or "").startswith("delay")
    assert spec.risk_term("Microsoft breaks ground on a new campus") is None


@pytest.mark.parametrize(
    "headline",
    [
        "PJM Issued First Backup-Generator Warnings During Heat Wave",
        "The tissue of the argument",
        "Utilities will reissue the notice",
    ],
)
def test_short_risk_terms_do_not_match_inside_a_word(spec, headline):
    """A term matches whole words, so "sue" does not hit "issued".

    Found on a live run when terms were plain substrings: the PJM headline below was
    queued as litigation news. (It is still kept since 2026-10-18 — "pjm" is a risk
    term now — but not as a lawsuit.)
    """
    assert spec.risk_term(headline) not in {"sue", "sues", "sued"}


@pytest.mark.parametrize(
    "headline",
    [
        "Residents sue to block the data center",
        "Town sues data center developer",
        "Neighbors sued the county over the approval",
    ],
)
def test_the_padded_litigation_terms_still_match(spec, headline):
    assert spec.risk_term(headline) is not None


def test_selection_applies_the_age_cutoff(spec):
    # topic_implied mirrors the shipped config for this outlet.
    entries = parse_feed(
        fixture("feed_rss.xml"), FeedSpec("dcd", "https://a.test/rss", topic_implied=True)
    )
    report = DiscoverReport()
    kept = select_candidates(entries, spec, since=NOW - dt.timedelta(days=30), report=report)
    urls = [c.url for c in kept]
    assert any("microsoft-fairwater" in u for u in urls)
    assert not any("ancient-campus" in u for u in urls), "2020 article is outside the window"
    assert report.entries_seen == 6
    # The opinion piece, the earnings item and the 2020 article. "AI power demand is
    # reshaping utility planning" is kept since the 2026-10-18 bank ("planning" names
    # a planning commission as often as a utility's plans): recall over precision.
    assert report.filtered == 3


def test_selection_matches_against_the_url_slug(spec):
    """Slugs carry the headline, and some feeds ship empty titles.

    Hyphenated, so this only works because the haystack normalizes separators.
    """
    kept = select_candidates(
        [Candidate(url="https://a.test/news/meta-1000mw-data-center-campus/", title="", feed="f")],
        spec,
    )
    assert len(kept) == 1


def test_the_host_is_not_evidence_about_an_article(spec):
    """ "datacenterfrontier.com" would otherwise satisfy the topic tier for free."""
    kept = select_candidates(
        [
            Candidate(
                url="https://www.datacenterfrontier.com/careers/apply/",
                title="We are hiring",
                feed="dcf",
            )
        ],
        spec,
    )
    assert kept == []


def test_a_specialist_feed_keeps_a_headline_that_never_says_data_center(spec):
    """A publication about nothing else does not repeat itself in every headline."""
    # Not "Crusoe expands Abilene campus to 1.2GW": since 2026-10-18 a campus and a
    # gigawatt figure are topic terms of their own.
    headline = "Crusoe expands Abilene operations"
    assert spec.matches(headline)[0] is False
    assert spec.matches(headline, topic_implied=True)[0] is True


def test_topic_implied_still_requires_a_project_signal(spec):
    """The relaxation is one tier, not both."""
    assert spec.matches("Our editorial team is growing", topic_implied=True)[0] is False


def test_closed_up_capacity_figures_match(spec):
    """ "900MW" is the strongest project signal and is almost always written closed-up."""
    assert spec.matches("New 900MW data center campus announced")[0] is True


# --- Queueing ---------------------------------------------------------------


def candidates() -> list[Candidate]:
    return [
        Candidate(
            url="https://a.test/one/",
            title="A 900MW data center campus",
            feed="dcd",
            published_at=dt.datetime(2026, 7, 20, 9, 0, 0),
        ),
        Candidate(
            url="https://a.test/two/",
            title="Another data center campus investment",
            feed="dcd",
            published_at=dt.datetime(2026, 7, 21, 9, 0, 0),
        ),
    ]


def test_queue_inserts_candidates_as_discovered(session):
    report = DiscoverReport()
    queued = queue_candidates(session, candidates(), run_id="r1", report=report)
    assert len(queued) == 2
    assert report.queued == 2

    rows = list(session.scalars(select(IngestUrl)))
    assert {r.status for r in rows} == {PENDING_URL_STATUS}
    assert {r.feed for r in rows} == {"dcd"}
    assert all(r.title for r in rows), "the title is what makes the queue triageable"
    assert all(r.attempts == 0 for r in rows)


def test_queueing_is_idempotent(session):
    queue_candidates(session, candidates(), run_id="r1", report=DiscoverReport())
    report = DiscoverReport()
    queued = queue_candidates(session, candidates(), run_id="r2", report=report)
    assert queued == []
    assert report.already_known == 2
    assert len(list(session.scalars(select(IngestUrl)))) == 2


def test_a_duplicate_within_one_run_is_queued_once(session):
    duplicated = candidates() + candidates()[:1]
    report = DiscoverReport()
    queue_candidates(session, duplicated, run_id="r1", report=report)
    assert report.queued == 2
    assert report.already_known == 1


def test_an_already_crawled_url_is_never_requeued(session):
    """Discovery must not undo the crawl path's bookkeeping."""
    session.add(IngestUrl(url="https://a.test/one/", run_id="crawl-1", status="ok", attempts=1))
    session.flush()

    report = DiscoverReport()
    queue_candidates(session, candidates(), run_id="r2", report=report)
    assert report.queued == 1
    assert report.already_known == 1
    row = session.scalar(select(IngestUrl).where(IngestUrl.url == "https://a.test/one/"))
    assert row.status == "ok", "the crawled row must be left exactly as it was"


def test_a_failed_url_is_not_requeued_either(session):
    session.add(
        IngestUrl(url="https://a.test/one/", run_id="crawl-1", status="fetch_error", attempts=3)
    )
    session.flush()
    report = DiscoverReport()
    queue_candidates(session, candidates(), run_id="r2", report=report)
    assert report.queued == 1
    assert report.already_known == 1


def test_a_url_already_read_under_another_spelling_is_not_queued_again(session):
    """69 queued URLs on a copy of production had another spelling already in the
    table — a second fetch, and mostly a second model call, on the same text."""
    session.add(IngestUrl(url="https://a.test/one", run_id="crawl-1", status="ok"))
    session.flush()
    report = DiscoverReport()
    queue_candidates(
        session,
        [Candidate(url="http://www.a.test/one/?utm_source=feed", title="x", feed="f")],
        run_id="r2",
        report=report,
    )
    assert report.queued == 0
    assert report.already_known == 1


def test_a_new_url_is_queued_without_its_tracking_parameters(session):
    report = DiscoverReport()
    queued = queue_candidates(
        session,
        [Candidate(url="https://a.test/story?srsltid=AfmBOoo1&id=7", title="x", feed="f")],
        run_id="r1",
        report=report,
    )
    assert [c.url for c in queued] == ["https://a.test/story?id=7"]
    assert session.scalar(select(IngestUrl)).url == "https://a.test/story?id=7"


def test_one_feed_listing_two_spellings_queues_one(session):
    report = DiscoverReport()
    queue_candidates(
        session,
        [
            Candidate(url="https://a.test/story", title="x", feed="f"),
            Candidate(url="https://a.test/story/", title="x", feed="f"),
        ],
        run_id="r1",
        report=report,
    )
    assert report.queued == 1


# --- Retrying what failed -----------------------------------------------------


def _failing(session, url: str, *, failures: int, status: str = "llm_error") -> IngestUrl:
    row = IngestUrl(url=url, run_id="r", status=status, attempts=failures, failures=failures)
    session.add(row)
    session.flush()
    return row


def test_a_url_that_keeps_failing_the_same_way_is_no_longer_retried(session):
    """Measured on a copy of production: 9 URLs "reply truncated" tried 66 times, 14
    failing with one SSL EOF tried 190 times, all still retried on the latest run."""
    _failing(session, "https://a.test/given-up", failures=discover.MAX_SAME_FAILURES)
    _failing(session, "https://a.test/worth-one-more", failures=discover.MAX_SAME_FAILURES - 1)

    assert [r.url for r in discover.retryable(session)] == ["https://a.test/worth-one-more"]
    assert [r.url for r in discover.given_up(session)] == ["https://a.test/given-up"]
    # Still listed as unread: giving up on retrying is not pretending it was read.
    assert {r.url for r in discover.failed(session)} == {
        "https://a.test/given-up",
        "https://a.test/worth-one-more",
    }


def test_the_retry_limit_is_the_streak_not_the_request_count(session):
    """`attempts` counts requests over a URL's whole life. A URL retried three times
    for three different reasons has not shown that retrying repeats itself."""
    row = _failing(session, "https://a.test/unlucky", failures=1)
    row.attempts = 40
    session.flush()
    assert [r.url for r in discover.retryable(session)] == ["https://a.test/unlucky"]


# --- Pages lost at the model come back -------------------------------------------
#
# The provider went away on 2026-12-01 while the news was being read. Three weeks later
# 140 of the 156 pages lost that night, and 38 from 11-02, had been read by nobody: the
# nightly read looks at what nobody has tried, and those had been tried.


def _lost(session, url: str, *, nights_ago: int = 1, minute: int = 0, **values) -> IngestUrl:
    night = dt.datetime.combine(utcnow().date(), dt.time(11)) - dt.timedelta(days=nights_ago)
    row = IngestUrl(
        **{
            "url": url,
            "run_id": "r",
            "status": "llm_error",
            "error": "provider unreachable for 0s",
            "attempts": 1,
            "failures": 1,
            "last_tried_at": night + dt.timedelta(minutes=minute),
            **values,
        }
    )
    session.add(row)
    session.flush()
    return row


def test_only_pages_the_model_failed_on_come_back(session):
    lost = _lost(session, "https://a.test/outage")
    garbled = _lost(session, "https://a.test/garbled", status="parse_error", failures=2)
    kept = [
        _lost(session, f"https://a.test/{status}", status=status)
        for status in ("fetch_error", "thin_content", "ok", "no_project", "skipped")
    ]
    given_up = _lost(session, "https://a.test/thrice", failures=discover.MAX_SAME_FAILURES)
    link = _lost(session, "https://www.google.com/goto?url=CAES1")

    assert discover.requeue_lost(session) == 2
    assert {(r.status, r.error, r.failures) for r in (lost, garbled)} == {
        ("discovered", None, 1),
        ("discovered", None, 2),
    }
    assert [r.status for r in kept] == [
        "fetch_error",
        "thin_content",
        "ok",
        "no_project",
        "skipped",
    ]
    assert (given_up.status, link.status) == ("llm_error", "llm_error")


def test_the_latest_night_comes_back_first_in_the_order_it_was_read(session):
    """A night reads its news first, so what it lost first mattered most."""
    for minute, page in enumerate(("news", "watch", "backlog")):
        _lost(session, f"https://a.test/yesterday/{page}", minute=minute)
    _lost(session, "https://a.test/october", nights_ago=60)

    assert discover.requeue_lost(session, limit=2) == 2
    back = {r.url.rsplit("/", 1)[1] for r in session.scalars(select(IngestUrl)) if not r.error}
    assert back == {"news", "watch"}


def test_a_night_takes_back_a_quarter_of_what_it_may_read(session):
    """Eight places, so two: a night after a long outage still reads its own news."""
    for n in range(5):
        _lost(session, f"https://a.test/{n}", minute=n)
    prep = discover.prepare_queue(session, None, limit=8)
    assert prep.lost == 2 and len(pending(session)) == 2
    # `tracker sync --limit 0` reads nothing, which is not leave to put them all back.
    assert discover.prepare_queue(session, None, limit=0).lost == 1


def test_a_page_the_model_keeps_failing_on_is_given_up_whatever_the_reason(session):
    """Three tries in all. Two outages word their errors differently, and a streak of the
    same failure alone would have let the page come back every night for ever."""
    from tracker.ingest.crawl import ExtractionOutcome, record_url

    url = "https://a.test/unreadable"
    queue_candidates(
        session, [Candidate(url=url, title="x", feed="f")], run_id="r", report=DiscoverReport()
    )
    tries = 0
    for night in range(6):
        if night and not discover.requeue_lost(session):
            break
        status = "llm_error" if night % 2 else "parse_error"
        failure = ExtractionOutcome(url=url, status=status, error=f"{'abcdef'[night]} new reason")
        record_url(session, f"n{night}", failure)
        tries += 1
    assert tries == discover.MAX_SAME_FAILURES == 3
    assert [r.url for r in discover.given_up(session)] == [url]


def test_a_lost_page_is_read_before_the_backlog_and_after_the_news(session):
    now = utcnow()
    for url, feed, days in (
        ("https://a.test/backlog", "dcpulse-archive", 300),
        ("https://a.test/watch-find", "watch:#1", 3),
        ("https://a.test/todays-news", "industry-news", 0),
    ):
        _queued(session, url, feed)
        row = session.scalar(select(IngestUrl).where(IngestUrl.url == url))
        row.published_at = now - dt.timedelta(days=days)
    _lost(session, "https://a.test/lost", feed="watch:#2", published_at=now - dt.timedelta(days=90))
    discover.requeue_lost(session)
    session.flush()

    assert [r.url.rsplit("/", 1)[1] for r in pending(session, new_first=True)] == [
        "todays-news",
        "lost",
        "watch-find",
        "backlog",
    ]


def test_a_lost_story_read_elsewhere_since_is_not_read_again(session):
    """Its other copies got its turn the night after it failed. Back in the queue it is
    held to the same rules as any page: one copy of a story, no refusing publisher."""
    title = "Developer files plans for 300 MW data center campus near Waco"
    _lost(session, "https://a.test/first-copy", title=title)
    _lost(session, "https://b.test/other-copy", title=title, status="ok", error=None)
    prep = discover.prepare_queue(session, None)
    assert (prep.lost, prep.copies) == (1, 1) and pending(session) == []


# --- Queue inspection -------------------------------------------------------


def test_pending_returns_oldest_published_first(session):
    queue_candidates(session, candidates(), run_id="r1", report=DiscoverReport())
    rows = pending(session)
    assert [r.url for r in rows] == ["https://a.test/one/", "https://a.test/two/"]


def test_pending_excludes_processed_urls(session):
    queue_candidates(session, candidates(), run_id="r1", report=DiscoverReport())
    row = session.scalar(select(IngestUrl).where(IngestUrl.url == "https://a.test/one/"))
    row.status = "ok"
    session.flush()
    assert [r.url for r in pending(session)] == ["https://a.test/two/"]


def test_pending_respects_a_limit(session):
    queue_candidates(session, candidates(), run_id="r1", report=DiscoverReport())
    assert len(pending(session, limit=1)) == 1


def test_drop_pending_removes_selected_urls(session):
    queue_candidates(session, candidates(), run_id="r1", report=DiscoverReport())
    assert drop_pending(session, ["https://a.test/one/"]) == 1
    assert [r.url for r in pending(session)] == ["https://a.test/two/"]


def _queued(session, url, feed):
    session.add(IngestUrl(url=url, run_id="r", status="discovered", feed=feed, attempts=0))
    session.flush()


def test_a_feed_ending_in_a_colon_drops_the_whole_template(session):
    """The only way to clear a search template's queue once it is retired.

    A template's rows are one feed per place — `search:rezoning:loudoun-va`,
    `search:rezoning:tx` — so there is no single name to drop, and the name the
    funnel reports is a rolled-up group that no row holds. An exact match would
    report dropping nothing and read as a bug.
    """
    _queued(session, "https://a.test/1", "search:rezoning:loudoun-va")
    _queued(session, "https://a.test/2", "search:rezoning:tx")
    _queued(session, "https://a.test/3", "search:permit:tx")

    assert drop_pending(session, feeds=["search:rezoning:"]) == 2
    assert [r.feed for r in pending(session)] == ["search:permit:tx"]


def test_a_feed_without_a_colon_still_matches_exactly(session):
    """Nothing that used to match one feed may quietly start matching more.

    That is what the trailing colon buys: no existing feed name ends in one, so
    prefix matching cannot be triggered by accident.
    """
    _queued(session, "https://a.test/1", "datacenterknowledge")
    _queued(session, "https://a.test/2", "datacenterknowledge-archive")

    assert drop_pending(session, feeds=["datacenterknowledge"]) == 1
    assert [r.feed for r in pending(session)] == ["datacenterknowledge-archive"]


def test_drop_pending_without_urls_clears_the_queue(session):
    queue_candidates(session, candidates(), run_id="r1", report=DiscoverReport())
    assert drop_pending(session) == 2
    assert pending(session) == []


def test_drop_pending_leaves_processed_rows_alone(session):
    session.add(IngestUrl(url="https://a.test/done/", run_id="c", status="ok"))
    queue_candidates(session, candidates(), run_id="r1", report=DiscoverReport())
    drop_pending(session)
    remaining = list(session.scalars(select(IngestUrl)))
    assert [r.url for r in remaining] == ["https://a.test/done/"]


# --- Full run ---------------------------------------------------------------


def feed_mapping(tmp_path: Path) -> tuple[Path, dict[str, str | None]]:
    """A config pointing at three fixture feeds, one of which 404s."""
    config = tmp_path / "feeds.toml"
    shipped = tomllib.loads(default_feeds_path().read_text(encoding="utf-8"))
    lines = [
        # topic_implied mirrors the shipped config: DCD covers only data centers.
        '[[feed]]\nname = "dcd"\nurl = "https://a.test/rss"\n'
        'source_type = "trade_press"\ntopic_implied = true\n',
        '[[feed]]\nname = "ms"\nurl = "https://a.test/atom"\nsource_type = "company_filing"\n',
        '[[feed]]\nname = "gone"\nurl = "https://a.test/missing"\n',
        "[filter]\n",
        f"topic = {shipped['filter']['topic']!r}\n",
        f"signal = {shipped['filter']['signal']!r}\n",
        f"exclude = {shipped['filter']['exclude']!r}\n",
    ]
    config.write_text("".join(lines), encoding="utf-8")
    return config, {
        "https://a.test/rss": fixture("feed_rss.xml"),
        "https://a.test/atom": fixture("feed_atom.xml"),
        "https://a.test/missing": None,
    }


class RaisingFeedFetcher(FakeFeedFetcher):
    """Raises for the URLs in `raise_for`, as httpx does for a URL it cannot parse."""

    def __init__(self, mapping, raise_for):
        super().__init__(mapping)
        self.raise_for = set(raise_for)

    async def fetch(self, url: str) -> FetchResult:
        if url in self.raise_for:
            import httpx

            raise httpx.InvalidURL("Invalid port: ':1'")
        return await super().fetch(url)


def test_a_malformed_feed_url_fails_that_feed_not_the_run(session, tmp_path: Path):
    """One mistyped URL in feeds.toml used to stop discovery for every other feed:
    the fetcher raised `httpx.InvalidURL`, which is not a `RequestError`, and the
    exception took the whole batch's `gather` with it."""
    config, mapping = feed_mapping(tmp_path)
    fetcher = RaisingFeedFetcher(mapping, raise_for={"https://a.test/atom"})

    report, queued = discover.run(
        session, feeds_path=config, fetcher=fetcher, since_days=None, run_id="r1"
    )

    assert report.feeds_failed == 2, "the malformed feed and the 404 are both reported"
    assert any(name == "ms" and "Invalid" in reason for name, reason in report.failures)
    assert any("xai-colossus" in c.url for c in queued), "the other feeds still ran"


def test_the_feed_fetcher_reports_an_unparseable_url_rather_than_raising():
    import asyncio

    from tracker.config import get_settings
    from tracker.ingest.discover import _RawFetcher

    result = asyncio.run(_RawFetcher(get_settings()).fetch("http://[::1/feed"))
    assert not result.ok
    assert "invalid" in (result.error or "").lower()


async def test_the_feed_request_says_who_it_is():
    """Measured on the thirteen feeds that answered 403 on 2026-10-02: a Chrome
    User-Agent changed nothing, so the poller keeps sending the project's own."""
    import httpx

    from tracker.config import get_settings
    from tracker.ingest.discover import _RawFetcher

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=fixture("feed_rss.xml"))

    settings = get_settings()
    fetcher = _RawFetcher(settings, transport=httpx.MockTransport(handler))
    result = await fetcher.fetch("https://a.test/rss")

    assert result.ok
    (request,) = seen
    assert request.headers["user-agent"] == settings.user_agent
    assert request.headers["accept"].startswith("application/rss+xml")


async def test_a_cloudflare_challenge_is_named_in_the_failure():
    """A bare "HTTP 403" sends the next person off to try User-Agents for an
    afternoon. Cloudflare marks its challenge page, so the failure can say what it is."""
    import httpx

    from tracker.config import get_settings
    from tracker.ingest.discover import _RawFetcher

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "challenged.test":
            return httpx.Response(
                403,
                headers={"cf-mitigated": "challenge"},
                text="<title>Just a moment...</title>",
            )
        return httpx.Response(403, text="forbidden")

    fetcher = _RawFetcher(get_settings(), transport=httpx.MockTransport(handler))
    challenged = await fetcher.fetch("https://challenged.test/feed/")
    plain = await fetcher.fetch("https://plain.test/feed/")

    assert (challenged.ok, challenged.status) == (False, 403)
    assert challenged.error == f"HTTP 403 ({discover.CHALLENGE_NOTE})"
    assert plain.error == "HTTP 403", "a 403 that Cloudflare did not mark is not called one"


def test_run_queues_matches_and_survives_a_dead_feed(session, tmp_path: Path):
    config, mapping = feed_mapping(tmp_path)
    fetcher = FakeFeedFetcher(mapping)

    report, queued = discover.run(
        session, feeds_path=config, fetcher=fetcher, since_days=None, run_id="r1"
    )

    assert report.feeds_polled == 3
    assert report.feeds_failed == 1, "the 404 feed must be reported, not fatal"
    assert ("gone", "HTTP 404") in report.failures
    assert report.queued >= 3, "matches from the two live feeds"

    urls = {c.url for c in queued}
    assert any("microsoft-fairwater" in u for u in urls)
    assert any("xai-colossus" in u for u in urls)
    assert any("mount-pleasant-investment" in u for u in urls)
    assert not any("teams-features" in u for u in urls)
    assert not any("boom-will-not-last" in u for u in urls)


def test_run_is_idempotent(session, tmp_path: Path):
    config, mapping = feed_mapping(tmp_path)
    fetcher = FakeFeedFetcher(mapping)
    first, _ = discover.run(session, feeds_path=config, fetcher=fetcher, since_days=None)
    second, queued = discover.run(session, feeds_path=config, fetcher=fetcher, since_days=None)
    assert queued == []
    assert second.queued == 0
    assert second.already_known == first.queued


def test_run_dry_run_writes_nothing(session, tmp_path: Path):
    config, mapping = feed_mapping(tmp_path)
    report, would_queue = discover.run(
        session,
        feeds_path=config,
        fetcher=FakeFeedFetcher(mapping),
        since_days=None,
        dry_run=True,
    )
    assert report.queued > 0, "the report still describes what would happen"
    assert would_queue, "and the candidates are returned for inspection"
    assert list(session.scalars(select(IngestUrl))) == []


def test_run_honours_the_age_window(session, tmp_path: Path):
    config, mapping = feed_mapping(tmp_path)
    report, queued = discover.run(
        session, feeds_path=config, fetcher=FakeFeedFetcher(mapping), since_days=1
    )
    del report
    # Fixture articles are dated July 2026; "1 day" from the real clock excludes
    # all of them, which proves the cutoff is applied rather than ignored.
    assert queued == []


# --- Prioritising the queue toward depth ------------------------------------


def tracked(session, company: str, name: str, city: str, state: str = "VA"):
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.models import utcnow
    from tracker.upsert import upsert_record

    return upsert_record(
        session,
        IngestRecord(
            project={"company": company, "name": name, "city": city, "state": state},
            sources=[
                SourceRecord(
                    url=f"https://seed.test/{name.replace(' ', '-')}",
                    source_type="trade_press",
                    fetched_at=utcnow(),
                    claims={"company": company, "city": city, "state": state},
                )
            ],
        ),
    ).project_id


def test_an_article_about_a_tracked_project_is_recognised(session):
    from tracker.ingest.discover import matches_known_project, project_identities

    pid = tracked(session, "Sabey Data Centers", "Sabey Ashburn Campus", "Ashburn")
    ids = project_identities(session)
    assert (
        matches_known_project(
            "https://x.test/news/sabey-data-centers-expands-ashburn-campus-70mw/", None, ids
        )
        == pid
    )


def test_generic_name_words_do_not_count_as_a_match(session):
    """ "Campus" and "center" appear in nearly every data-center headline.

    Treating them as distinctive matched every Sabey article to the Ashburn
    project, including genuinely different sites in other cities.
    """
    from tracker.ingest.discover import matches_known_project, project_identities

    tracked(session, "Sabey Data Centers", "Sabey Ashburn Campus", "Ashburn")
    ids = project_identities(session)
    assert (
        matches_known_project(
            "https://x.test/news/sabey-data-centers-plans-70mw-campus-in-quincy/", None, ids
        )
        is None
    ), "a Quincy campus is not the Ashburn project"


def test_a_single_company_token_is_not_enough(session):
    """ "digital" + "ashburn" hit every Ashburn article by any operator, which
    inflated one project's apparent coverage from a handful to 154."""
    from tracker.ingest.discover import matches_known_project, project_identities

    tracked(session, "Digital Realty", "Digital Ashburn Campus", "Ashburn")
    ids = project_identities(session)
    assert (
        matches_known_project("https://x.test/news/cologix-pre-leases-120mw-in-ashburn/", None, ids)
        is None
    )


def test_an_unrelated_article_is_not_matched(session):
    from tracker.ingest.discover import matches_known_project, project_identities

    tracked(session, "Sabey Data Centers", "Sabey Ashburn Campus", "Ashburn")
    ids = project_identities(session)
    assert matches_known_project("https://x.test/news/meta-hyperion-louisiana/", None, ids) is None


def test_known_first_puts_depth_before_breadth(session):
    from tracker.ingest.discover import pending, pending_split

    tracked(session, "Sabey Data Centers", "Sabey Ashburn Campus", "Ashburn")
    queue_candidates(
        session,
        [
            Candidate(
                "https://x.test/brand-new-data-center-campus-500mw/", "A new 500MW campus", "f"
            ),
            Candidate(
                "https://x.test/sabey-data-centers-ashburn-expansion-70mw/",
                "Sabey expands its Ashburn data center campus by 70MW",
                "f",
            ),
        ],
        run_id="r",
        report=DiscoverReport(),
    )

    assert pending_split(session) == (1, 1)
    ordered = pending(session, known_first=True)
    assert "sabey" in ordered[0].url, "the article that deepens a project must come first"
    # Without the flag the queue keeps its oldest-first order.
    assert "brand-new" in pending(session)[0].url


def test_an_obstacle_article_outranks_another_article_on_the_same_project(session):
    """Both deepen a tracked project, so the tiebreak is which one can add a risk."""
    from tracker.ingest.discover import pending, pending_risk_count

    spec = load_config()[1]
    tracked(session, "Sabey Data Centers", "Sabey Ashburn Campus", "Ashburn")
    queue_candidates(
        session,
        [
            Candidate(
                "https://x.test/sabey-data-centers-ashburn-expansion-70mw/",
                "Sabey expands its Ashburn data center campus by 70MW",
                "f",
            ),
            Candidate(
                "https://x.test/sabey-data-centers-ashburn-rezoning-denied/",
                "Ashburn board denies Sabey data center rezoning",
                "f",
            ),
        ],
        run_id="r",
        report=DiscoverReport(),
    )

    assert pending_risk_count(session, spec) == 1
    ordered = pending(session, known_first=True, spec=spec)
    assert "rezoning" in ordered[0].url, "the article that can record an obstacle must come first"
    # Without a spec the two are indistinguishable and oldest-first wins.
    assert "expansion" in pending(session, known_first=True)[0].url


def test_an_obstacle_article_about_an_untracked_project_does_not_jump_the_queue(session):
    """The risk bucket refines depth-first; it does not override it.

    An obstacle article about a project we do not track still only creates another
    single-source row, so it has no claim on going first.
    """
    from tracker.ingest.discover import pending

    spec = load_config()[1]
    tracked(session, "Sabey Data Centers", "Sabey Ashburn Campus", "Ashburn")
    queue_candidates(
        session,
        [
            Candidate(
                "https://x.test/stranger-corp-data-center-lawsuit/",
                "Residents sue over Stranger Corp data center",
                "f",
            ),
            Candidate(
                "https://x.test/sabey-data-centers-ashburn-expansion-70mw/",
                "Sabey expands its Ashburn data center campus by 70MW",
                "f",
            ),
        ],
        run_id="r",
        report=DiscoverReport(),
    )

    ordered = pending(session, known_first=True, spec=spec)
    assert "sabey" in ordered[0].url


def test_known_first_still_honours_the_limit(session):
    from tracker.ingest.discover import pending

    tracked(session, "Sabey Data Centers", "Sabey Ashburn Campus", "Ashburn")
    queue_candidates(
        session,
        [
            Candidate(f"https://x.test/a{i}-data-center-campus-100mw/", f"New campus {i}", "f")
            for i in range(5)
        ],
        run_id="r",
        report=DiscoverReport(),
    )
    assert len(pending(session, limit=2, known_first=True)) == 2


def test_the_nightly_order_reads_the_news_first_then_untracked_campuses(session):
    """What the crawl learns tonight is mailed tomorrow, so anything published
    within the email's window goes first, newest first, whatever it is about. A
    2026-09-21 lawsuit against a *tracked* campus sorted behind 1,600 backlog
    articles, was read on 10-03 and mailed as news on 10-04.

    After the news: campuses nobody tracks, newest first — enrich reads for one row
    and creates none, so this is the only place a new campus comes from at night.
    """
    from tracker.ingest.discover import pending

    now = dt.datetime.now()
    tracked(session, "Sabey Data Centers", "Sabey Ashburn Campus", "Ashburn")
    queue_candidates(
        session,
        [
            Candidate(
                "https://x.test/sabey-data-centers-ashburn-lawsuit/",
                "Neighbours sue over Sabey's Ashburn data center campus",
                "f",
                published_at=now - dt.timedelta(days=2),
            ),
            Candidate(
                "https://x.test/old-new-data-center-campus-100mw/",
                "A 100MW campus",
                "f",
                published_at=dt.datetime(2024, 1, 5),
            ),
            Candidate("https://x.test/undated-data-center-campus-200mw/", "A 200MW campus", "f"),
            Candidate(
                "https://x.test/recent-new-data-center-campus-300mw/",
                "A 300MW campus",
                "f",
                published_at=now - dt.timedelta(days=10),
            ),
            Candidate(
                "https://x.test/sabey-data-centers-ashburn-expansion-2023/",
                "Sabey expands its Ashburn data center campus",
                "f",
                published_at=dt.datetime(2023, 3, 1),
            ),
        ],
        run_id="r",
        report=DiscoverReport(),
    )

    ordered = [row.url.rsplit("/", 2)[-2] for row in pending(session, new_first=True)]
    assert ordered == [
        "sabey-data-centers-ashburn-lawsuit",  # news, about a tracked row
        "recent-new-data-center-campus-300mw",  # news
        "old-new-data-center-campus-100mw",  # backlog, untracked
        "undated-data-center-campus-200mw",
        "sabey-data-centers-ashburn-expansion-2023",  # backlog, tracked
    ]
    assert len(pending(session, limit=2, new_first=True)) == 2


# --- Operator newsrooms -----------------------------------------------------


def newsroom_config(tmp_path):
    """A feeds file with one operator newsroom and one trade-press archive."""
    path = tmp_path / "feeds.toml"
    path.write_text(
        """
[[feed]]
name = "x"
url = "https://x.test/rss"

[filter]
topic = ["data cent*"]
signal = ["campus*"]

[[sitemap]]
name = "stack-newsroom"
url = "https://www.stackinfra.com/sitemap_index.xml"
source_type = "company_filing"
company = "STACK Infrastructure"
topic_implied = true

[[sitemap]]
name = "trade-archive"
url = "https://www.datacenterfrontier.com/sitemap.xml"
source_type = "trade_press"
""",
        encoding="utf-8",
    )
    return path


def test_a_newsroom_entry_records_its_operator(tmp_path):
    specs = {s.name: s for s in discover.load_sitemaps(newsroom_config(tmp_path))}
    assert specs["stack-newsroom"].company == "STACK Infrastructure"
    assert specs["trade-archive"].company is None, "trade press belongs to no operator"


def test_newsroom_companies_maps_host_to_company_key(tmp_path):
    mapping = discover.newsroom_companies(newsroom_config(tmp_path))
    assert mapping == {"stackinfra.com": "stack"}, "www. is stripped; the key is normalized"


def test_the_domain_can_stand_in_for_the_company(tmp_path):
    """The measured win: 15 articles over 8 projects became 28 over 13.

    A release on the operator's own site is titled "New Hillsboro campus
    announced" — it names the city, not the company, because the reader already
    knows whose site they are on.
    """
    identity = discover.ProjectIdentity(
        project_id=7, company="stack", locality="hillsboro", name_tokens=()
    )
    url = "https://www.stackinfra.com/news/new-hillsboro-campus-announced/"

    assert discover.matches_known_project(url, None, [identity]) is None
    implied = discover.newsroom_companies(newsroom_config(tmp_path))
    assert discover.matches_known_project(url, None, [identity], implied_companies=implied) == 7


def test_an_implied_company_still_needs_a_locality_or_name_token(tmp_path):
    """Precision is unchanged: the domain replaces one requirement, not both.

    Otherwise every corporate page — careers, leadership, an ESG report — would
    match every project that operator owns.
    """
    identity = discover.ProjectIdentity(
        project_id=7, company="stack", locality="hillsboro", name_tokens=()
    )
    implied = discover.newsroom_companies(newsroom_config(tmp_path))
    for path in ("/news/our-commitment-to-sustainability/", "/company/leadership/"):
        assert (
            discover.matches_known_project(
                f"https://www.stackinfra.com{path}", None, [identity], implied_companies=implied
            )
            is None
        )


def test_one_operators_domain_does_not_imply_another_operators_projects(tmp_path):
    mine = discover.ProjectIdentity(
        project_id=7, company="stack", locality="hillsboro", name_tokens=()
    )
    theirs = discover.ProjectIdentity(
        project_id=8, company="vantage", locality="hillsboro", name_tokens=()
    )
    implied = discover.newsroom_companies(newsroom_config(tmp_path))
    url = "https://www.stackinfra.com/news/new-hillsboro-campus/"
    assert discover.matches_known_project(url, None, [theirs, mine], implied_companies=implied) == 7


# --- closed publishers, asked again once a week ---------------------------------


def test_every_closed_entry_is_asked_once_a_week_and_not_again_sooner(session, tmp_path: Path):
    config = _closed_config(tmp_path)
    fetcher = FakeFeedFetcher({})
    first = discover.probe_closed(session, feeds_path=config, fetcher=fetcher)

    assert {r.name for r in first} == {"refused", "unexplained", "refused-archive"}
    assert not any(r.open for r in first)
    assert discover.reopened_names(session) == frozenset()

    again = discover.probe_closed(
        session, feeds_path=config, fetcher=fetcher, now=utcnow() + dt.timedelta(days=6)
    )
    assert again == [], "asked six days ago: not due"
    week = discover.probe_closed(
        session, feeds_path=config, fetcher=fetcher, now=utcnow() + dt.timedelta(days=7)
    )
    assert len(week) == 3


def test_a_closed_feed_that_answers_again_is_polled_and_closed_again_when_it_fails(
    session, tmp_path: Path
):
    """Reopened by its weekly check, polled from that night; the first poll that
    fails closes it again rather than leaving it to fail for a week."""
    config = _closed_config(tmp_path)
    live = FakeFeedFetcher(
        {
            "https://refused.test/feed/": fixture("feed_rss.xml"),
            "https://refused.test/sitemap.xml": fixture("feed_sitemap.xml"),
        }
    )
    report, _ = discover.run(session, feeds_path=config, fetcher=live, since_days=None)

    assert "refused" in report.reopened
    assert ("feeds reopened", 1) in report.as_rows()
    assert "refused" not in {name for name, _ in report.closed}
    assert live.calls.count("https://refused.test/feed/") == 2, "the check, then the poll"
    assert discover.closed_domains(config, reopened=discover.reopened_names(session)) == {
        "c.test"
    }, "a reopened publisher's pages are no longer read last — feed and archive both answered"

    gone = FakeFeedFetcher({})
    again, _ = discover.run(session, feeds_path=config, fetcher=gone, since_days=None)
    assert "refused" in again.reopened, "still open going in"
    assert "refused" not in discover.reopened_names(session), "closed by the failed poll"


def test_a_check_counts_only_a_real_feed_as_open(session, tmp_path: Path):
    """A challenge page served with 200, or an empty document, is not a reopening."""
    config = _closed_config(tmp_path)
    fetcher = FakeFeedFetcher(
        {
            "https://refused.test/feed/": "<html><title>Just a moment...</title></html>",
            "https://c.test/feed/": "<rss><channel></channel></rss>",
        }
    )
    results = {
        r.name: r for r in discover.probe_closed(session, feeds_path=config, fetcher=fetcher)
    }
    assert not results["refused"].open
    assert not results["unexplained"].open


# --- headlines only ---------------------------------------------------------------

_GOOGLE_NEWS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>AWS plans 36-building data center campus in Indiana County, Pennsylvania - Data Center Dynamics</title>
<link>https://news.google.com/rss/articles/AAA</link><pubDate>Tue, 06 Oct 2026 09:00:00 GMT</pubDate>
<source url="https://www.datacenterdynamics.com">Data Center Dynamics</source></item>
<item><title>Somebody else's take on the AWS campus - Other Paper</title>
<link>https://news.google.com/rss/articles/BBB</link><pubDate>Tue, 06 Oct 2026 10:00:00 GMT</pubDate>
<source url="https://other.example">Other Paper</source></item>
</channel></rss>"""

_HEADLINE_CONFIG = """
[[feed]]
name = "dcd-headlines"
url = "https://news.example/rss?q=dcd"
topic_implied = true
headlines_of = "datacenterdynamics.com"

[[feed]]
name = "dcd"
url = "https://www.datacenterdynamics.com/en/rss/"
closed = "2026-10-02: Cloudflare challenge on every page"

[filter]
topic = ["data cent*"]
signal = ["campus*"]
"""


class FakeSearch:
    def __init__(self, hits):
        self.hits = hits
        self.queries: list[str] = []

    def search(self, query, *, limit=10):
        from tracker.ingest.search import SearchHit

        self.queries.append(query)
        return [SearchHit(url=u, title=t, snippet=sn, query=query) for u, t, sn in self.hits]


def test_headlines_are_kept_only_from_the_named_publisher_without_its_suffix():
    feed = discover.FeedSpec("dcd-headlines", "https://x", headlines_of="datacenterdynamics.com")
    [item] = discover.parse_headlines(_GOOGLE_NEWS, feed)
    assert item.title == "AWS plans 36-building data center campus in Indiana County, Pennsylvania"
    assert item.published_at == dt.datetime(2026, 10, 6, 9, 0)


def test_a_headline_is_looked_up_once_and_its_readable_copies_queued(session, tmp_path: Path):
    """The DCD page is never queued; the same story from somebody we can read is,
    dated like the headline. A repost carrying DCD's words, the closed publisher
    itself, and a different story about the same company are all left out."""
    config = tmp_path / "feeds.toml"
    config.write_text(_HEADLINE_CONFIG, encoding="utf-8")
    fetcher = FakeFeedFetcher({"https://news.example/rss?q=dcd": _GOOGLE_NEWS})
    search = FakeSearch(
        [
            (
                "https://www.pennlive.com/news/2026/10/aws-36-data-centers-homer-city.html",
                "AWS files plans for 36 data center buildings at Homer City campus in Indiana County",
                "Amazon Web Services plans a 36-building data center campus in Pennsylvania",
            ),
            (
                "https://repost.example/aws-plans-36-building",
                "AWS plans 36-building data center campus in Indiana County ... - Repost",
                "",
            ),
            (
                "https://www.datacenterdynamics.com/en/news/aws-indiana-county/",
                "AWS plans 36-building data center campus in Indiana County",
                "",
            ),
            (
                "https://elsewhere.example/aws-quarterly-results",
                "AWS reports quarterly data center campus spending",
                "Amazon's cloud unit spent more on data center campus construction",
            ),
        ]
    )

    report, queued = discover.run(
        session, feeds_path=config, fetcher=fetcher, since_days=None, search_provider=search
    )

    assert [c.url for c in queued] == [
        "https://www.pennlive.com/news/2026/10/aws-36-data-centers-homer-city.html"
    ]
    assert queued[0].published_at == dt.datetime(2026, 10, 6, 9, 0)
    assert queued[0].feed == "lead:dcd-headlines"
    assert "-site:datacenterdynamics.com" in search.queries[0]
    assert (report.headlines_new, report.headlines_looked_up, report.leads_queued) == (1, 1, 1)

    headline = session.scalar(select(IngestUrl).where(IngestUrl.feed == "dcd-headlines"))
    assert headline.status == "skipped", "never handed to the crawl, which could not read it"

    again, _ = discover.run(
        session, feeds_path=config, fetcher=fetcher, since_days=None, search_provider=search
    )
    assert len(search.queries) == 1, "a headline is looked up once"
    assert again.headlines_new == 0


def test_a_failed_search_leaves_the_headline_for_tomorrow(session, tmp_path: Path):
    from tracker.ingest.search import SearchError

    class Down:
        def search(self, query, *, limit=10):
            raise SearchError("quota")

    config = tmp_path / "feeds.toml"
    config.write_text(_HEADLINE_CONFIG, encoding="utf-8")
    fetcher = FakeFeedFetcher({"https://news.example/rss?q=dcd": _GOOGLE_NEWS})
    report, _ = discover.run(
        session, feeds_path=config, fetcher=fetcher, since_days=None, search_provider=Down()
    )
    assert report.headlines_looked_up == 0
    assert session.scalar(select(IngestUrl).where(IngestUrl.feed == "dcd-headlines")) is None


def test_a_headline_lead_on_a_refusing_publisher_is_passed_over(session, tmp_path: Path):
    """The crawl would only set it aside; another copy of the story is queued instead."""
    config = tmp_path / "feeds.toml"
    config.write_text(_HEADLINE_CONFIG, encoding="utf-8")
    _refused(session, "pennlive.test", days=2)
    fetcher = FakeFeedFetcher({"https://news.example/rss?q=dcd": _GOOGLE_NEWS})
    search = FakeSearch(
        [
            (
                "https://www.pennlive.test/news/2026/10/aws-36-data-centers-homer-city.html",
                "AWS files plans for 36 data center buildings at Homer City campus in Indiana County",
                "Amazon Web Services plans a 36-building data center campus in Pennsylvania",
            ),
            (
                "https://wjac.test/news/aws-homer-city-campus",
                "AWS files plans for 36 data center buildings at Homer City campus, Indiana County",
                "Amazon Web Services plans a 36-building data center campus in Pennsylvania",
            ),
        ]
    )
    _, queued = discover.run(
        session, feeds_path=config, fetcher=fetcher, since_days=None, search_provider=search
    )
    assert [c.url for c in queued] == ["https://wjac.test/news/aws-homer-city-campus"]


def test_a_headline_must_name_the_topic_or_a_capacity_and_not_be_a_survey():
    """Measured on the first night: 23 of 39 DCD/DCF headlines were telecom, chips
    or quantum, and a survey and a poll each led to a page with no project."""
    feed = discover.FeedSpec("h", "https://x", headlines_of="datacenterdynamics.com")
    _, spec = load_config()

    def item(title):
        return (
            f"<item><title>{title} - Data Center Dynamics</title><link>https://n/{abs(hash(title))}</link>"
            "<pubDate>Tue, 06 Oct 2026 09:00:00 GMT</pubDate>"
            '<source url="https://www.datacenterdynamics.com">Data Center Dynamics</source></item>'
        )

    titles = [
        "Crusoe files for $4.8bn data center campus in Jayton, Texas",
        "TeraWulf's Kentucky campus to reach 1GW in 2029",
        "Rightfiber finalizes acquisition of Fastwyre's Nebraska business",
        "DCD Survey: Data center construction",
        "DCF Poll: What Must Data Centers Prove to Keep Building at AI Scale?",
    ]
    xml = "<rss><channel>" + "".join(item(t) for t in titles) + "</channel></rss>"
    kept = discover.select_candidates(discover.parse_headlines(xml, feed), spec)
    assert [c.title for c in kept] == titles[:2]


def test_same_story_and_copies():
    headline = "Former IBM research campus in Silicon Valley set to be acquired by data center firm"
    assert discover.copies_headline(
        headline, "Former IBM research campus in Silicon Valley set to ... - Voltcal"
    )
    assert not discover.copies_headline(
        headline, "Data center company to acquire former South San Jose IBM site"
    )
    assert discover.same_story(
        headline, "Data center company to acquire former South San Jose IBM research campus"
    )
    assert not discover.same_story(headline, "IBM reports quarterly results")


# --- headlines through a news-search API --------------------------------------

_NEWS_CONFIG = """
[[feed]]
name = "dcd-news"
headlines_of = "datacenterdynamics.com"
news_search = '"Data Center Dynamics"'
news_pages = 2

[[feed]]
name = "dcd"
url = "https://www.datacenterdynamics.com/en/rss/"
closed = "2026-10-02: Cloudflare challenge on every page"

[filter]
topic = ["data cent*"]
signal = ["campus*"]
"""


class FakeNews(FakeSearch):
    """Serper's two endpoints: `news` lists headlines, `search` finds copies."""

    def __init__(self, pages, hits):
        super().__init__(hits)
        self.pages = pages
        self.news_calls: list[tuple[str, int]] = []

    def news(self, query, *, page=1, window="qdr:w"):
        from tracker.ingest.search import SearchHit

        self.news_calls.append((query, page))
        rows = self.pages[page - 1] if page <= len(self.pages) else []
        return [SearchHit(url=u, title=t, date=d, source=s, query=query) for u, t, d, s in rows]

    def recent(self, query, *, page=1, window="qdr:w"):
        self.news_calls.append((query, page))
        return []


_DCD_PAGE = [
    (
        "https://www.datacenterdynamics.com/en/news/aws-indiana-county/",
        "AWS plans 36-building data center campus in Indiana County, Pennsylvania",
        "3 days ago",
        "Data Center Dynamics",
    ),
    (
        "https://other.example/aws",
        "Somebody else on the AWS data center campus",
        "1 day ago",
        "Other",
    ),
]


def test_a_news_result_is_kept_only_from_the_named_publisher_and_dated():
    from tracker.ingest.search import SearchHit

    feed = discover.FeedSpec(
        "n", "https://x", headlines_of="datacenterfrontier.com", news_search="q"
    )
    now = dt.datetime(2026, 10, 11, 12, 0)
    hits = [
        SearchHit(
            url="https://www.datacenterfrontier.com/a/1",
            title="Crusoe adds 1GW in Wyoming | Data Center Frontier",
            date="4 days ago",
            source="Data Center Frontier",
        ),
        SearchHit(
            url="https://www.datacenterfrontier.com/a/2", title="Old one", date="Oct 2, 2026"
        ),
        SearchHit(url="https://elsewhere.example/a", title="Not theirs", date="1 day ago"),
    ]
    first, second = discover.news_headlines(hits, feed, now=now)
    assert first.title == "Crusoe adds 1GW in Wyoming"
    assert first.published_at == dt.datetime(2026, 10, 7, 12, 0)
    assert first.topic_implied, "a stated capacity stands in for the topic word"
    assert second.published_at == dt.datetime(2026, 10, 2)


def test_news_headlines_are_looked_up_like_any_headline(session, tmp_path: Path):
    config = tmp_path / "feeds.toml"
    config.write_text(_NEWS_CONFIG, encoding="utf-8")
    provider = FakeNews(
        [_DCD_PAGE],
        [
            (
                "https://www.pennlive.com/news/2026/10/aws-36-data-centers-homer-city.html",
                "AWS files plans for 36 data center buildings at Homer City campus in Indiana County",
                "Amazon Web Services plans a 36-building data center campus in Pennsylvania",
            )
        ],
    )
    fetcher = FakeFeedFetcher({})

    report, queued = discover.run(
        session,
        feeds_path=config,
        fetcher=fetcher,
        since_days=None,
        search_provider=provider,
        probe=False,
    )

    assert provider.news_calls == [('"Data Center Dynamics"', 1), ('"Data Center Dynamics"', 2)]
    assert fetcher.calls == [], "a news-search feed is never fetched as a URL"
    assert [c.url for c in queued] == [
        "https://www.pennlive.com/news/2026/10/aws-36-data-centers-homer-city.html"
    ]
    assert (report.headlines_new, report.headlines_looked_up) == (1, 1)
    headline = session.scalar(select(IngestUrl).where(IngestUrl.feed == "dcd-news"))
    assert headline.status == "skipped"
    assert headline.url == "https://www.datacenterdynamics.com/en/news/aws-indiana-county/"


_DCD_AWS = "https://www.datacenterdynamics.com/en/news/aws-indiana-county/"
_PENNLIVE = (
    "https://www.pennlive.com/news/2026/10/aws-36-data-centers-homer-city.html",
    "AWS files plans for 36 data center buildings at Homer City campus in Indiana County",
    "Amazon Web Services plans a 36-building data center campus in Pennsylvania",
)


def _goto(name: str) -> str:
    return f"https://www.google.com/goto?url={name}"


def _news_night(session, tmp_path: Path, monkeypatch, page, answer):
    """One headline search over `page`, with Serper's resolver answering `answer`: (the
    search, the resolver's calls as lists of links, the report, what was queued)."""
    import httpx
    import respx

    from tracker.config import get_settings
    from tracker.ingest import links

    monkeypatch.setenv("TRACKER_SERPER_API_KEY", "test-key")
    get_settings.cache_clear()
    config = tmp_path / "feeds.toml"
    config.write_text(_NEWS_CONFIG, encoding="utf-8")
    provider = FakeNews([page], [_PENNLIVE])
    asked: list[list[str]] = []

    def resolve(request):
        asked.append([item["link"] for item in json.loads(request.content)["organic"]])
        if isinstance(answer, httpx.Response):
            return answer
        found = [{"title": "", "link": answer.get(link, link)} for link in asked[-1]]
        return httpx.Response(200, json={"organic": found})

    with respx.mock() as router:
        router.post(links.ENDPOINT).mock(side_effect=resolve)
        report, queued = discover.run(
            session,
            feeds_path=config,
            fetcher=FakeFeedFetcher({}),
            since_days=None,
            search_provider=provider,
            probe=False,
        )
    return provider, asked, report, queued


def test_a_headline_behind_googles_link_is_known_by_its_page(session, tmp_path, monkeypatch):
    """Since 2026-11-18 most of what the news search returns is a redirect link, which names
    no publisher, and this search keeps a result only when its address is DCD's own: DCD's
    headlines fell from about 60 a week to about 40. The links are asked about together."""
    title = "AWS plans 36-building data center campus in Indiana County, Pennsylvania"
    page = [
        (_goto("a"), title, "3 days ago", "Data Center Dynamics"),
        (_goto("b"), "Somebody else on the AWS data center campus", "1 day ago", "Other"),
        (_goto("c"), "TeraWulf's campus to reach 1GW", "1 day ago", "Data Center Dynamics"),
    ]
    answer = {_goto("a"): f"{_DCD_AWS}?utm_source=x", _goto("b"): "https://other.example/aws"}
    provider, asked, report, queued = _news_night(session, tmp_path, monkeypatch, page, answer)

    assert asked == [[_goto("a"), _goto("b"), _goto("c")]]
    [headline] = session.scalars(select(IngestUrl).where(IngestUrl.feed == "dcd-news"))
    assert (headline.url, headline.title, headline.status) == (_DCD_AWS, title, "skipped")
    assert [c.url for c in queued] == [_PENNLIVE[0]] and len(provider.queries) == 1
    said = dict(report.failures)["headline search"]
    assert said == (
        "1 result(s) passed over: Google redirect links that were not turned into pages"
    )

    # The same story the next night, under another link: known, and not paid for again.
    again = [(_goto("d"), title, "4 days ago", "Data Center Dynamics")]
    provider, _, report, _ = _news_night(
        session, tmp_path, monkeypatch, again, {_goto("d"): _DCD_AWS}
    )
    assert (report.headlines_new, provider.queries, report.failures) == (0, [], [])


def test_a_refused_resolver_costs_the_headline_search_only_its_links(
    session, tmp_path, monkeypatch
):
    import httpx

    page = [
        *_DCD_PAGE,
        (_goto("a"), "TeraWulf's campus to reach 1GW", "1 day ago", "Data Center Dynamics"),
    ]
    refusal = httpx.Response(403, json={"message": "Unauthorized."})
    _, asked, report, queued = _news_night(session, tmp_path, monkeypatch, page, refusal)
    assert asked == [[_goto("a")]]
    assert (report.headlines_new, len(queued)) == (1, 1), "the real link is looked up as ever"
    said = dict(report.failures)["headline search"]
    assert said.startswith("1 result(s) passed over") and "Serper refused it (HTTP 403" in said


def test_a_news_feed_without_a_key_fails_alone(session, tmp_path: Path, monkeypatch):
    from tracker.ingest import search

    def no_key(*a, **kw):
        raise search.SearchError("no key")

    monkeypatch.setattr(search, "SerperProvider", no_key)
    config = tmp_path / "feeds.toml"
    config.write_text(_NEWS_CONFIG, encoding="utf-8")
    report, queued = discover.run(
        session, feeds_path=config, fetcher=FakeFeedFetcher({}), since_days=None
    )
    assert queued == []
    assert report.feeds_failed == 1
    assert "Serper key" in dict(report.failures)["dcd-news"]


def test_the_shipped_headline_feeds_use_the_news_api_not_google_news():
    feeds, _ = load_config()
    heads = {f.name: f for f in feeds if f.headlines_of}
    assert set(heads) == {"datacenterdynamics-headlines", "datacenterfrontier-headlines"}
    for feed in heads.values():
        assert feed.news_search and not feed.closed
        assert "news.google.com" not in feed.url


def test_serper_news_asks_the_news_endpoint_for_a_week(monkeypatch):
    import httpx

    from tracker.ingest import search

    monkeypatch.setenv("TRACKER_SERPER_API_KEY", "test-key")
    from tracker.config import get_settings

    get_settings.cache_clear()
    sent = {}

    import json as _json

    import respx

    def fake_post(request):
        sent.update(url=str(request.url), body=_json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "news": [
                    {
                        "link": "https://d.example/a",
                        "title": "T",
                        "date": "1 day ago",
                        "source": "D",
                    }
                ]
            },
        )

    with respx.mock() as router:
        router.post(search.SerperProvider.NEWS_ENDPOINT).mock(side_effect=fake_post)
        [hit] = search.SerperProvider().news('"Data Center Dynamics"', page=2)
    assert sent["url"] == search.SerperProvider.NEWS_ENDPOINT
    assert sent["body"]["tbs"] == "qdr:w" and sent["body"]["page"] == 2
    assert (hit.date, hit.source) == ("1 day ago", "D")


def test_sponsored_pieces_and_studio_segments_are_not_headlines():
    from tracker.ingest.search import SearchHit

    feed = discover.FeedSpec("n", "https://x", headlines_of="datacenterdynamics.com")
    hits = [
        SearchHit(
            url="https://www.datacenterdynamics.com/en/news/a/",
            title="Crusoe plans 1GW campus - DCD",
        ),
        SearchHit(
            url="https://www.datacenterdynamics.com/en/sponsored/b/",
            title="Why 1GW campuses need cooling",
        ),
        SearchHit(
            url="https://www.datacenterdynamics.com/en/c/",
            title="DCD Studio: Permitting for Edge sites",
        ),
        SearchHit(
            url="https://www.datacenterdynamics.com/en/d/",
            title="Data Center Jobs: Engineering, Construction",
        ),
    ]
    assert [c.title for c in discover.news_headlines(hits, feed)] == ["Crusoe plans 1GW campus"]


def test_a_searched_feed_unions_its_news_and_web_queries_once_each(tmp_path: Path):
    from tracker.ingest.search import SearchHit

    feed = discover.FeedSpec(
        "n",
        "https://x",
        headlines_of="datacenterdynamics.com",
        news_search=("q-news",),
        news_pages=2,
        web_search=("q-web",),
        web_pages=1,
    )
    same = "https://www.datacenterdynamics.com/en/news/a/"

    class Both:
        def __init__(self):
            self.calls: list[tuple[str, str, int]] = []

        def news(self, query, *, page=1):
            self.calls.append(("news", query, page))
            return [SearchHit(url=same, title="A 1GW campus")] if page == 1 else []

        def recent(self, query, *, page=1):
            self.calls.append(("web", query, page))
            return [
                SearchHit(url=same, title="A 1GW campus - DCD"),
                SearchHit(
                    url="https://www.datacenterdynamics.com/en/news/b/", title="B 2GW campus"
                ),
            ]

    provider = Both()
    found = discover.search_news(feed, provider)
    assert [c.url for c in found] == [same, "https://www.datacenterdynamics.com/en/news/b/"]
    assert provider.calls == [("news", "q-news", 1), ("news", "q-news", 2), ("web", "q-web", 1)]


def test_company_profile_stubs_are_never_leads():
    from tracker.ingest.search import is_useful_host

    assert not is_useful_host("https://www.cbinsights.com/company/airtrunk")
    assert not is_useful_host("https://app.dealroom.co/companies/terawulf")


def test_a_result_matching_only_in_its_snippet_is_not_the_same_story():
    headline = "Council rejects 80MW data center in northern Italy"
    assert not discover.same_story(
        headline,
        "The WA-AIR Room",
        "Council rejects 80MW data center in northern Italy, citing water",
    )
    assert discover.same_story(
        headline,
        "Council in northern Italy rejects 80MW data center, citing water",
        "",
    )


# --- The shipped keyword bank, against what it was measured on -------------------

#: 345 headlines and slugs with the verdict the 2026-10-18 bank was built to give:
#: real production rows, live feed items, web headlines, and a few constructed cases
#: that pin why a proposed exclusion was refused. `source` says which.
KEYWORD_CASES = json.loads((FIXTURES / "keyword_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "case", KEYWORD_CASES, ids=[f"{i}-{c['text'][:40]}" for i, c in enumerate(KEYWORD_CASES)]
)
def test_the_shipped_bank_judges_each_measured_case_as_measured(spec, case):
    """A change to `[filter]` that flips one of these is a decision, not an accident."""
    keep, reason = spec.matches(case["text"], topic_implied=case["implied"])
    assert keep is case["keep"], f"{reason} ({case['source']})"


# --- one walk a night ----------------------------------------------------------------

_OP_SITEMAP = "https://op.test/sitemap.xml"
_OP_URLSET = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    "<url><loc>https://op.test/news/op-breaks-ground-on-new-data-center-campus/</loc></url>"
    "</urlset>"
)


def _walk_config(tmp_path: Path) -> Path:
    config = tmp_path / "feeds.toml"
    config.write_text(
        '[[feed]]\nname = "f"\nurl = "https://f.test/rss"\n\n'
        '[filter]\ntopic = ["data cent*"]\nsignal = ["campus*"]\n\n'
        f'[[sitemap]]\nname = "op"\nurl = "{_OP_SITEMAP}"\ncompany = "Op"\n'
        "topic_implied = true\n",
        encoding="utf-8",
    )
    return config


def test_discoverys_walk_is_kept_and_a_later_walk_that_night_reads_it(session, tmp_path):
    """On 2026-10-19 enrich walked all 28 archives an hour after discovery had: 101
    requests for the bytes discovery had just fetched."""
    import asyncio

    fetcher = FakeFeedFetcher({_OP_SITEMAP: _OP_URLSET})
    discover.run(
        session, feeds_path=_walk_config(tmp_path), fetcher=fetcher, probe=False, since_days=None
    )
    assert _OP_SITEMAP in fetcher.calls

    later = FakeFeedFetcher({})
    walker = discover.RecentWalkFetcher(later, discover.walk_cache())
    result = asyncio.run(walker.fetch(_OP_SITEMAP))
    assert result.ok and "new-data-center-campus" in result.markdown
    assert later.calls == [] and (walker.read, walker.fetched) == (1, 0)
    assert result.via == discover.RecentWalkFetcher.VIA


def test_a_dry_run_keeps_no_walk(session, tmp_path):
    fetcher = FakeFeedFetcher({_OP_SITEMAP: _OP_URLSET})
    discover.run(
        session,
        feeds_path=_walk_config(tmp_path),
        fetcher=fetcher,
        probe=False,
        since_days=None,
        dry_run=True,
    )
    assert not cache_path(_OP_SITEMAP, discover.walk_cache()).exists()


def test_a_walk_older_than_the_night_is_walked_again(tmp_path):
    """Enrich run by hand the next working day walks the archives itself."""
    import asyncio
    import os
    import time

    root = tmp_path / "walks"
    asyncio.run(
        discover.RememberingFetcher(FakeFeedFetcher({_OP_SITEMAP: _OP_URLSET}), root).fetch(
            _OP_SITEMAP
        )
    )
    old = time.time() - discover.WALK_FRESH.total_seconds() - 60
    os.utime(cache_path(_OP_SITEMAP, root), (old, old))

    fetcher = FakeFeedFetcher({_OP_SITEMAP: _OP_URLSET})
    walker = discover.RecentWalkFetcher(fetcher, root)
    assert asyncio.run(walker.fetch(_OP_SITEMAP)).ok
    assert fetcher.calls == [_OP_SITEMAP] and (walker.read, walker.fetched) == (0, 1)
    never = discover.RecentWalkFetcher(FakeFeedFetcher({}), root)
    assert not asyncio.run(never.fetch("https://other.test/sitemap.xml")).ok
    assert never.fetched == 1, "a sitemap discovery did not walk is fetched as before"


def test_a_failed_fetch_is_not_kept_as_a_walk(tmp_path):
    import asyncio

    root = tmp_path / "walks"
    asyncio.run(discover.RememberingFetcher(FakeFeedFetcher({}), root).fetch(_OP_SITEMAP))
    assert not cache_path(_OP_SITEMAP, root).exists()
