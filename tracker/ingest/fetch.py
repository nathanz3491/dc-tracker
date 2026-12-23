"""Fetching article text, behind a protocol with two implementations.

**httpx is the default and Crawl4AI is the escalation**, which is the reverse of
the PRD's framing. The reasons:

* The definition-of-done articles (a Microsoft release, a trade-press piece) are
  ordinary server-rendered pages. A headless Chromium adds seconds per page and
  hundreds of megabytes of install to fetch HTML that `httpx` already gets.
* Crawl4AI hard-pins a third-party fork of litellm. Keeping it out of the default
  path keeps that out of the dependency graph for everyone who does not need it.
* It is still genuinely useful where it earns its weight: JS-rendered shells. So
  a browser stays, as the top rung of an escalation ladder reached only when the
  cheaper fetchers come back with a 403 or a suspiciously empty body.

**The browser is now plain Playwright** (the `[browser]` extra, Chrome's headless
shell), with Crawl4AI kept only where it is the one installed. Crawl4AI 0.9 pulls
Patchright — a Playwright fork built to hide automation — alongside Playwright
itself, and a disguised browser is the one thing this project will not run: see
`PlaywrightFetcher` for the line and how `robots.txt` enforces it.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import lru_cache
from html import unescape
from pathlib import Path
from typing import Final, Protocol
from urllib.parse import urlsplit

import httpx

from tracker import robots
from tracker.config import Settings, get_settings
from tracker.models import utcnow

log = logging.getLogger(__name__)

#: Below this many characters of extracted text, assume we got a JS shell or a
#: consent wall rather than an article, and escalate to a real browser.
MIN_USEFUL_CHARS = 400

RETRYABLE_STATUS = frozenset({408, 425, 500, 502, 503, 504})
#: Statuses no amount of retrying will fix, but a browser sometimes will.
BROWSER_WORTHY_STATUS = frozenset({403, 503})
HARD_FAIL_STATUS = frozenset({401, 402, 404, 410, 451})

#: "Too many requests": the site is limiting how often we ask, so the page is left
#: for a later night -- `fetch_error`, which the automatic retries take up -- rather
#: than asked again now or handed up the ladder. The 429s on record came on a site's
#: first request of the night (Lee Enterprises' BLOX papers among them: madison.com,
#: richmond.com, azdailysun.com, fredericknewspost.com), and climbing almost never
#: got past one: of 116 pages the nightly log shows climbing on a 429, the
#: browser-like client read one (tdtnews.com, 2026-10-08), and 261 pages in the queue
#: ended on a 429 after every rung had been tried, while several of the same papers'
#: pages read on a later night with the plain client. A browser is not a different
#: answer to a rate limit, and each rung was one more request to a site that had
#: asked for fewer.
RATE_LIMITED_STATUS = frozenset({429})

#: "Refused": straight to the last rung, past the browser-like client and the browser
#: (`reads_refused`). They are more clients of ours at the same address, and a site that
#: refuses the plain one now refuses them too. Of the 6,032 pages the nightly log shows
#: answered 403 from November to 2026-12-23, the first is on record as having read 24 and
#: the second 15, at seconds a page and two more requests to a site that had said no;
#: DeepSeek's fetch read 1,872, all of them since its account had a balance on 12-05.
#: The two keep the rest of their work: a 503, and a page that comes back as a shell, of
#: which the browser read 198 in 506.
REFUSED_STATUS = frozenset({403})


class MissingDependency(RuntimeError):
    """An optional extra is needed. Message names the exact install command."""


@dataclass(frozen=True)
class FetchResult:
    url: str
    ok: bool
    markdown: str = ""
    status: int | None = None
    error: str | None = None
    fetched_at: datetime | None = None
    via: str = "httpx"
    attempts: int = 1
    #: When the publisher says it published this, read out of the page's own
    #: metadata by :func:`published_date`. None when the page states none —
    #: never a guess, because this feeds a merge tiebreak.
    published_at: datetime | None = None

    @property
    def sha1(self) -> str:
        return hashlib.sha1(self.markdown.encode("utf-8"), usedforsecurity=False).hexdigest()

    @property
    def looks_thin(self) -> bool:
        return len(self.markdown.strip()) < MIN_USEFUL_CHARS


class Fetcher(Protocol):
    async def fetch(self, url: str) -> FetchResult: ...


def refused(url: str) -> FetchResult:
    """The result of a fetch `robots.txt` did not permit: no request was made."""
    return FetchResult(
        url, False, error=robots.refusal(url), fetched_at=utcnow(), via=robots.VIA, attempts=0
    )


async def permitted(url: str, settings: Settings, get: robots.AsyncGetter) -> bool:
    """Whether this project may fetch `url`, asking the site's `robots.txt` through `get`."""
    if not settings.respect_robots:
        return True
    return await robots.allowed_async(url, settings.user_agent_for(url), get)


# --- Publication date -------------------------------------------------------
#
# Read here, in the fetcher, because it is the only place the raw HTML exists.
# `html_to_text` strips every tag a few lines later and the article cache stores
# its output, so by the time anything downstream sees the page the metadata is
# gone: measured across 585 cached articles, zero contain `datePublished`,
# `article:published_time`, `<time` or a JSON-LD block.
#
# What it buys: `upsert` ranks competing claims on `(confirmed, weight, recency)`
# and `recency` falls back to `fetched_at` — crawl order — whenever a date is
# missing, which it is for 88% of citations. Hyperion (#10) holds Meta's
# superseded $10B for exactly that reason: two `government_doc` pages from the
# SAME publisher (opportunitylouisiana.gov), both quote-backed, so no authority
# rule can separate them. $50B was published 2026-07-13 and $10B on 2024-12-04,
# but $10B was crawled eighteen hours later and won.
#
# Sampled on ten live Hyperion URLs: 7 carry a machine-readable date (5 JSON-LD,
# 2 `<time>`).

#: Earliest date treated as real. A `<time>` element or a stray meta tag often
#: carries a template default or a copyright year; nothing in this dataset was
#: published before the modern data centre industry existed, so anything below
#: this is evidence the selector matched furniture rather than a byline.
_PLAUSIBLE_FROM: Final = datetime(2000, 1, 1)

#: How far ahead of now a date may sit and still be believed. Not zero: a
#: publisher in UTC+13 legitimately stamps "tomorrow" by our clock, and some
#: newsrooms post-date a release by a day. Beyond that it is a scheduled-content
#: placeholder, not a publication date.
_PLAUSIBLE_AHEAD_DAYS: Final = 2

#: JSON-LD. Matched with a regex rather than parsed, for the same reason
#: `html_to_text` is a regex pass: the blocks are frequently invalid JSON, are
#: often nested inside an `@graph`, and there is nothing to gain from a parser
#: that refuses the whole document over a trailing comma.
#: Case-insensitive on the key: schema.org says `datePublished`, and real pages
#: emit `datepublished` and `DatePublished` too.
_LD_DATE = re.compile(r'"datepublished"\s*:\s*"([^"]{4,40})"', re.IGNORECASE)

#: OpenGraph and friends, in both attribute orders — `content` may precede or
#: follow the name, and real pages do both.
_META_NAMES = r"(?:article:published_time|og:published_time|publish[-_]date|pubdate|date)"
_META_DATE = (
    re.compile(
        rf'<meta[^>]+(?:property|name)\s*=\s*["\']{_META_NAMES}["\'][^>]*?'
        rf'content\s*=\s*["\']([^"\']{{4,40}})["\']',
        re.IGNORECASE,
    ),
    re.compile(
        rf'<meta[^>]+content\s*=\s*["\']([^"\']{{4,40}})["\'][^>]*?'
        rf'(?:property|name)\s*=\s*["\']{_META_NAMES}["\']',
        re.IGNORECASE,
    ),
)

