"""Search results that are Google's redirect links: turned into pages, or never read.

From 2026-11-18 to 12-23 most of what the news watch queued was a `google.com/goto` link
nobody here may open, and from 12-19 those links took four reading places in five. What
these hold:

* Serper's resolver is asked 25 links at a time, waited for within a limit, and never
  raises: a dead endpoint, a refusal or a missing key leaves the links as they were.
* A link becomes the page it leads to, once, and the page passes what a fresh find passes.
* A link that could not be turned into its page takes no reading place, whatever other
  google.com pages do, and is asked about again while it is recent.
* The queue command and the morning report say how many there were and what came of them.

Offline: a fake stands in for the resolver, answering the way it was seen to on 2026-12-23.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import logging
import sqlite3
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import respx
from sqlalchemy import select

from tracker.config import Settings
from tracker.db import session_scope
from tracker.ingest import desk, discover, links, screen
from tracker.models import IngestUrl, utcnow
from tracker.vocab import PENDING_URL_STATUS

KEY = "serper-key-nobody-may-log"
NOW = dt.datetime(2026, 12, 23, 10, 30)
STORY = "Nebius Group cleared to build 50 MW Spartanburg data center"


def goto(n: int | str) -> str:
    return f"https://www.google.com/goto?url=CAES{n}"


def with_key(**kwargs) -> Settings:
    return Settings(_env_file=None, serper_api_key=KEY, **kwargs)


class Serper:
    """The resolver as probed: at most `cap` answers a call, in the order sent, a link it
    cannot turn sent back as it came, and `retryAfter` while one is not ready."""

    def __init__(self, pages: dict[str, str], *, cap: int = 25) -> None:
        self.pages = pages
        self.cap = cap
        #: link -> how many more times it is "not ready".
        self.not_ready: dict[str, int] = {}
        self.retry_after = 12
        #: Replies given before any of the above, in order.
        self.first: list[httpx.Response | Exception] = []
        #: Something to do while a call is waited for.
        self.meanwhile: Callable[[], None] = lambda: None
        self.calls: list[list[str]] = []
        self.keys: list[str | None] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)["organic"]
        assert all(item["title"] == "" and set(item) == {"title", "link"} for item in sent)
        self.calls.append([item["link"] for item in sent])
        self.keys.append(request.headers.get("X-API-KEY"))
        self.meanwhile()
        if self.first:
            answer = self.first.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        reply: dict = {"organic": []}
        for link in self.calls[-1][: self.cap]:
            if self.not_ready.get(link, 0) > 0:
                self.not_ready[link] -= 1
                reply["retryAfter"] = self.retry_after
                reply["organic"].append({"title": "", "link": link})
            else:
                reply["organic"].append({"title": "", "link": self.pages.get(link, link)})
        return httpx.Response(200, json=reply)


@pytest.fixture
def serper():
    """Install a fake resolver: `serper({link: page})`."""
    with respx.mock() as router:

        def install(pages: dict[str, str], **kwargs) -> Serper:
            fake = Serper(pages, **kwargs)
            router.post(links.ENDPOINT).mock(side_effect=fake)
            return fake

        yield install


class Clock:
    """The resolver's time, which passes only when it waits or a test says so."""

    def __init__(self) -> None:
        self.now = 0.0
        #: Every wait made, in seconds.
        self.waits: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += seconds


