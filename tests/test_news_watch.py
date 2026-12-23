"""Keeping up with the news: the keyword matcher, what discovery remembers, the
operator-newsroom walk, the campus news watch, and the morning's account of it.

The failures these pin, in the order they cost (measured 2026-10-18):

* Meta's "Kuna, we are online!" sat on Meta's own site for six weeks: the keyword
  filter dropped it on every walk of the sitemap and left no trace, and nothing
  searched the news for a campus whose fields were already filled.
* Plain-substring terms threw news away both ways: "jobs" cut "creating 100 jobs",
  "stock" cut Stockton.
* A watch result or a newsroom post sorted behind a backlog of a thousand.
"""

from __future__ import annotations

import datetime as dt
import re
import threading
import time
import zlib
from pathlib import Path

import pytest
from sqlalchemy import event, select

from tracker.ingest import desk, discover, watch
from tracker.ingest.discover import (
    Candidate,
    DiscoverReport,
    FeedSpec,
    FilterSpec,
    SitemapSpec,
    first_term,
    normalize_haystack,
)
from tracker.ingest.fetch import FetchResult
from tracker.ingest.search import QuotaExhausted, SearchHit
from tracker.models import (
    CompanyWatch,
    Condition,
    IngestUrl,
    NewsWatch,
    Project,
    SeenUrl,
    Source,
    Watch,
)
from tracker.vocab import PENDING_URL_STATUS

NOW = dt.datetime(2026, 10, 18, 10, 0)


def _hay(text: str) -> str:
    return normalize_haystack(text)


# --- the matcher -------------------------------------------------------------------


def test_a_term_matches_whole_words_and_a_star_the_start_of_one():
    assert first_term(["stock"], _hay("Stockton data center approved")) is None
    assert first_term(["stock"], _hay("Data center stock falls")) == "stock"
    assert first_term(["announc*"], _hay("Meta announced a campus")) == "announc*"
    assert first_term(["data cent*"], _hay("the data-centre in Slough")) == "data cent*"
    assert first_term(["jobs"], _hay("creating 100 new jobs")) == "jobs", "a word is a word"
    assert first_term(["ebook"], _hay("Facebook campus")) is None, "no longer inside a word"


def test_quotes_and_closed_up_figures_are_normalized_like_the_terms():
    assert first_term(["mw"], _hay("a 900MW campus")) == "mw"
    assert first_term(["meta"], _hay("Meta\u2019s campus")) == "meta"
    assert first_term(["were growing"], _hay("/2025/09/montgomery-were-growing/"))
    assert first_term(["we're growing"], _hay("Montgomery, we\u2019re growing!"))


SPEC = FilterSpec(
    topic=("data cent*",),
    signal=("campus*", "online", "operational"),
    exclude=("careers", "podcast"),
    risk_signal=("withdraw*",),
)


def test_a_headline_naming_a_tracked_campus_is_kept_without_a_keyword():
    entries = [
        Candidate("https://a.test/kuna-update", "Kuna update from Meta", "f"),
        Candidate("https://a.test/kuna-podcast", "Kuna podcast with Meta", "f"),
        Candidate("https://a.test/other", "Something else entirely", "f"),
    ]
    kept, dropped = discover.judge_candidates(
        entries, SPEC, known=lambda c: 1543 if "kuna" in c.url else None
    )
    assert [c.url for c in kept] == ["https://a.test/kuna-update"]
    reasons = {c.url: why for c, why in dropped}
    assert reasons["https://a.test/kuna-podcast"].startswith("excluded"), "exclusion still wins"
    assert "no data-center topic" in reasons["https://a.test/other"]


def test_a_county_is_not_a_distinctive_name():
    """ "Newton County Data Center" made every Meta post naming any county about it."""
    assert "county" in discover._GENERIC_NAME_TOKENS


# --- what discovery remembers ---------------------------------------------------------


def test_every_entry_is_remembered_once_and_a_later_queueing_upgrades_it(session):
    entry = Candidate("https://a.test/x?utm_source=feed", "X", "feed-a")
    discover.record_seen(session, [(entry, discover.DROPPED, "no signal")], now=NOW)
    discover.record_seen(
        session,
        [(Candidate("https://a.test/x", "X", "feed-b"), discover.QUEUED, None)],
        now=NOW + dt.timedelta(days=1),
    )
    [row] = session.scalars(select(SeenUrl)).all()
    assert row.source == "feed-a", "where it was first seen"
    assert row.verdict == discover.QUEUED
    assert row.last_seen_at == NOW + dt.timedelta(days=1)


def test_a_revised_filter_queues_what_the_old_one_dropped(session, tmp_path: Path):
    config = tmp_path / "feeds.toml"
    config.write_text(
        '[[feed]]\nname = "f"\nurl = "https://f.test/rss"\n\n'
        '[filter]\ntopic = ["data cent*"]\nsignal = ["online"]\n',
        encoding="utf-8",
    )
    discover.record_seen(
        session,
        [
            (Candidate("https://a.test/1", "Data center goes online", "f"), discover.DROPPED, "x"),
            (Candidate("https://a.test/2", "Data center", "f"), discover.DROPPED, "x"),
            (
                Candidate("https://a.test/3", "Data center online", "f"),
                discover.DROPPED,
                discover.TOO_OLD,
            ),
        ],
        now=NOW,
    )
    queued = discover.rejudge(session, feeds_path=config)
    assert [c.url for c in queued] == ["https://a.test/1"]
    assert session.scalar(select(IngestUrl.url)) == "https://a.test/1"
    assert {r.url: r.verdict for r in session.scalars(select(SeenUrl))}["https://a.test/3"] == (
        discover.DROPPED
    ), "too old is not a filter's verdict"


# --- the operator-newsroom walk --------------------------------------------------------

_SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{rows}
</urlset>"""


def _urlset(*rows: tuple[str, str]) -> str:
    return _SITEMAP.format(
        rows="\n".join(f"<url><loc>{u}</loc><lastmod>{m}</lastmod></url>" for u, m in rows)
    )


class Fetcher:
    def __init__(self, mapping: dict[str, str]) -> None:
        self.mapping = mapping

    async def fetch(self, url: str) -> FetchResult:
        body = self.mapping.get(url)
        if body is None:
            return FetchResult(url, False, error="HTTP 404", status=404, fetched_at=NOW, via="t")
        return FetchResult(url, True, markdown=body, status=200, fetched_at=NOW, via="t")


OWN = SitemapSpec(
    "meta-datacenters",
    "https://dc.test/sitemap.xml",
    source_type="company_filing",
    topic_implied=True,
    company="Meta",
)
NEWSROOM_SPEC = FilterSpec(
    topic=("data cent*",), signal=("hello",), exclude=("careers",), risk_signal=()
)


def test_an_operator_newsroom_is_caught_up_once_then_read_whole(session):
    first = _urlset(
        ("https://dc.test/2026/04/hello-tulsa/", "2025-11-01T00:00:00+00:00"),
        ("https://dc.test/2021/03/sarpy-update/", "2025-11-25T00:00:00+00:00"),
    )
    report = DiscoverReport()
    queued, seen = discover.watch_newsrooms(
        session, [OWN], Fetcher({OWN.url: first}), NEWSROOM_SPEC, report=report
    )
    # The first walk is a catch-up: what passes the filter, and nothing else.
    assert [c.url for c in queued] == ["https://dc.test/2026/04/hello-tulsa/"]
    assert queued[0].published_at == dt.datetime(2026, 4, 1), "the path's month, not lastmod"
    verdicts = {c.url: (v, why) for c, v, why in seen}
    assert verdicts["https://dc.test/2021/03/sarpy-update/"][0] == discover.LISTED
    tulsa = verdicts["https://dc.test/2026/04/hello-tulsa/"]
    assert tulsa[0] == discover.QUEUED
    assert tulsa[1].startswith("catch-up"), "not read ahead of the backlog as news"
    discover.queue_candidates(session, queued, run_id="t", report=DiscoverReport())
    discover.record_seen(session, seen, now=NOW)

    second = _urlset(
        ("https://dc.test/2026/04/hello-tulsa/", "2025-11-01T00:00:00+00:00"),
        ("https://dc.test/2021/03/sarpy-update/", "2025-11-25T00:00:00+00:00"),
        ("https://dc.test/kuna-we-are-online/", "2026-09-03T16:07:32+00:00"),
        ("https://dc.test/careers/", "2026-09-04T00:00:00+00:00"),
    )
    queued, seen = discover.watch_newsrooms(
        session,
        [OWN],
        Fetcher({OWN.url: second}),
        NEWSROOM_SPEC,
        report=DiscoverReport(),
        now=dt.datetime(2026, 9, 4, 10),
    )
    # From then on everything new on the operator's own site is read, no keyword
    # needed, dated by its lastmod; an exclusion still keeps a careers page out.
    assert [c.url for c in queued] == ["https://dc.test/kuna-we-are-online/"]
    assert queued[0].published_at == dt.datetime(2026, 9, 3, 16, 7, 32)
    assert {(c.url, v, why) for c, v, why in seen} == {
        ("https://dc.test/kuna-we-are-online/", discover.QUEUED, discover.NEWSROOM_NEW),
        ("https://dc.test/careers/", discover.DROPPED, "excluded by 'careers'"),
    }


def _walk(session, spec, body, **kw):
    kw.setdefault("now", NOW)
    queued, seen = discover.watch_newsrooms(
        session, [spec], Fetcher({spec.url: body}), NEWSROOM_SPEC, report=DiscoverReport(), **kw
    )
    discover.queue_candidates(session, queued, run_id="t", report=DiscoverReport())
    discover.record_seen(session, seen, now=NOW)
    return queued, seen


def test_a_surge_of_unseen_posts_is_read_as_a_catch_up_not_as_news(session):
    """A child sitemap that failed on the first walk answers the next night: its
    hundreds of old posts are not tonight's news, and lastmod is no publish date."""
    _walk(session, OWN, _urlset(("https://dc.test/first/", "2026-01-01")))
    rows = [(f"https://dc.test/old-post-{i}/", "2026-09-15") for i in range(40)]
    rows.append(("https://dc.test/2026/10/hello-tulsa/", "2026-10-17"))
    queued, seen = _walk(session, OWN, _urlset(*rows))
    assert [c.url for c in queued] == ["https://dc.test/2026/10/hello-tulsa/"]
    assert queued[0].published_at == dt.datetime(2026, 10, 1), "the path's month, not lastmod"
    assert sum(1 for _, v, _ in seen if v == discover.LISTED) == 40