#: A date in the URL path: `/2026/07/13/slug` or `/20260713-slug`. Anchored on a
#: separator at both ends so a bare run of digits — an article id, a product
#: number — cannot be read as a date.
_URL_DATE = (
    re.compile(r"/(20[12]\d)/(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01])(?=[/\-_]|$)"),
    re.compile(r"/(20[12]\d)-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?=[/\-_]|$)"),
    re.compile(r"/(20[12]\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?=[/\-_]|$)"),
)

#: A `<time datetime="...">` element. Last rung: the tag marks *a* date, not
#: necessarily the publication date — it is also used for event dates and comment
#: timestamps — so it only answers when nothing more explicit did.
_TIME_DATE = re.compile(r'<time[^>]+datetime\s*=\s*["\']([^"\']{4,40})["\']', re.IGNORECASE)


def parse_timestamp(raw: str) -> datetime | None:
    """A date from a feed or a page, as naive UTC, or None.

    Naive UTC with `microsecond=0`, matching `models.utcnow` and every other
    timestamp in the schema — mixing aware and naive values gives SQLite a
    silently unorderable column, and this one is sorted on.

    Handles RFC 2822 (RSS), ISO 8601 (Atom, JSON-LD, OpenGraph) and a bare
    `YYYY-MM-DD`. `discover._parse_date` delegates here so a feed date and a page
    date cannot end up in two different conventions in the same column.
    """
    raw = (raw or "").strip()
    if not raw:
        return None
    parsed: datetime | None = None
    # RFC 2822 first only when it looks like it: `parsedate_to_datetime` accepts
    # some ISO strings and mangles them.
    if "," in raw or raw.endswith(("GMT", "UTC")):
        try:
            parsed = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            parsed = None
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = parsedate_to_datetime(raw)
            except (TypeError, ValueError):
                return None
    if parsed is None:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed.replace(microsecond=0)


def date_from_url(url: str) -> datetime | None:
    """A publication date embedded in the URL path, or None.

    `…/2026/07/13/slug` and `…/20260713-slug`. Free, offline, and deterministic,
    which is why it is worth having even though it only reaches part of the corpus:
    measured over the live database it dates 175 citations that nothing else does,
    taking coverage from 11.8% to 18.2%.

    A dated path is a publisher's own filing convention, not an inference — CMSes
    put it there — so this is not the guess the module docstring rules out. It is
    still the *weakest* rung, because a URL can be re-slugged; it answers only when
    the page's own metadata did not.
    """
    for pattern in _URL_DATE:
        match = pattern.search(urlsplit(url or "").path)
        if match is None:
            continue
        year, month, day = match.groups()
        try:
            return datetime(int(year), int(month), int(day))
        except ValueError:
            continue  # 2026/02/31 — a slug that only looks like a date
    return None


def published_date(html: str, url: str | None = None) -> datetime | None:
    """The publication date the page states, or None.

    Cheapest and most explicit rung first, matching the escalation ladder the
    fetchers themselves use, and falling back to the URL path last. **Returns None
    rather than guessing.** A fabricated timestamp here is worse than no timestamp:
    `upsert._published_at` already refuses to invent one on the same grounds,
    because a wrong date does not degrade the merge tiebreak, it inverts it.
    """
    if not html:
        return date_from_url(url) if url else None
    ceiling = utcnow() + timedelta(days=_PLAUSIBLE_AHEAD_DAYS)

    candidates = (
        (_LD_DATE.search(html), "json-ld"),
        *((pattern.search(html), "meta") for pattern in _META_DATE),
        (_TIME_DATE.search(html), "time"),
    )
    for match, where in candidates:
        if match is None:
            continue
        when = parse_timestamp(unescape(match.group(1)))
        if when is None:
            continue
        if not (_PLAUSIBLE_FROM <= when <= ceiling):
            # Worth a line: a page whose only date is out of range is usually a
            # template default, and silently returning None makes that look like
            # a page that carries no date at all.
            log.debug("ignoring implausible %s date %s", where, when)
            continue
        return when
    return date_from_url(url) if url else None


# --- A file is not a page ----------------------------------------------------------
#
# The plain clients decode whatever comes back as text. For a PDF that is the file's
# compressed streams: 107,617 characters for one Nevada tax-abatement PDF, which the
# prose check counted as 51,678 characters of English, so the crawl sent it to the
# model. Of 384 PDFs read since August none produced a citation, and 352 were model
# calls on that. A file is now a failed fetch that says what it was, before any text
# is made of it, and no rung is asked to do better. The queue sets PDFs aside before
# reading (`screen.file_kind`); this is for the ones that reach a fetch another way,
# by a search result, a harvest or an address that does not end in ".pdf".

#: Content types that are files, not pages.
_FILE_TYPES: Final = re.compile(
    r"^(?:application/(?:pdf|zip|x-zip|msword|vnd\.ms-|vnd\.openxmlformats|x-7z|x-rar|gzip)"
    r"|image/|video/|audio/|font/)",
    re.I,
)


def file_type(content_type: str | None, head: bytes) -> str | None:
    """What a response is when it is a file rather than a page, or None. `head` is the
    body's first bytes: a PDF is often served as `application/octet-stream`."""
    kind = (content_type or "").split(";", 1)[0].strip().lower()
    if head.startswith(b"%PDF-") or kind == "application/pdf":
        return "a PDF"
    return f"a file ({kind})" if _FILE_TYPES.match(kind) else None


def _a_file(url: str, status: int, kind: str, via: str) -> FetchResult:
    """The result for a file: a failure, and not one a stronger client could improve."""
    return FetchResult(
        url,
        False,
        status=status,
        error=f"{kind}, not a web page: no text is taken from one",
        fetched_at=utcnow(),
        via=via,
    )


# --- HTML -> text -----------------------------------------------------------

_DROP_TAGS = re.compile(
    r"<(script|style|noscript|nav|footer|aside|form|svg|iframe|template)\b.*?</\1>",
    re.DOTALL | re.IGNORECASE,
)
_COMMENTS = re.compile(r"<!--.*?-->", re.DOTALL)
_BLOCK_END = re.compile(
    r"</(p|div|section|article|h[1-6]|li|tr|blockquote|figcaption)\s*>", re.IGNORECASE
)
_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")
_BLANKS = re.compile(r"\n{3,}")


def html_to_text(html: str) -> str:
    """Reduce HTML to readable text, preserving paragraph breaks.

    Deliberately a small regex pass rather than a parser dependency. Its only job
    is to give the model prose to quote from; the evidence gate later checks each
    quote against this same text, so both sides see identical input.

    **Entities are decoded with `html.unescape`, not a hand-written table.** The
    table this replaces held nine *named* entities and no numeric ones, and the
    docstring justified that by saying both sides of the gate see the same text so
    markup precision cannot affect correctness. That reasoning holds for matching a
    quote and fails for reading a value out of one: `crawl._stated_in` re-parses
    quantities from the quote with `_MONEY_EXPR` and `norm_money_detail`, and those
    patterns require the unit to sit next to its number.

    Measured on SEC filings, where `&#160;` appears 17,469 times across 39
    documents and routinely separates a figure from its unit:

        "$ 13.5 &#160;billion"  ->  $13              (a 10^9 error)
        "393 &#160;MW"          ->  no match at all, the value silently lost

    News HTML mostly emits `&nbsp;`, which the old table did cover, so this stayed
    invisible until a numeric-entity-heavy source arrived. The `\\xa0` that
    unescaping produces is folded to a space by the whitespace pass below.
    """
    text = _COMMENTS.sub("", html)
    text = _DROP_TAGS.sub(" ", text)
    text = _BR.sub("\n", text)
    text = _BLOCK_END.sub("\n\n", text)
    text = _TAG.sub(" ", text)
    text = unescape(text)
    lines = [re.sub(r"[ \t ]+", " ", line).strip() for line in text.splitlines()]
    return _BLANKS.sub("\n\n", "\n".join(lines)).strip()