@pytest.fixture(autouse=True)
def clock(monkeypatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(links, "time", fake)
    return fake


def add(
    engine, url: str, title: str = STORY, *, feed="watch:#7", minutes: int = 0, **fields
) -> int:
    """One row of the queue, first seen `minutes` after :data:`NOW` less an hour."""
    seen = fields.pop("seen", NOW - dt.timedelta(hours=1) + dt.timedelta(minutes=minutes))
    values = {
        "run_id": "watch-1",
        "status": PENDING_URL_STATUS,
        "attempts": 0,
        "failures": 0,
        "first_seen_at": seen,
        "last_tried_at": seen,
        **fields,
    }
    with session_scope(engine) as session:
        row = IngestUrl(url=url, title=title, feed=feed, **values)
        session.add(row)
        session.flush()
        return row.id


def rows(engine) -> dict[int, IngestUrl]:
    with session_scope(engine, commit=False) as session:
        found = {row.id: row for row in session.scalars(select(IngestUrl))}
        session.expunge_all()  # the rollback would expire them
        return found


def turn(engine, **kwargs) -> links.QueueLinks:
    kwargs.setdefault("settings", with_key())
    kwargs.setdefault("now", NOW)
    return links.resolve_queue(engine, **kwargs)


def to_read(engine, limit: int | None = None) -> list[str]:
    """What the crawl is handed after the queue's preparation, as `ingest queue` does it."""
    with session_scope(engine) as session:
        prep = discover.prepare_queue(session, None, probe=True, limit=limit)
    with session_scope(engine, commit=False) as session:
        queued = discover.pending(
            session, limit, new_first=True, unreadable=prep.unreadable, probes=prep.probes
        )
        return [row.url for row in queued]


# --- which addresses are links --------------------------------------------------------


def test_only_googles_two_redirect_addresses_are_links(engine):
    """In Python and in SQL alike: a query and the code beside it must not disagree."""
    redirects = [
        goto(1),
        "https://www.google.com/url?opi=89978449&q=CAESewHEIk",
        "https://google.com/goto?url=x",
        "http://www.google.com/url?q=x",
    ]
    pages = [
        "https://www.google.com/travel/flights/flights-from-wichita",
        "https://www.google.com/about/datacenters/locations/council-bluffs/",
        "https://www.google.com/goto-market?url=x",
        "https://www.google.com/url",
        "https://blog.google/goto?url=x",
        "https://notgoogle.com/goto?url=x",
        "https://a.test/share?u=https://www.google.com/goto?url=x",
    ]
    assert [u for u in redirects + pages if links.is_redirect(u)] == redirects
    for url in redirects + pages:
        add(engine, url)
    with session_scope(engine, commit=False) as session:
        found = set(session.scalars(select(IngestUrl.url).where(links.redirect_rows())))
    assert found == set(redirects)


# --- asking the resolver --------------------------------------------------------------


def test_links_are_asked_about_twenty_five_at_a_time(serper):
    """The script that first did this sent 40 and got 25 back: 15 of each call were lost
    without a word."""
    pages = {goto(n): f"https://news.test/{n}?utm_source=x" for n in range(60)}
    fake = serper(pages)
    found = links.Resolver(with_key()).pages(pages)
    assert [len(call) for call in fake.calls] == [25, 25, 10]
    assert [link for call in fake.calls for link in call] == list(pages), "in the order given"
    assert found == {goto(n): f"https://news.test/{n}" for n in range(60)}, "canonical addresses"
    assert set(fake.keys) == {KEY}


def test_links_not_ready_are_asked_again_after_the_wait_the_reply_names(serper, clock):
    """A link is ready about 30 seconds after its search. The rest are not kept waiting."""
    pages = {goto(n): f"https://news.test/{n}" for n in range(30)}
    fake = serper(pages)
    fake.not_ready = {goto(0): 1, goto(29): 2}
    resolver = links.Resolver(with_key())
    assert resolver.pages(pages) == pages
    assert fake.calls[2:] == [[goto(0), goto(29)], [goto(29)]], "only those two again"
    assert clock.waits == [12, 12]
    assert resolver.stopped is None


def test_the_waiting_is_bounded_however_long_a_link_stays_unready(serper, clock):
    fake = serper({goto(1): "https://news.test/1"})
    fake.not_ready = {goto(1): 10_000, goto(2): 10_000}
    assert links.Resolver(with_key()).pages([goto(1), goto(2)]) == {}
    assert 0 < sum(clock.waits) <= links.WAIT_S
    assert len(fake.calls) == 1 + len(clock.waits)

    fake.retry_after = 3_600
    clock.waits.clear()
    assert links.Resolver(with_key()).pages([goto(1)]) == {}
    assert clock.waits == [], "an hour is not waited for at all"


def test_a_link_the_resolver_cannot_turn_is_asked_about_once(serper, clock):
    fake = serper({goto(1): "https://news.test/1"})
    assert links.Resolver(with_key()).pages([goto(1), goto(2)]) == {goto(1): "https://news.test/1"}
    assert len(fake.calls) == 1 and clock.waits == []


@pytest.mark.parametrize(
    "answer",
    [
        "https://www.google.com/sorry/index?continue=x",
        "https://www.google.com/search?q=x",
        goto(2),
        "",
        "not an address",
        "https://[broken",
        "https:///no-host",
    ],
)
def test_an_answer_that_is_no_page_is_not_taken_for_one(serper, answer):
    serper({goto(1): answer})
    assert links.Resolver(with_key()).pages([goto(1)]) == {}


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("no route to host"),
        httpx.ReadTimeout("timed out"),
        httpx.Response(502, text="<html>Bad Gateway</html>"),
        httpx.Response(429, json={"message": "Too many requests"}),
        httpx.Response(200, text="<html>maintenance</html>"),
        httpx.Response(200, json=["not", "an", "object"]),
        httpx.Response(200, json={"organic": "none"}),
    ],
)
def test_a_dead_endpoint_costs_three_calls_and_raises_nothing(serper, clock, caplog, failure):
    caplog.set_level(logging.DEBUG)
    fake = serper({})
    fake.first = [failure] * 10
    resolver = links.Resolver(with_key())
    assert resolver.pages(goto(n) for n in range(100)) == {}
    assert len(fake.calls) == links.GIVE_UP_AFTER
    assert "3 calls in a row failed" in resolver.stopped
    assert sum(clock.waits) <= links.WAIT_S
    assert "Serper's resolver failed" in caplog.text and KEY not in caplog.text