THIRD = SitemapSpec("utilitydive-archive", "https://ud.test/sitemap.xml")


def test_an_entry_listed_late_is_a_catch_up_not_news(session):
    """Utility Dive answered six monthly child sitemaps with a challenge on the first
    walk (2026-10-19). The night they answer, their 2024 articles are unseen."""
    _walk(session, THIRD, _urlset(("https://ud.test/news/first/", "2026-10-18")), now=NOW)
    _walk(session, OWN, _urlset(("https://dc.test/first/", "2026-10-18")), now=NOW)
    rows = [
        ("https://ud.test/news/data-center-campus-hello-2024/", "2024-11-20"),
        ("https://ud.test/news/data-center-campus-hello-today/", "2026-10-17"),
    ]
    queued, seen = _walk(session, THIRD, _urlset(*rows), now=NOW)
    assert [c.url for c in queued] == ["https://ud.test/news/data-center-campus-hello-today/"]
    late = {c.url: (v, why) for c, v, why in seen}[
        "https://ud.test/news/data-center-campus-hello-2024/"
    ]
    assert late == (discover.LISTED, "listed late")

    # On an operator's own site a late post is judged by the filter, not read whole.
    rows = [("https://dc.test/2024/05/a-community-grant/", "2024-05-02")]
    rows += [("https://dc.test/2024/06/hello-tulsa/", "2024-06-02")]
    queued, seen = _walk(session, OWN, _urlset(*rows), now=NOW)
    assert [c.url for c in queued] == ["https://dc.test/2024/06/hello-tulsa/"]
    assert {why for _, _, why in seen} >= {"catch-up: topic implied by the feed + 'hello'"}


def test_a_renamed_newsroom_is_not_walked_for_the_first_time_again(session):
    from dataclasses import replace

    _walk(session, OWN, _urlset(*[(f"https://dc.test/p{i}/", "2026-01-01") for i in range(10)]))
    renamed = replace(OWN, name="meta-dc-renamed")
    rows = [(f"https://dc.test/p{i}/", "2026-01-01") for i in range(10)]
    rows.append(("https://dc.test/kuna-we-are-online/", "2026-10-17"))
    queued, _ = _walk(session, renamed, _urlset(*rows))
    assert [c.url for c in queued] == ["https://dc.test/kuna-we-are-online/"]


def test_the_sighting_that_queued_a_url_owns_its_record(session):
    archive = Candidate("https://a.test/story", "story", "utilitydive-archive")
    feed = Candidate("https://a.test/story", "Data center story", "utilitydive")
    discover.record_seen(
        session, [(archive, discover.DROPPED, "no signal"), (feed, discover.QUEUED, None)], now=NOW
    )
    [row] = session.scalars(select(SeenUrl)).all()
    assert (row.verdict, row.source) == (discover.QUEUED, "utilitydive")


def test_a_relative_link_is_resolved_and_found_again(session):
    rss = (
        "<rss><channel><item><title>Data center campus</title><link>/news/x</link></item>"
        "<item><title>Mail</title><link>mailto:a@b.test</link></item></channel></rss>"
    )
    [entry] = discover.parse_feed(rss, FeedSpec("f", "https://pub.test/feed/"))
    assert entry.url == "https://pub.test/news/x"
    discover.record_seen(session, [(Candidate("/odd", "x", "f"), discover.DROPPED, "x")], now=NOW)
    discover.record_seen(session, [(Candidate("/odd", "x", "f"), discover.DROPPED, "x")], now=NOW)
    assert len(session.scalars(select(SeenUrl)).all()) == 1


def test_a_term_with_no_letter_or_digit_is_refused(tmp_path):
    config = tmp_path / "feeds.toml"
    config.write_text(
        '[[feed]]\nname = "f"\nurl = "https://f.test/rss"\n\n'
        '[filter]\ntopic = ["data cent*"]\nsignal = ["campus*"]\nexclude = ["&"]\n',
        encoding="utf-8",
    )
    with pytest.raises(discover.DiscoverError, match="no letter or digit"):
        discover.load_config(config)


def test_media_child_sitemaps_are_not_walked():
    index = (
        '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<sitemap><loc>https://dc.test/sitemap-1.xml</loc></sitemap>"
        "<sitemap><loc>https://dc.test/image-sitemap-1.xml</loc></sitemap>"
        "<sitemap><loc>https://dc.test/video-sitemap-1.xml</loc></sitemap>"
        "</sitemapindex>"
    )
    assert discover.index_children(index) == ["https://dc.test/sitemap-1.xml"]
    for kept in ("media-releases-sitemap.xml", "media/post-sitemap.xml", "port-authority-news.xml"):
        assert not discover._MEDIA_SITEMAP.search(kept.rsplit("/", 1)[-1]), kept
    for dropped in ("db-authors-sitemap.xml", "post_tag-sitemap.xml", "sitemap-image-1.xml"):
        assert discover._MEDIA_SITEMAP.search(dropped), dropped


def test_a_sitemap_read_as_a_feed_keeps_its_newest_entries():
    rows = [(f"https://m.test/p{i}", f"2026-01-{i % 28 + 1:02d}") for i in range(80)]
    rows.append(("https://m.test/changed", "2026-10-14"))
    entries = discover.parse_feed(_urlset(*rows), FeedSpec("m", "https://m.test/s.xml"))
    assert len(entries) == discover.MAX_PER_FEED
    assert entries[0].url == "https://m.test/changed"


def test_a_site_wide_edit_is_not_news():
    """morethanjustparks re-dated 1,234 pages on 2026-10-14, its index pages among
    them, and dated that day they were read first as news. Pages changed one by one
    keep their date and come first; the edit's keep only a date their address holds."""
    rows = [(f"https://m.test/state/s{i}", "2026-10-14") for i in range(40)]
    rows += [("https://m.test/2026/09/posted", "2026-10-14")]
    rows += [("https://m.test/campus/new-one", "2026-10-16"), ("https://m.test/old", "2026-03-02")]
    entries = discover.parse_feed(_urlset(*rows), FeedSpec("m", "https://m.test/s.xml"))
    dated = {e.url: e.published_at for e in entries}
    assert [e.url for e in entries[:3]] == [
        "https://m.test/campus/new-one",
        "https://m.test/2026/09/posted",
        "https://m.test/old",
    ]
    assert dated["https://m.test/2026/09/posted"] == dt.datetime(2026, 9, 1)
    assert dated["https://m.test/state/s0"] is None


# --- the reading order ---------------------------------------------------------------


def _queue(session, url, feed, published):
    session.add(
        IngestUrl(
            url=url,
            run_id="t",
            status=PENDING_URL_STATUS,
            feed=feed,
            published_at=published,
            attempts=0,
            first_seen_at=NOW,
            last_tried_at=NOW,
        )
    )


def test_watch_results_come_after_the_news_and_before_the_backlog(session, monkeypatch):
    monkeypatch.setattr(discover, "utcnow", lambda: NOW)
    _queue(session, "https://a.test/old-backlog", "prospect:x", NOW - dt.timedelta(days=300))
    _queue(session, "https://a.test/watch-old", "watch:#1543", NOW - dt.timedelta(days=200))
    _queue(session, "https://a.test/news", "lead", NOW - dt.timedelta(days=2))
    _queue(session, "https://a.test/future", "lead", NOW + dt.timedelta(days=40))
    # A newsroom post queued as new tonight goes with the watch's finds; one an old
    # --deep sweep queued under the same feed name does not.
    _queue(session, "https://dc.test/new-post", "meta-datacenters", NOW - dt.timedelta(days=90))
    _queue(session, "https://dc.test/deep-post", "meta-datacenters", NOW - dt.timedelta(days=90))
    discover.record_seen(
        session,
        [
            (
                Candidate("https://dc.test/new-post", "x", "meta-datacenters"),
                discover.QUEUED,
                discover.NEWSROOM_NEW,
            )
        ],
        now=NOW,
    )
    session.flush()
    order = [row.url for row in discover.pending(session, new_first=True)]
    assert order.index("https://a.test/news") < order.index("https://a.test/watch-old")
    assert order.index("https://a.test/watch-old") < order.index("https://a.test/old-backlog")
    assert order.index("https://dc.test/new-post") < order.index("https://dc.test/deep-post")
    assert order[0] != "https://a.test/future", "a date in the future is no date"