# --- Implementations --------------------------------------------------------


class _LentPool(httpx.AsyncBaseTransport):
    """The run's connection pool, lent to one short-lived client per request.

    A client closes its transport when it closes, so handing it the pool directly
    would have the first request shut it for the rest of the run. The borrower's
    `aclose` is therefore a no-op, and `HttpxFetcher.__aexit__` closes the pool.
    """

    def __init__(self, pool: httpx.AsyncBaseTransport) -> None:
        self._pool = pool

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._pool.handle_async_request(request)

    async def aclose(self) -> None:
        """The run closes the pool, not the request that borrowed it."""


def _run_pool() -> httpx.AsyncHTTPTransport:
    """The connection pool a run's requests share, going the way httpx's own default
    would: through the machine's proxy when it names one.

    httpx looks the proxy up only for a client it builds the transport for; handed a
    transport of its own, it connects directly. So from the day the run's pool was
    shared, every article request on the production host -- whose DNS is poisoned and
    whose proxy is named only in its macOS settings -- went around the proxy: on
    2026-10-19 robots.txt "could not be read" for Reuters, the BBC, Business Wire and
    MassLive, each in ten seconds or none, while the same requests through the
    proxy answered in a fifth of a second.
    """
    proxies = machine_proxies()
    proxy = proxies.get("https") or proxies.get("http")
    return httpx.AsyncHTTPTransport(proxy=proxy) if proxy else httpx.AsyncHTTPTransport()


