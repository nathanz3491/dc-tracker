"""Search results that are Google's redirect links, turned into the pages behind them.

A search result is an address to read, and many are not one. Since 2026-10-30 Google lets
only the top few links of a fresh results page be followed, so Serper hands the rest on as
`https://www.google.com/goto?url=...`, and some as `https://www.google.com/url?...`.
Google's robots.txt forbids the first, so the reader refuses every one; the second opens,
and what is read through it is filed under google.com, which hides the publisher from every
rule that goes by it. Neither says what page it leads to, nor that two lead to the same.

**It was mended once, and came back unnoticed.** Serper put real links back on 10-31, and a
one-off script recovered the two nights lost (`scripts/resolve_goto_links.py`). From
2026-11-18 its *news* results were redirects again, and those are what the news watch
reads: 70-86% of what it queued each night (1,409 of 1,673 on 12-22), about 6,200 headlines
never seen in any other form, and from 12-19 about 1,100 of each night's 1,350 reading
places.

**The cure is Serper's own resolver** (:data:`ENDPOINT`), which is free. A link is ready
there about 30 seconds *after* its search, so asking inside each search would stall the
night. The queue's links are asked about together instead, just before the queue is read
(:func:`resolve_queue`, called by `tracker ingest queue`), so that everything after it
judges the real page: publishers closed to us or refusing every read, addresses that are no
campus news, one copy of a story, the headline screen, the reading order.

**A link not turned into its page takes no reading place.** It is unreadable, whatever
Google's other pages do (`discover.unreadable_test`), so it is set aside at no cost with
:data:`UNRESOLVED`, and asked about again on the next nights while it is recent
(:data:`RECENT`).
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from collections import deque
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import urlsplit

import httpx
from sqlalchemy import ColumnElement, Engine, Row, and_, or_, select
from sqlalchemy.orm import Session

from tracker.config import Settings, get_settings
from tracker.db import session_scope
from tracker.models import IngestUrl, utcnow
from tracker.normalize import canonical_url, url_identity, url_variants
from tracker.vocab import PENDING_URL_STATUS

log = logging.getLogger(__name__)

#: Serper's resolver: `{"organic": [{"title": "", "link": <redirect>}, ...]}` in, the same
#: list with the real links out, and `retryAfter` in seconds when some are not ready yet.
#: It costs no search credit.
ENDPOINT: Final = "https://google.serper.dev/resolve"

#: Links sent in one call. It answers no more: of 40 sent 25 came back, of 25 all did
#: (2026-12-23, when 250 links took ten calls and nine seconds, every one of them turned).
#: The script that first did this sent 40, and 15 of each call were lost without a word.
PER_CALL: Final = 25

#: Seconds waited, in all, for links the resolver says are not ready. A link is ready about
#: 30 seconds after its search, and the night's last search ends as this starts, so this is
#: that wait three times over.
WAIT_S: Final = 90.0

#: Seconds the asking may take in all, waits included. A night's 500 or so headlines take
#: about twenty; a resolver answering slowly must not cost the night an hour of reading.
LIMIT_S: Final = 600.0

#: Calls that fail one after another before the rest are left for another night, and the
#: seconds between a failed call and the next.
GIVE_UP_AFTER: Final = 3
RETRY_S: Final = 5.0

#: How far back the nightly read looks for links to turn into pages: the night a link is
#: found and the two after it. One that has not resolved by then is not going to, and news
#: still being reported is found again under a new link. Older links are the backlog (some
#: 13,000 headlines on 2026-12-23), which `scripts/resolve_goto_links.py` takes on purpose
#: and not every night, because every page it brings back is a page to pay for reading.
RECENT: Final = dt.timedelta(days=3)

#: The `error` of a queued link nobody has turned into its page. A constant, not prose:
#: :func:`waiting` finds the link by it, to ask again on a later night.
UNRESOLVED: Final = (
    "discarded: a Google redirect link not turned into its page, which nothing here may open"
)

#: What the `error` of a retired link begins with, before the address it led to (and, for
#: the second, why).
RETIRED: Final = "a Google redirect link to a page the queue already holds: "
UNUSABLE: Final = "a Google redirect link to a page search never queues "

_GOOGLE: Final = "google.com"

#: Google's addresses that stand for another page.
_REDIRECT_PATHS: Final = ("/goto", "/url")


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def is_redirect(url: str) -> bool:
    """Whether an address is Google's redirect link rather than a page.

    `google.com/goto?url=...` and `google.com/url?...` only. Google's other pages are
    pages, and so is a story whose own query happens to carry such a link.
    """
    if f"{_GOOGLE}/" not in url:
        return False
    parts = urlsplit(url)
    return parts.path in _REDIRECT_PATHS and bool(parts.query) and _host(url) == _GOOGLE


def redirect_rows() -> ColumnElement[bool]:
    """:func:`is_redirect` as SQL, for a query over `ingest_url`: of its 93,000 addresses on
    2026-12-23, 35,000 were such links. An address is stored in lower case up to its path."""
    return or_(
        *(
            IngestUrl.url.like(f"{scheme}://{host}{path}?%")
            for scheme in ("https", "http")
            for host in (f"www.{_GOOGLE}", _GOOGLE)
            for path in _REDIRECT_PATHS
        )
    )


def waiting() -> ColumnElement[bool]:
    """The SQL test for a queued redirect link nothing has settled: never read, and neither
    turned into its page nor retired.

    Queued; or failed, which says something about the link and nothing about the page
    behind it; or discarded as unreadable, under this module's reason or, before it was
    written, as though google.com were a publisher. Not one set aside as another copy of a
    story, or by its headline: what it reports is in hand, or is not wanted.
    """
    from tracker.ingest.discover import (
        DISCARDED_REFUSING,
        DISCARDED_UNREADABLE,
        RETRYABLE_STATUSES,
    )

    return and_(
        redirect_rows(),
        or_(
            IngestUrl.status.in_((PENDING_URL_STATUS, *RETRYABLE_STATUSES)),
            and_(
                IngestUrl.status == "skipped",
                IngestUrl.error.in_((UNRESOLVED, DISCARDED_REFUSING, DISCARDED_UNREADABLE)),
            ),
        ),
    )


# --- Asking Serper what page a link leads to ------------------------------------------


def _is_page(answer: str) -> bool:
    """Whether the resolver's answer is a page: a web address, and not one still on
    google.com -- the same link unresolved, a results page, a check for robots."""
    if not answer.lower().startswith(("https://", "http://")):
        return False
    try:
        return _host(answer) not in ("", _GOOGLE)
    except ValueError:  # not an address at all: "https://[..."
        return False


def _seconds(value: Any) -> float:
    """`retryAfter` as seconds; 0 for none, or for anything that is not a number."""
    try:
        return max(0.0, float(value or 0))
    except (TypeError, ValueError):
        return 0.0


class Resolver:
    """Asks Serper's resolver what page each redirect link leads to.

    One per run, because three things are remembered from one list of links to the next: how
    long it has waited, how many links a call may hold, and why it stopped, if it did.

    **It never raises for a network failure or a refusal.** The links concerned stay
    unresolved, the log says why, and `stopped` holds the reason when nothing more will be
    asked. The key goes out in a header and into nothing this writes: what Serper says back
    is quoted with the key taken out.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        wait_s: float = WAIT_S,
        limit_s: float = LIMIT_S,
        progress: Callable[[int, int], None] | None = None,
    ) -> None:
        settings = settings or get_settings()
        #: Why nothing more is asked, once something has stopped it.
        self.stopped: str | None = None
        self._key = ""
        if settings.has_serper_key():
            self._key = settings.serper_api_key.get_secret_value()
        else:
            self.stopped = "no Serper key is configured"
        self._size = PER_CALL
        self._failures = 0
        self._wait_left = wait_s
        self._limit_s = limit_s
        self._deadline = time.monotonic() + limit_s
        #: Told (links settled, links asked about) after each call.
        self._progress = progress

    def pages(self, links: Iterable[str]) -> dict[str, str]:
        """{redirect link: the page it leads to}, for the links that could be turned.

        Asked in the order given, :data:`PER_CALL` at a time. When some of a call are not
        ready, the reply says in how many seconds they will be (`retryAfter`): those are
        asked again after that wait, once everything else has been, for as long as the
        run's allowance of waiting lasts (:data:`WAIT_S`). A link that comes back
        unresolved with no `retryAfter` is not asked again.
        """
        found: dict[str, str] = {}
        todo = deque(dict.fromkeys(links))
        asked = len(todo)
        later: list[str] = []
        ready_at = 0.0
        while self.stopped is None and (todo or later):
            if not todo:
                if not self._wait(ready_at - time.monotonic()):
                    log.info(
                        "%d redirect link(s) not ready yet: left for another night", len(later)
                    )
                    break
                todo, later = deque(later), []
            if time.monotonic() >= self._deadline:
                self._stop(f"the {self._limit_s:,.0f} seconds this may take are up")
                break
            batch = [todo.popleft() for _ in range(min(self._size, len(todo)))]
            reply = self._ask(batch)
            if reply is None:
                # Asked again after the others, and not at once: a rate limit or an outage
                # is not over a moment later.
                todo.extend(batch)
                if self.stopped is None:
                    self._wait(RETRY_S)
                continue
            answers, retry_after = reply
            if len(answers) != len(batch):
                self._ask_for_fewer(batch, len(answers), todo)
                continue
            for link, answer in zip(batch, answers, strict=True):
                if _is_page(answer):
                    found[link] = canonical_url(answer)
                elif retry_after:
                    later.append(link)
            if retry_after:
                ready_at = max(ready_at, time.monotonic() + retry_after)
            if self._progress is not None:
                self._progress(asked - len(todo) - len(later), asked)
        if asked:
            log.info("%d of %d redirect link(s) turned into their page", len(found), asked)
        return found

    def _ask_for_fewer(self, batch: list[str], answered: int, todo: deque[str]) -> None:
        """After a reply with answers missing, ask about the same links in smaller calls.

        An answer is told from the others only by its place, so once one is missing none
        can be trusted: paired up regardless, a story would be filed under another's
        headline. A link asked about alone and not answered is left unresolved.
        """
        log.warning("Serper's resolver answered %d of %d link(s)", answered, len(batch))
        if len(batch) > 1:
            self._size = len(batch) // 2
            todo.extendleft(reversed(batch))

    def _ask(self, links: Sequence[str]) -> tuple[list[str], float] | None:
        """One call: (what came back for each link, in the links' order; the seconds until
        the ones not ready are). None when it failed."""
        from tracker.ingest.search import SearchError, SerperProvider, _payload, _search_client

        body = {"organic": [{"title": "", "link": link} for link in links]}
        try:
            response = _search_client().post(ENDPOINT, headers={"X-API-KEY": self._key}, json=body)
        except httpx.HTTPError as exc:
            return self._failed(f"no answer ({type(exc).__name__})")
        said = response.text.replace(self._key, "<key>")[:200]
        if response.status_code in (401, 403) or SerperProvider._out_of_credit(response):
            # The key or the account, not this call: every later one would hear the same.
            return self._stop(f"Serper refused it (HTTP {response.status_code}: {said})")
        if response.status_code != 200:
            return self._failed(f"HTTP {response.status_code}: {said}")
        try:
            payload = _payload(response, "Serper's resolver")
        except SearchError:
            return self._failed(f"an answer that is not a JSON object: {said}")
        items = payload.get("organic")
        if not isinstance(items, list):
            return self._failed(f"an answer without links: {said}")
        self._failures = 0
        answers = [str(i.get("link") or "") if isinstance(i, dict) else "" for i in items]
        return answers, _seconds(payload.get("retryAfter"))

    def _failed(self, reason: str) -> None:
        """Note a failed call, whose answer is None, and stop at the
        :data:`GIVE_UP_AFTER`-th in a row."""
        self._failures += 1
        log.warning("Serper's resolver failed (%d in a row): %s", self._failures, reason)
        if self._failures >= GIVE_UP_AFTER:
            self._stop(f"{self._failures} calls in a row failed, the last with {reason}")

    def _stop(self, reason: str) -> None:
        self.stopped = reason
        log.warning("the redirect links not turned yet are left as they are: %s", reason)

    def _wait(self, seconds: float) -> bool:
        """Wait, if the run's allowance still covers it. Whether it did."""
        seconds = max(1.0, seconds)
        if seconds > self._wait_left:
            return False
        self._wait_left -= seconds
        time.sleep(seconds)
        return True