def test_a_builders_post_about_an_unknown_campus_takes_turns_with_the_watch(session, monkeypatch):
    """The watch's first look queued about 5,000 results; read first, they would have
    kept Meta's "Hello Tulsa" -- a campus the database never held -- waiting weeks."""
    monkeypatch.setattr(discover, "utcnow", lambda: NOW)
    days = dt.timedelta(days=1)
    _queue(session, "https://a.test/news", "lead", NOW - 2 * days)
    _queue(session, "https://a.test/w-undated", "watch:#1", None)
    for n in (210, 220, 230):
        _queue(session, f"https://a.test/w{n}", "watch:#1", NOW - n * days)
    meta = "https://datacenters.atmeta.com"
    _queue(session, f"{meta}/2026/04/hello-tulsa/", "meta-datacenters", dt.datetime(2026, 4, 1))
    _queue(session, f"{meta}/2024/05/hello-x/", "meta-datacenters", dt.datetime(2024, 5, 1))
    _queue(session, "https://dir.test/a-campus", "servercountry-archive", NOW - 100 * days)
    # Recent, but the watch's: on 2026-10-19 about 350 of its first-look results fell
    # inside the email's window, and counted as news they took every slot.
    _queue(session, "https://a.test/w3", "watch:#1", NOW - 3 * days)
    _queue(session, "https://a.test/w5", "watch:#1", NOW - 5 * days)
    session.flush()
    order = [row.url for row in discover.pending(session, new_first=True)]
    assert order == [
        "https://a.test/news",
        "https://a.test/w3",
        f"{meta}/2026/04/hello-tulsa/",
        "https://a.test/w5",
        f"{meta}/2024/05/hello-x/",
        "https://a.test/w210",
        "https://a.test/w220",
        "https://a.test/w230",
        "https://a.test/w-undated",
        "https://dir.test/a-campus",
    ]


# --- the campus news watch ------------------------------------------------------------


def _campus(session, n: int, **kw) -> Project:
    project = Project(
        name=kw.pop("name", "Meta Kuna"),
        company=kw.pop("company", "Meta"),
        state=kw.pop("state", "ID"),
        city=kw.pop("city", "Kuna"),
        county=kw.pop("county", "Ada County"),
        dedup_key=f"key-{n}",
        phase=kw.pop("phase", "construction"),
        **kw,
    )
    session.add(project)
    session.flush()
    return project


def _date_cited(session, project) -> None:
    """A citation stating the campus's online date in words the gate verified."""
    session.add(
        Source(
            project_id=project.id,
            url=f"https://news.test/date/{project.id}",
            source_type="trade_press",
            claims=f'{{"expected_online": "{project.expected_online.isoformat()}"}}',
            fields="expected_online",
        )
    )
    session.flush()
    session.refresh(project)


def test_the_query_names_the_company_as_the_press_does_and_the_place():
    kuna = Project(name="Meta Kuna", company="Meta", city="Kuna", county="Ada County")
    assert watch.anchor(kuna) == '"Meta" ("Kuna" OR "Ada County")'
    qts = Project(name="Digital Gateway", company="QTS Data Centers", county="Prince William")
    assert watch.anchor(qts) == '"QTS" ("Prince William County" OR "Digital Gateway")'
    old = Project(name="Eagle Mountain Data Center", company="Facebook", city="Eagle Mountain")
    assert watch.anchor(old) == '("Facebook" OR "Meta") "Eagle Mountain"'
    code = Project(name="Stargate (Project Jupiter)", company="Oracle", city="Las Cruces")
    assert watch.anchor(code) == '"Oracle" ("Las Cruces" OR "Project Jupiter")'
    assert watch.anchor(Project(name="Data Center Campus", company="Acme")) is None


def test_a_site_code_or_a_short_whole_name_is_searched_and_a_short_word_is_not():
    """Tesla's go-live search never said "Dojo" and could not find its shutdown; a
    DataBank building is "IAD3" in the trade press. "One" in "Houston One" is a word."""
    dojo = Project(name="Dojo", company="Tesla", city="Palo Alto")
    assert watch.anchor(dojo) == '"Tesla" ("Palo Alto" OR "Dojo")'
    mp2 = Project(name="Savvis MP2", company="Savvis", city="Shakopee")
    assert watch.anchor(mp2) == '("Savvis" OR "Centersquare") ("Shakopee" OR "MP2")'
    split = Project(name="VA-2", company="Iron Mountain", city="Manassas")
    assert watch.anchor(split) == '"Iron Mountain" ("Manassas" OR "VA 2")'
    for name, city in (
        ("Houston One", "Houston"),
        ("Hillsboro Meta Campus", "Hillsboro"),
        ("San Antonio Edge Data Center", "San Antonio"),
    ):
        row = Project(name=name, company="Acme", city=city, state="TX")
        assert watch.anchor(row) == f'"Acme" "{city}"', name


def test_a_follow_up_asks_for_the_dates_since_the_last_look_newest_first():
    """Google's fixed windows rank a page of ten by relevance; a busy place's older
    stories could fill it and push out the one published since the last look."""
    assert watch.window_for(NOW - dt.timedelta(hours=20), NOW) == (
        "cdr:1,cd_min:10/16/2026,cd_max:10/18/2026,sbd:1"
    )
    assert watch.window_for(NOW - dt.timedelta(days=90), NOW) == "qdr:y"


@pytest.mark.parametrize(
    ("company", "term"),
    [
        ("QTS Data Centers", '"QTS"'),
        ("Amazon Web Services (AWS)", '("Amazon Web Services" OR "AWS")'),
        ("TA Realty / EdgeConneX", '("TA Realty" OR "EdgeConneX")'),
        ("Yondr Group and Cerberus", '("Yondr Group and Cerberus" OR "Yondr Group" OR "Cerberus")'),
        ("Prologis, L.P.", '"Prologis"'),
        ("The Data Centers LLC", '"The Data Centers"'),
    ],
)
def test_a_company_is_searched_under_every_name_the_press_uses(company, term):
    assert watch._company_term(Project(company=company)) == term


def test_two_counties_are_two_places_and_various_is_none():
    row = Project(
        name="Amazon campuses",
        company="Amazon",
        city="Various",
        county="Caddo and Bossier parishes",
        state="LA",
    )
    assert watch.anchor(row) == '"Amazon" ("Caddo Parish" OR "Bossier Parish")'
    vague = Project(name="Calvert Technology Center", company="AWS", county="Calvert County")
    assert watch.anchor(vague) == '("AWS" OR "Amazon") "Calvert County"'


class FakeNews:
    def __init__(self, news=(), web=(), fail_after: int | None = None):
        self.news_hits, self.web_hits = list(news), list(web)
        self.calls: list[tuple[str, str, str]] = []
        self.fail_after = fail_after

    def _spend(self):
        if self.fail_after is not None and len(self.calls) >= self.fail_after:
            raise QuotaExhausted("cap")

    def news(self, query, *, page=1, window="qdr:w"):
        self._spend()
        self.calls.append(("news", query, window))
        return self.news_hits

    def recent(self, query, *, page=1, window="qdr:w"):
        self._spend()
        self.calls.append(("web", query, window))
        return self.web_hits


def _hit(url, title, snippet="", date="2 days ago"):
    return SearchHit(url=url, title=title, snippet=snippet, query="q", date=date)


def test_a_first_look_reaches_back_a_year_and_a_later_one_to_the_last(session):
    kuna = _campus(session, 1)
    provider = FakeNews(
        news=[
            _hit("https://news.test/kuna-online", "Meta's Kuna data center is now online"),
            _hit("https://news.test/old", "Meta Kuna data center plans", date="Jan 3, 2024"),
            _hit("https://www.facebook.com/kuna", "Kuna data center online"),
            _hit("https://news.test/weather", "Kuna weather this weekend"),
        ],
        web=[_hit("https://news.test/kuna-expands", "Meta expands Kuna campus", date="")],
    )
    report = watch.run(session, provider=provider, now=NOW, feeds_path=_feeds(session))
    assert [c[0] for c in provider.calls] == ["news", "web"]
    assert all(c[2] == "qdr:y" for c in provider.calls)
    assert '"online" OR "operational"' in provider.calls[1][1], "the words its stage waits on"
    urls = set(session.scalars(select(IngestUrl.url)))
    assert urls == {"https://news.test/kuna-online", "https://news.test/kuna-expands"}
    assert {r.feed for r in session.scalars(select(IngestUrl))} == {f"watch:#{kuna.id}"}
    look = session.get(NewsWatch, kuna.id)
    assert look.baseline_at == NOW and look.queries == 2 and look.queued == 2
    assert report.queued == 2

    later = FakeNews()
    watch.run(session, provider=later, now=NOW + dt.timedelta(hours=12), feeds_path=_feeds(session))
    assert later.calls == [], "not due: construction is looked at daily"
    # A night that starts a little earlier than the last is still the next day.
    watch.run(
        session,
        provider=later,
        now=NOW + dt.timedelta(hours=23, minutes=59),
        feeds_path=_feeds(session),
    )
    assert [(c[0], c[2]) for c in later.calls] == [
        ("news", "cdr:1,cd_min:10/17/2026,cd_max:10/19/2026,sbd:1")
    ]


