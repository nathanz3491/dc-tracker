"""Search results that are Google's redirect links: turned into pages, or never read.

From 2026-11-18 to 12-23 most of what the news watch queued was a `google.com/goto` link
nobody here may open, and from 12-19 those links took four reading places in five. What
these hold:

* Serper's resolver is asked 25 links at a time, waited for within a limit, and never
  raises: a dead endpoint, a refusal or a missing key leaves the links as they were.
* A link becomes the page it leads to, once, and the page passes what a fresh find passes.
* One link of a headline is enough while its page was read or still can be. When that page
  is lost, the next has its turn: the same night, or the night after the read found out.
* A link that could not be turned into its page takes no reading place, whatever other
  google.com pages do, and is asked about again while it is recent.
* The queue command and the morning report say how many there were and what came of them,
  and the report does so for a kind of link nothing here knows.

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
from tracker.ingest import desk, discover, headlines, links, screen
from tracker.ingest.fetch import cache_path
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
        #: Whether a reply leaves out a link that is not ready, rather than send it back.
        self.hides_unready = False
        #: Links every reply leaves out. Serper was never seen to; its answers are told
        #: apart by their place alone, so one missing must not be guessed around.
        self.left_out: set[str] = set()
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
            answer = self.pages.get(link, link)
            if self.not_ready.get(link, 0) > 0:
                self.not_ready[link] -= 1
                reply["retryAfter"] = self.retry_after
                answer = None if self.hides_unready else link
            if answer is not None and link not in self.left_out:
                reply["organic"].append({"title": "", "link": answer})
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


def refusing(engine, host: str) -> None:
    """Teach the queue that `host` refuses every read: four pages refused, on two days."""
    for n, day in enumerate((9, 9, 8, 8)):
        add(
            engine,
            f"https://{host}/{n}",
            f"Refused {n}",
            status="fetch_error",
            http_status=403,
            via="httpx",
            error="HTTP 403",
            seen=NOW - dt.timedelta(days=day),
        )


def to_read(engine, limit: int | None = None, *, probe: bool = True) -> list[str]:
    """What the crawl is handed after the queue's preparation, as `ingest queue` does it."""
    with session_scope(engine) as session:
        prep = discover.prepare_queue(session, None, probe=probe, limit=limit)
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
        "https://news.google.com/rss/articles/CBMi0?oc=5",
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
        httpx.Response(200, json={"organic": []}),
        httpx.Response(200, json={"organic": [{"link": "https://news.test/1"}] * 26}),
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


@pytest.mark.parametrize("place", [0, 3, 24, 500, 966])
def test_one_link_left_out_of_a_reply_costs_ten_calls_and_not_the_night(serper, place):
    """An answer is told from the others by its place alone, so a reply with one missing is
    never matched up: a story would be filed under another's headline. Its links are asked
    about again in smaller calls, and only its links. When every later call kept the smaller
    size, one link left out made 667 calls of the 39 that the 967 headlines of 2026-12-22
    need, and 303 headlines were not asked about."""
    pages = {goto(n): f"https://news.test/{n}" for n in range(967)}
    fake = serper(pages)
    fake.left_out = {goto(place)}
    resolver = links.Resolver(with_key())
    found = resolver.pages(pages)

    assert found == {link: page for link, page in pages.items() if link != goto(place)}
    assert (resolver.unturned, resolver.stopped) == (1, None)
    assert len(fake.calls) <= 39 + 10
    assert [len(call) for call in fake.calls].count(links.PER_CALL) == 38, "whole calls again"


@pytest.mark.parametrize(
    "places",
    [
        (3, 4),
        (1, 2, 3),
        (400, 401, 402, 403),
        tuple(range(50, 75)),
        (3, 4, 30, 400, 401, 402, 900),
        tuple(range(7, 967, 61)),
    ],
)
def test_links_left_out_side_by_side_do_not_pass_for_a_limit(serper, places):
    """Ten calls each at most, wherever they stand: a run of them can make a smaller call
    stop at the very number the larger one did, and that must not set the size of the rest."""
    pages = {goto(n): f"https://news.test/{n}" for n in range(967)}
    fake = serper(pages)
    fake.left_out = {goto(n) for n in places}
    found = links.Resolver(with_key()).pages(pages)
    assert found == {link: page for link, page in pages.items() if link not in fake.left_out}
    assert len(fake.calls) <= 39 + 10 * len(places)