def test_a_failed_call_is_made_again_after_the_others(serper):
    pages = {goto(n): f"https://news.test/{n}" for n in range(30)}
    fake = serper(pages)
    fake.first = [httpx.Response(503, text="busy")]
    resolver = links.Resolver(with_key())
    assert resolver.pages(pages) == pages and resolver.stopped is None
    assert [len(call) for call in fake.calls] == [25, 25, 5]


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "Unauthorized."), (403, "Unauthorized."), (400, "Not enough credits")],
)
def test_a_refusal_ends_the_asking_and_the_key_is_not_logged(serper, caplog, status, message):
    """Every later call would hear the same. What Serper says is quoted, without the key."""
    caplog.set_level(logging.DEBUG)
    fake = serper({})
    fake.first = [httpx.Response(status, json={"message": f"{message} key={KEY}"})]
    resolver = links.Resolver(with_key())
    assert resolver.pages(goto(n) for n in range(100)) == {}
    assert len(fake.calls) == 1
    assert f"HTTP {status}" in resolver.stopped and message in resolver.stopped
    assert KEY not in caplog.text and KEY not in resolver.stopped


def test_a_reply_with_answers_missing_never_files_a_story_under_anothers_headline(serper):
    """An answer is told from the others by its place alone. With a lower cap, or a link
    left out of the reply, the same links are asked again in calls it answers whole."""
    pages = {goto(n): f"https://news.test/{n}" for n in range(40)}
    fake = serper(pages, cap=10)
    assert links.Resolver(with_key()).pages(pages) == pages
    assert [len(call) for call in fake.calls[:4]] == [25, 12, 6, 6]


def test_a_slow_resolver_does_not_cost_the_night_an_hour(serper, clock):
    """Ten minutes in all, whatever it is doing; what was turned by then counts."""
    pages = {goto(n): f"https://news.test/{n}" for n in range(500)}
    fake = serper(pages)

    def three_minutes_pass() -> None:
        clock.now += 180

    fake.meanwhile = three_minutes_pass
    resolver = links.Resolver(with_key())
    assert len(resolver.pages(pages)) == 100
    assert len(fake.calls) == 4
    assert "the 600 seconds this may take are up" in resolver.stopped


# --- the queue's links become pages ---------------------------------------------------


def test_a_link_becomes_the_page_it_leads_to_as_new_as_any_find(engine, serper):
    """Refused by the reader on an earlier night, screened, given up on: all of it was
    about the link. Where and when it was found stays."""
    link = add(
        engine,
        goto(1),
        feed="watch:company:nebius",
        published_at=dt.datetime(2026, 12, 19),
        status="fetch_error",
        attempts=3,
        failures=3,
        error="robots.txt does not permit this crawler to read this page",
        via="robots",
        http_status=403,
        content_sha1="abc",
        screened_by="headline-1",
        read_by="extract-v1",
    )
    before = rows(engine)[link]
    serper({goto(1): "https://www.wyff4.com/article/nebius-spartanburg/1?utm_source=google"})
    found = turn(engine)

    assert (found.met, found.headlines, found.became, found.left) == (1, 1, 1, 0)
    row = rows(engine)[link]
    assert row.url == "https://www.wyff4.com/article/nebius-spartanburg/1"
    assert (row.status, row.attempts, row.failures) == (PENDING_URL_STATUS, 0, 0)
    reset = (row.error, row.http_status, row.via, row.content_sha1, row.screened_by, row.read_by)
    assert reset == (None,) * 6
    for kept in ("title", "feed", "published_at", "first_seen_at"):
        assert getattr(row, kept) == getattr(before, kept)
    assert row.run_id == "resolve-20261223T103000"


@pytest.mark.parametrize("status", ["ok", "no_project", "fetch_error", PENDING_URL_STATUS])
def test_a_page_already_in_the_queue_retires_its_link(engine, serper, status):
    """Known under any spelling, and read or not, as for a fresh find."""
    held = "http://www.wyff4.com/article/nebius/"
    page = add(engine, held, "Nebius cleared", feed="lead", status=status)
    link = add(engine, goto(1))
    serper({goto(1): "https://wyff4.com/article/nebius"})
    found = turn(engine)

    assert (found.known, found.became, found.left) == (1, 0, 0)
    after = rows(engine)
    assert (after[link].status, after[link].error) == ("skipped", f"{links.RETIRED}{held}")
    assert after[link].url == goto(1)
    assert (after[page].url, after[page].status) == (held, status), "the page is left alone"
    assert turn(engine).met == 0, "a retired link is not asked about again"


def test_one_link_of_a_headline_is_asked_about_and_the_others_follow(engine, serper):
    """The same story is found again under a new link every night it is news: 2.6 links to
    a headline from 11-18 to 12-23."""
    first = add(engine, goto(1), f"{STORY} - WYFF")
    later = [add(engine, goto(n), STORY, minutes=n) for n in (2, 3)]
    fake = serper({goto(n): f"https://news.test/{n}" for n in (1, 2, 3)})
    found = turn(engine)

    assert fake.calls == [[goto(1)]]
    assert (found.met, found.headlines, found.became, found.copies) == (3, 1, 1, 2)
    after = rows(engine)
    assert after[first].url == "https://news.test/1"
    for link in later:
        assert after[link].status == "skipped"
        assert after[link].error == f"{discover.SAME_STORY}https://news.test/1"
    assert to_read(engine) == ["https://news.test/1"]


