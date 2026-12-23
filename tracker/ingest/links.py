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

**One link of a headline is enough, until its page is lost.** The same story is found again
under a new link every night it is news, so the others stand behind the first as copies of
its page. If that page cannot be read, the next of them has its turn (:func:`waiting`).

The headline search for the trade papers closed to us (`discover.search_news`) is the other
user of the :class:`Resolver`: it keeps a result by its publisher, which a link hides.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from collections import deque
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

import httpx
from sqlalchemy import ColumnElement, Engine, Row, and_, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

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

#: Links sent in one call. It answers no more: probed on 2026-12-23, 25 of 40 sent came back
#: and all of 25, and 250 links from the production queue took ten calls and nine seconds,
#: every one of them turned. The script that first did this sent 40, and 15 of each call
#: were lost without a word.
PER_CALL: Final = 25

#: Seconds waited, in all, for links the resolver says are not ready. A link is ready about
#: 30 seconds after its search, and the night's last search ends as this starts, so this is
#: that wait three times over.
WAIT_S: Final = 90.0

#: Seconds the asking may take in all, waits included. The 967 headlines of 2026-12-22 are 39
#: calls, about 35 seconds at the 0.9 a call took in the probe; a resolver answering slowly
#: must not cost the night an hour of reading.
LIMIT_S: Final = 600.0

#: Calls that fail one after another before the rest are left for another night, and the
#: seconds between a failed call and the next.
GIVE_UP_AFTER: Final = 3
RETRY_S: Final = 5.0

#: How far back the nightly read looks for links to turn into pages: the night a link is
#: found, or the page kept before it is lost, and the two after. One that has not resolved by
#: then is not going to, and news still being reported is found again under a new link. The
#: rest is backlog (20,589 links under 10,909 headlines on 2026-12-23, the last three days'
#: 1,413 included), which `scripts/resolve_goto_links.py` takes when it is told to and not
#: every night, because every page it brings back is a page to pay for reading.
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

#: Google's addresses that stand for another page, and that the resolver is asked about.
_REDIRECT_PATHS: Final = ("/goto", "/url")

#: Google's hosts on which a news result is somebody else's page, whatever its path.
_NEWS_HOSTS: Final = frozenset({_GOOGLE, f"news.{_GOOGLE}"})


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def on_google(url: str) -> bool:
    """Whether an address is still Google's, on google.com or news.google.com, and so not
    yet the page of whoever wrote the story. Wider than :func:`is_redirect`, which knows two
    forms: it is what notices a third."""
    try:
        return _host(url) in _NEWS_HOSTS
    except ValueError:  # not an address at all: "https://[..."
        return False


def is_redirect(url: str) -> bool:
    """Whether an address is Google's redirect link rather than a page.

    `google.com/goto?url=...` and `google.com/url?...` only. Google's other pages are
    pages, and so is a story whose own query happens to carry such a link.
    """
    if f"{_GOOGLE}/" not in url:
        return False
    parts = urlsplit(url)
    return parts.path in _REDIRECT_PATHS and bool(parts.query) and _host(url) == _GOOGLE


def redirect_rows(row: Any = IngestUrl) -> ColumnElement[bool]:
    """:func:`is_redirect` as SQL, for a query over `ingest_url` (`row`, or an alias of it):
    of its 93,353 addresses on 2026-12-23, 38,515 were such links. An address is stored in
    lower case up to its path."""
    return or_(
        *(
            row.url.like(f"{scheme}://{host}{path}?%")
            for scheme in ("https", "http")
            for host in (f"www.{_GOOGLE}", _GOOGLE)
            for path in _REDIRECT_PATHS
        )
    )


def in_hand(row: Any = IngestUrl) -> ColumnElement[bool]:
    """The SQL test for a row of the queue that settles its story, so that no other copy of
    it is wanted.

    It was read. Or it still can be: a page that is queued, or was itself set aside as a
    copy, which goes back in the queue if the copy kept for it is lost
    (`discover.drop_same_story`). Or it was set aside for what its headline or its text says
    (`headlines`, `pagescore`), which the other copies say too. Not a page that failed, came
    back thin or is on a publisher that
    refuses us; and not a redirect link, which nothing here may open, queued or not.
    """
    from tracker.ingest import pagescore
    from tracker.ingest.discover import SAME_STORY
    from tracker.ingest.headlines import ASIDE

    aside = row.status == "skipped"
    return or_(
        row.status.in_(("ok", "no_project")),
        and_(aside, or_(row.error.startswith(ASIDE), row.error.startswith(pagescore.ASIDE))),
        and_(
            or_(row.status == PENDING_URL_STATUS, and_(aside, row.error.startswith(SAME_STORY))),
            ~redirect_rows(row),
        ),
    )