@pytest.mark.parametrize("cap", [24, 13, 12, 10, 1])
def test_a_lower_limit_is_learned_from_the_first_call_it_cuts_short(serper, cap):
    """The resolver answered 25 on 2026-12-23, and the script before it believed 40. Once a
    call is split, a limit shows: what fits under it is answered whole and what does not
    stops at it. From there on that many are sent, and nothing is split again."""
    pages = {goto(n): f"https://news.test/{n}" for n in range(200)}
    fake = serper(pages, cap=cap)
    assert links.Resolver(with_key()).pages(pages) == pages
    split = [len(call) > cap for call in fake.calls]
    first_whole = len(split) - split[::-1].index(True)
    assert first_whole <= 2 * links.PER_CALL, "all of the splitting is of the first call"
    assert {len(call) for call in fake.calls[first_whole + 2 : -1]} <= {cap}


def test_a_short_reply_is_asked_again_after_the_wait_it_names(serper, clock):
    """What it left out may only be what was not ready. The same links at once, in smaller
    calls, would ask five times over about one that will be ready in twelve seconds."""
    pages = {goto(n): f"https://news.test/{n}" for n in range(60)}
    fake = serper(pages)
    fake.hides_unready = True
    fake.not_ready = {goto(4): 1}
    assert links.Resolver(with_key()).pages(pages) == pages
    assert clock.waits == [12]
    assert [len(call) for call in fake.calls] == [25, 25, 10, 25], "once the others are done"
    assert fake.calls[3] == fake.calls[0]


def test_a_reply_with_nothing_ready_in_it_is_waited_for_too(serper, clock):
    """Empty, and naming a wait: not the empty answer of an endpoint that is broken."""
    pages = {goto(n): f"https://news.test/{n}" for n in range(5)}
    fake = serper(pages)
    fake.hides_unready = True
    fake.not_ready = dict.fromkeys(pages, 1)
    resolver = links.Resolver(with_key())
    assert resolver.pages(pages) == pages and resolver.stopped is None
    assert (len(fake.calls), clock.waits) == (2, [12])


def test_a_link_never_ready_does_not_keep_back_the_others_of_its_call(serper, clock):
    """The waiting runs out, and then the call is split like any other short one: 24 pages
    are not left for another night because of the 25th."""
    pages = {goto(n): f"https://news.test/{n}" for n in range(60)}
    fake = serper(pages)
    fake.hides_unready = True
    fake.not_ready = {goto(4): 10_000}
    found = links.Resolver(with_key()).pages(pages)
    assert found == {link: page for link, page in pages.items() if link != goto(4)}
    assert sum(clock.waits) <= links.WAIT_S
    assert len(fake.calls) <= 3 + len(clock.waits) + 10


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


@pytest.mark.parametrize(
    "held",
    [
        {"status": "ok"},
        {"status": "no_project"},
        {"status": PENDING_URL_STATUS},
        {"status": "skipped", "error": f"{discover.SAME_STORY}https://read.test/a"},
        {"status": "skipped", "error": f"{headlines.ASIDE}abroad"},
    ],
    ids=["read", "read, no campus", "queued", "a copy itself", "not wanted by its headline"],
)
def test_a_held_page_that_was_read_or_still_can_be_is_enough_for_its_headline(engine, serper, held):
    """Only the link asked about is known to lead there, and is retired. The others stand
    behind the page as copies of it, so that one still queued can give them their turn."""
    add(engine, "http://www.news.test/1/", "The same story", feed="lead", **held)
    first, second = (add(engine, goto(n), minutes=n) for n in (1, 2))
    fake = serper({goto(1): "https://news.test/1", goto(2): "https://other.test/1"})
    found = turn(engine)

    assert (found.met, found.known, found.copies, found.left) == (2, 1, 1, 0)
    after = rows(engine)
    assert after[first].error == f"{links.RETIRED}http://www.news.test/1/"
    assert after[second].error == f"{discover.SAME_STORY}http://www.news.test/1/"
    assert turn(engine).met == 0 and fake.calls == [[goto(1)]]