def test_links_to_a_page_already_held_are_all_retired(engine, serper):
    add(engine, "https://news.test/1", "A page read last week", status="ok")
    both = [add(engine, goto(n), STORY, minutes=n) for n in (1, 2)]
    serper({goto(1): "https://news.test/1"})
    found = turn(engine)
    assert (found.met, found.known) == (2, 2)
    after = rows(engine)
    assert {after[link].error for link in both} == {f"{links.RETIRED}https://news.test/1"}


def test_a_copy_gets_its_turn_when_the_page_that_came_first_cannot_be_read(engine, serper):
    """A paywall on the first site is not a reason to lose the story, and the second link
    may lead to another: it waits for its page, and never goes back in the queue as a link."""
    first, second = add(engine, goto(1)), add(engine, goto(2), minutes=1)
    serper({goto(1): "https://paywall.test/a", goto(2): "https://free.test/a"})
    turn(engine)
    with session_scope(engine) as session:
        session.get(IngestUrl, first).status = "thin_content"
    assert to_read(engine) == []
    assert rows(engine)[second].error == links.UNRESOLVED

    turn(engine)
    assert to_read(engine) == ["https://free.test/a"]


def test_a_short_headline_is_no_evidence_that_two_links_are_one_story(engine, serper):
    """Under eight words two sites' headlines collide by accident, so each is asked about."""
    for n in (1, 2):
        add(engine, goto(n), "Data center approved", minutes=n)
    fake = serper({goto(1): "https://a.test/lima", goto(2): "https://b.test/kuna"})
    assert turn(engine).became == 2
    assert fake.calls == [[goto(1), goto(2)]]


def test_two_headlines_may_lead_to_one_page(engine, serper):
    add(engine, goto(1), "Spartanburg clears Nebius for a fifty megawatt data center")
    second = add(engine, goto(2), STORY, minutes=1)
    serper({goto(1): "https://news.test/1", goto(2): "https://www.news.test/1/"})
    found = turn(engine)
    assert (found.became, found.known) == (1, 1)
    assert rows(engine)[second].error == f"{links.RETIRED}https://news.test/1"


def test_a_page_on_a_site_search_never_queues_is_not_queued(engine, serper):
    """A fresh find on one is dropped (`search.is_useful_host`), and nothing after this
    asks. Another link to the headline may lead somewhere better."""
    lost = add(engine, goto(1), "A data center campus nobody but Facebook wrote about today")
    posted, reported = add(engine, goto(2), minutes=1), add(engine, goto(3), minutes=2)
    fake = serper(
        {
            goto(1): "https://www.facebook.com/spartanburg/posts/1",
            goto(2): "https://www.linkedin.com/posts/nebius",
            goto(3): "https://news.test/nebius",
        }
    )
    found = turn(engine)
    assert fake.calls == [[goto(1), goto(2)], [goto(3)]]
    assert (found.unusable, found.became, found.left) == (2, 1, 0)
    after = rows(engine)
    assert after[lost].error.startswith(links.UNUSABLE)
    assert after[lost].error.endswith(": https://www.facebook.com/spartanburg/posts/1")
    assert after[lost].status == after[posted].status == "skipped"
    assert after[reported].url == "https://news.test/nebius"
    assert turn(engine).met == 0


def test_a_word_the_filter_excludes_counts_once_the_address_is_known(engine, serper):
    """A real link to an opinion page is dropped by its address when it is found; a
    redirect link hid it. A result naming a campus is kept whatever its words."""
    letter = add(engine, goto(1), "Data centers are bad neighbors", feed="watch:place:SC")
    campus = add(engine, goto(2), "Our town needs Nebius", feed="watch:#7", minutes=1)
    news = add(engine, goto(3), "Spartanburg votes", feed="watch:company:nebius", minutes=2)
    serper(
        {
            goto(1): "https://paper.test/opinion/letters/neighbors",
            goto(2): "https://paper.test/opinion/nebius",
            goto(3): "https://paper.test/news/spartanburg-votes",
        }
    )
    found = turn(engine)
    assert (found.unusable, found.became) == (1, 2)
    after = rows(engine)
    assert after[letter].status == "skipped" and "'opinion'" in after[letter].error
    assert after[campus].status == after[news].status == PENDING_URL_STATUS