def test_a_failed_follow_up_leaves_the_window_open(session):
    """A missed night is late news, not lost news: the clock moves only when the
    search went through."""
    from tracker.ingest.search import SearchError

    kuna = _campus(session, 9)
    session.add(NewsWatch(project_id=kuna.id, baseline_at=NOW, checked_at=NOW))
    session.flush()

    class Broken(FakeNews):
        def news(self, query, *, page=1, window="qdr:w"):
            raise SearchError("proxy 502")

    watch.run(
        session, provider=Broken(), now=NOW + dt.timedelta(days=1), feeds_path=_feeds(session)
    )
    assert session.get(NewsWatch, kuna.id).checked_at == NOW


def test_a_date_given_in_weeks_is_not_stored_as_a_day(session):
    kuna = _campus(session, 10)
    provider = FakeNews(
        news=[
            _hit("https://news.test/a", "Kuna data center online", date="3 weeks ago"),
            _hit("https://news.test/b", "Kuna data center campus", date="2 days ago"),
        ]
    )
    watch.run(session, provider=provider, now=NOW, feeds_path=_feeds(session))
    dates = {r.url: r.published_at for r in session.scalars(select(IngestUrl))}
    assert dates["https://news.test/a"] is None, "the page's own date fills it when read"
    assert dates["https://news.test/b"] == NOW - dt.timedelta(days=2)
    assert kuna.id


def test_a_look_taken_after_midnight_is_due_at_that_evenings_run(session):
    """The first look at every campus ran by hand from 00:11 on 2026-10-19; at six
    hours' slack every daily campus fell due at 18:11, after that night's watch."""
    campus = _campus(session, 2, phase="construction")
    took = dt.datetime(2026, 10, 18, 16, 11)  # 00:11 in Beijing
    session.add(NewsWatch(project_id=campus.id, baseline_at=took, checked_at=took))
    session.flush()
    evening = dt.datetime(2026, 10, 19, 10, 4)  # 18:04: the loop's watch
    assert [p.id for p, _ in watch.due(session, now=evening)[0]] == [campus.id]
    assert watch.due(session, now=took + dt.timedelta(hours=5))[0] == [], "not twice a day"


def test_a_watched_companys_operating_campus_is_looked_at_daily(session):
    from tracker import accounts

    campus = _campus(session, 2, phase="operational")
    session.add(NewsWatch(project_id=campus.id, baseline_at=NOW, checked_at=NOW))
    session.flush()
    assert watch.due(session, now=NOW + dt.timedelta(days=1, hours=1))[0] == []
    account = accounts.create(session, "reader@example.com", "a long enough password 1")
    session.add(Watch(account_id=account.id, entry="Meta", company_key="meta"))
    session.flush()
    followups, _ = watch.due(session, now=NOW + dt.timedelta(days=1, hours=1))
    assert [p.id for p, _ in followups] == [campus.id]


def test_a_campus_with_nothing_new_in_two_weeks_is_looked_at_weekly(session):
    """Over 14 nights to 11-04, 396 of 892 campuses searched daily produced nothing
    readable, and their searches were half the night's."""
    from tracker import accounts

    quiet = _campus(session, 2, phase="construction")
    young = _campus(session, 3, name="Hyperion", city="Rayville", phase="construction")
    long_ago, lately = NOW - dt.timedelta(days=30), NOW - dt.timedelta(days=2)
    session.add(NewsWatch(project_id=quiet.id, baseline_at=long_ago, checked_at=lately))
    session.add(
        NewsWatch(project_id=young.id, baseline_at=NOW - dt.timedelta(days=5), checked_at=lately)
    )
    # An old citation is not news: it was first seen before the two weeks.
    session.add(Source(project_id=quiet.id, url="https://news.test/old", source_type="trade_press"))
    session.add(
        IngestUrl(url="https://news.test/old", run_id="t", status="ok", first_seen_at=long_ago)
    )
    session.flush()

    assert [p.id for p, _ in watch.due(session, now=NOW)[0]] == [young.id], (
        "a campus first looked at five days ago is still daily"
    )
    assert quiet.id in [p.id for p, _ in watch.due(session, now=NOW + dt.timedelta(days=5))[0]]

    session.add(Source(project_id=quiet.id, url="https://news.test/new", source_type="trade_press"))
    session.add(
        IngestUrl(url="https://news.test/new", run_id="t", status="ok", first_seen_at=lately)
    )
    session.flush()
    assert quiet.id in [p.id for p, _ in watch.due(session, now=NOW)[0]], (
        "a new citation, from anywhere, makes it daily again"
    )

    session.delete(session.scalars(select(Source).where(Source.url.endswith("/new"))).one())
    account = accounts.create(session, "reader@example.com", "a long enough password 1")
    session.add(Watch(account_id=account.id, entry="Meta", company_key="meta"))
    session.flush()
    assert quiet.id in [p.id for p, _ in watch.due(session, now=NOW)[0]], (
        "a campus a reader watches is never quiet"
    )


def test_the_search_cap_stops_the_watch_and_keeps_what_it_did(session):
    a = _campus(session, 3, mw_planned=900.0)
    b = _campus(
        session, 4, name="Hyperion", city="Rayville", county="Richland Parish", mw_planned=100.0
    )
    provider = FakeNews(fail_after=2)
    report = watch.run(session, provider=provider, now=NOW, feeds_path=_feeds(session))
    assert report.stopped == "cap"
    assert session.get(NewsWatch, a.id).baseline_at == NOW, "the largest went first, whole"
    assert session.get(NewsWatch, b.id) is None, "untouched, so first in line next night"


def _feeds(session) -> Path:
    """A feeds.toml with a small filter, written beside the test database."""
    path = Path(session.get_bind().url.database).with_name("feeds.toml")
    path.write_text(
        '[[feed]]\nname = "f"\nurl = "https://f.test/rss"\n\n'
        '[filter]\ntopic = ["data cent*"]\nsignal = ["online", "campus*", "plans"]\n',
        encoding="utf-8",
    )
    return path


# --- the company watch ------------------------------------------------------------------


def test_a_company_with_three_campuses_or_a_watched_one_is_searched_as_a_company(session):
    """The campus watch asks only about campuses held; a company's next one is
    likely somewhere the database holds nothing."""
    from tracker import accounts

    for n in range(3):
        _campus(session, 100 + n, name=f"Meta site {n}", city=f"Town{n}")
    _campus(session, 110, company="Foo Corp", name="Foo One", city="Elsewhere")
    account = accounts.create(session, "reader@example.com", "a long enough password 1")
    session.add(Watch(account_id=account.id, entry="xAI", company_key="xai"))
    session.flush()
    due = watch.companies_due(session, now=NOW)
    assert [(key, label) for key, label, _ in due] == [("xai", "xAI"), ("meta", "Meta")]


def test_a_weeks_company_searches_are_spread_a_seventh_a_night_watched_ones_never_held(session):
    """75 companies came due together on 2026-11-10, against about 16 on an ordinary
    night: a week after a night that had searched them all."""
    from tracker import accounts

    for c in range(14):
        for n in range(3):
            _campus(session, 300 + c * 3 + n, company=f"Co{c}", name=f"Co{c} site {n}",
                    city=f"Town{c}x{n}")  # fmt: skip
        session.add(
            CompanyWatch(
                company_key=f"co{c}", baseline_at=NOW, checked_at=NOW - dt.timedelta(days=c)
            )
        )
    account = accounts.create(session, "reader@example.com", "a long enough password 1")
    session.add(Watch(account_id=account.id, entry="xAI", company_key="xai"))
    session.flush()

    later = NOW + dt.timedelta(days=7)
    plan, held = watch.tonights_companies(session, now=later)
    keys = [key for key, _, _ in plan]
    assert keys[0] == "xai", "a watched company is searched daily and never held"
    assert len(keys) == 1 + 2 and held == 12, "14 weekly companies: two a night"
    assert keys[1:] == ["co13", "co12"], "the most overdue first"