def _copy_kept(test: Callable[[Any], ColumnElement[bool]]) -> ColumnElement[bool]:
    """The SQL test for a row set aside as a copy (`discover.SAME_STORY`) whose kept copy is
    in the table and passes `test`."""
    from tracker.ingest.discover import SAME_STORY

    kept = aliased(IngestUrl)
    address = func.substr(IngestUrl.error, len(SAME_STORY) + 1)
    return and_(
        IngestUrl.error.startswith(SAME_STORY),
        exists(select(kept.id).where(kept.url == address, test(kept))),
    )


def waiting() -> ColumnElement[bool]:
    """The SQL test for a redirect link nothing has settled: never read, neither turned into
    its page nor retired, and its story not in hand.

    Queued; or failed, which says something about the link and nothing about the page
    behind it; or discarded as unreadable, under this module's reason or, before it was
    written, as though google.com were a publisher. **Or set aside as a copy of one that
    does not have the story after all** (:func:`in_hand`): a page that could not be read, or
    another link. That is asked of the kept copy each time, and written nowhere, so a copy
    has its turn the first night after its page is lost, and keeps its place when the page is
    read on a second try. Not one set aside by its headline: what it reports is not wanted.
    """
    from tracker.ingest.discover import (
        DISCARDED_REFUSING,
        DISCARDED_UNREADABLE,
        RETRYABLE_STATUSES,
        SAME_STORY,
    )

    return and_(
        redirect_rows(),
        or_(
            IngestUrl.status.in_((PENDING_URL_STATUS, *RETRYABLE_STATUSES)),
            and_(
                IngestUrl.status == "skipped",
                or_(
                    IngestUrl.error.in_((UNRESOLVED, DISCARDED_REFUSING, DISCARDED_UNREADABLE)),
                    and_(IngestUrl.error.startswith(SAME_STORY), ~_copy_kept(in_hand)),
                ),
            ),
        ),
    )


def _due(since: dt.datetime) -> ColumnElement[bool]:
    """The SQL test for which of the :func:`waiting` links are recent: first seen since
    `since`, or set aside for a page that was lost since then, however old the link.

    A page can wait days for its reading place, and the links behind it are then older than
    any find: going by their own age, the second link of a story whose first was paywalled
    was never asked about.

    **Only behind a page.** A link set aside behind another link, as the queue did before
    links were turned into pages, was never kept for anything that could be read, and goes by
    its own age. On 2026-12-23 there were 7,690 of them over three days old, under 3,484
    headlines: however old, they would all have come back on the first night, with more than
    two nights' reading in pages to pay for.
    """

    def lost_since(kept: Any) -> ColumnElement[bool]:
        return and_(kept.last_tried_at >= since, ~redirect_rows(kept))

    return or_(IngestUrl.first_seen_at >= since, _copy_kept(lost_since))


# --- Asking Serper what page a link leads to ------------------------------------------


def _is_page(answer: str) -> bool:
    """Whether the resolver's answer is a page: a web address, and not one still on
    Google -- the same link unresolved, a results page, a check for robots."""
    if not answer.lower().startswith(("https://", "http://")) or on_google(answer):
        return False
    try:
        return bool(_host(answer))
    except ValueError:
        return False


def _seconds(value: Any) -> float:
    """`retryAfter` as seconds; 0 for none, or for anything that is not a number."""
    try:
        return max(0.0, float(value or 0))
    except (TypeError, ValueError):
        return 0.0