@pytest.mark.parametrize(
    "lost",
    [
        {"status": "fetch_error", "error": "HTTP 403", "http_status": 403, "via": "httpx"},
        {"status": "thin_content"},
        {"status": "parse_error"},
        {"status": "llm_error"},
        {"status": "skipped", "error": discover.DISCARDED_REFUSING},
        {"status": "skipped", "error": discover.DISCARDED_UNREADABLE},
        {"status": "skipped", "error": f"{screen.SET_ASIDE}a PDF"},
        {"status": "skipped", "error": "headline only: 0 readable cop(y/ies) queued"},
    ],
    ids=lambda lost: (lost.get("error") or lost["status"])[:40],
)
def test_a_held_page_nobody_could_read_retires_only_the_link_that_led_to_it(engine, serper, lost):
    """With the first link to a page the queue had failed to open, the second was retired
    unasked, though it led to a site that can be read. While links were real, 49 headlines in
    17 nights were read only because of a later copy like it."""
    add(engine, "https://paywall.test/nebius", feed="lead", **lost)
    first, second = (add(engine, goto(n), minutes=n) for n in (1, 2))
    fake = serper(
        {goto(1): "https://paywall.test/nebius", goto(2): "https://free.test/nebius"},
    )
    found = turn(engine)

    assert fake.calls == [[goto(1)], [goto(2)]]
    assert (found.known, found.became, found.copies, found.left) == (1, 1, 0, 0)
    after = rows(engine)
    assert after[first].error == f"{links.RETIRED}https://paywall.test/nebius"
    assert (after[second].url, after[second].status) == ("https://free.test/nebius", "discovered")


def test_a_page_held_twice_was_read_if_either_spelling_was(engine, serper):
    """69 queued pages on production had a second row under another spelling."""
    add(engine, "http://news.test/1", feed="lead", status="fetch_error", error="HTTP 403")
    add(engine, "https://www.news.test/1/", feed="lead", status="ok")
    add(engine, "https://news.test/1/", feed="lead", status="thin_content")
    for n in (1, 2):
        add(engine, goto(n), minutes=n)
    fake = serper({goto(1): "https://news.test/1", goto(2): "https://other.test/1"})
    found = turn(engine)
    assert fake.calls == [[goto(1)]] and (found.known, found.copies) == (1, 1)


def test_a_headline_is_asked_about_until_a_link_leads_to_a_page_that_can_be_read(engine, serper):
    """Links one, two and four lead to the paywall, three nowhere yet, five to the story; the
    sixth, not asked about, stands behind that page and not behind the paywall."""
    add(engine, "https://paywall.test/nebius", status="fetch_error", error="HTTP 403")
    ids = [add(engine, goto(n), minutes=n) for n in range(1, 7)]
    pages = {goto(n): "https://paywall.test/nebius" for n in (1, 2, 4)}
    fake = serper(pages | {goto(5): "https://free.test/a", goto(6): "https://third.test/a"})
    found = turn(engine)
    assert fake.calls == [[goto(n)] for n in range(1, 6)]
    assert (found.met, found.known, found.became, found.copies, found.left) == (6, 3, 1, 2, 0)
    errors = [rows(engine)[link].error for link in ids]
    behind = f"{discover.SAME_STORY}https://free.test/a"
    retired = f"{links.RETIRED}https://paywall.test/nebius"
    assert errors == [retired, retired, behind, retired, None, behind]


def test_a_headline_none_of_whose_links_lead_elsewhere_is_done_with(engine, serper):
    """Each retired by its own answer; one that had none is asked about the next night."""
    add(engine, "https://paywall.test/nebius", status="fetch_error", error="HTTP 403")
    three = [add(engine, goto(n), minutes=n) for n in (1, 2, 3)]
    fake = serper({goto(n): "https://paywall.test/nebius" for n in (1, 3)})
    found = turn(engine)
    assert (found.known, found.left) == (2, 1)
    retired = f"{links.RETIRED}https://paywall.test/nebius"
    assert [rows(engine)[link].error for link in three] == [retired, None, retired]

    fake.pages[goto(2)] = "https://paywall.test/nebius"
    assert turn(engine, now=NOW + dt.timedelta(days=1)).known == 1
    assert turn(engine, now=NOW + dt.timedelta(days=2)).met == 0