def test_a_company_search_reaches_back_a_month_then_to_its_last_look():
    first = watch.company_query("Meta", None, now=NOW)
    assert first.text == '"Meta" "data center"' and first.window == "qdr:m"
    look = CompanyWatch(company_key="meta", baseline_at=NOW, checked_at=NOW)
    later = watch.company_query("Meta", look, now=NOW + dt.timedelta(days=7))
    assert later.window.startswith("cdr:1,") and later.window.endswith(",sbd:1")


def test_a_companys_news_is_queued_and_its_next_search_waits_a_week(session):
    for n in range(3):
        _campus(session, 120 + n, name=f"Meta site {n}", city=f"Town{n}")
    provider = FakeNews(
        news=[
            _hit(
                "https://news.test/meta-lea-county",
                "Meta plans $10 billion data center campus in Lea County",
            ),
            _hit("https://news.test/meta-earnings", "Meta earnings beat on ad revenue"),
        ]
    )
    report = watch.run_companies(session, provider=provider, now=NOW, feeds_path=_feeds(session))
    assert provider.calls == [("news", '"Meta" "data center"', "qdr:m")]
    queued = {row.url: row.feed for row in session.scalars(select(IngestUrl))}
    assert queued == {"https://news.test/meta-lea-county": "watch:company:meta"}
    assert report.queued == 1
    assert watch.companies_due(session, now=NOW + dt.timedelta(days=1)) == []
    later = watch.companies_due(session, now=NOW + dt.timedelta(days=7))
    assert [key for key, _, _ in later] == ["meta"]


# --- follow-ups sent together ------------------------------------------------------------


class FakePages(FakeNews):
    """A news search whose results come a page at a time."""

    def __init__(self, pages, **kw):
        super().__init__(**kw)
        self.pages = pages

    def news(self, query, *, page=1, window="qdr:w"):
        self._spend()
        self.calls.append(("news", query, window))
        return self.pages[page - 1] if page <= len(self.pages) else []


def _looked(session, *campuses, at=NOW):
    for campus in campuses:
        session.add(NewsWatch(project_id=campus.id, baseline_at=at, checked_at=at))
    session.flush()


def test_a_companys_follow_ups_go_out_as_one_search_and_each_result_to_its_campus(session):
    """On 2026-11-03 1,083 follow-ups, one a campus, returned 2,011 results at a
    credit each; one search for a company's towns fills its pages instead."""
    kuna = _campus(session, 200)
    rayville = _campus(session, 201, name="Hyperion", city="Rayville", county="Richland Parish")
    _looked(session, kuna, rayville)
    provider = FakePages(
        [
            [
                _hit("https://news.test/kuna", "Meta's Kuna data center is now online"),
                _hit("https://news.test/hyperion", "Meta Hyperion data center campus expands"),
                _hit("https://news.test/lea", "Meta plans data center campus in Lea County"),
            ]
        ]
    )
    report = watch.run(
        session, provider=provider, now=NOW + dt.timedelta(days=1), feeds_path=_feeds(session)
    )
    assert len(provider.calls) == 1
    text = provider.calls[0][1]
    assert text.startswith('"Meta" (') and '"Kuna"' in text and '"Rayville"' in text
    queued = {row.url: row.feed for row in session.scalars(select(IngestUrl))}
    assert queued == {
        "https://news.test/kuna": f"watch:#{kuna.id}",
        "https://news.test/hyperion": f"watch:#{rayville.id}",
        "https://news.test/lea": "watch:company:meta",
    }
    assert report.queries == 1 and report.queued == 3
    assert dict(report.as_rows())["of them in a shared search"] == 2
    for campus in (kuna, rayville):
        assert session.get(NewsWatch, campus.id).checked_at == NOW + dt.timedelta(days=1)


def test_a_company_search_turns_its_pages_while_they_come_back_full(session):
    a = _campus(session, 210)
    b = _campus(session, 211, name="Hyperion", city="Rayville", county="Richland Parish")
    _looked(session, a, b)
    full = [_hit(f"https://news.test/{n}", f"Kuna data center campus {n}") for n in range(10)]
    provider = FakePages([full, full[:3]])
    watch.run(
        session, provider=provider, now=NOW + dt.timedelta(days=1), feeds_path=_feeds(session)
    )
    assert len(provider.calls) == 2, "the second page was short, so it was the last"


def test_a_failed_company_search_leaves_every_campus_window_open(session):
    from tracker.ingest.search import SearchError

    a = _campus(session, 220)
    b = _campus(session, 221, name="Hyperion", city="Rayville", county="Richland Parish")
    _looked(session, a, b)

    class Broken(FakeNews):
        def news(self, query, *, page=1, window="qdr:w"):
            raise SearchError("proxy 502")

    watch.run(
        session, provider=Broken(), now=NOW + dt.timedelta(days=1), feeds_path=_feeds(session)
    )
    assert {session.get(NewsWatch, c.id).checked_at for c in (a, b)} == {NOW}


def test_a_campus_far_behind_or_alone_in_its_company_is_searched_on_its_own():
    now = NOW + dt.timedelta(days=1)
    meta = [Project(id=n, name=f"Meta {n}", company="Meta", city=f"Town{n}") for n in (1, 2, 3)]
    foo = Project(id=4, name="Foo One", company="Foo Corp", city="Elsewhere")
    looks = [NewsWatch(project_id=p.id, baseline_at=NOW, checked_at=NOW) for p in [*meta, foo]]
    looks[2].checked_at = now - dt.timedelta(days=20)
    groups, alone = watch.split_followups(list(zip([*meta, foo], looks, strict=True)), now=now)
    assert [(key, [p.id for p, _ in members]) for key, members in groups] == [("meta", [1, 2])]
    assert [p.id for p, _ in alone] == [3, 4]


def test_campuses_alone_in_their_companies_share_their_states_search():
    """2026-11-10: 263 of 964 follow-ups were their company's only one due, a search
    each. By state they are about 60."""
    now = NOW + dt.timedelta(days=1)
    texas = [
        Project(id=1, name="Abilene campus", company="Crusoe", city="Abilene", state="TX"),
        Project(id=2, name="Amarillo site", company="Fermi America", city="Amarillo", state="TX"),
        Project(id=3, name="Lone site", company="NoCorp", city=None, county=None, state="TX"),
    ]
    ohio = Project(id=4, name="Lima campus", company="Acme", city="Lima", state="OH")
    projects = [*texas, ohio]
    looks = [NewsWatch(project_id=p.id, baseline_at=NOW, checked_at=NOW) for p in projects]
    groups, alone = watch.split_followups(list(zip(projects, looks, strict=True)), now=now)
    assert [(key, [p.id for p, _ in members]) for key, members in groups] == [("place:TX", [1, 2])]
    assert [p.id for p, _ in alone] == [3, 4], "no town to search by; alone in its state"

    [query] = watch.group_queries("place:TX", groups[0][1], now=now)
    assert query.text.startswith('"Texas" (') and '"Abilene"' in query.text
    assert '"Amarillo"' in query.text and "Crusoe" not in query.text


def test_a_states_search_labels_a_result_naming_none_of_its_campuses_by_the_state(session):
    abilene = _campus(
        session, 230, name="Abilene campus", company="Crusoe", state="TX", city="Abilene",
        county="Taylor County",
    )  # fmt: skip
    amarillo = _campus(
        session, 231, name="Amarillo site", company="Fermi America", state="TX",
        city="Amarillo", county="Potter County",
    )  # fmt: skip
    _looked(session, abilene, amarillo)
    provider = FakePages(
        [
            [
                _hit("https://news.test/abilene", "Abilene data center campus doubles"),
                _hit("https://news.test/odessa", "Odessa approves a new data center campus"),
            ]
        ]
    )
    report = watch.run(
        session, provider=provider, now=NOW + dt.timedelta(days=1), feeds_path=_feeds(session)
    )
    assert len(provider.calls) == 1 and provider.calls[0][1].startswith('"Texas" (')
    queued = {row.url: row.feed for row in session.scalars(select(IngestUrl))}
    assert queued["https://news.test/abilene"] == f"watch:#{abilene.id}"
    assert queued["https://news.test/odessa"] == "watch:place:TX"
    assert report.queries == 1


def test_a_company_with_many_campuses_is_split_into_searches_google_reads_whole():
    now = NOW + dt.timedelta(days=1)
    members = [
        (
            Project(id=n, name=f"Site {n}", company="Google", city=f"Springfield Heights {n}"),
            NewsWatch(project_id=n, baseline_at=NOW, checked_at=NOW - dt.timedelta(hours=n)),
        )
        for n in range(1, 13)
    ]
    queries = watch.group_queries("google", members, now=now)
    assert len(queries) > 1
    assert sorted(pid for q in queries for pid in q.members) == list(range(1, 13))
    for query in queries:
        assert watch._words(query.text) <= watch.GROUP_WORDS
        oldest = min(look.checked_at for p, look in members if p.id in query.members)
        assert query.since == oldest, "each reaches back to its earliest last look"


# --- searches sent side by side ------------------------------------------------------------