def test_everything_after_judges_the_real_page(engine, serper):
    """A PDF, a second copy of a story already read, a publisher that refuses every read:
    the address says so, and until now the address was Google's."""
    title = "County board approves rezoning for a 300 MW data center campus"
    add(engine, "https://read.test/a", title, feed="lead", status="ok")
    for n, day in enumerate((9, 9, 8, 8)):
        when = NOW - dt.timedelta(days=day)
        add(
            engine,
            f"https://refuses.test/{n}",
            f"Refused {n}",
            status="fetch_error",
            http_status=403,
            via="httpx",
            error="HTTP 403",
            seen=when,
        )
    pdf = add(engine, goto(1), "Findings report on the proposed Lima campus data center site")
    copy = add(engine, goto(2), title, minutes=1)
    refused = add(engine, goto(3), "Refusing paper reports another data center campus in Ohio")
    news = add(engine, goto(4), STORY, minutes=3)
    serper(
        {
            goto(1): "https://county.test/findings.pdf",
            goto(2): "https://other.test/b",
            goto(3): "https://refuses.test/new",
            goto(4): "https://news.test/nebius",
        }
    )
    assert turn(engine).became == 4
    with session_scope(engine) as session:
        discover.prepare_queue(session, None)
    after = rows(engine)
    assert after[pdf].error.startswith(screen.SET_ASIDE)
    assert after[copy].error == f"{discover.SAME_STORY}https://read.test/a"
    assert after[refused].error == discover.DISCARDED_REFUSING
    assert (after[news].url, after[news].status) == ("https://news.test/nebius", "discovered")


# --- which links are asked about, and in what order -------------------------------------


def test_the_oldest_links_are_asked_about_first(engine, serper):
    """Those found seconds ago are the ones not ready yet, so they come last."""
    for n, minutes in ((1, 50), (2, 0), (3, 25)):
        add(engine, goto(n), f"Short headline {n}", minutes=minutes)
    fake = serper({})
    turn(engine)
    assert fake.calls == [[goto(2), goto(3), goto(1)]]


def test_the_link_found_for_a_campus_keeps_its_label(engine, serper):
    """News of a campus past its date is read ahead of everything by that label."""
    add(engine, goto(1), feed="watch:place:SC")
    campus = add(engine, goto(2), feed="watch:#7", minutes=1)
    serper({goto(1): "https://news.test/1", goto(2): "https://news.test/1"})
    turn(engine)
    after = rows(engine)
    assert (after[campus].url, after[campus].feed) == ("https://news.test/1", "watch:#7")


def test_only_recent_links_are_asked_about_unless_told_otherwise(engine, serper):
    recent = add(engine, goto(1), "Recent one", seen=NOW - links.RECENT + dt.timedelta(hours=1))
    old = add(engine, goto(2), "Old one", seen=NOW - links.RECENT - dt.timedelta(hours=1))
    fake = serper({goto(1): "https://a.test/1", goto(2): "https://a.test/2"})
    assert turn(engine).met == 1
    assert rows(engine)[old].url == goto(2)
    assert turn(engine, within=None).met == 1, "the backlog, for the script"
    assert fake.calls == [[goto(1)], [goto(2)]]
    assert rows(engine)[recent].url == "https://a.test/1"


def test_a_link_already_settled_is_not_asked_about(engine, serper):
    """Asked: queued, refused by the reader, set aside when google.com counted as a
    refusing publisher. Not asked: read, or set aside for what it says."""
    asked = [
        add(engine, goto(1), "One"),
        add(engine, goto(2), "Two", status="fetch_error", error="robots.txt does not permit"),
        add(engine, goto(3), "Three", status="skipped", error=discover.DISCARDED_REFUSING),
        add(engine, goto(4), "Four", status="skipped", error=links.UNRESOLVED),
    ]
    from tracker.ingest import headlines

    add(engine, goto(5), "Five", status="skipped", error=f"{headlines.ASIDE}abroad")
    add(engine, goto(6), "Six", status="skipped", error=f"{discover.SAME_STORY}https://a.test/x")
    add(engine, "https://a.test/x", "Six", status="ok")
    add(engine, "https://www.google.com/url?q=read", "Seven", status="ok", via="httpx")
    fake = serper({goto(n): f"https://b.test/{n}" for n in range(1, 7)})
    assert turn(engine).became == 4
    assert sorted(fake.calls[0]) == [goto(n) for n in (1, 2, 3, 4)]
    assert {rows(engine)[link].status for link in asked} == {PENDING_URL_STATUS}


# --- a link not turned into its page ----------------------------------------------------


def test_a_link_not_turned_takes_no_reading_place_and_is_asked_about_again(engine, serper):
    """Not even when nothing else is waiting: sorted last, 2,637 of them would still have
    filled a night's list that had run out of pages."""
    links_queued = [
        add(engine, url, f"Headline {n}", minutes=n)
        for n, url in enumerate((goto(1), goto(2), "https://www.google.com/url?q=3"))
    ]
    add(engine, "https://news.test/real", "Another headline", feed="lead")
    fake = serper({})
    assert turn(engine).left == 3
    assert to_read(engine, limit=10) == ["https://news.test/real"]
    after = rows(engine)
    assert {(after[n].status, after[n].error) for n in links_queued} == {
        ("skipped", links.UNRESOLVED)
    }
    assert {after[n].attempts for n in links_queued} == {0}, "nobody tried to read one"

    fake.pages = {goto(1): "https://news.test/late"}
    tomorrow = turn(engine, now=NOW + dt.timedelta(days=1))
    assert (tomorrow.met, tomorrow.became, tomorrow.left) == (3, 1, 2)
    assert sorted(to_read(engine)) == ["https://news.test/late", "https://news.test/real"]