class HttpxFetcher:
    """Plain HTTP. The default: fast, free, no browser.

    **Entered as a context manager it keeps one connection pool for the run**, and
    `fetch_all` enters the one it creates. Each request used to open its own client
    and with it its own pool — a new connection and TLS handshake per page, on a
    queue where 115 of the first 200 URLs are one host. What is shared is the pool
    and nothing else: every request still gets a client of its own, and so a cookie
    jar of its own. That keeps a page fetched exactly as before — a cookie wall's
    "set this on the redirect, then come back" still works within one request, and
    no cookie one article set rides along to the next — which is why the pool is
    shared rather than a single client. Used without entering, `fetch` builds its
    own pool per call, as it always did; the one-off callers (`agent`, `backfill`)
    do that.

    `transport` stands in for the pool, for tests that serve pages without a network.
    """

    def __init__(
        self, settings: Settings | None = None, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.settings = settings or get_settings()
        self._transport = transport
        self._pool: httpx.AsyncBaseTransport | None = None

    def _client(self) -> httpx.AsyncClient:
        """A client for one request, on the run's pool when there is one."""
        pool = self._pool if self._pool is not None else self._transport
        return httpx.AsyncClient(
            timeout=httpx.Timeout(self.settings.fetch_timeout_s, connect=10.0),
            follow_redirects=True,
            headers={
                "User-Agent": self.settings.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
            transport=_LentPool(pool) if self._pool is not None else pool,
        )

    async def __aenter__(self) -> HttpxFetcher:
        self._pool = self._transport or _run_pool()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None

    async def _get(self, url: str) -> tuple[int | None, str]:
        try:
            async with self._client() as client:
                response = await client.get(
                    url, headers={"User-Agent": self.settings.user_agent_for(url)}
                )
        except (httpx.RequestError, httpx.InvalidURL):
            return None, ""
        return response.status_code, response.text

    async def fetch(self, url: str) -> FetchResult:
        if not await permitted(url, self.settings, self._get):
            return refused(url)
        try:
            async with self._client() as client:
                response = await client.get(
                    url, headers={"User-Agent": self.settings.user_agent_for(url)}
                )
        # `InvalidURL` is not a `RequestError`: a URL httpx cannot parse raises it
        # before any request, and it used to escape here and take the whole batch.
        except (httpx.RequestError, httpx.InvalidURL) as exc:
            return FetchResult(url, False, error=str(exc), fetched_at=utcnow(), via="httpx")

        if response.status_code >= 400:
            return FetchResult(
                url,
                False,
                status=response.status_code,
                error=f"HTTP {response.status_code}",
                fetched_at=utcnow(),
                via="httpx",
            )
        kind = file_type(response.headers.get("content-type"), response.content[:8])
        if kind:
            return _a_file(url, response.status_code, kind, "httpx")

        # The date is read from the raw HTML, before `html_to_text` discards it.
        published = published_date(response.text, url)
        text = html_to_text(response.text)
        return FetchResult(
            url,
            bool(text.strip()),
            markdown=text,
            status=response.status_code,
            fetched_at=utcnow(),
            via="httpx",
            published_at=published,
        )


_MISSING_CURL_CFFI = (
    "curl_cffi is not installed. It is an optional extra:\n"
    '  python -m pip install -e ".[impersonate]"\n\n'
    "It is what reaches sites whose WAF fingerprints the TLS handshake rather "
    "than reading the User-Agent. The default httpx fetcher needs nothing."
)


@lru_cache(maxsize=1)
def machine_proxies() -> dict[str, str]:
    """The HTTP proxies this machine is set to use, for a client that would not find
    them on its own.

    httpx reads the environment and, on macOS, the system's network settings
    (`urllib.request.getproxies`); libcurl, under curl_cffi, reads only the
    environment. The production host names its proxy in the macOS settings alone,
    and its own DNS answers are poisoned (www.google.com resolved to a Facebook
    address on 2026-10-19). So the browser-like rung connected directly and timed
    out on google.com, axios.com and wric.com while httpx read them in a second --
    and a robots.txt it could not read closed the whole site to every client for 30
    minutes, which is what "robots.txt could not be read" meant all evening.
    Read once a process: the setting does not move under a night's run.
    """
    import urllib.request

    found = urllib.request.getproxies()
    return {scheme: found[scheme] for scheme in ("http", "https") if found.get(scheme)}


class CurlCffiFetcher:
    """HTTP presenting a real browser's TLS fingerprint.

    **Why this exists, measured.** A growing share of hosts answer 403 to
    `httpx` and 200 to `curl` *for the same URL and the same User-Agent*. The
    block is on the TLS ClientHello — cipher and extension ordering, a JA3/JA4
    fingerprint — so it cannot be argued with by setting headers, and it is not
    a statement about who we are.

    On the five 403s from one live `enrich` run, every one returned 200 here:

        investor.atmeta.com   403 -> 200      (Meta/Blue Owl JV press release)
        entergy.com           403 -> 200      10,266 characters of prose
        lailluminator.com     403 -> 200
        bloomberg.com         403 -> 200      (paywall teaser, ~1.1k prose)
        electricchoice.com    403 -> 200

    **This is not defeating an access control, and the distinction is the whole
    justification.** Each of those hosts' `robots.txt` permits us — investor.
    atmeta.com says `Allow: /` with `Crawl-delay: 10`, entergy.com disallows only
    `/wp-admin/`. An over-broad WAF rule is not a policy, which is the same
    reasoning that already sanctions `--browser` for the operator sitemaps that
    serve curl and refuse httpx. Where a site genuinely *does* refuse crawlers —
    DataCenterDynamics' bot management — it is left alone, and this changes
    nothing about that. Nor does it get past a Cloudflare challenge page, which
    lets through only a client that runs the site's script: since 2026-10-02
    lailluminator.com answers every request with one, this rung included.

    It sits *below* the browser on the ladder because it is far cheaper: one
    request, no Chromium. It cannot render JavaScript, which is why the rung
    above it still earns its place — the Blue Owl release returns 200 here and
    only 106 characters of text, being an ASP.NET shell that assembles itself in
    the browser.

    **It is no longer asked about a 403**, which is what it was added for. It read 338
    pages in August 2026 and 24 in November and December together: nearly every site
    that refuses the plain client now refuses this one too (:data:`REFUSED_STATUS`).
    """

    VIA = "curl_cffi"

    #: Whether a page answered 403 is worth asking it for. See :data:`REFUSED_STATUS`.
    reads_refused = False

    #: Which browser to impersonate. "chrome" tracks curl_cffi's current stable
    #: Chrome profile rather than pinning a version that ages out of relevance.
    IMPERSONATE = "chrome"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @staticmethod
    def available() -> bool:
        """Whether the optional extra is importable, for building the ladder."""
        try:
            import curl_cffi  # noqa: F401
        except ImportError:
            return False
        return True

    @staticmethod
    def ensure_available() -> None:
        """Raise now, naming the install command, rather than at first use."""
        try:
            import curl_cffi  # noqa: F401
        except ImportError as exc:
            raise MissingDependency(_MISSING_CURL_CFFI) from exc

    async def fetch(self, url: str) -> FetchResult:
        try:
            from curl_cffi.requests import AsyncSession
        except ImportError as exc:
            raise MissingDependency(_MISSING_CURL_CFFI) from exc

        if not await permitted(url, self.settings, lambda u: _get_text(u, self.settings)):
            return refused(url)
        headers = {
            "User-Agent": self.settings.user_agent_for(url),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        try:
            async with AsyncSession(
                impersonate=self.IMPERSONATE, proxies=machine_proxies() or None
            ) as session:
                response = await session.get(
                    url,
                    headers=headers,
                    timeout=self.settings.fetch_timeout_s,
                    allow_redirects=True,
                )
        except Exception as exc:  # curl_cffi raises its own error hierarchy
            return FetchResult(url, False, error=str(exc), fetched_at=utcnow(), via=self.VIA)

        status = response.status_code
        if status >= 400:
            return FetchResult(
                url,
                False,
                status=status,
                error=f"HTTP {status}",
                fetched_at=utcnow(),
                via=self.VIA,
            )

        body = getattr(response, "content", b"")
        kind = file_type(
            response.headers.get("content-type"), body[:8] if isinstance(body, bytes) else b""
        )
        if kind:
            return _a_file(url, status, kind, self.VIA)

        # Decode once: `_decode` is not free, and reading the date from a
        # differently-decoded copy could disagree with the text the gate checks.
        raw = _decode(response)
        text = html_to_text(raw)
        return FetchResult(
            url,
            bool(text.strip()),
            markdown=text,
            status=status,
            fetched_at=utcnow(),
            via=self.VIA,
            published_at=published_date(raw, url),
        )


def _decode(response: object) -> str:
    """Response body as text, without mangling smart quotes.

    curl_cffi's `.text` guessed wrong on entergy.com and turned the apostrophe in
    "Meta's" into replacement characters, which then reach the model and the
    evidence gate as literal mojibake. Trying the declared charset first and
    UTF-8 before falling back keeps the article's own punctuation intact.
    """
    body = getattr(response, "content", None)
    if not isinstance(body, bytes):
        return str(getattr(response, "text", "") or "")
    declared = (getattr(response, "encoding", None) or "").strip()
    for encoding in (declared, "utf-8", "cp1252", "latin-1"):
        if not encoding:
            continue
        try:
            return body.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return body.decode("utf-8", errors="replace")


_MISSING_CRAWL4AI = (
    "crawl4ai is not installed. It is an optional extra:\n"
    '  python -m pip install -e ".[crawl]"\n'
    "  crawl4ai-setup            # downloads the Chromium build\n\n"
    "The default httpx fetcher needs neither."
)

#: Seconds to let a page finish assembling itself after load, before reading it.
#:
#: **Why this is not zero.** Without it the browser rung was worthless on exactly
#: the pages it exists for. Meta's investor-relations release announcing the Blue
#: Owl joint venture — the primary source for Hyperion's $27B, which the row has
#: been holding the superseded $10B against — returned HTTP 200 and **one
#: character** of text: a Q4 Inc. shell that fetches its own body after load. At
#: 3 seconds the same page yields 15,546 characters containing both "Blue Owl"
#: and the figure.
#:
#: Investor-relations pages are the worst case and the most valuable one, because
#: `investment_usd` is the field this database is thinnest on and a press release
#: states it in the first sentence. The cost is bounded: this rung only runs after
#: httpx *and* curl_cffi have both fallen short, which is a few pages per run.
JS_SETTLE_S: Final = 3.0

#: Tags the browser rung drops as furniture before reading a page.
#:
#: **`form` is deliberately NOT here, and that is the whole point of the list
#: existing.** ASP.NET WebForms wraps the entire document body in a single
#: `<form runat="server">` — which is what every Q4 Inc. investor-relations site
#: is built on — so excluding `form` deleted the article along with the search
#: box. Measured on Meta's Blue Owl press release, same page, same 3-second
#: settle, the only difference being this list:
#:
#:     excluded_tags with "form"     ->      1 character
#:     excluded_tags without "form"  ->  9,180 characters, "Blue Owl" present
#:
#: A stray search box costs a few tokens. Losing the body costs the citation.
_BOILERPLATE_TAGS: Final = ("nav", "footer", "aside", "script")


class Crawl4AIFetcher:
    """Headless-browser fetch via Crawl4AI. Optional, for pages httpx cannot get."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._crawler = None

    @staticmethod
    def ensure_available() -> None:
        """Raise now if the optional extra is missing.

        Constructing the fetcher cannot tell you this — the import lives in
        `__aenter__`, which does not run until the first page needs escalating,
        by which point the command has already fetched half its work. Callers
        offering `--browser` check this before starting so the failure lands on
        the flag rather than twenty pages in.
        """
        try:
            import crawl4ai  # noqa: F401
        except ImportError as exc:
            raise MissingDependency(_MISSING_CRAWL4AI) from exc

    async def __aenter__(self) -> Crawl4AIFetcher:
        try:
            from crawl4ai import AsyncWebCrawler, BrowserConfig
        except ImportError as exc:
            raise MissingDependency(_MISSING_CRAWL4AI) from exc

        _assert_proactor_loop()
        self._crawler = AsyncWebCrawler(config=BrowserConfig(headless=True, verbose=False))
        await self._crawler.__aenter__()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        if self._crawler is not None:
            await self._crawler.__aexit__(*exc_info)
            self._crawler = None

    async def fetch(self, url: str) -> FetchResult:
        if self._crawler is None:
            raise RuntimeError("Crawl4AIFetcher must be used as an async context manager")
        if not await permitted(url, self.settings, lambda u: _get_text(u, self.settings)):
            return refused(url)
        from crawl4ai import CacheMode, CrawlerRunConfig

        try:
            result = await self._crawler.arun(
                url,
                config=CrawlerRunConfig(
                    cache_mode=CacheMode.BYPASS,
                    page_timeout=int(self.settings.fetch_timeout_s * 1000),
                    excluded_tags=list(_BOILERPLATE_TAGS),
                    delay_before_return_html=JS_SETTLE_S,
                ),
            )
        except Exception as exc:
            return FetchResult(url, False, error=str(exc), fetched_at=utcnow(), via="crawl4ai")

        text = ""
        markdown = getattr(result, "markdown", None)
        if markdown is not None:
            # `fit_markdown` is the pruned, boilerplate-stripped variant, which
            # directly reduces LLM input cost. Fall back to the raw form.
            text = (
                getattr(markdown, "fit_markdown", "")
                or getattr(markdown, "raw_markdown", "")
                or (markdown if isinstance(markdown, str) else "")
            )
        if not text and getattr(result, "html", None):
            text = html_to_text(result.html)

        return FetchResult(
            url,
            bool(getattr(result, "success", False) and text.strip()),
            markdown=text,
            status=getattr(result, "status_code", None),
            error=getattr(result, "error_message", None),
            fetched_at=utcnow(),
            via="crawl4ai",
        )


_MISSING_PLAYWRIGHT = (
    "Playwright is not installed. It is an optional extra:\n"
    '  python -m pip install -e ".[browser]"\n'
    "  PLAYWRIGHT_BROWSERS_PATH=.cache/ms-playwright \\\n"
    "    python -m playwright install --only-shell chromium   # run from the checkout\n\n"
    "That is Chrome's headless shell, about 150 MB, kept in the checkout's ignored\n"
    "`.cache/` beside the article cache. The default fetchers need neither."
)


def browsers_path() -> Path:
    """Where the headless Chrome shell lives: `PLAYWRIGHT_BROWSERS_PATH`, else `.cache/`.

    Inside the checkout's ignored `.cache/` by default, beside the article cache,
    rather than Playwright's own default under `~/Library/Caches`: everything this
    project keeps on the host lives under its own directory (`CLAUDE.md` §5).
    """
    import os

    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured:
        return Path(configured)
    from tracker.config import home

    return home() / ".cache" / "ms-playwright"


class PlaywrightFetcher:
    """A real headless Chrome, for pages that assemble themselves after they load.

    **The top rung, and only for what the two below it could not read.** httpx and
    `curl_cffi` fetch HTML; a page that builds its article with JavaScript comes
    back as a shell — Applied Digital's campus updates at 74 characters of prose,
    Iron Mountain's investor releases at 140 — and a browser is the only thing
    that reads it. It costs seconds and a browser process, so it runs only when
    both cheaper rungs have fallen short (`should_escalate`).

    **Plain, and named.** Chrome's headless shell with nothing disguised: every
    request says `settings.user_agent`, the same identity the other rungs send, and
    nothing patches away the signs of automation. A site that refuses a browser it
    can see is a crawler has made a decision, and this does not argue with it.

    **It asks `robots.txt` first, and gets the answer every other rung gets.** The
    line this project draws — rendering a page a site permits but an over-broad
    firewall refuses is fine, getting past a site that refuses crawlers is not
    (`docs/ingesting.md`, the DataCenterDynamics section) — is written down in
    `robots.txt`, so the browser opens a page only if that file permits this
    crawler to. Since 2026-10-20 the file is read once per site per run, for every
    rung, by `tracker.robots` and the RFC 9309 rules the crawler's public page
    states: a 4xx is no file and nothing disallowed, a 5xx, a 429 or no answer is
    "cannot say" and nothing is fetched for half an hour. The browser used to read
    the file again on its own and count any answer but a 200 as a refusal, so the
    same page was refused to our own named browser and then sent to DeepSeek's fetch,
    which asks the shared rules. On 2026-10-19 that stricter reading refused pages on
    58 sites whose `robots.txt` answered 403 or 429, and each refusal was retried
    after a backoff as though it were a network failure. A refusal is now tagged
    `via = "robots"` (`refused`), which is never retried and never escalated.

    Each article gets a fresh browser context, so no cookie or storage carries from
    one publisher's page to the next; images, media and fonts are not downloaded,
    because the text is all this reads.
    """

    VIA = "playwright"

    #: Not asked about a page answered 403 (:data:`REFUSED_STATUS`) unless a person asks
    #: for the browser by name: `--browser` sets this (:func:`escalation_ladder`).
    reads_refused = False

    #: Resource types never downloaded. The article is text; these are most of the
    #: bytes of a modern page and none of its words.
    _SKIPPED_RESOURCES: Final = frozenset({"image", "media", "font"})

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._playwright = None
        self._browser = None

    @staticmethod
    def available() -> bool:
        """Whether the extra is importable and the Chrome shell is on disk."""
        try:
            import playwright.async_api  # noqa: F401
        except ImportError:
            return False
        root = browsers_path()
        return root.is_dir() and any(root.glob("chromium_headless_shell-*"))

    async def __aenter__(self) -> PlaywrightFetcher:
        import os

        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise MissingDependency(_MISSING_PLAYWRIGHT) from exc
        _assert_proactor_loop()
        # Set only while the driver starts: it reads the variable once, at spawn,
        # and leaving it set would make every later `available()` in this process
        # agree with whichever home was active first.
        previous = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers_path())
        try:
            self._playwright = await async_playwright().start()
        finally:
            if previous is None:
                os.environ.pop("PLAYWRIGHT_BROWSERS_PATH", None)
            else:
                os.environ["PLAYWRIGHT_BROWSERS_PATH"] = previous
        try:
            self._browser = await self._playwright.chromium.launch(headless=True)
        except Exception:
            await self._playwright.stop()
            self._playwright = None
            raise
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        if self._browser is not None:
            with contextlib.suppress(Exception):
                await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            with contextlib.suppress(Exception):
                await self._playwright.stop()
            self._playwright = None

    async def fetch(self, url: str) -> FetchResult:
        if self._browser is None:
            raise RuntimeError("PlaywrightFetcher must be used as an async context manager")
        if not await self.permitted(url):
            return refused(url)

        context = await self._browser.new_context(
            user_agent=self.settings.user_agent_for(url), locale="en-US"
        )
        try:
            page = await context.new_page()

            async def trim(route) -> None:
                if route.request.resource_type in self._SKIPPED_RESOURCES:
                    await route.abort()
                else:
                    await route.continue_()

            await page.route("**/*", trim)
            response = await page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=int(self.settings.fetch_timeout_s * 1000),
            )
            await page.wait_for_timeout(int(JS_SETTLE_S * 1000))
            status = response.status if response is not None else None
            # Published date from the page as served, before the furniture goes:
            # `<time>` and JSON-LD often sit in exactly the tags removed below.
            raw = await page.content()
            await page.evaluate(
                "(tags) => tags.forEach(t => document.querySelectorAll(t)"
                ".forEach(e => e.remove()))",
                list(_BOILERPLATE_TAGS),
            )
            text = html_to_text(await page.content())
        except Exception as exc:  # a timeout, a crashed tab, a refused navigation
            return FetchResult(url, False, error=str(exc), fetched_at=utcnow(), via=self.VIA)
        finally:
            with contextlib.suppress(Exception):
                await context.close()

        if status is not None and status >= 400:
            return FetchResult(
                url,
                False,
                status=status,
                error=f"HTTP {status}",
                fetched_at=utcnow(),
                via=self.VIA,
            )
        return FetchResult(
            url,
            bool(text.strip()),
            markdown=text,
            status=status,
            fetched_at=utcnow(),
            via=self.VIA,
            published_at=published_date(raw, url),
        )

    async def permitted(self, url: str) -> bool:
        """Whether `robots.txt` lets this crawler read `url`: the run's one reading of
        the site's file (`tracker.robots`), read here only if no rung has asked yet,
        through the browser-fingerprint client the rung below uses."""
        return await permitted(url, self.settings, lambda u: _get_text(u, self.settings))


async def _get_text(url: str, settings: Settings) -> tuple[int | None, str]:
    """(status, body) for one small GET, through curl_cffi when it is installed."""
    headers = {"User-Agent": settings.user_agent_for(url)}
    try:
        if CurlCffiFetcher.available():
            from curl_cffi.requests import AsyncSession

            async with AsyncSession(
                impersonate=CurlCffiFetcher.IMPERSONATE, proxies=machine_proxies() or None
            ) as session:
                response = await session.get(url, headers=headers, timeout=15)
                return response.status_code, _decode(response)
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            response = await client.get(url, headers=headers)
            return response.status_code, response.text
    except Exception as exc:
        log.info("could not read %s: %s", url, exc)
        return None, ""


def ensure_browser_available() -> None:
    """Raise now if `--browser` was asked for and no browser rung can run.

    Playwright is the browser rung; Crawl4AI is still accepted where it is the one
    installed. Checked before the command starts, so the failure lands on the flag
    rather than twenty pages in.
    """
    if PlaywrightFetcher.available():
        return
    try:
        import crawl4ai  # noqa: F401
    except ImportError as exc:
        raise MissingDependency(_MISSING_PLAYWRIGHT) from exc


def _assert_proactor_loop() -> None:
    """Playwright on Windows needs the Proactor loop to spawn a browser.

    It is the 3.13 default, but a stray `WindowsSelectorEventLoopPolicy` anywhere
    in the process turns this into an opaque `NotImplementedError` from deep
    inside asyncio's subprocess machinery.
    """
    if sys.platform != "win32":  # pragma: no cover - platform specific
        return
    loop = asyncio.get_event_loop_policy().get_event_loop()
    if type(loop).__name__ == "SelectorEventLoop":  # pragma: no cover
        raise RuntimeError(
            "Windows requires the Proactor event loop to launch a browser, but a "
            "SelectorEventLoop is active. Remove any "
            "asyncio.set_event_loop_policy(WindowsSelectorEventLoopPolicy()) call."
        )


# --- Escalation and caching -------------------------------------------------


def cache_path(url: str, root: Path) -> Path:
    digest = hashlib.sha1(url.encode("utf-8"), usedforsecurity=False).hexdigest()
    return root / f"{digest}.txt"


async def fetch_with_retry(
    fetcher: Fetcher,
    url: str,
    *,
    attempts: int = 3,
    gate: asyncio.Semaphore | None = None,
) -> FetchResult:
    """Retry a transient failure with exponential backoff.

    The result's `attempts` is the number of requests actually made. A failure that
    is not retried — a 404, a 403 that wants a different client — is one request,
    and used to be recorded as the full `attempts` allowance, three.

    `gate` is held around each request and let go for the backoff between them, so
    a URL waiting to retry does not keep a slot another host could be using.
    """
    settings = get_settings()
    last = FetchResult(url, False, error="not attempted", fetched_at=utcnow())
    made = 0
    for attempt in range(1, attempts + 1):
        if gate is None:
            last = await fetcher.fetch(url)
        else:
            async with gate:
                last = await fetcher.fetch(url)
        made = attempt
        if last.ok:
            return FetchResult(**{**last.__dict__, "attempts": made})
        if last.via == robots.VIA:
            # No request was made, and asking again gets the same file's answer.
            return last
        if last.via == DeepSeekFetcher.VIA:
            # A service that retries on its own side, with 30-second timeouts.
            return FetchResult(**{**last.__dict__, "attempts": made})
        if last.status in HARD_FAIL_STATUS or last.status in BROWSER_WORTHY_STATUS:
            break  # retrying the same tool will not help; escalate instead
        if last.status in RATE_LIMITED_STATUS:
            break  # the site asked for fewer requests: a later night, not a backoff
        if last.status is not None and last.status not in RETRYABLE_STATUS:
            break
        if attempt < attempts:
            # Exponential with a little jitter, so a batch of URLs failing against
            # one host does not retry in lockstep.
            delay = min(
                settings.retry_backoff_base_s * 2**attempt, settings.retry_backoff_max_s
            ) * (1.0 + 0.25 * (attempt % 2))
            if delay > 0:
                log.warning("fetch failed for %s (%s); retrying in %.1fs", url, last.error, delay)
                await asyncio.sleep(delay)
    return FetchResult(**{**last.__dict__, "attempts": made})


class DeepSeekFetcher:
    """The last rung: DeepSeek's Fetch tool reads the page on DeepSeek's servers.

    For a page every client of ours was refused, by a firewall rather than by the
    site's `robots.txt`: Cloudflare, CloudFront and Varnish answer 403 to anything
    that is not a person's browser. DeepSeek requests the page under its own identity
    and its own access policy, and returns its text as Markdown
    (https://api-docs.deepseek.com/zh-cn/guides/search/). Tried on 2026-10-19 on four
    such pages: WRIC's article came back whole, 5,193 characters; WTVR's failed on
    DeepSeek's side too, and Virginia Business and Axios timed out there.

    **It is asked only about a page `robots.txt` lets dc-tracker read.** The ladder
    never climbs past a refusal, and this asks again itself, so a site that refuses
    us stays refused however the page is reached. One attempt a page: the service
    retries on its own side, and its timeouts run to 30 seconds.

    Billed to the DeepSeek account at 5 yuan per 1,000 pages it returns; a failure is
    not billed. (DeepSeek's own agent tools use it free until 2026-11-01; a direct API
    call like this one is billed now, and an empty balance answers 402.) Each page it
    returns is a line in the night's spend ledger (`spend.FETCH_MODEL`), counted apart
    from the model's money.
    `TRACKER_DEEPSEEK_FETCH=0` takes the rung out.

    **A page is sent once, ever** (:meth:`answered`). A page it could not read stays
    failed in the queue and was escalated again every night it was retried: of 3,385
    escalations in the 14 nights to 11-04, 522 were a page already sent. The answer
    is remembered in its own cache; an empty balance, a rate limit or DeepSeek's own
    outage is not an answer, and is asked again.

    **Nor a page behind a subscription** (:data:`PAYWALLED`): what it would bring back
    is the teaser our own clients already got. Those hosts were 11% of escalations.
    """

    VIA = "deepseek-fetch"
    PATH = "/v1/tools/fetch"
    TIMEOUT_S = 60.0

    #: Hosts whose articles are for subscribers. bizjournals.com alone was 288 of
    #: the 3,385 escalations in the 14 nights to 11-04.
    PAYWALLED: Final = frozenset(
        {
            "bizjournals.com",
            "bloomberg.com",
            "costar.com",
            "ft.com",
            "nytimes.com",
            "seekingalpha.com",
            "spglobal.com",
            "theinformation.com",
            "wsj.com",
        }
    )

    #: Answers that are about DeepSeek's account or service, not the page.
    _NOT_AN_ANSWER: Final = frozenset({402, 429})

    #: Set by the first "insufficient balance" (HTTP 402) a process meets; the rung
    #: then stands down for the rest of the process rather than ask again for every
    #: blocked page. The tool is billed to the DeepSeek account, which the nightly
    #: loop otherwise leaves empty (its model calls go to OpenCode Go): on 2026-10-19
    #: the first page it fetched took the last of the balance.
    _EMPTY = threading.Event()

    #: How long an empty balance is believed by every process, in seconds. The night
    #: runs each step as a command of its own, so the per-process memory above made
    #: every step ask once more and be refused once more: 4 to 9 refusals and as many
    #: warnings a night through November 2026. Twelve hours spans a night with one
    #: ask, and a balance topped up during the day is asked about again by the next.
    EMPTY_FOR_S: Final = 12 * 3600.0

    @staticmethod
    def _empty_mark() -> Path:
        from tracker.config import cache_dir

        return cache_dir("deepseek-fetch") / "_empty-balance"

    @classmethod
    def _known_empty(cls) -> bool:
        """Whether this process, or any within `EMPTY_FOR_S`, was told the balance is empty."""
        if cls._EMPTY.is_set():
            return True
        try:
            age = time.time() - cls._empty_mark().stat().st_mtime
        except OSError:
            return False
        if age < cls.EMPTY_FOR_S:
            cls._EMPTY.set()
            return True
        return False

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @staticmethod
    def available(settings: Settings) -> bool:
        """Whether this install may use it: switched on, and a DeepSeek key to pay with."""
        return bool(settings.deepseek_fetch and settings.has_api_key())

    @classmethod
    def paywalled(cls, url: str) -> bool:
        host = (urlsplit(url).hostname or "").lower()
        return any(host == h or host.endswith("." + h) for h in cls.PAYWALLED)

    @staticmethod
    def _record(url: str) -> Path:
        from tracker.config import cache_dir

        return cache_path(url, cache_dir("deepseek-fetch"))

    @classmethod
    def answered(cls, url: str) -> str | None:
        """What DeepSeek answered when this page was sent before, or None if never."""
        record = cls._record(url)
        return record.read_text(encoding="utf-8").strip() if record.exists() else None

    def _skip(self, url: str, why: str) -> FetchResult:
        return FetchResult(
            url, False, error=f"DeepSeek fetch skipped: {why}", fetched_at=utcnow(), via=self.VIA
        )

    async def fetch(self, url: str) -> FetchResult:
        if self._known_empty():
            return self._skip(url, "the DeepSeek account has no balance")
        if self.paywalled(url):
            return self._skip(url, "a subscriber's page; it would return the teaser")
        before = self.answered(url)
        if before is not None:
            return self._skip(url, f"sent before ({before})")
        if not await permitted(url, self.settings, lambda u: _get_text(u, self.settings)):
            return refused(url)
        key = (
            self.settings.deepseek_api_key.get_secret_value()
            if self.settings.deepseek_api_key
            else ""
        )
        endpoint = self.settings.deepseek_base_url.rstrip("/") + self.PATH
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(self.TIMEOUT_S, connect=10.0)
            ) as client:
                response = await client.post(
                    endpoint,
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json={"url": url},
                )
        except httpx.HTTPError as exc:
            return FetchResult(
                url, False, error=f"DeepSeek fetch: {exc}", fetched_at=utcnow(), via=self.VIA
            )
        try:
            body = response.json()
        except ValueError:
            body = {}
        data = body.get("data", body) if isinstance(body, dict) else {}
        if response.status_code < 500 and response.status_code not in self._NOT_AN_ANSWER:
            self._record(url).write_text(
                f"{utcnow():%Y-%m-%d}, HTTP {response.status_code}", encoding="utf-8"
            )
        if response.status_code == 402 and not self._EMPTY.is_set():
            self._EMPTY.set()
            try:
                self._empty_mark().write_text(f"{utcnow():%Y-%m-%d %H:%M} UTC", encoding="utf-8")
            except OSError as exc:
                log.debug("could not record the empty balance: %s", exc)
            log.warning(
                "DeepSeek's fetch tool refused for an empty balance; not asked again for "
                "%.0f hours. Top up the DeepSeek account to read pages every other client "
                "was refused.",
                self.EMPTY_FOR_S / 3600,
            )
        if response.status_code != 200 or not isinstance(data, dict):
            error = body.get("error") if isinstance(body, dict) else None
            message = (
                (error or {}).get("message", "") if isinstance(error, dict) else str(error or "")
            )
            return FetchResult(
                url,
                False,
                error=f"DeepSeek fetch answered {response.status_code}: {message}"[:500],
                fetched_at=utcnow(),
                via=self.VIA,
            )
        text = _markdown_text(str(data.get("content") or ""))
        title = str(data.get("title") or "").strip()
        if title and title not in text[:2000]:
            text = f"# {title}\n\n{text}"
        if text.strip():
            from tracker.llm import record_search, spend_about
            from tracker.spend import FETCH_MODEL

            with spend_about(url=url):
                record_search(self.settings, "fetch", model=FETCH_MODEL)
        return FetchResult(
            url, bool(text.strip()), markdown=text, status=200, fetched_at=utcnow(), via=self.VIA
        )


#: Markdown's backslash escapes and link syntax, which DeepSeek's text carries and
#: an article's does not: "\\# Google advances\\: ..." would never match the quote the
#: evidence gate checks against it.
_MD_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")


def _markdown_text(markdown: str) -> str:
    """DeepSeek's Markdown as the plain text the rest of the crawl reads: links reduced
    to their words, images to their caption, and every backslash escape undone."""
    text = _MD_IMAGE.sub(r"\1", markdown)
    text = _MD_LINK.sub(r"\1", text)
    return _MD_ESCAPE.sub(r"\1", text)


def should_escalate(result: FetchResult) -> bool:
    """Whether a stronger fetcher is worth trying after this attempt.

    True for a status a different client might get past, and for an ok-but-thin
    body — which is what a JavaScript shell looks like. Any rung below the top
    may escalate, so the check is "did this rung fall short", not "was this
    httpx": the Blue Owl press release returns 200 and 106 characters through
    `curl_cffi` and needs the browser above it.

    Which rung comes next is `fetch_all`'s: a 403 passes over the ones that are only
    another client of ours (:data:`REFUSED_STATUS`).
    """
    if result.via == DeepSeekFetcher.VIA:
        return False  # the top rung; nothing left to escalate to
    if result.via == robots.VIA:
        return False  # the site said no; a stronger client is not a different answer
    if result.status in RATE_LIMITED_STATUS:
        return False  # nor to "too many requests"; see RATE_LIMITED_STATUS
    if result.status in BROWSER_WORTHY_STATUS:
        return True
    return result.ok and result.looks_thin


def escalation_ladder(
    settings: Settings | None = None, *, browser: bool = False, paid: bool = True
) -> list[Fetcher]:
    """Escalation rungs available in this install, cheapest first.

    `curl_cffi` is included whenever it is installed, without a flag: it costs
    one ordinary request.

    **The Playwright rung is included whenever it is installed too**, which the
    Crawl4AI rung never was. It runs only for a page both rungs below it fell
    short on, so its seconds are spent on a handful of pages a run, and it asks
    `robots.txt` before it opens one — so installing it is the decision, and no
    command has to remember a flag. `browser=True` (`--browser`) still asks for a
    browser rung, for a page answered 403 as well, and falls back to Crawl4AI where
    that is the one installed.

    **DeepSeek's Fetch tool is the last rung** when there is a DeepSeek key and
    `TRACKER_DEEPSEEK_FETCH` is not off: after the browser for a page that came back as
    a shell, at once for one our plain client was refused (:data:`REFUSED_STATUS`), and
    never for one `robots.txt` refuses. See :class:`DeepSeekFetcher`. `paid=False`
    leaves it out, for a caller that wants something its text does not carry.
    """
    settings = settings or get_settings()
    rungs: list[Fetcher] = []
    if CurlCffiFetcher.available():
        rungs.append(CurlCffiFetcher(settings))
    if PlaywrightFetcher.available():
        rung = PlaywrightFetcher(settings)
        rung.reads_refused = browser
        rungs.append(rung)
    elif browser:
        rungs.append(Crawl4AIFetcher(settings))
    if paid and DeepSeekFetcher.available(settings):
        rungs.append(DeepSeekFetcher(settings))
    return rungs


async def fetch_all(
    urls: list[str],
    *,
    fetcher: Fetcher | None = None,
    escalate: Fetcher | Sequence[Fetcher] | None = None,
    settings: Settings | None = None,
) -> list[FetchResult]:
    """Fetch concurrently, at most one request in flight per host.

    The per-host gate plus the politeness delay matter: fanning ten simultaneous
    requests at one newsroom is how a scraper earns a block.

    **`escalate` is a ladder, cheapest rung first**, and a single fetcher is still
    accepted so existing callers and test doubles are unaffected. Each rung is
    tried only because the one below it fell short, which is the same
    cost-proportionate ordering `enrich` uses for its harvesters:
    `curl_cffi` costs one ordinary request; Chromium costs seconds and renders
    JavaScript. A page answered 403 is the exception: it passes over the rungs that
    say they do not read those (:data:`REFUSED_STATUS`), and with none left it stays
    refused.

    **This is also where each rung is started and stopped.** A browser fetcher is
    an async context manager — it has to launch Chromium and tear it down — and
    only code already inside the event loop can enter it. Every caller here is
    synchronous (`crawl.run` owns the `asyncio.run`), so if this function did not
    do it, nobody could: `--browser` raised "must be used as an async context
    manager" the first time a page needed escalating, on every path that offered
    the flag.

    Rungs are entered lazily, on the first page that actually needs each one.
    Most runs never escalate, and launching a browser for them would cost several
    seconds and a Chromium process for nothing. The default fetcher is entered up
    front, because entering it only opens the one HTTP client the run's requests
    share — see `HttpxFetcher`. A fetcher the caller passes in is the caller's to
    manage.

    **The host gate is taken first and the global slot only for a request.** The
    slot was taken first and held while waiting on a busy host and through the
    politeness sleep, so every other host queued behind a slot that was doing
    nothing — in real queue order 115 of the first 200 URLs are one host. A
    simulation of that queue went from 24.1 s to 20.1 s with the gates this way
    round, against a floor of 17.3 s. At most `fetch_concurrency` requests are in
    flight, and one per host, exactly as before.
    """
    settings = settings or get_settings()
    owned = fetcher is None
    primary = fetcher or HttpxFetcher(settings)
    gate = asyncio.Semaphore(settings.fetch_concurrency)
    host_gates: dict[str, asyncio.Semaphore] = {}

    if escalate is None:
        ladder: list[Fetcher] = []
    elif isinstance(escalate, (list, tuple)):
        ladder = list(escalate)
    else:
        ladder = [escalate]

    #: Started rungs, by index. `False` means starting that rung failed and we are
    #: not going to keep retrying — a missing Chromium fails the same way for
    #: every URL, and twenty identical tracebacks help nobody.
    started: dict[int, Fetcher | bool] = {}
    start_lock = asyncio.Lock()

    def host_gate(url: str) -> asyncio.Semaphore:
        host = urlsplit(url).netloc.lower()
        return host_gates.setdefault(host, asyncio.Semaphore(1))

    async def rung(index: int) -> Fetcher | None:
        """One escalation rung, started on first use. None if unavailable."""
        if index in started:
            return started[index] or None
        async with start_lock:
            if index not in started:
                candidate = ladder[index]
                enter = getattr(candidate, "__aenter__", None)
                if enter is None:
                    started[index] = candidate  # a plain fetcher, e.g. a test double
                else:
                    try:
                        started[index] = await enter()
                    except Exception as exc:
                        # Loud, once. The pages still get their plain-HTTP result,
                        # and `tracker queue --failed` will show what could not be
                        # read, so this degrades visibly rather than silently.
                        log.error(
                            "could not start the %s fetcher, continuing without it: %s",
                            type(candidate).__name__,
                            exc,
                        )
                        started[index] = False
        return started[index] or None

    async def one(url: str) -> FetchResult:
        # The host first, the slot only around each request: see the docstring.
        async with host_gate(url):
            try:
                result = await fetch_with_retry(primary, url, gate=gate)
                #: Every request this URL cost, across the rungs it climbed.
                requests = result.attempts
                for index in range(len(ladder)):
                    if not should_escalate(result):
                        break
                    if result.status in REFUSED_STATUS and not getattr(
                        ladder[index], "reads_refused", True
                    ):
                        continue
                    stronger = await rung(index)
                    if stronger is None:
                        continue
                    log.info(
                        "escalating %s to %s (status=%s)",
                        url,
                        getattr(stronger, "VIA", type(stronger).__name__),
                        result.status,
                    )
                    escalated = await fetch_with_retry(stronger, url, attempts=2, gate=gate)
                    requests += escalated.attempts
                    if escalated.ok:
                        result = escalated
                if result.attempts != requests:
                    result = FetchResult(**{**result.__dict__, "attempts": requests})
            except Exception as exc:
                # One URL's failure is that URL's outcome, never the batch's. A
                # fetcher that raised — a URL httpx could not parse, a bug in a
                # rung — used to escape `gather` and throw away every other URL's
                # result: one mistyped feed stopped discovery for all of them.
                log.warning("fetching %s raised %s: %s", url, type(exc).__name__, exc)
                result = FetchResult(
                    url, False, error=f"{type(exc).__name__}: {exc}", fetched_at=utcnow()
                )
            # The project's own gap, or the site's `Crawl-delay` when that is longer.
            pause = settings.politeness_delay_s
            if settings.respect_robots:
                pause = max(pause, robots.crawl_delay(url, settings.user_agent_for(url)))
            if pause and result.via != robots.VIA:
                await asyncio.sleep(pause)
            return result

    # dict.fromkeys dedupes while preserving order, so a repeated URL in the
    # input file is fetched once.
    unique = list(dict.fromkeys(urls))
    enter_primary = getattr(primary, "__aenter__", None) if owned else None
    if enter_primary is not None:
        await enter_primary()
    try:
        return await asyncio.gather(*(one(u) for u in unique))
    finally:
        if enter_primary is not None:
            with contextlib.suppress(Exception):
                await primary.__aexit__(None, None, None)
        # Chromium does not exit on its own, and a leaked one survives the
        # command that started it. Every rung that was actually entered is closed,
        # not just the last one.
        for index, instance in started.items():
            if not instance:
                continue
            exit_ = getattr(ladder[index], "__aexit__", None)
            if exit_ is not None:
                with contextlib.suppress(Exception):
                    await exit_(None, None, None)


__all__ = [
    "BROWSER_WORTHY_STATUS",
    "HARD_FAIL_STATUS",
    "MIN_USEFUL_CHARS",
    "RATE_LIMITED_STATUS",
    "REFUSED_STATUS",
    "RETRYABLE_STATUS",
    "Crawl4AIFetcher",
    "CurlCffiFetcher",
    "DeepSeekFetcher",
    "FetchResult",
    "Fetcher",
    "HttpxFetcher",
    "MissingDependency",
    "cache_path",
    "escalation_ladder",
    "fetch_all",
    "fetch_with_retry",
    "html_to_text",
    "should_escalate",
]