@pytest.mark.parametrize("held", [False, True], ids=["new", "queued"])
@pytest.mark.parametrize(
    "page",
    ["https://refuses.test/nebius", "https://www.datacenterdynamics.com/en/news/nebius/"],
    ids=["refusing", "closed"],
)
def test_a_page_tonights_read_cannot_have_does_not_settle_its_headline(engine, serper, page, held):
    """As two real links are both queued, and the one on a publisher that refuses every read
    is set aside: asked about a night later, the copy that can be read would be read a night
    later. The page waits for the day its publisher relents."""
    refusing(engine, "refuses.test")
    if held:
        add(engine, page, "The same story", feed="lead")
    add(engine, goto(1))
    add(engine, goto(2), minutes=1)
    serper({goto(1): page, goto(2): "https://free.test/nebius"})
    turn(engine)
    assert to_read(engine, probe=False) == ["https://free.test/nebius"]
    kept = {row.url: row.error for row in rows(engine).values()}
    assert kept[page] in (discover.DISCARDED_REFUSING, discover.DISCARDED_UNREADABLE)


def test_a_page_with_its_body_cached_can_be_read_whoever_published_it(engine, serper, tmp_path):
    """The test is the one the crawl's own choice goes by (`discover.unreadable_test`)."""
    refusing(engine, "refuses.test")
    for n in (1, 2):
        add(engine, goto(n), minutes=n)
    page = "https://refuses.test/nebius"
    cache_path(page, tmp_path).write_text("the article", encoding="utf-8")
    fake = serper({goto(1): page, goto(2): "https://free.test/nebius"})
    assert turn(engine, cache_dir=tmp_path).copies == 1
    assert fake.calls == [[goto(1)]]


def test_a_pdf_does_not_settle_its_headline(engine, serper):
    """No campus story can be in one, so it is set aside before the read; the article about
    it is what the headline's next link may lead to."""
    for n in (1, 2):
        add(engine, goto(n), minutes=n)
    serper({goto(1): "https://county.test/findings.pdf", goto(2): "https://news.test/nebius"})
    turn(engine)
    assert to_read(engine) == ["https://news.test/nebius"]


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
    nobody could read. A copy that is itself a link does not come back as one: it is
    asked about (:func:`links.waiting`)."""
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
    with session_scope(engine, commit=False) as session:
        assert set(session.scalars(select(IngestUrl.id).where(links.waiting()))) == {link, other}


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
    assert "4 Google redirect link(s) found, or due another turn, in the last 3 days" in said
    assert "3 headline(s): 2 became the page itself, 1 led to a page the queue already" in said
    assert "1 carry the headline of one of those" in said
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


def test_the_queue_read_counts_a_page_it_has_cached_as_one_it_can_read(night, serper):
    """The command hands the resolver step the cache its own read will serve from."""
    from tracker.config import cache_dir

    refusing(night.engine, "refuses.test")
    seen = utcnow() - dt.timedelta(minutes=20)
    for n in (1, 2):
        add(night.engine, goto(n), seen=seen + dt.timedelta(minutes=n))
    page = "https://refuses.test/nebius"
    cached = cache_path(page, cache_dir("articles"))
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text("the article", encoding="utf-8")
    fake = serper({goto(1): page, goto(2): "https://free.test/nebius"})
    night.read("--limit", "10")
    assert fake.calls == [[goto(1)]] and night.asked[-1] == [page]


# --- a story's second link, night by night --------------------------------------------------

PAYWALL, FREE = "https://paywall.test/nebius", "https://free.test/nebius"


@pytest.fixture
def nights(night, serper, monkeypatch):
    """The command itself, run night after night: every clock it reads a day on each time,
    and a reader that is refused at paywall.test and reads everything else."""
    from tracker.ingest import crawl
    from tracker.ingest.records import IngestReport

    clock = SimpleNamespace(now=NOW)
    for module in (links, discover):
        monkeypatch.setattr(module, "utcnow", lambda: clock.now)
    fake = serper({goto(1): PAYWALL, goto(2): FREE})

    def reader(session, urls, **_kw):
        night.asked.append(list(urls))
        for row in session.scalars(select(IngestUrl).where(IngestUrl.url.in_(urls))):
            row.last_tried_at = clock.now + dt.timedelta(hours=1)
            row.attempts, row.via, row.status = row.attempts + 1, "httpx", "ok"
            if "paywall" in row.url:
                row.status, row.http_status, row.error = "fetch_error", 403, "HTTP 403"
        return IngestReport()

    monkeypatch.setattr(crawl, "run", reader)

    def run(number: int, *, limit: int = 10) -> tuple[list[str], list[str]]:
        """(the links asked about, the pages read) on night `number`, the first being 1."""
        clock.now = NOW + dt.timedelta(days=number - 1)
        fake.calls.clear()
        night.asked.clear()
        night.read("--new-first", "--limit", str(limit))
        asked = [link for call in fake.calls for link in call]
        return asked, [url for urls in night.asked for url in urls]

    return SimpleNamespace(engine=night.engine, run=run, serper=fake, clock=clock)


def both_found(nights) -> list[int]:
    """The story's two links, found on the first night by the news watch."""
    seen = NOW - dt.timedelta(minutes=30)
    return [add(nights.engine, goto(n), seen=seen + dt.timedelta(minutes=n)) for n in (1, 2)]