def test_a_readable_google_page_decides_nothing_about_the_links(engine):
    """On 2026-12-18 a research search opened a flight-price page on google.com, which took
    the host off the refusing list: 29,955 discarded rows were back in the queue the next
    night, and 1,156 of the 1,350 pages read were links refused at the door."""
    link = add(engine, goto(1), status="skipped", error=discover.DISCARDED_REFUSING)
    new = add(engine, goto(2), "A second headline")
    add(
        engine,
        "https://www.google.com/travel/flights/flights-from-wichita",
        "Flights",
        feed="enrich:search",
        status="no_project",
        http_status=200,
        via="curl_cffi",
    )
    assert to_read(engine) == []
    after = rows(engine)
    assert after[link].status == after[new].status == "skipped"


def test_the_links_refusals_do_not_hold_back_googles_own_pages(engine):
    """Nor is the week's check of a refusing publisher spent on a link."""
    for n, day in enumerate((9, 9, 8, 8, 8)):
        add(
            engine,
            goto(n),
            f"Refused {n}",
            status="fetch_error",
            via="robots",
            error="robots.txt does not permit this crawler to read this page",
            seen=NOW - dt.timedelta(days=day),
        )
    page = "https://www.google.com/about/datacenters/locations/council-bluffs/"
    add(engine, page, "Council Bluffs", feed="enrich:search")
    with session_scope(engine, commit=False) as session:
        assert discover.refusing_publishers(session) == {}
    assert to_read(engine) == [page]

    for n, day in enumerate((9, 9, 8, 8)):  # its own pages refused: then it is refusing
        add(
            engine,
            f"https://www.google.com/about/{n}",
            f"About {n}",
            status="fetch_error",
            http_status=403,
            via="httpx",
            error="HTTP 403",
            seen=NOW - dt.timedelta(days=day),
        )
    add(engine, goto(99), "The newest row of the host is a link", minutes=30)
    with session_scope(engine) as session:
        refusing = discover.refusing_publishers(session)
        assert refusing["google.com"].pages == 4
        assert discover.probe_refusing(session, refusing, None, now=NOW) == [page]


def test_a_refused_link_is_not_retried(engine):
    """No client here may open one. In the retry pool they took 62 to 95 of the research
    passes' 950 reading places a night."""
    add(engine, goto(1), status="fetch_error", error="robots.txt does not permit")
    page = add(engine, "https://news.test/busy", status="fetch_error", error="HTTP 503")
    with session_scope(engine, commit=False) as session:
        assert [row.id for row in discover.retryable(session)] == [page]
        assert [row.id for row in discover.retryable(session, limit=1)] == [page]
        assert len(discover.failed(session)) == 2, "still listed as not read"


def test_a_page_set_aside_behind_a_link_comes_back(engine):
    """59 of the 264 real pages found on 12-22 were set aside as another copy of a link
    nobody could read. A copy that is itself a link does not come back as one."""
    link = add(engine, goto(1), status="skipped", error=discover.DISCARDED_REFUSING)
    page = add(
        engine,
        "https://news.test/nebius",
        status="skipped",
        error=f"{discover.SAME_STORY}{goto(1)}",
    )
    other = add(engine, goto(2), status="skipped", error=f"{discover.SAME_STORY}{goto(1)}")
    assert to_read(engine) == ["https://news.test/nebius"]
    after = rows(engine)
    assert after[page].status == PENDING_URL_STATUS
    assert after[link].status == after[other].status == "skipped"
    assert after[other].error == links.UNRESOLVED


def test_without_a_key_nothing_is_asked_and_nothing_changes(engine):
    """No fake here: a request would fail the test."""
    link = add(engine, goto(1))
    found = turn(engine, settings=Settings(_env_file=None))
    assert (found.met, found.left, found.stopped) == (1, 1, "no Serper key is configured")
    row = rows(engine)[link]
    assert (row.url, row.status, row.error) == (goto(1), PENDING_URL_STATUS, None)
    assert to_read(engine) == []


def test_a_dead_resolver_leaves_every_link_as_it_was(engine, serper):
    before = [add(engine, goto(n), f"Headline {n}", minutes=n) for n in range(40)]
    fake = serper({goto(n): f"https://news.test/{n}" for n in range(40)})
    good = httpx.Response(
        200, json={"organic": [{"title": "", "link": f"https://news.test/{n}"} for n in range(25)]}
    )
    fake.first = [good] + [httpx.ConnectError("gone")] * 9
    found = turn(engine)
    assert (found.became, found.left) == (25, 15), "what was answered before it died counts"
    assert "3 calls in a row failed" in found.stopped
    after = rows(engine)
    assert [after[n].url for n in before[25:]] == [goto(n) for n in range(25, 40)]


# --- the database ------------------------------------------------------------------------