@pytest.fixture
def six_at_once(monkeypatch):
    from tracker.config import get_settings

    monkeypatch.setenv("TRACKER_SEARCH_CONCURRENCY", "6")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class SlowNews:
    """A news search whose results depend only on the question and the page, answered in
    any order but the one asked: how two runs of one plan are compared."""

    def __init__(self, *, delay=0.004, fails=lambda n: None):
        self.calls: list[tuple[str, int]] = []
        self.out = self.most = 0
        self.fails, self.delay = fails, delay
        self.lock = threading.Lock()

    def _answer(self, query, page):
        with self.lock:
            self.calls.append((query, page))
            error = self.fails(len(self.calls))
            self.out += 1
            self.most = max(self.most, self.out)
        weight = zlib.crc32(f"{query}|{page}".encode())
        time.sleep(self.delay * (1 + weight % 5))
        with self.lock:
            self.out -= 1
        if error is not None:
            raise error
        # A question fills one to three pages; every third result is one others find too.
        full = page <= weight_of(query) % 3
        town = re.findall(r'"([^"]+)"', query)[-1]
        return [
            _hit(
                f"https://news.test/{'shared' if n % 3 == 0 else weight}/{n}",
                f"{town} data center campus plans {n}",
                date=f"{n % 4 + 1} days ago" if n % 2 else "3 weeks ago",
            )
            for n in range(10 if full else weight % 7)
        ]

    def news(self, query, *, page=1, window="qdr:w"):
        return self._answer(query, page)

    def recent(self, query, *, page=1, window="qdr:w"):
        return self._answer(query, page)


def weight_of(query: str) -> int:
    return zlib.crc32(query.encode())


def _every_kind_of_look(session) -> None:
    """An overdue campus, companies and a state that share searches, lone follow-ups and
    first looks: what one night's plan holds."""
    n = 400
    for company in ("Meta", "Google", "QTS", "Vantage", "Crusoe"):
        for town in ("Alma", "Bend", "Cody"):
            n += 1
            _looked(session, _campus(session, n, company=company, name=f"{company} {town} site",
                                     city=f"{town} {company}", county=None))  # fmt: skip
    for town in ("Abilene", "Amarillo", "Lubbock"):
        n += 1
        _looked(session, _campus(session, n, company=f"{town} Co", name=f"{town} site",
                                 state="TX", city=town, county=None))  # fmt: skip
    for state in ("OH", "IA", "UT", "NV"):
        n += 1
        _looked(session, _campus(session, n, company=f"{state} Power", name=f"{state} yard",
                                 state=state, city=f"{state} Falls", county=None))  # fmt: skip
    for state in ("ME", "VT", "NH", "RI"):
        n += 1
        _campus(session, n, company=f"{state} Digital", name=f"{state} works", state=state,
                city=f"{state} Springs", county=None)  # fmt: skip
    late = _campus(session, n + 1, company="Savvis", name="Savvis MP2", state="MN", city="Eagan")
    late.expected_online = dt.date(2022, 1, 1)
    late.expected_online_precision = "year"
    _date_cited(session, late)
    session.commit()


def _what_a_run_left(session, report) -> dict:
    return {
        "queue": [
            (r.id, r.url, r.title, r.feed, r.published_at, r.status)
            for r in session.scalars(select(IngestUrl).order_by(IngestUrl.id))
        ],
        "clocks": [
            (w.project_id, w.baseline_at, w.checked_at, w.queries, w.results, w.queued)
            for w in session.scalars(select(NewsWatch).order_by(NewsWatch.project_id))
        ],
        "looks": [(x.project_id, x.queries, x.results, x.kept, x.queued) for x in report.looks],
        "rows": report.as_rows(),
        "stopped": report.stopped,
    }


def test_six_searches_at_once_leave_exactly_what_one_at_a_time_left(
    tmp_path, migrated_copy, monkeypatch, six_at_once
):
    """A night's 656 searches took 27.7 minutes one after another. What is queued, in what
    order, and every campus's clock must not depend on which answer came back first."""
    from tracker.config import get_settings
    from tracker.db import make_engine, session_scope

    left, providers = {}, {}
    main = threading.get_ident()
    for at_once in ("1", "6"):
        monkeypatch.setenv("TRACKER_SEARCH_CONCURRENCY", at_once)
        get_settings.cache_clear()
        engine = make_engine(migrated_copy(tmp_path / f"at-{at_once}" / "tracker.db"))
        event.listen(
            engine,
            "before_cursor_execute",
            lambda *a: _is(threading.get_ident(), main, "the database was asked off its thread"),
        )
        provider = providers[at_once] = SlowNews()
        with session_scope(engine) as session:
            _every_kind_of_look(session)
            report = watch.run(
                session,
                provider=provider,
                now=NOW + dt.timedelta(days=1),
                feeds_path=_feeds(session),
            )
            left[at_once] = _what_a_run_left(session, report)

    assert left["6"] == left["1"]
    assert len(left["1"]["queue"]) > 60 and left["1"]["stopped"] is None
    one, six = providers["1"], providers["6"]
    assert one.most == 1 and 2 <= six.most <= 6
    assert sorted(six.calls) == sorted(one.calls), "the same searches, no more and no fewer"
    for query in {q for q, _ in six.calls}:
        pages = [page for q, page in six.calls if q == query]
        assert pages == list(range(1, len(pages) + 1)), "a page is asked for after the last"


def _is(got, wanted, why):
    assert got == wanted, why


def test_the_allowance_is_never_passed_however_many_are_out(session, six_at_once):
    for n in range(20):
        _rule(session, n)
    provider = SlowNews()
    report = watch.run_conditions(
        session, provider=provider, max_queries=7, now=NOW, feeds_path=_feeds(session)
    )
    assert len(provider.calls) == report.queries == len(report.looks) == 7
    assert report.stopped == "the run's search allowance is spent (7 sent)"
    unsearched = [c for c in session.scalars(select(Condition)) if c.checked_at is None]
    assert len(unsearched) == 13, "the rest are first in line the next night"


def test_a_first_look_is_not_begun_when_only_half_of_it_can_be_sent(session, six_at_once):
    for n in range(6):
        _campus(session, n, name=f"Site {n}", city=f"Town{n}", company=f"Co{n}")
    provider = SlowNews()
    report = watch.run(
        session, provider=provider, max_queries=5, now=NOW, feeds_path=_feeds(session)
    )
    assert len(provider.calls) == 4 and "allowance" in report.stopped
    done = list(session.scalars(select(NewsWatch)))
    assert len(done) == 2 and all(look.baseline_at == NOW for look in done)


def test_an_outage_stops_the_run_after_a_handful_of_searches(session, six_at_once):
    from tracker.ingest.search import SearchError

    for n in range(60):
        _rule(session, n)
    provider = SlowNews(fails=lambda n: SearchError("proxy 502"))
    report = watch.run_conditions(
        session, provider=provider, limit=None, now=NOW, feeds_path=_feeds(session)
    )
    assert report.stopped == "30 searches failed in a row; the last: proxy 502"
    assert report.failures == len(provider.calls) <= 35, "five by six, and those on their way"
    assert report.looks == [] and session.scalars(select(Condition)).first().checked_at is None


def test_one_bad_moment_does_not_end_the_night(session, six_at_once):
    """The six out together fail together when the line drops for a moment. One at a time
    that cost one search; read as five in a row, it stopped the night's searching."""
    from tracker.ingest.search import SearchError

    for n in range(20):
        _rule(session, n)
    provider = SlowNews(fails=lambda n: SearchError("connection refused") if n <= 6 else None)
    report = watch.run_conditions(session, provider=provider, now=NOW, feeds_path=_feeds(session))
    assert report.stopped is None
    assert (report.failures, len(report.looks)) == (6, 14)
    unsearched = [c for c in session.scalars(select(Condition)) if c.checked_at is None]
    assert len(unsearched) == 6, "first in line the next night"


def test_the_nights_cap_met_by_one_search_stops_them_all_and_loses_nothing(session, six_at_once):
    for n in range(20):
        _rule(session, n)
    provider = SlowNews(fails=lambda n: QuotaExhausted("cap") if n > 8 else None)
    report = watch.run_conditions(session, provider=provider, now=NOW, feeds_path=_feeds(session))
    assert report.stopped == "cap" and report.queries == len(report.looks) == 8
    searched = [c for c in session.scalars(select(Condition)) if c.checked_at is not None]
    assert len(searched) == 8, "every search that went through is kept"
    assert len(provider.calls) <= 8 + 6


# --- the morning's account --------------------------------------------------------------


def test_the_desk_says_when_no_discovery_ran_and_when_credit_is_low(session, tmp_path):
    report = desk.build(session, since=NOW, now=NOW + dt.timedelta(hours=10))
    assert report.lines()[0].startswith("    NO DISCOVERY RAN")

    discover.record_seen(
        session,
        [(Candidate("https://a.test/1", "Data center", "lead", NOW), discover.QUEUED, None)],
        now=NOW + dt.timedelta(hours=1),
    )
    ledger = tmp_path / "night.spend"
    ledger.write_text("2026-10-18T10:00:00Z\t1\tnews\tserper\t0\t0\t0\t0\tnews\n" * 100)
    report = desk.build(
        session, since=NOW, now=NOW + dt.timedelta(hours=10), ledger=ledger, credit=900
    )
    text = "\n".join(report.lines())
    assert "NO DISCOVERY RAN" not in text
    assert "SEARCH CREDIT LOW: about 9 night(s) left" in text