# --- The queue's links ------------------------------------------------------------------


@dataclass
class QueueLinks:
    """What became of the queue's redirect links, for the caller to report.

    Every link met is counted once: in `became`, `known`, `copies`, `unusable` or `left`.
    """

    met: int = 0
    #: Different headlines among them: one link of each is enough.
    headlines: int = 0
    #: Now the page itself, waiting to be read like any new find.
    became: int = 0
    #: Retired: the page is already in the queue, read or not.
    known: int = 0
    #: Set aside: another link to a headline whose page has just come in.
    copies: int = 0
    #: Retired: the page is one a fresh find's rules would have dropped (:func:`_unwanted`).
    unusable: int = 0
    #: Still a link: unreadable, so it takes no reading place, and asked about again while
    #: it is recent.
    left: int = 0
    #: Why the resolver stopped before every link was asked about.
    stopped: str | None = None


def resolve_queue(
    engine: Engine,
    *,
    settings: Settings | None = None,
    within: dt.timedelta | None = RECENT,
    now: dt.datetime | None = None,
    dry_run: bool = False,
    limit_s: float = LIMIT_S,
    progress: Callable[[int, int], None] | None = None,
) -> QueueLinks:
    """Turn the queue's redirect links into the pages they lead to. Returns what became of
    them. Without a Serper key it does nothing.

    Links first seen `within` this long (None for every one), the oldest asked about first,
    so that those found seconds ago have the longest to become ready. **One link of a
    headline is enough**: its next is asked about only when the one before led nowhere
    usable.

    A page the queue does not hold takes the place of its link: the row carries the page's
    address and is as new as any find, with the feed, headline and dates it was found
    under. A page it does hold retires the link, `skipped` with an error naming the page.
    The headline's other links follow it either way: retired too, or set aside as copies of
    the new page (`discover.SAME_STORY`), which gives them another turn if that page turns
    out unreadable. The page has to pass what a fresh find does (:func:`_unwanted`); the
    rest of what is asked of an address, the queue's preparation asks.

    **The database is not held while Serper is asked.** The links are read in one session,
    asked about in none, and the outcome written in one short transaction, which looks at
    each row again and leaves alone any that has moved since. `dry_run` rolls that back.
    """
    now = now or utcnow()
    with session_scope(engine, commit=False) as session:
        groups = _by_headline(_unsettled(session, None if within is None else now - within))
    report = QueueLinks(met=sum(map(len, groups)), headlines=len(groups))
    if not groups:
        return report

    resolver = Resolver(settings, limit_s=limit_s, progress=progress)
    excluded = _excluded_words()
    led: list[tuple[list[Row], str]] = []
    unusable: dict[int, str] = {}
    place = 0  # which link of its headline each group still open is asked about
    while groups and resolver.stopped is None:
        pages = resolver.pages(group[place].url for group in groups)
        still_open = []
        for group in groups:
            link = group[place]
            page = pages.get(link.url)
            why = _unwanted(page, link.feed, excluded) if page else None
            if page and why is None:
                led.append(([link, *(other for other in group if other is not link)], page))
                continue
            if page:
                unusable[link.id] = f"{UNUSABLE}({why}): {page}"
            if len(group) > place + 1:
                still_open.append(group)
        groups, place = still_open, place + 1
    report.stopped = resolver.stopped

    if led or unusable:
        with session_scope(engine, commit=not dry_run) as session:
            _settle(session, led, unusable, report, now=now)
    report.left = report.met - report.became - report.known - report.copies - report.unusable
    return report