def test_the_database_is_not_locked_while_serper_is_asked(engine, db_path, serper):
    """SQLite takes one writer, and the resolver can take minutes."""
    add(engine, goto(1))
    written: list[int] = []

    def another_command_writes() -> None:
        other = sqlite3.connect(db_path, timeout=0)  # refused at once if anybody writes
        try:
            other.execute("BEGIN IMMEDIATE")
            written.append(other.execute("UPDATE ingest_url SET attempts = 0").rowcount)
            other.commit()
        finally:
            other.close()

    serper({goto(1): "https://news.test/1"}).meanwhile = another_command_writes
    assert turn(engine).became == 1
    assert written == [1]


def test_a_row_that_moved_while_serper_was_asked_is_left_alone(engine, serper):
    dropped, read = add(engine, goto(1), "One"), add(engine, goto(2), "Two", minutes=1)

    def another_command_moves_them() -> None:
        with session_scope(engine) as session:
            session.delete(session.get(IngestUrl, dropped))
            session.get(IngestUrl, read).status = "ok"

    fake = serper({goto(1): "https://a.test/1", goto(2): "https://a.test/2"})
    fake.meanwhile = another_command_moves_them
    assert turn(engine).became == 0
    after = rows(engine)
    assert dropped not in after
    assert (after[read].url, after[read].status) == (goto(2), "ok")


def test_a_dry_run_asks_and_writes_nothing(engine, serper, db_path, logical_snapshot):
    for n in (1, 2, 3):
        add(engine, goto(n), f"Headline {n}", minutes=n)
    before = logical_snapshot(db_path)
    serper({goto(1): "https://a.test/1", goto(2): "https://www.facebook.com/x"})
    found = turn(engine, dry_run=True)
    assert (found.became, found.unusable, found.left) == (1, 1, 1)
    assert logical_snapshot(db_path) == before


# --- what the night says about it ---------------------------------------------------------