# --- where a URL came from -----------------------------------------------------------------


def test_a_url_the_queue_did_not_hold_is_labelled_with_how_it_was_found(session):
    from tracker.ingest import crawl
    from tracker.ingest.crawl import ExtractionOutcome

    crawl.record_url(
        session, "r", ExtractionOutcome("https://a.test/n", "ok"), origin="enrich:search"
    )
    _queue(session, "https://a.test/q", "lead", None)
    session.flush()
    crawl.record_url(
        session, "r", ExtractionOutcome("https://a.test/q", "ok"), origin="enrich:archive"
    )
    labels = {row.url: row.feed for row in session.scalars(select(IngestUrl))}
    assert labels == {"https://a.test/n": "enrich:search", "https://a.test/q": "lead"}


def test_the_desk_says_when_search_credit_is_gone_and_counts_only_real_reads(session):
    report = desk.build(session, since=NOW, now=NOW + dt.timedelta(hours=10), credit=0)
    assert any("SEARCH CREDIT EXHAUSTED" in w for w in report.warnings)

    failed = IngestUrl(
        url="https://a.test/reread",
        run_id="t",
        status="ok",
        feed="lead",
        error="HTTP 503",
        attempts=2,
        first_seen_at=NOW - dt.timedelta(days=30),
        last_tried_at=NOW + dt.timedelta(hours=1),
    )
    session.add(failed)
    session.flush()
    report = desk.build(session, since=NOW, now=NOW + dt.timedelta(hours=10))
    assert all(row.read == 0 for row in report.sources), "a failed re-read is not a read"
    assert [(row.source, row.failed) for row in report.sources] == [("lead", 1)], "it failed"


def test_the_desk_counts_what_would_not_load_and_what_was_set_aside(session):
    """The reads alone made a source look whole. On 2026-10-19 the news watch showed
    146 reads and nothing else, while 115 more of its articles would not load and 410
    left the queue unread, as copies of a story or on a closed publisher."""

    def tried(url, status, error=None, *, feed="watch:#7", when=NOW + dt.timedelta(hours=1)):
        session.add(
            IngestUrl(
                url=url,
                run_id="t",
                status=status,
                feed=feed,
                error=error,
                attempts=1,
                first_seen_at=NOW - dt.timedelta(days=1),
                last_tried_at=when,
            )
        )

    tried("https://a.test/read", "ok")
    tried("https://a.test/403", "fetch_error", "HTTP 403")
    tried("https://a.test/robots", "fetch_error", "robots.txt could not be read")
    tried("https://a.test/reply", "parse_error", "model did not return a JSON object")
    tried("https://a.test/copy", "skipped", f"{discover.SAME_STORY}https://a.test/read")
    tried("https://a.test/closed", "skipped", discover.DISCARDED_UNREADABLE)
    tried("https://a.test/last-week", "fetch_error", "HTTP 403", when=NOW - dt.timedelta(days=7))
    tried("https://b.test/other", "fetch_error", "HTTP 429", feed="enrich:search")
    session.flush()

    report = desk.build(session, since=NOW, now=NOW + dt.timedelta(hours=10))
    rows = {row.source: (row.read, row.failed, row.aside, row.found) for row in report.sources}
    assert rows == {"news watch": (1, 3, 2, 1), "enrich:search": (0, 1, 0, 0)}

    text = "\n".join(report.lines())
    assert "read failed  aside  found" in text
    assert "1 read; 4 failed" in text and "2 set aside unread" in text


def test_a_companys_other_name_is_not_a_campus_name(session):
    """ "Facebook Prineville Campus" is filed under Meta. "facebook" is the company's
    other name, not the campus's: it must not make every Facebook post news of it."""
    prineville = _campus(
        session,
        11,
        name="Facebook Prineville Campus",
        city="Prineville",
        county="Crook County",
        state="OR",
    )
    identities = [i for i in discover.project_identities(session) if i.project_id == prineville.id]
    implied = {"about.fb.com": "meta"}
    groups = "https://about.fb.com/news/2026/01/new-facebook-groups-features/"
    assert discover.matches_known_project(groups, "", identities, implied_companies=implied) is None
    local = "https://about.fb.com/news/2026/01/prineville-data-center-expansion/"
    assert discover.matches_known_project(local, "", identities, implied_companies=implied) == (
        prineville.id
    )


# --- what the watch never queues -----------------------------------------------------------


def test_the_watch_never_queues_a_page_no_campus_story_can_be_in(session):
    """By 2026-10-19 the watch had queued 125 of these; of the 42 tried, one produced
    a citation."""
    _campus(session, 30)
    provider = FakeNews(
        news=[
            _hit("https://stocktwits.com/news-articles/meta-kuna", "Meta Kuna data center online"),
            _hit("https://county.test/kuna-data-center-findings.pdf", "Kuna data center plans"),
            _hit("https://jobs.example.test/kuna-data-center-technician", "Kuna data center jobs"),
            _hit("https://www.datacenters.com/meta-kuna", "Meta Kuna data center campus"),
            _hit("https://news.test/kuna-online", "Meta's Kuna data center is now online"),
        ]
    )
    watch.run(session, provider=provider, now=NOW, feeds_path=_feeds(session))
    assert set(session.scalars(select(IngestUrl.url))) == {"https://news.test/kuna-online"}


def test_a_campus_towns_football_recap_is_not_news_of_the_campus(session):
    """The New Albany Co.'s corridor is named for its town, and so is the school team."""
    _campus(
        session,
        31,
        name="North Beech Corridor",
        company="New Albany Co.",
        city="New Albany",
        county="Licking County",
        state="OH",
    )
    provider = FakeNews(
        news=[
            _hit(
                "https://sports.test/recap",
                "Football Recap: New Albany Extends Home Winning Streak",
                "New Albany Co. stadium night",
            ),
            _hit(
                "https://news.test/beech",
                "New Albany Co. buys more land near North Beech",
                "the data center corridor keeps growing",
            ),
        ]
    )
    watch.run(session, provider=provider, now=NOW, feeds_path=_feeds(session))
    assert set(session.scalars(select(IngestUrl.url))) == {"https://news.test/beech"}


def test_a_campus_past_its_date_is_searched_for_going_live_before_it_is_flagged(session):
    """The client's rule: past its date *and a search still finds no news of it going
    live*. The search reaches back to before the stated date, so a campus that opened
    years ago is found; until it has run, the campus is not shown as late."""
    from tracker import delays

    late = _campus(session, 1, phase="construction")
    late.expected_online = dt.date(2022, 1, 1)
    late.expected_online_precision = "year"
    _date_cited(session, late)
    session.commit()
    today = NOW.date()
    assert delays.suspected_delay(late, today=today) is None  # not searched yet

    provider = FakeNews(
        web=[
            _hit(
                "https://news.test/kuna-open",
                "Meta's Kuna data center is now online",
                date="Mar 3, 2023",
            )
        ],
    )
    report = watch.run(
        session, provider=provider, now=NOW, feeds_path=_feeds(session), followups=0, baselines=0
    )
    golive = [c for c in provider.calls if "opened" in c[1]]
    assert len(golive) == 1 and golive[0][0] == "web"
    assert "cd_min:09/03/2021" in golive[0][2], "from 120 days before the stated date"
    assert report.golive_checked == 1 and report.golive_queued == 1
    assert session.get(Project, late.id).golive_checked_at == NOW
    assert "https://news.test/kuna-open" in set(session.scalars(select(IngestUrl.url)))
    # Searched after the date passed: the record now decides, and nothing yet says
    # it runs — until the queued article is read.
    assert delays.suspected_delay(session.get(Project, late.id), today=today) is not None
    again = FakeNews()
    watch.run(
        session, provider=again, now=NOW, feeds_path=_feeds(session), followups=0, baselines=0
    )
    assert not [c for c in again.calls if "opened" in c[1]], "searched once per passed date"