def _unsettled(session: Session, since: dt.datetime | None) -> list[Row]:
    """What asking about a link needs to know of it, for every waiting link first seen
    since `since`. Columns, not rows: nothing is written from this session."""
    stmt = select(
        IngestUrl.id, IngestUrl.url, IngestUrl.title, IngestUrl.feed, IngestUrl.first_seen_at
    ).where(waiting())
    if since is not None:
        stmt = stmt.where(IngestUrl.first_seen_at >= since)
    return list(session.execute(stmt))


def _by_headline(links: Iterable[Row]) -> list[list[Row]]:
    """The links grouped by the headline they carry, the oldest first.

    A headline shorter than two sites have to share to be telling one story
    (`discover.SAME_STORY_WORDS_ACROSS_SITES`) is no evidence that two links lead to one
    page, so each of those stands alone. Within a group a link found for a campus comes
    first: its row keeps the label it was found under, and news of a campus past its date
    is read ahead of everything by that label (`discover.deciding`).
    """
    from tracker.ingest.discover import SAME_STORY_WORDS_ACROSS_SITES, _headline

    groups: dict[Any, list[Row]] = {}
    for link in links:
        words, _ = _headline(link.title)
        key = words if len(words) >= SAME_STORY_WORDS_ACROSS_SITES else link.id
        groups.setdefault(key, []).append(link)

    def first(link: Row) -> tuple:
        return not (link.feed or "").startswith("watch:#"), link.first_seen_at, link.id

    ordered = [sorted(group, key=first) for group in groups.values()]
    return sorted(ordered, key=lambda group: (group[0].first_seen_at, group[0].id))