class Resolver:
    """Asks Serper's resolver what page each redirect link leads to.

    One per run, because these are remembered from one list of links to the next: how long
    it has waited, how many links a call may hold, how many links it could not turn, and why
    it stopped, if it did.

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
        #: Links it was given and could not turn into a page, asked about or not.
        self.unturned = 0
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

        **A reply with answers missing is not matched up.** An answer is told from the
        others only by its place, so with one missing none can be trusted: paired up
        regardless, a story would be filed under another's headline. When the reply names a
        wait, what it left out may only be what was not ready, and the same links are asked
        about after it. Else they are asked about in halves, each half that comes back short
        in halves again, and a link asked about alone and not answered is left unresolved.

        **Only that call is split**, and the ones after it are whole again, so one link left
        out costs ten more calls at most, however long the list. When every later call kept
        the smaller size, one such link made 667 calls of the 39 that the 967 headlines of
        2026-12-22 need, and the ten minutes ran out with 303 not asked about. The size is
        lowered for the rest of the run only when the smaller calls show that the reply had
        stopped at a limit and left out no link in particular: those that fit under it were
        answered whole, and those that do not stopped at the same number.
        """
        found: dict[str, str] = {}
        todo = deque(dict.fromkeys(links))
        asked = len(todo)
        later: list[str] = []
        ready_at = 0.0
        halves: list[int] = []  # sizes of the calls still to make of a split one, next one last
        limit = 0  # where the split call's reply stopped, while that may be a limit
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
            part = bool(halves)
            size = halves.pop() if part else self._size
            batch = [todo.popleft() for _ in range(min(size, len(todo)))]
            reply = self._ask(batch, part=part)
            if part and (reply is None or len(reply[0]) != min(len(batch), limit)):
                limit = 0  # not what a limit of that many would have answered
            if reply is None:
                # Asked again after the others, and not at once: a rate limit or an outage
                # is not over a moment later.
                todo.extend(batch)
                if self.stopped is None:
                    self._wait(RETRY_S)
                continue
            answers, wait = reply
            if wait:
                ready_at = max(ready_at, time.monotonic() + wait)
            if len(answers) != len(batch):
                log.warning("Serper's resolver answered %d of %d link(s)", len(answers), len(batch))
                if wait:
                    later += batch
                elif len(batch) > 1:
                    limit = limit if part else len(answers)
                    todo.extendleft(reversed(batch))
                    halves += [len(batch) - len(batch) // 2, len(batch) // 2]
                continue
            for link, answer in zip(batch, answers, strict=True):
                if _is_page(answer):
                    found[link] = canonical_url(answer)
                elif wait:
                    later.append(link)
            if part and limit and not halves:
                self._size = limit
            if self._progress is not None:
                self._progress(asked - len(todo) - len(later), asked)
        if asked:
            log.info("%d of %d redirect link(s) turned into their page", len(found), asked)
        self.unturned += asked - len(found)
        return found

    def _ask(self, links: Sequence[str], *, part: bool) -> tuple[list[str], float] | None:
        """One call: (what came back for each link, in the links' order; the seconds until
        the ones not ready are, 0 when none is named or the run has no time left for it).
        None when it failed.

        A reply with no link in it, or more than were asked about, is a failed call: an
        endpoint answering every call like that would otherwise be asked about each link of
        the night alone. An empty one is about the links, and not the endpoint, when it
        names a wait, or the call holds one link or is `part` of one that was split.
        """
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
        wait = _seconds(payload.get("retryAfter"))
        if wait and not self._can_wait(wait):
            log.info("no time left to wait %.0f s for the redirect links not ready yet", wait)
            wait = 0.0
        items = payload.get("organic")
        if not isinstance(items, list) or not (items or wait or part or len(links) == 1):
            return self._failed(f"an answer without links: {said}")
        if len(items) > len(links):
            return self._failed(f"{len(items)} answers for {len(links)} link(s): {said}")
        self._failures = 0
        return [str(i.get("link") or "") if isinstance(i, dict) else "" for i in items], wait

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

    def _can_wait(self, seconds: float) -> bool:
        """Whether the run's allowance still covers a wait."""
        return max(1.0, seconds) <= self._wait_left

    def _wait(self, seconds: float) -> bool:
        """Wait, if the run's allowance still covers it. Whether it did."""
        if not self._can_wait(seconds):
            return False
        seconds = max(1.0, seconds)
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
    #: Set aside: another link to a headline whose page is one of those.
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
    cache_dir: Path | None = None,
    dry_run: bool = False,
    limit_s: float = LIMIT_S,
    progress: Callable[[int, int], None] | None = None,
) -> QueueLinks:
    """Turn the queue's redirect links into the pages they lead to. Returns what became of
    them. Without a Serper key it does nothing.

    Links first seen `within` this long, or given another turn since (:func:`_due`; None for
    every one), the oldest asked about first, so that those found seconds ago have the
    longest to become ready.

    A page the queue does not hold takes the place of its link: the row carries the page's
    address and is as new as any find, with the feed, headline and dates it was found
    under. A page it does hold retires the link, `skipped` with an error naming the page.
    The page has to pass what a fresh find does (:func:`_unwanted`); the rest of what is
    asked of an address, the queue's preparation asks.

    **One link of a headline is enough once its page was read or still can be**
    (:func:`in_hand`). The headline's other links are then set aside as copies of that page
    (`discover.SAME_STORY`), and have another turn if it turns out unreadable. A page that
    failed, came back thin, or is on a publisher closed to us or refusing every read, with
    nothing in `cache_dir`, settles only the link that led to it, and the headline's next
    link is asked about: a paywall on the first site is no reason to lose the story. While
    links were real, 2026-11-01 to 11-17, the watch found 99 headlines on two sites or more
    whose first page could not be read, and 49 of them were read from another.

    **The database is not held while Serper is asked.** The links are read in one session,
    asked about in none, and the outcome written in one short transaction, which looks at
    each row again and leaves alone any that has moved since. `dry_run` rolls that back.
    """
    from tracker.ingest import screen
    from tracker.ingest.discover import unreadable_now

    now = now or utcnow()
    with session_scope(engine, commit=False) as session:
        groups = _by_headline(_unsettled(session, None if within is None else now - within))
        if not groups:
            return QueueLinks()
        unreadable, _ = unreadable_now(session, cache_dir)
    report = QueueLinks(met=sum(map(len, groups)), headlines=len(groups))

    def settles(page: str, held: dict[str, Row]) -> bool:
        """Whether its headline needs no other page: this one was read, or tonight's read
        can have it."""
        row = held.get(url_identity(page))
        if row is not None and row.status != PENDING_URL_STATUS:
            return bool(row.in_hand)
        address = row.url if row is not None else page
        return not unreadable(address) and screen.not_news(address) is None

    resolver = Resolver(settings, limit_s=limit_s, progress=progress)
    excluded = _excluded_words()
    led: list[tuple[list[Row], str]] = []
    unusable: dict[int, str] = {}
    place = 0  # which link of its headline each group still open is asked about
    while groups and resolver.stopped is None:
        pages = resolver.pages(group[place].url for group in groups)
        with session_scope(engine, commit=False) as session:
            held = _held(session, pages.values())
        still_open = []
        for group in groups:
            link = group[place]
            page = pages.get(link.url)
            why = _unwanted(page, link.feed, excluded) if page else None
            if page and why:
                unusable[link.id] = f"{UNUSABLE}({why}): {page}"
            elif page and settles(page, held):
                led.append(([link, *(other for other in group if other is not link)], page))
                continue
            elif page:
                led.append(([link], page))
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
    """What asking about a link needs to know of it, for every waiting link that is due
    (:func:`_due`). Columns, not rows: nothing is written from this session."""
    stmt = select(
        IngestUrl.id, IngestUrl.url, IngestUrl.title, IngestUrl.feed, IngestUrl.first_seen_at
    ).where(waiting())
    if since is not None:
        stmt = stmt.where(_due(since))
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

    `led` holds each page with the links it settles, the one that led to it first, in the
    order they were asked about; `unusable` the reason of each link that led to a page
    nobody wants, by id. A link settled by an earlier entry is not settled again by the one
    its headline ended on.
    """
    from tracker.ingest.discover import SAME_STORY

    rows = _still_waiting(session, {link.id for group, _ in led for link in group} | set(unusable))
    held = {key: row.url for key, row in _held(session, (page for _, page in led)).items()}
    run_id = now.strftime("resolve-%Y%m%dT%H%M%S")

    def set_aside(row: IngestUrl, error: str) -> None:
        row.status, row.error, row.last_tried_at = "skipped", error[:1000], now

    for link_id, reason in unusable.items():
        row = rows.pop(link_id, None)
        if row is not None:
            set_aside(row, reason)
            report.unusable += 1
    for group, page in led:
        links = [rows.pop(link.id) for link in group if link.id in rows]
        if not links:
            continue
        first, *others = links
        identity = url_identity(page)
        if identity in held:
            set_aside(first, f"{RETIRED}{held[identity]}")
            report.known += 1
        else:
            held[identity] = page
            _become(first, page, run_id=run_id)
            report.became += 1
        for row in others:
            set_aside(row, f"{SAME_STORY}{held[identity]}")
        report.copies += len(others)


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


def _held(session: Session, pages: Iterable[str]) -> dict[str, Row]:
    """{`url_identity`: its address, status and whether it is :func:`in_hand`} of each of
    `pages` the queue already holds, under any spelling of it, as
    `discover.queue_candidates` counts a page known. Of two spellings, one in hand."""
    spellings = list(dict.fromkeys(v for page in pages for v in url_variants(page)))
    held: dict[str, Row] = {}
    for start in range(0, len(spellings), 500):  # SQLite caps bound parameters
        stmt = select(IngestUrl.url, IngestUrl.status, in_hand().label("in_hand")).where(
            IngestUrl.url.in_(spellings[start : start + 500])
        )
        for row in session.execute(stmt):
            identity = url_identity(row.url)
            if identity not in held or (row.in_hand and not held[identity].in_hand):
                held[identity] = row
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
    "in_hand",
    "is_redirect",
    "on_google",
    "redirect_rows",
    "resolve_queue",
    "waiting",
]