def test_the_second_link_has_its_turn_the_night_after_its_page_is_lost(nights):
    """Released only once the asking was over, it was asked about a night late."""
    both_found(nights)
    assert nights.run(1) == ([goto(1)], [PAYWALL])
    assert nights.run(2) == ([goto(2)], [FREE])
    assert nights.run(3) == ([], [])


def test_the_second_link_has_its_turn_when_the_page_waited_a_night_to_be_read(nights):
    """Released on the third night and over three days old on the fourth, it was never asked
    about at all."""
    both_found(nights)
    urgent = "https://feed.test/ohio"
    add(nights.engine, urgent, "Ohio county approves a data center", feed="lead", published_at=NOW)
    assert nights.run(1, limit=1) == ([goto(1)], [urgent]), "the limit is reached before it"
    assert nights.run(2) == ([], [PAYWALL])
    assert nights.run(3) == ([goto(2)], [FREE])
    assert nights.run(4) == ([], [])


def test_the_second_link_has_its_turn_when_the_resolver_was_down_on_the_first_night(nights):
    both_found(nights)
    nights.serper.first = [httpx.ConnectError("gone")] * links.GIVE_UP_AFTER
    assert nights.run(1) == ([goto(1)] * links.GIVE_UP_AFTER, [])
    assert nights.run(2) == ([goto(1)], [PAYWALL])
    assert nights.run(3) == ([goto(2)], [FREE])
    assert nights.run(4) == ([], [])


def test_a_link_is_due_the_night_its_page_is_lost_whatever_its_own_age(nights):
    """Four nights in the queue before the page has its place, behind each day's news: by
    then the second link is older than any find, and it is the first night it is of use."""
    both_found(nights)
    for n in range(1, 5):
        published = NOW + dt.timedelta(days=n - 1)
        url = f"https://feed.test/{n}"
        add(nights.engine, url, f"County {n} approves", feed="lead", published_at=published)
    asked = [nights.run(n, limit=1)[0] for n in range(1, 5)]
    assert asked == [[goto(1)], [], [], []]
    assert nights.run(5) == ([], [PAYWALL])
    assert nights.run(6) == ([goto(2)], [FREE])


def test_a_link_that_cannot_be_turned_is_not_asked_about_for_ever(nights):
    """Three nights from the read that lost its page, as from the night a find comes in.
    After that it is backlog, which the script takes when it is told to."""
    both_found(nights)
    nights.serper.pages = {goto(1): PAYWALL}
    asked = [nights.run(n)[0] for n in range(1, 8)]
    assert asked == [[goto(1)], [goto(2)], [goto(2)], [goto(2)], [], [], []]
    assert turn(nights.engine, now=nights.clock.now, within=None).met == 1


def test_a_page_read_on_a_second_try_keeps_the_storys_other_link_aside(nights):
    """A research pass opened it before the next queue read, so nothing is missing."""
    _, second = both_found(nights)
    assert nights.run(1) == ([goto(1)], [PAYWALL])
    with session_scope(nights.engine) as session:
        session.scalar(select(IngestUrl).where(IngestUrl.url == PAYWALL)).status = "ok"
    assert nights.run(2) == ([], [])
    assert rows(nights.engine)[second].error == f"{discover.SAME_STORY}{PAYWALL}"