def _excluded_words() -> tuple[str, ...]:
    """The discovery filter's exclusions; none when `seed/feeds.toml` cannot be read, which
    is `tracker discover`'s to report."""
    from tracker.ingest.discover import DiscoverError, load_config

    try:
        return load_config()[1].exclude
    except DiscoverError:
        return ()


def _unwanted(page: str, feed: str | None, excluded: tuple[str, ...]) -> str | None:
    """Why a fresh find at this address would never have been queued, or None.

    Two rules go by what a redirect link hid, and nothing after this applies them: the
    sites search never queues (`search.is_useful_host`), and a word the discovery filter
    excludes standing in the address (`/opinion/`, `/sponsored/`). The second not for a
    link found for a campus, as a result naming one is kept whatever its words
    (`watch.judge`).
    """
    from tracker.ingest.discover import first_term, normalize_haystack
    from tracker.ingest.search import is_useful_host

    if not is_useful_host(page):
        return "a site with no reporting of its own"
    if (feed or "").startswith("watch:#"):
        return None
    word = first_term(excluded, normalize_haystack(urlsplit(page).path))
    return f"its address says {word!r}" if word else None


def _settle(
    session: Session,
    led: list[tuple[list[Row], str]],
    unusable: dict[int, str],
    report: QueueLinks,
    *,
    now: dt.datetime,
) -> None:
    """Write what the resolver said, and count it in `report`.

    `led` holds each headline's links, the one that was turned first, with the page it led
    to; `unusable` the reason of each link that led to a page nobody wants, by id.
    """
    from tracker.ingest.discover import SAME_STORY

    rows = _still_waiting(session, {link.id for group, _ in led for link in group} | set(unusable))
    held = _held(session, (page for _, page in led))
    run_id = now.strftime("resolve-%Y%m%dT%H%M%S")

    def set_aside(row: IngestUrl, error: str) -> None:
        row.status, row.error, row.last_tried_at = "skipped", error[:1000], now

    for link_id, reason in unusable.items():
        row = rows.pop(link_id, None)
        if row is not None:
            set_aside(row, reason)
            report.unusable += 1
    for group, page in led:
        links = [rows[link.id] for link in group if link.id in rows]
        if not links:
            continue
        identity = url_identity(page)
        if identity in held:
            for row in links:
                set_aside(row, f"{RETIRED}{held[identity]}")
            report.known += len(links)
            continue
        held[identity] = page
        _become(links[0], page, run_id=run_id)
        for row in links[1:]:
            set_aside(row, f"{SAME_STORY}{page}")
        report.became += 1
        report.copies += len(links) - 1