@pytest.fixture
def night(tmp_path: Path, migrated_copy, monkeypatch):
    """`tracker ingest queue` on a database of its own, the crawl swapped for a recorder."""
    from typer.testing import CliRunner

    from tracker.cli import app
    from tracker.config import get_settings
    from tracker.db import init_db
    from tracker.ingest import crawl
    from tracker.ingest.records import IngestReport

    db = migrated_copy(tmp_path / "t.db")
    engine, _ = init_db(db)
    asked: list[list[str]] = []

    def fake_run(session, urls, **_kw):
        asked.append(list(urls))
        return IngestReport()

    monkeypatch.setattr(crawl, "run", fake_run)
    monkeypatch.setenv("TRACKER_DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("TRACKER_SERPER_API_KEY", KEY)
    get_settings.cache_clear()

    def read(*args: str) -> str:
        result = CliRunner().invoke(app, ["--db", str(db), "ingest", "queue", *args])
        assert result.exit_code == 0, result.output
        return " ".join(result.output.split())

    return SimpleNamespace(engine=engine, read=read, asked=asked)


def test_the_queue_read_turns_the_links_first_and_reads_the_pages(night, serper):
    """Before the preparation, so that the second copy of a story goes by its real page."""
    seen = utcnow() - dt.timedelta(minutes=20)
    add(night.engine, "https://held.test/a", "Held", status="ok", seen=seen)
    add(night.engine, goto(1), STORY, seen=seen)
    add(night.engine, goto(2), STORY, seen=seen + dt.timedelta(minutes=1))
    add(night.engine, goto(3), "Lima board votes on the Bitdeer data center campus", seen=seen)
    add(night.engine, goto(4), "Findings", seen=seen)
    serper(
        {
            goto(1): "https://news.test/nebius",
            goto(3): "https://held.test/a",
            goto(4): "https://county.test/findings.pdf",
        }
    )
    said = night.read("--new-first", "--limit", "10")
    assert night.asked == [["https://news.test/nebius"]]
    assert "4 Google redirect link(s) among the finds of the last 3 days, 3 headline(s)" in said
    assert "2 became the page itself, 1 led to a page the queue already holds" in said
    assert "1 carry the headline of one that became its page" in said
    assert "1 PDFs" in said
    assert "could not be turned" not in said and KEY not in said


def test_the_queue_read_says_when_links_could_not_be_turned(night, serper):
    seen = utcnow() - dt.timedelta(minutes=20)
    for n in range(3):
        add(night.engine, goto(n), f"Headline {n}", seen=seen)
    add(night.engine, "https://news.test/a", "Real", feed="lead", seen=seen)
    fake = serper({})
    fake.first = [httpx.Response(403, json={"message": "Unauthorized."})]
    said = night.read("--limit", "10")
    assert night.asked == [["https://news.test/a"]], "no reading place for any of the three"
    assert "3 redirect link(s) could not be turned into a page (Serper refused it" in said
    assert "take no reading place" in said


def test_a_queue_without_links_says_nothing_of_them(night):
    add(night.engine, "https://news.test/a", "Real", feed="lead")
    assert "redirect" not in night.read()


def test_a_dry_run_of_the_queue_read_reports_and_keeps_the_links(night, serper):
    link = add(night.engine, goto(1), seen=utcnow() - dt.timedelta(minutes=20))
    serper({goto(1): "https://news.test/1"})
    assert "1 would become the page itself" in night.read("--dry-run")
    assert rows(night.engine)[link].url == goto(1)


def test_the_morning_report_says_when_the_finds_could_not_be_opened(engine, serper):
    """For five weeks 70-86% of each night's finds were links nobody could open, and the
    report counted them among the pages set aside."""
    for n in range(8):
        add(engine, goto(n), f"Headline {n}", minutes=60 + n)
    for n in range(2):
        add(engine, f"https://news.test/{n}", f"Real {n}", minutes=60 + n)
    add(engine, goto(99), "Last week's", seen=NOW - dt.timedelta(days=6))
    add(engine, "https://www.google.com/url?q=x", "Another feed's", feed="lead", minutes=60)
    serper({})
    turn(engine)
    to_read(engine)

    with session_scope(engine, commit=False) as session:
        report = desk.build(session, since=NOW - dt.timedelta(minutes=5), now=NOW)
    assert (report.watched, report.unopened) == (10, 8)
    text = "\n".join(report.lines())
    assert "8 of the news watch's 10 new finds are still Google redirect links" in text
    assert "NEWS LINKS NOT OPENED: 80% of what the news watch found tonight" in text


def test_the_morning_report_is_quiet_when_the_links_were_turned(engine, serper):
    """Turned into a page, retired, set aside as a copy: none of those is a link left shut.
    One left over is counted, and is not a warning."""
    for n in range(12):
        add(engine, goto(n), f"Headline {n}", minutes=60 + n)
    add(engine, goto(20), STORY, minutes=60)
    add(engine, goto(21), STORY, minutes=61)
    serper({goto(n): f"https://news.test/{n % 10}" for n in (*range(1, 12), 20)})
    turn(engine)
    to_read(engine)
    with session_scope(engine, commit=False) as session:
        report = desk.build(session, since=NOW - dt.timedelta(minutes=5), now=NOW)
    assert (report.watched, report.unopened) == (14, 1)
    text = "\n".join(report.lines())
    assert "1 of the news watch's 14 new finds" in text and "NOT OPENED" not in text


# --- the script for the backlog ------------------------------------------------------------


def _script():
    path = Path(__file__).resolve().parent.parent / "scripts" / "resolve_goto_links.py"
    spec = importlib.util.spec_from_file_location("resolve_goto_links", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def backlog(tmp_path: Path, migrated_copy, monkeypatch):
    """The script against a database of its own, and the engine to look at it with."""
    from tracker.config import get_settings
    from tracker.db import make_engine

    db = migrated_copy(tmp_path / "t.db")
    monkeypatch.setenv("TRACKER_DB", str(db))
    monkeypatch.setenv("TRACKER_SERPER_API_KEY", KEY)
    get_settings.cache_clear()
    return SimpleNamespace(engine=make_engine(db), run=_script().main)


def test_the_script_takes_the_whole_backlog_and_writes_only_when_told(backlog, serper, capsys):
    old = utcnow() - dt.timedelta(days=30)
    many = [add(backlog.engine, goto(n), f"Headline {n}", seen=old) for n in range(30)]
    url_link = add(backlog.engine, "https://www.google.com/url?q=x", "Of the other kind", seen=old)
    pages = {goto(n): f"https://news.test/{n}" for n in range(30)}
    fake = serper({**pages, "https://www.google.com/url?q=x": "https://news.test/url"})

    assert backlog.run([]) == 0
    said = capsys.readouterr().out
    assert [len(call) for call in fake.calls] == [25, 6]
    assert "31 redirect link(s) in the queue, 31 headline(s)" in said
    assert "31 would be queued again" in said and "dry run: nothing written" in said
    assert rows(backlog.engine)[many[0]].url == goto(0)

    assert backlog.run(["--apply"]) == 0
    assert "31 queued again as the page they lead to" in capsys.readouterr().out
    after = rows(backlog.engine)
    assert [after[n].url for n in many] == list(pages.values())
    assert after[url_link].url == "https://news.test/url"


def test_the_script_can_be_kept_to_the_last_days(backlog, serper, capsys):
    now = utcnow()
    recent = add(backlog.engine, goto(1), "Recent", seen=now - dt.timedelta(days=5))
    old = add(backlog.engine, goto(2), "Old", seen=now - dt.timedelta(days=9))
    serper({goto(1): "https://news.test/1", goto(2): "https://news.test/2"})
    assert backlog.run(["--days", "7", "--apply"]) == 0
    after = rows(backlog.engine)
    assert (after[recent].url, after[old].url) == ("https://news.test/1", goto(2))
    with pytest.raises(SystemExit):
        backlog.run(["--days", "0"])


def test_the_script_needs_a_key(backlog, monkeypatch, capsys):
    from tracker.config import get_settings

    monkeypatch.delenv("TRACKER_SERPER_API_KEY")
    get_settings.cache_clear()
    assert backlog.run([]) == 2
    assert "no Serper key" in capsys.readouterr().err