def test_a_story_read_elsewhere_is_not_asked_about_again(nights):
    """The page the first link led to is set aside as a copy of one read last week. That
    still is the story, so the second link stays behind it."""
    add(nights.engine, "https://read.test/a", status="ok", seen=NOW - dt.timedelta(days=7))
    both_found(nights)
    assert nights.run(1) == ([goto(1)], [])
    assert nights.run(2) == ([], [])


# --- copies of another link, from before links were turned into pages ---------------------


@pytest.mark.parametrize(
    "older",
    [
        {"status": "fetch_error", "error": "robots.txt does not permit"},
        {"status": PENDING_URL_STATUS},
        {"status": "skipped", "error": f"{discover.SAME_STORY}{goto(9)}"},
    ],
    ids=["refused", "queued", "behind a third"],
)
def test_a_link_set_aside_behind_another_link_goes_by_its_own_age(engine, serper, older):
    """Another link never had the story, queued or refused. One found in the last three days
    is asked about in its own right: 165 headlines were not, on 2026-12-23, because every
    link they had stood behind an older one. An old one is backlog, whatever became of the
    link before it: there were 7,690, and each page is one to pay for reading."""
    behind = {"status": "skipped", "error": f"{discover.SAME_STORY}{goto(1)}"}
    day = dt.timedelta(days=1)
    first = add(engine, goto(1), seen=NOW - 8 * day, **older)
    with session_scope(engine) as session:  # as if refused last night, however it ended
        session.get(IngestUrl, first).last_tried_at = NOW - day
    old = add(engine, goto(2), seen=NOW - 7 * day, **behind)
    recent = add(engine, goto(3), seen=NOW - day, **behind)
    fake = serper({goto(n): "https://news.test/nebius" for n in (1, 2, 3)})

    assert turn(engine).met == 1 and fake.calls == [[goto(3)]]
    after = rows(engine)
    assert after[recent].url == "https://news.test/nebius"
    assert after[old].error == f"{discover.SAME_STORY}{goto(1)}"

    everything = turn(engine, within=None)
    assert (everything.met, everything.known, everything.copies) == (2, 1, 1)


def test_a_link_read_through_google_holds_its_story(engine, serper):
    """`google.com/url` opens, and 131 finds were read through it: a copy of one of those
    has its story in hand."""
    add(engine, "https://www.google.com/url?q=a", status="ok", via="httpx")
    add(
        engine,
        goto(2),
        status="skipped",
        error=f"{discover.SAME_STORY}https://www.google.com/url?q=a",
    )
    assert turn(engine).met == 0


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
    assert "8 of the news watch's 10 new finds are still Google's links" in text
    assert "NEWS LINKS NOT OPENED: 80% of what the news watch found tonight" in text
    assert "after that only scripts/resolve_goto_links.py does, run by hand" in text
    assert "never asked about" not in text


@pytest.mark.parametrize(
    "form",
    [
        "https://www.google.com/g/r?url=CAES{}",
        "https://google.com/goto/CAES{}",
        "https://news.google.com/rss/articles/CBMi{}?oc=5",
    ],
)
@pytest.mark.parametrize("tried", [False, True], ids=["waiting", "refused"])
def test_the_alarm_does_not_depend_on_knowing_the_kind_of_link(engine, form, tried):
    """It goes by where a find still is. Going by the two kinds the resolver is asked about,
    it would have missed a third as both were once missed: no link met, eight of ten finds
    handed to the reader, and a report with nothing in it. After four refusals on two days
    google.com counts as a refusing publisher, and they are set aside in silence. No fake
    here: the resolver is not asked."""
    for n in range(8):
        add(engine, form.format(n), f"Headline {n}", minutes=60 + n)
    for n in range(2):
        add(engine, f"https://news.test/{n}", f"Real {n}", minutes=60 + n)
    assert turn(engine).met == 0, "nothing here knows them for links"
    assert len(to_read(engine)) == 10, "and so all of them are handed to the reader"
    if tried:
        with session_scope(engine) as session:
            for n, row in enumerate(session.scalars(select(IngestUrl).limit(8))):
                row.status, row.error = (
                    ("skipped", discover.DISCARDED_REFUSING) if n % 2 else ("fetch_error", "robots")
                )
    with session_scope(engine, commit=False) as session:
        report = desk.build(session, since=NOW - dt.timedelta(minutes=5), now=NOW)

    assert (report.watched, report.unopened) == (10, 8)
    text = "\n".join(report.lines())
    assert "NEWS LINKS NOT OPENED: 80% of what the news watch found tonight" in text
    kind = form.removeprefix("https://").split("?")[0].format(0)
    assert f"8 are links of a kind never asked about ({kind})" in text
    assert "`ingest queue` above says why" not in text, "it says nothing of these"