def _become(row: IngestUrl, page: str, *, run_id: str) -> None:
    """Make a link's row the page it leads to: a new find, never tried, with the feed,
    headline and dates the link was found under."""
    row.url = page
    row.run_id = run_id
    row.status = PENDING_URL_STATUS
    row.attempts = row.failures = 0
    row.error = row.http_status = row.via = row.content_sha1 = None
    row.read_by = row.screened_by = None


def _still_waiting(session: Session, ids: Collection[int]) -> dict[int, IngestUrl]:
    """The rows of `ids` that are still waiting links, by id. Another command may have read
    or dropped one while Serper was asked."""
    wanted = sorted(ids)
    rows: dict[int, IngestUrl] = {}
    for start in range(0, len(wanted), 500):  # SQLite caps bound parameters
        stmt = select(IngestUrl).where(IngestUrl.id.in_(wanted[start : start + 500]), waiting())
        rows.update((row.id, row) for row in session.scalars(stmt))
    return rows


def _held(session: Session, pages: Iterable[str]) -> dict[str, str]:
    """{`url_identity`: the address stored} of each of `pages` the queue already holds,
    under any spelling of it, as `discover.queue_candidates` counts a page known."""
    spellings = list(dict.fromkeys(v for page in pages for v in url_variants(page)))
    held: dict[str, str] = {}
    for start in range(0, len(spellings), 500):  # SQLite caps bound parameters
        for url in session.scalars(
            select(IngestUrl.url).where(IngestUrl.url.in_(spellings[start : start + 500]))
        ):
            held.setdefault(url_identity(url), url)
    return held


__all__ = [
    "ENDPOINT",
    "LIMIT_S",
    "PER_CALL",
    "RECENT",
    "RETIRED",
    "UNRESOLVED",
    "UNUSABLE",
    "WAIT_S",
    "QueueLinks",
    "Resolver",
    "is_redirect",
    "redirect_rows",
    "resolve_queue",
    "waiting",
]