def test_a_go_live_check_reads_the_campus_s_stale_listings_again(session, monkeypatch):
    """NTT's VA10 page on datacenterHawk said "under construction" when read on 09-15
    and "Commissioned" by 10-26; the row stayed late on the old reading, because
    nothing read a cited page twice."""
    from tracker import delays

    monkeypatch.setattr(discover, "utcnow", lambda: NOW)
    late = _campus(session, 1, phase="construction")
    late.expected_online = dt.date(2024, 1, 1)
    late.expected_online_precision = "year"
    _date_cited(session, late)
    old = NOW - dt.timedelta(days=41)
    pages = {
        "https://datacenterhawk.com/marketplace/providers/x/va10": old,  # stale listing
        "https://baxtel.com/data-center/fresh": NOW - dt.timedelta(days=5),  # read lately
        "https://news.test/old-article": old,  # an article, not a listing
    }
    for url, when in pages.items():
        session.add(Source(project_id=late.id, url=url, source_type="trade_press", fetched_at=when))
        session.add(
            IngestUrl(
                url=url,
                run_id="t",
                status="ok",
                attempts=1,
                first_seen_at=when,
                last_tried_at=when,
            )
        )
    session.commit()
    assert delays.awaiting_search(session, today=NOW.date())

    report = watch.run(
        session,
        provider=FakeNews(),
        now=NOW,
        feeds_path=_feeds(session),
        followups=0,
        baselines=0,
    )
    status = {u.url: u.status for u in session.scalars(select(IngestUrl))}
    assert report.golive_relisted == 1
    assert status["https://datacenterhawk.com/marketplace/providers/x/va10"] == PENDING_URL_STATUS
    assert status["https://baxtel.com/data-center/fresh"] == "ok"
    assert status["https://news.test/old-article"] == "ok"
    assert [r.url for r in discover.deciding(session)] == [
        "https://datacenterhawk.com/marketplace/providers/x/va10"
    ]


def test_what_could_settle_a_late_flag_is_read_before_anything_else(session, monkeypatch):
    """On 2026-10-22 the first go-live searches queued 19 results for 13 campuses; a
    crawl in the backlog's order read one, and all 13 were flagged with their answers
    unread. Results about a campus late by the record now lead every order."""
    monkeypatch.setattr(discover, "utcnow", lambda: NOW)
    late = _campus(session, 1, phase="construction")
    late.expected_online = dt.date(2014, 3, 1)
    on_time = _campus(session, 2, phase="construction")
    on_time.expected_online = dt.date(2030, 1, 1)
    session.flush()
    _date_cited(session, late)
    _date_cited(session, on_time)
    days = dt.timedelta(days=1)
    _queue(session, "https://a.test/backlog", "prospect:x", NOW - 900 * days)
    _queue(session, "https://a.test/news", "lead", NOW - 2 * days)
    _queue(session, "https://a.test/on-time", f"watch:#{on_time.id}", NOW - 3 * days)
    _queue(session, "https://a.test/opened", f"watch:#{late.id}", NOW - 400 * days)
    _queue(session, "https://a.test/undated", f"watch:#{late.id}", None)
    session.flush()

    for order in ({}, {"new_first": True}, {"known_first": True}):
        urls = [row.url for row in discover.pending(session, **order)]
        assert urls[:2] == ["https://a.test/opened", "https://a.test/undated"], order
        assert len(urls) == len(set(urls)) == 5, "read once, not twice"
    assert [r.url for r in discover.pending(session, limit=1)] == ["https://a.test/opened"]


# --- rules not yet settled ---------------------------------------------------------------


def _rule(session, n: int = 1, *, status="pledged", reported_days=4, checked=None, **kw):
    """A rule as `tracker conditions read` keeps it, last reported `reported_days` ago."""
    row = Condition(
        title=kw.pop("title", f"Texas data center moratorium {n}"),
        kind=kw.pop("kind", "moratorium"),
        channel="permitting",
        scope=kw.pop("scope", "state"),
        state=kw.pop("state", "TX"),
        status=status,
        summary="A pause on new data centers.",
        match_key=f"rule-{n}",
        last_reported=NOW.date() - dt.timedelta(days=reported_days),
        checked_at=checked,
        created_at=NOW - dt.timedelta(days=30),
        updated_at=NOW - dt.timedelta(days=30),
        **kw,
    )
    session.add(row)
    session.flush()
    return row


def _rule_feeds(session) -> Path:
    """A filter that keeps a headline about a rule, as the real one does."""
    path = Path(session.get_bind().url.database).with_name("rule-feeds.toml")
    path.write_text(
        '[[feed]]\nname = "f"\nurl = "https://f.test/rss"\n\n'
        '[filter]\ntopic = ["data cent*"]\nsignal = ["plans"]\n'
        'risk_signal = ["moratori*", "ban*", "pause*"]\n',
        encoding="utf-8",
    )
    return path


def test_a_rule_not_yet_settled_is_searched_by_its_place_and_kind(session):
    """A pledge that became an order waited for a campus story to mention it, while
    every Texas project was flagged under the pledge."""
    pledge = _rule(session, 1)
    _rule(session, 2, status="in_force", title="Texas order")
    _rule(session, 3, status="lifted", title="Texas lifted")
    provider = FakeNews(
        news=[
            _hit("https://news.test/tx-order", "Texas governor orders data center moratorium"),
            _hit("https://news.test/oh-ban", "Ohio town passes data center ban"),
            _hit("https://news.test/tx-rodeo", "Texas rodeo draws record crowd"),
        ]
    )

    report = watch.run_conditions(
        session, provider=provider, now=NOW, feeds_path=_rule_feeds(session)
    )

    assert report.due == 1, "a rule in force or lifted is settled: not searched"
    assert provider.calls == [
        (
            "news",
            '"Texas" data center ("moratorium" OR "pause")',
            "cdr:1,cd_min:10/13/2026,cd_max:10/18/2026,sbd:1",
        )
    ], "from the day before its newest article, newest first"
    queued = {row.url: row.feed for row in session.scalars(select(IngestUrl))}
    assert queued == {"https://news.test/tx-order": f"watch:condition:{pledge.id}"}, (
        "another place's ban and a story off the topic are not queued"
    )
    assert report.queued == 1 and pledge.checked_at == NOW


def test_a_rule_is_searched_again_three_days_after_the_last_word_of_it(session):
    searched = _rule(session, 1, checked=NOW)
    fresh = _rule(session, 2, reported_days=1, title="Texas ban")
    assert watch.conditions_due(session, now=NOW + dt.timedelta(days=1)) == []
    later = watch.conditions_due(session, now=NOW + dt.timedelta(days=3))
    assert [c.id for c in later] == [fresh.id, searched.id], "the one heard of longest ago first"


def test_the_rule_searches_keep_to_their_nightly_cap_and_the_allowance(session):
    for n in range(watch.CONDITIONS_PER_RUN + 5):
        _rule(session, n)
    provider = FakeNews()
    report = watch.run_conditions(session, provider=provider, now=NOW, feeds_path=_feeds(session))
    assert report.due == watch.CONDITIONS_PER_RUN + 5
    assert len(provider.calls) == watch.CONDITIONS_PER_RUN

    rest = FakeNews()
    report = watch.run_conditions(
        session, provider=rest, max_queries=3, now=NOW, feeds_path=_feeds(session)
    )
    assert len(rest.calls) == 3 and "allowance" in report.stopped


def test_a_failed_rule_search_leaves_it_first_in_line(session):
    from tracker.ingest.search import SearchError

    rule = _rule(session)

    class Broken(FakeNews):
        def news(self, query, *, page=1, window="qdr:w"):
            raise SearchError("proxy 502")

    report = watch.run_conditions(session, provider=Broken(), now=NOW, feeds_path=_feeds(session))
    assert report.failures == 1 and rule.checked_at is None


def test_a_county_or_town_is_searched_with_its_state_beside_it(session):
    """Washington County is in thirty states; the state's name narrows it."""
    county = _rule(session, 1, scope="county", state="VA", county="Loudoun", kind="ban")
    town = _rule(session, 2, scope="place", state="OH", place="Piqua", kind="zoning")
    grid = _rule(session, 3, scope="grid_region", state=None, region="ERCOT", kind="grid_rule")
    land = _rule(session, 4, scope="national", state=None, kind="executive_order")
    assert watch.condition_query(county, now=NOW).text == (
        '"Loudoun County" Virginia data center ("ban" OR "prohibit")'
    )
    assert watch.condition_query(town, now=NOW).text.startswith('"Piqua" Ohio data center (')
    assert watch.condition_query(grid, now=NOW).text.startswith('"ERCOT" data center ("large load"')
    assert watch.condition_query(land, now=NOW).text == 'federal data center ("executive order")'


def test_the_news_command_searches_rules_first_out_of_its_allowance(engine, db_path, monkeypatch):
    """Twenty rule searches at most, and every one of them is one the campus watch
    does not send: the night's search allowance is not raised by a rule."""
    from typer.testing import CliRunner

    from tracker.cli import app
    from tracker.db import session_scope
    from tracker.ingest import search

    with session_scope(engine) as session:
        _rule(session)
        _campus(session, 1)
    provider = FakeNews()
    monkeypatch.setattr(search, "SerperProvider", lambda *a, **k: provider)
    runner = CliRunner()
    args = ["--db", str(db_path), "news", "--golive", "0", "--no-companies", "--max-queries", "2"]

    done = runner.invoke(app, args)

    assert done.exit_code == 0, done.output
    assert [query for _, query, _ in provider.calls] == [
        '"Texas" data center ("moratorium" OR "pause")'
    ], "the rule first; the campus's first look needs two searches and one was left"

    provider.calls.clear()
    with session_scope(engine) as session:
        session.scalars(select(Condition)).one().checked_at = None
    done = runner.invoke(app, [*args, "--rules", "0"])
    assert done.exit_code == 0, done.output
    assert len(provider.calls) == 2 and all("Kuna" in q for _, q, _ in provider.calls)