@pytest.mark.parametrize(
    ("url", "status", "error", "shut"),
    [
        (goto(1), PENDING_URL_STATUS, None, True),
        (goto(1), "skipped", links.UNRESOLVED, True),
        (goto(1), "skipped", discover.DISCARDED_REFUSING, True),
        (goto(1), "fetch_error", "robots.txt does not permit", True),
        (goto(1), "thin_content", "too short", True),
        ("https://www.google.com/g/r?url=1", "skipped", f"{discover.SAME_STORY}{goto(1)}", True),
        ("https://www.google.com/url?q=1", "ok", None, False),
        ("https://www.google.com/url?q=1", "no_project", "HTTP 503", False),
        (goto(1), "skipped", f"{links.RETIRED}https://news.test/1", False),
        (goto(1), "skipped", f"{links.UNUSABLE}(a site ...): https://x.com/1", False),
        (goto(1), "skipped", f"{discover.SAME_STORY}https://news.test/1", False),
        (goto(1), "skipped", f"{headlines.ASIDE}abroad", False),
        ("https://www.google.com/finance", "skipped", f"{screen.SET_ASIDE}quotes", False),
        ("https://news.test/1", "fetch_error", "HTTP 403", False),
        ("https://blog.google/a", PENDING_URL_STATUS, None, False),
        ("https://cloud.google.com/blog/a", "llm_error", None, False),
        ("https://notgoogle.com/goto?url=1", PENDING_URL_STATUS, None, False),
    ],
)
def test_a_find_is_shut_until_it_is_read_or_what_is_behind_it_is_known(url, status, error, shut):
    assert desk._shut(url, status, error) is shut


def test_the_morning_report_is_quiet_when_the_links_were_turned(engine, serper):
    """Turned into a page, retired, set aside as a copy: none of those is a link left shut,
    though the last two keep Google's address. On the links of 12-22 they were 1,016 of the
    1,673 finds, so a count of addresses alone would warn on every night that works. One
    left over is counted, and is not a warning."""
    for n in range(12):
        add(engine, goto(n), f"Headline {n}", minutes=60 + n)
    add(engine, goto(20), STORY, minutes=60)
    add(engine, goto(21), STORY, minutes=61)
    serper({goto(n): f"https://news.test/{n % 10}" for n in (*range(1, 12), 20)})
    turn(engine)
    to_read(engine)
    assert sum(links.on_google(row.url) for row in rows(engine).values()) == 4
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


def test_the_script_counts_a_cached_page_as_one_that_can_be_read(backlog, serper):
    from tracker.config import cache_dir

    refusing(backlog.engine, "refuses.test")
    seen = utcnow() - dt.timedelta(days=30)
    for n in (1, 2):
        add(backlog.engine, goto(n), seen=seen + dt.timedelta(minutes=n))
    page = "https://refuses.test/nebius"
    cache_path(page, cache_dir("articles")).write_text("the article", encoding="utf-8")
    fake = serper({goto(1): page, goto(2): "https://free.test/nebius"})
    assert backlog.run(["--apply"]) == 0
    assert fake.calls == [[goto(1)]]


def test_the_script_needs_a_key(backlog, monkeypatch, capsys):
    from tracker.config import get_settings

    monkeypatch.delenv("TRACKER_SERPER_API_KEY")
    get_settings.cache_clear()
    assert backlog.run([]) == 2
    assert "no Serper key" in capsys.readouterr().err
