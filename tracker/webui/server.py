"""The HTTP surface: static files, a read-only data API, and the sign-in routes.

Routing is written out rather than derived, because the read/write split is the
security posture and it should be readable in one screen.

**Nothing here writes the dataset.** The one write a reader makes about the data is
``POST /api/watch``, and it is as narrow as a write gets — it adds or drops a row of
`watch`, which says whose news Updates shows, which nothing derives from and no
ingest consults. The other writes are about accounts only: a reader's own password
and API keys (``/api/account/*``), and the admin page's account edits. Every read
opens the database ``mode=ro``, so a bug in a read path raises instead of silently
changing a row.

**Two more hostnames, each only one thing.** On the docs hostname the server is the
reader documentation (`_docs`, `webui/docsite.py`); on the API hostname it is the
read-only public API, authenticated by API key (`_public_api`,
`webui/publicapi.py`). Neither answers anything of the console.

**Before signing in, a browser can have seven pages and five files, and nothing
else** — `assets.PUBLIC_PAGES` at their own routes (a short front page at `/`, the
account forms at `/signin`, `/register`, `/forgot`, `/reset` and `/confirm`, and a
404 page) and `assets.PUBLIC_STATIC` under `/static/`. Every one was written to be
public: fixed bytes plus asset stamps, nothing about the data, nothing reflected
from the request. The console's code, its data and its health check stay behind
the sign-in. A signed-out link to a console page is a 303 to `/signin?next=<that
page>`, and `next` is checked against the console's own page paths (`safe_next`)
before anything is sent there. See `Handler._unauthenticated` for the table.

This console used to be able to run commands: a palette read out of the CLI, a
`/dev` face, and a real subprocess per button. That is gone. The database is
changed from the CLI, by one person, on the host — so keeping a command runner
behind a public URL meant keeping its three doors (the typed-name confirmation, the
single-writer check, the argv-never-a-string rule) correct forever in exchange for
a feature with no users. `tracker tui` is where the buttons live now, and it still
shares `webui/catalog.py` and `webui/runner.py`, which is why those modules are
still here.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hmac
import ipaddress
import json
import logging
import re
import threading
import time
import webbrowser
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from html import escape as html_escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import parse_qs, quote, urlsplit

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from tracker import __version__
from tracker.config import home
from tracker.db import MigrationError, make_engine, session_scope
from tracker.webui import assets, docsite, faults, mapsummary, publicapi, statussite, warm
from tracker.webui.auth import COOKIE, Gate, cookie_value
from tracker.webui.reads import ReadSide

log = logging.getLogger(__name__)

#: Loopback only unless the operator overrides it deliberately.
#:
#: This process no longer executes commands, but the bind address is still a
#: security boundary rather than a convenience setting: what is behind it is the
#: whole dataset and, with `--ai`, a model panel that spends real tokens per click.
#: An open console on a routable address is those two things offered to the network.
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

#: Below this, compressing costs more than it saves.
GZIP_MIN = 8192

#: The largest request body any route here accepts, refused on the header alone.
#:
#: Sized from the routes rather than picked: the biggest legitimate body is a
#: registration with every field at its own limit — a 1,024-character password
#: (`accounts.MAX_PASSWORD_LEN`), a 254-character address, a code and a name —
#: which is a few kilobytes even if every character took four bytes. Everything
#: else is an id, an action word or a watchlist entry.
#:
#: Checked before anything else because the body used to be read whole before any
#: check, sign-in included: measured, one 64 MiB POST to `/api/login` peaked at
#: 132 MiB allocated, from a request that needed no credential to send.
MAX_BODY = 64 * 1024

#: How long a connection may sit without sending or receiving before it is dropped.
#:
#: Each connection is a thread (`ThreadingHTTPServer`), and without a socket
#: timeout one that opens and then says nothing holds its thread forever — before
#: signing in, since nothing has been read yet. Thirty seconds is far longer than
#: any legitimate pause inside a request; it bounds each wait, not a whole
#: response, so a briefing that streams for a minute is unaffected. It also closes
#: an idle keep-alive connection, which is otherwise a thread parked on `readline`.
REQUEST_TIMEOUT_S = 30


class _BodyRefused(ValueError):
    """A request body that will not be read, and the status that says why.

    Raised before a byte of the body is consumed, so whatever the client sent is
    still on the socket — which is why every refusal also closes the connection
    rather than letting the unread bytes be parsed as the next request.
    """

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _database_busy(exc: OperationalError) -> bool:
    """Whether SQLite refused because another connection holds its lock.

    pysqlite words SQLITE_BUSY as "database is locked"; "busy" covers the rest of
    the family. The request was fine and the moment was not — an answer the
    caller can retry, never a 500.
    """
    message = str(exc).lower()
    return "locked" in message or "busy" in message


#: How long `Console.auth_required` may go without re-reading the database. See
#: that property for why it is cached at all and why the window is this short.
AUTH_CACHE_S = 5.0

#: The views that have their own URL. One face now, where there used to be two.
#:
#: Duplicated from `app.js` on purpose, and the duplication is bounded: the server
#: needs to know which paths are pages so an unknown one 404s instead of silently
#: serving the console. A test asserts the two lists agree, which is cheaper than
#: a route that generates itself from a JavaScript array.
#:
#: `help` arrives here from the old `/dev` set, and belongs here: it explains tiers,
#: tracks and confidence — what a reader needs in order not to misread the data —
#: and was only filed under the machinery because that is where the tab happened to
#: sit.
#:
#: `rules` is the rules that apply to a place rather than one campus — a state's
#: permit pause, a town's ban (`tracker.conditions`, `webui/rules.py`).
READ_VIEWS: frozenset[str] = frozenset(
    {"updates", "monitor", "projects", "rules", "sources", "map", "capex"}
)

#: Pages about the reader's own account rather than the dataset, so not tabs in the
#: nav: `/account` is anybody's own (their password), `/admin` manages every account
#: and draws only for an admin. Literals, like `READ_VIEWS`, for the reason `_page`
#: gives — a view name reaches an unescaped interpolation.
ACCOUNT_VIEWS: frozenset[str] = frozenset({"account", "admin"})

#: `/projects/<id>` — one project's own page, which `READ_VIEWS` cannot express
#: because it is a set of whole paths and this one carries an id.
#:
#: Digits only, deliberately. Two things rest on that: a typo 404s instead of
#: quietly serving the console, and the captured id reaches an unescaped
#: interpolation in `_page`, where being parseable as an `int` is the whole
#: defence. Widening this pattern without reading `_page` first would be a
#: script-injection bug.
_PROJECT_PATH = re.compile(r"/projects/(\d{1,18})")

#: `/projects/<id>/sources` — every citation behind one project, on its own page,
#: so the project page can show a few and link here. Same digits-only rule.
_PROJECT_SOURCES_PATH = re.compile(r"/projects/(\d{1,18})/sources")

#: `/companies/<slug>` — one company's campuses (`tracker.company`). Lowercase
#: letters, digits and hyphens only, and that is the defence: the slug reaches the
#: page shell's `<script>`, so nothing that could close a string may match.
_COMPANY_PATH = re.compile(r"/companies/([a-z0-9][a-z0-9-]{0,80})")

#: Every page of the console a sign-in may send somebody back to, whole paths.
APP_PATHS: frozenset[str] = frozenset({"/"} | {f"/{v}" for v in READ_VIEWS | ACCOUNT_VIEWS})

#: `/projects/<id>` as `next` may name it. `[0-9]`, not `\d`: `\d` also matches
#: Arabic-Indic and every other script's digits, which `int()` then accepts, and a
#: JSON body can carry any of them.
_NEXT_PROJECT = re.compile(r"/projects/([0-9]{1,18})")
_NEXT_PROJECT_SOURCES = re.compile(r"/projects/([0-9]{1,18})/sources")

#: The policy the public pages are served under, stricter than the console's.
#:
#: Scripts are `'self'` only: no public page has an inline `<script>` or an
#: `on…=` attribute, so nothing injected into one could run. `'unsafe-inline'`
#: survives for styles alone, because the drawing staggers its strokes with
#: `style="animation-delay:…"` attributes, and a style cannot run code.
#: `frame-ancestors 'none'` stops another site framing the sign-in form under a
#: page of its own.
PUBLIC_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; form-action 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
)

#: How the public pages and every redirect are cached: never. `no-transform` asks
#: a proxy not to rewrite the body — an edge that injects its own inline script
#: would have it blocked by `PUBLIC_CSP`, and the forms with it.
_PUBLIC_CACHE = "no-store, no-transform"


def safe_next(raw: object) -> str | None:
    """The console's own page path `raw` names, canonical, or None.

    An allowlist, not a parser: `//x`, `/\\x`, schemes, queries, CR/LF, `/api`,
    `/static` and the public pages are refused by not being members, so no
    spelling a browser would read as another host can survive it. Never stripped
    or otherwise normalised first — `//updates` stripped would be a redirect to a
    host called "updates".
    """
    if not isinstance(raw, str) or len(raw) > 64:
        return None
    if raw in APP_PATHS:
        return raw
    if raw == "/watch-for":
        # The Monitor page's old name, still in sign-in links already sent.
        return "/monitor"
    if match := _NEXT_PROJECT.fullmatch(raw):
        return f"/projects/{int(match.group(1))}"
    if match := _NEXT_PROJECT_SOURCES.fullmatch(raw):
        return f"/projects/{int(match.group(1))}/sources"
    if match := _COMPANY_PATH.fullmatch(raw):
        return f"/companies/{match.group(1)}"
    return None


def _app_path(route: str) -> str | None:
    """The canonical console page a request path names, or None if it names none.

    Decided by the path alone, never a database read: a signed-out request for a
    project that does not exist is answered exactly like one for a project that
    does, so a stranger cannot probe which ids exist.
    """
    page = route.strip("/")
    if page in READ_VIEWS or page in ACCOUNT_VIEWS:
        return "/" + page
    if page == "watch-for":
        # Monitor's old name, in every email sent before the rename. Signed out,
        # this is what turns it into a sign-in that lands on Monitor, not a 404.
        return "/monitor"
    if match := _PROJECT_PATH.fullmatch(route):
        return f"/projects/{int(match.group(1))}"
    if match := _PROJECT_SOURCES_PATH.fullmatch(route):
        return f"/projects/{int(match.group(1))}/sources"
    if match := _COMPANY_PATH.fullmatch(route):
        return f"/companies/{match.group(1)}"
    return None


def _git_dirs() -> tuple[Path, Path] | None:
    """`(where HEAD lives, where refs live)`, or None outside a checkout.

    The same directory twice in an ordinary checkout, and **two different ones in
    a worktree** — which is the whole reason this function exists. There, `.git`
    is a file holding `gitdir: <path>` rather than a directory, so reading
    `.git/HEAD` raises `NotADirectoryError` and the commit reads as unknown.

    That was harmless in production, which is an ordinary checkout, and corrosive
    everywhere else: this project is worked on in worktrees, so the health test
    failed on every run and the deploy runbook had to carve out an exception for
    it by name. A suite that is always one red is a suite nobody reads.

    **HEAD is per-worktree; refs are shared.** A worktree's gitdir holds its own
    `HEAD`, but `refs/heads/*` and `packed-refs` live in the common directory that
    its `commondir` file points at. Resolving a branch against the worktree's own
    gitdir finds nothing and falls through to the packed-refs scan, which then
    also finds nothing — so both paths are needed, not just the first.
    """
    dot = home() / ".git"
    if dot.is_dir():
        return dot, dot
    try:
        pointer = dot.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not pointer.startswith("gitdir: "):
        return None
    # Git writes this absolute in some versions and relative to the worktree in
    # others, so it is resolved against the worktree either way.
    gitdir = Path(pointer[len("gitdir: ") :].strip())
    if not gitdir.is_absolute():
        gitdir = home() / gitdir
    try:
        common = (gitdir / (gitdir / "commondir").read_text(encoding="utf-8").strip()).resolve()
    except OSError:
        common = gitdir
    return gitdir, common


@lru_cache(maxsize=1)
def deployed_commit() -> str | None:
    """The commit this process is serving, or None when there is no checkout.

    **Which version is in production is a question this system created.** Code
    now reaches the host by a poller rather than by a person, so "is my fix live
    yet?" has no answer at the keyboard — the deploy log is on the far side of an
    ssh, and a restart is not proof that the restart picked up the commit you
    meant.

    Read from `.git` directly rather than by running `git`: this is answered on a
    health check, and a subprocess per request is a cost with no return. Cached,
    because the answer cannot change without the process restarting — the
    deployer restarts it precisely so that it does.
    """
    found = _git_dirs()
    if found is None:
        return None
    gitdir, common = found
    try:
        ref = (gitdir / "HEAD").read_text(encoding="utf-8").strip()
        if ref.startswith("ref: "):
            name = ref[5:]
            target = common / name
            if target.is_file():
                return target.read_text(encoding="utf-8").strip()[:8]
            # A packed ref: the loose file is gone once `git gc` has run.
            packed = common / "packed-refs"
            for line in packed.read_text(encoding="utf-8").splitlines():
                if line.endswith(f" {name}"):
                    return line.split()[0][:8]
            return None
        return ref[:8]  # detached HEAD
    except OSError:
        return None


class Console:
    """Shared state one server instance hands to every request."""

    def __init__(
        self,
        db_path: Path,
        *,
        allow_ai: bool = True,
        allow_watch: bool = True,
        published: bool = False,
        docs_host: str | None = None,
        console_host: str | None = None,
        api_host: str | None = None,
        status_host: str | None = None,
        status_interval_s: int = 300,
    ) -> None:
        self.db_path = db_path
        #: The hostname on which this server is the reader documentation and
        #: nothing else, already checked by `docsite.hostname`. None serves the docs
        #: only under `/docs/`. See `Handler._docs`.
        self.docs_host = docs_host
        #: The console's own public hostname, for the docs' "Open the console" link
        #: when they are read on `docs_host`. Same check, same source (`.env`).
        self.console_host = console_host
        #: The hostname on which this server is the public API and nothing else
        #: (`Handler._public_api`). None serves the API only under `/api/v1/`.
        self.api_host = api_host
        #: Requests per API key per minute, in memory. See `publicapi.RateLimiter`.
        self.api_limiter = publicapi.RateLimiter()
        #: The hostname on which this server is the status page and nothing else
        #: (`Handler._status_site`). None serves it under `/status/` on any host.
        self.status_host = status_host
        #: Seconds between the status page's checks, which `serve` runs.
        self.status_interval_s = status_interval_s
        #: Where the checks are kept: `status.db`, beside the database and apart
        #: from it. See `webui/statussite.py` for why it is not a migration.
        self.status_store = statussite.Store(db_path.parent / "status.db")
        #: The pages and parts of rows this console could not build, kept there too.
        self.faults = faults.Faults(self.status_store)
        #: Whether this console was started behind a tunnel — on a public URL.
        #:
        #: **A published console requires a sign-in whatever the account count.**
        #: Behind a tunnel every request arrives from 127.0.0.1, so "reaching
        #: loopback already means having the machine" — the reason zero accounts
        #: may mean an open console — is simply false there. Startup already refused
        #: to publish with no accounts; this is the same rule held for the life of
        #: the process, because `tracker users rm` of the last account used to turn
        #: a published console into an open one within five seconds.
        self.published = published
        #: Whether the LLM panels — the briefing, `infer`, the capex overview —
        #: may run. They *read* a row and spend a token; `tracker infer` has never
        #: written its answer anywhere, which is why spending and writing were two
        #: flags rather than one even when this console could still write.
        self.allow_ai = allow_ai
        #: Whether the watchlist may be edited from the page.
        #:
        #: This is now the console's **only** write, and it is a narrow one: add or
        #: drop a row of `watch`, a statement about whose news to show, which no
        #: derived value reads and no ingest consults. Losing the table would lose a
        #: preference rather than a fact. `serve --no-watch-edits` turns it off for
        #: a deployment that wants the page strictly read-only.
        #:
        #: It still requires a session, and now requires more than that: an
        #: anonymous visitor to an open console has no list to edit, because a
        #: watchlist without an owner is the shared list that accounts exist to
        #: replace. See `Handler._watch`.
        self.allow_watch = allow_watch
        #: Sessions are also kept in the database, so a deploy's restart does not
        #: sign every reader out (`webui/sessions.py`).
        from tracker.webui.sessions import DatabaseSessions

        self.gate = Gate(store=DatabaseSessions(self))
        #: One engine, one version probe and one cache for the life of the process.
        #: See `webui/reads.py` for why each exists and what is never cached.
        self.reads = ReadSide(db_path)
        self._accounts_exist = False
        self._auth_checked_at = 0.0

    @contextmanager
    def read_session(self) -> Iterator[Any]:
        """A read-only session on the console's one engine.

        On the way out, any campus it built without a part of its row is written down
        (`webui/faults.py`), whichever page was asking.
        """
        with self.reads.session() as session:
            yield session
            self.faults.short(session)

    def cached(self, key: Hashable, compute: Callable[[], Any]) -> Any:
        """A reader-independent answer, recomputed only after the database changes.

        Never pass anything that depends on who is asking: the value is served to
        every account on the console. See `webui/reads.py`.
        """
        return self.reads.cached(key, compute)

    @contextmanager
    def write_session(self, *, busy_timeout_ms: int | None = None) -> Iterator[Any]:
        """A read-write session on an engine made for this one write, then disposed.

        The four writes a console performs — a watchlist edit, a `watch_all`
        toggle, a redeemed invite, a sign-in's last-seen stamp — each used
        `open_db(readonly=False)`, re-checking every migration per write, and the
        watchlist's never disposed its engine. The read engine has already checked
        the file, so this goes straight to `make_engine`; and it is thrown away
        after one write, so a shortened `busy_timeout` cannot leak into the next.
        """
        self.reads.engine()  # the file exists and its migrations are current
        engine = make_engine(self.db_path)
        try:
            with session_scope(engine) as session:
                if busy_timeout_ms is not None:
                    session.execute(text(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}"))
                yield session
        finally:
            engine.dispose()

    def close(self) -> None:
        """Release the engine and the probe. Safe to call twice."""
        self.reads.close()

    @property
    def schema_version(self) -> int:
        return self.reads.schema_version

    @property
    def auth_required(self) -> bool:
        """Whether anybody has to sign in.

        **Always, on a published console** — see `published`. On loopback, whether
        any account exists, and zero is the no-setup default a fresh install has.
        """
        return self.published or self.accounts_exist

    @property
    def accounts_exist(self) -> bool:
        """Whether any account exists.

        Read from the database rather than from a flag, because the answer is made
        by `tracker users add` in a *different process* and a console that had been
        told at startup would keep serving an open page until somebody restarted
        it. That is the trap this property exists to avoid.

        Cached for a few seconds, because `_authed` runs on every request including
        every static asset, and opening the database per file would be a real cost
        for an answer that changes about once. The staleness window is shorter than
        the time it takes to alt-tab to the browser after creating an account.

        A database that cannot be read at all is treated as **having** accounts, so
        a sign-in is required. The request is going to fail anyway, and the safe
        direction for a doubt about whether a password is needed is "yes".
        """
        now = time.monotonic()
        if now - self._auth_checked_at < AUTH_CACHE_S:
            return self._accounts_exist
        had = self._accounts_exist
        try:
            with self.read_session() as session:
                from tracker import accounts

                self._accounts_exist = accounts.any_exist(session)
        except Exception:  # a missing file, a pending migration, a locked database
            log.debug("console: could not count accounts; assuming a sign-in is needed")
            self._accounts_exist = True
        self._auth_checked_at = now
        if had and not self._accounts_exist and self.published:
            log.warning(
                "console: the last account was deleted; this published console now "
                "refuses every sign-in until `tracker users add` makes one"
            )
        return self._accounts_exist

    def send_mail(self, to: str, notice: Any, *, key: str | None = None) -> None:
        """Mail one account notice on a thread of its own, and return at once.

        **The form's answer must not wait on it**, for two reasons. A mail server
        taking ten seconds would be ten seconds of a spinner for somebody who only
        needs to be told to check their inbox. And the sign-up and forgot-password
        answers are worded to say nothing about which addresses exist; a response
        that took longer whenever an email went out would say it anyway.

        The thread also records how the email ended (`account_mail.send`), which is
        what puts one that never arrived into the next morning's alert.
        """
        from tracker import account_mail

        threading.Thread(
            target=account_mail.send,
            args=(to, notice),
            kwargs={"key": key, "record": self.write_session},
            daemon=True,
        ).start()

    def mail_ready(self) -> str | None:
        """The console's public address, if this console can mail links; else None.

        Links come only from `TRACKER_NOTIFY_CONSOLE_URL` — see `account_mail` for why
        never from the request — and need the Resend key and sender the morning email
        already uses.
        """
        from tracker.config import get_settings

        settings = get_settings()
        url = (settings.notify_console_url or "").strip()
        key = settings.resend_api_key
        if not url or not (key and key.get_secret_value().strip()):
            return None
        if not (settings.notify_from or "").strip():
            return None
        return url

    def account_holds(self, account_id: int, stamp: str) -> bool | None:
        """Whether a session's account still exists with the credential it signed in on.

        The question `Gate.session_for` puts to the database, at most once per
        session every `auth.SESSION_CONFIRM_S`. It exists because `tracker users
        rm` and `tracker users passwd` run in another process and cannot reach the
        gate's table — so without it a deleted account read every route but
        `/api/dataset` for the rest of its session.

        One primary-key read of one column. The stamp comparison is what makes it
        more than an existence check: see `accounts.session_stamp` for why the id
        alone cannot say whether the row is still the same person.

        `None` for "could not say" — a database error of the ordinary kind — and
        the gate refuses the request without dropping the session. A pending
        migration or a missing file is *not* swallowed: those propagate to the
        route's handler, which answers 503 with the fix, where a refusal here would
        have sent every reader to a sign-in form that cannot help them.
        """
        from sqlalchemy import select

        from tracker import accounts
        from tracker.models import Account

        try:
            with self.read_session() as session:
                row = session.execute(
                    select(
                        Account.password_hash,
                        Account.session_epoch,
                        Account.disabled_at,
                        Account.approved_at,
                    ).where(Account.id == account_id)
                ).first()
        except OperationalError:
            log.warning("console: could not re-read account %d; refusing this request", account_id)
            return None
        if row is None or row.disabled_at is not None or row.approved_at is None:
            return False
        return hmac.compare_digest(
            accounts.session_stamp(row.password_hash, row.session_epoch or 0), stamp
        )


class Handler(BaseHTTPRequestHandler):
    console: Console  # set by serve()
    server_version = f"dc-tracker/{__version__}"
    protocol_version = "HTTP/1.1"
    #: `StreamRequestHandler.setup` applies it to the socket. See `REQUEST_TIMEOUT_S`.
    timeout = REQUEST_TIMEOUT_S

    # --- plumbing ---------------------------------------------------------

    def log_message(self, fmt: str, *args: Any) -> None:
        log.debug("%s - %s", self.address_string(), fmt % args)

    def handle_one_request(self) -> None:
        """One request off the socket, and a quiet end when the peer has hung up.

        The stdlib reads the next request line before any `do_*` method runs, so a
        peer that resets a keep-alive connection *between* requests — a tab
        closed, a client that closes with part of a response unread — raised out
        of `readline`, past every handler here, and socketserver printed "Exception
        occurred during processing of request" with a traceback for it. There is
        nothing to answer and nobody to answer it to; `TimeoutError` the stdlib
        already handles the same way.
        """
        try:
            super().handle_one_request()
        except ConnectionError:
            log.debug("%s: connection dropped between requests", self.address_string())
            self.close_connection = True

    def _send(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        cache: str = "no-store",
        extra: dict[str, str] | None = None,
        csp: str | None = None,
    ) -> None:
        if len(body) >= GZIP_MIN and "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, 6)
            encoding = "gzip"
        else:
            encoding = None
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        # The page loads only same-origin vendored files; say so, so a stray CDN
        # URL creeping into the front end fails loudly in the console instead of
        # quietly reintroducing a network dependency.
        #
        # `frame-src 'self' https:` is the single deliberate exception, and it is
        # scoped as narrowly as the feature allows. The sources modal frames two
        # things: our own reader view at `/api/article`, and — behind a second tab
        # — the publisher's live page. Everything else stays shut: scripts, styles,
        # fonts, images and `connect-src` are all still same-origin, so this widens
        # what the page may *display* and nothing it may load or call.
        #
        # **`'self'` is listed explicitly and has to be.** Naming `frame-src` at
        # all replaces the fallback chain to `default-src`, so `frame-src https:`
        # alone silently forbade our own same-origin reader frame — the browser
        # blocked it and the modal came up empty.
        #
        # It buys less than it looks like. Publishers that send `X-Frame-Options`
        # or their own `frame-ancestors` still refuse, and no header of ours can
        # override theirs — see `ArticleModal` in app.js for what is shown instead.
        #
        # **`csp` replaces this policy rather than adding to it, and that is not a
        # convenience.** A response carrying two CSP headers is held to *both*: the
        # browser intersects them. The reader view needs `img-src https:` and the
        # console's policy says `img-src 'self'`, so appending a second header
        # would leave an intersection permitting no images at all — a stricter
        # result than either policy asks for, arrived at silently.
        self.send_header(
            "Content-Security-Policy",
            csp
            or (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                "script-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "font-src 'self'; connect-src 'self'; frame-src 'self' https:"
            ),
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        if encoding:
            self.send_header("Content-Encoding", encoding)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(
        self, payload: Any, status: int = 200, *, extra: dict[str, str] | None = None
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra=extra)

    def _error(self, status: int, message: str, *, close: bool = False) -> None:
        """Send an error, and never become one.

        This is called from inside `except` blocks. If the peer has already gone —
        which is exactly the situation that lands here most often — writing the
        response raises a second time, out of an exception handler, and escapes to
        socketserver as an unhandled error. That is the second traceback in the
        report that started this: one for the aborted stream, one for the failed
        attempt to apologise for it. A peer that stopped reading (the socket timed
        out) is the same case.

        `close` ends the connection after this response. `send_header` notices a
        `Connection: close` and stops the keep-alive loop, which is what a refusal
        of an unread body needs.
        """
        try:
            self._json(
                {"error": message}, status=status, extra={"Connection": "close"} if close else None
            )
        except (ConnectionError, TimeoutError):
            log.debug("could not send %d to a client that had already gone", status)

    def _body(self) -> dict[str, Any]:
        """The request body as a JSON object, or `_BodyRefused` before reading it.

        **Every check happens on the headers, before a byte of the body is read**,
        because this runs ahead of the origin check and the sign-in: whatever it
        does, anybody can make it do. A negative length used to reach
        `rfile.read(-1)` — read to end of stream, holding the thread until the
        client let go — and an unbounded one was allocated in full. The digits
        rule rejects both, and anything else `int()` would have been lenient about.

        No length at all is an empty body, as before, *unless* the client says it
        is sending one another way: a chunked body cannot be read here, and
        treating it as empty answered the request and then parsed the chunks as the
        next one.
        """
        if self.headers.get("Transfer-Encoding"):
            raise _BodyRefused(
                411, "send the request body with a Content-Length; chunked bodies are not read"
            )
        declared = self.headers.get("Content-Length")
        if declared is None:
            return {}
        digits = declared.strip()
        if not (digits.isascii() and digits.isdigit()):
            raise _BodyRefused(400, "Content-Length must be a whole number of bytes")
        length = int(digits)
        if length > MAX_BODY:
            raise _BodyRefused(
                413,
                f"no route here takes a body over {MAX_BODY // 1024} KB; this one is {length:,}",
            )
        if not length:
            return {}
        raw = self.rfile.read(length)
        if len(raw) < length:
            raise _BodyRefused(400, "the request body ended before its Content-Length")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ValueError("request body is not valid JSON") from None
        if not isinstance(data, dict):
            raise ValueError("request body must be a JSON object")
        return data

    # --- the gate ---------------------------------------------------------

    @property
    def _session(self) -> str | None:
        return cookie_value(self.headers.get("Cookie"))

    @property
    def _account_id(self) -> int | None:
        """Which account this request is, or None for nobody.

        None means two different things and the caller has to know which: on a
        console with no accounts it means "anonymous, and that is allowed"; on one
        with accounts it means "not signed in". `_authed` is the question that
        distinguishes them, and it is the only one the routing asks.

        **Confirmed against the account row, not only looked up in the gate.** A
        session outlives nothing its account does: deleted, re-passworded, or its
        id handed to somebody new, and the next request that finds the
        confirmation older than `auth.SESSION_CONFIRM_S` drops it. See
        `Console.account_holds`.
        """
        return self.console.gate.session_for(self._session, confirm=self.console.account_holds)

    @property
    def _authed(self) -> bool:
        """Whether this request may be served at all.

        An open console — no accounts at all — serves everybody, exactly as an
        unset `TRACKER_CONSOLE_PASSWORD` did before accounts existed: reaching
        loopback already means having the machine, and publishing is what refuses
        (see `cli._console_accounts`). Once one account exists, every route needs
        a session whose account still exists, except the public pages and
        `assets.PUBLIC_STATIC` (see `_unauthenticated`). Every other static file
        and the health check are included, so a deleted account loses the page
        shell along with the data.
        """
        if not self.console.auth_required:
            return True
        return self._account_id is not None

    def _client(self) -> str:
        """Who is knocking, for the lockout counter.

        Behind a tunnel every request arrives from 127.0.0.1, so the socket
        address would put the whole internet in one bucket — which is not wrong
        so much as blunt. `CF-Connecting-IP` is trusted *only* when the socket is
        loopback, i.e. when the request really did come through the local
        cloudflared process; a header on a direct connection is ignored.
        """
        peer = self.client_address[0]
        if peer in {"127.0.0.1", "::1"}:
            forwarded = (
                self.headers.get("CF-Connecting-IP")
                or self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            )
            if forwarded:
                return forwarded
        return peer

    def _https(self) -> bool:
        """Whether the browser reached us over TLS, for the Secure cookie flag."""
        return (self.headers.get("X-Forwarded-Proto") or "").lower() == "https"

    def _set_session_cookie(self, token: str | None) -> dict[str, str]:
        if token is None:
            value = f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"
        else:
            # SameSite=Lax is doing real work: it is what stops another site
            # POSTing to /api/run with this cookie attached. HttpOnly keeps it
            # out of reach of any script that gets injected into the page.
            value = f"{COOKIE}={token}; Path=/; Max-Age={self.console.gate.session_ttl}; HttpOnly; SameSite=Lax"
        if self._https():
            value += "; Secure"
        return {"Set-Cookie": value}

    def _same_origin(self) -> bool:
        """Reject a cross-site state-changing request outright.

        SameSite=Lax already blocks the cookie on a cross-site POST, so this is
        the second lock rather than the first. Requests with no Origin at all
        (curl, the tests) are allowed: the cookie is the credential, and refusing
        them would break scripting the console without adding safety.
        """
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("Host", "")
        return urlsplit(origin).netloc == host

    # --- routes -----------------------------------------------------------

    def do_GET(self) -> None:  # BaseHTTPRequestHandler's naming contract
        parsed = urlsplit(self.path)
        route, query = parsed.path, parse_qs(parsed.query)
        try:
            # Before the sign-in, because the docs are for anybody and the API has
            # keys of its own; and before the console's routes, because on either
            # hostname nothing else answers.
            # The API first: on its own hostname it claims every path, including
            # `/docs/`, so nothing but the API ever answers there.
            if self._foreign_host(route, query):
                return None
            if self._public_api(route, query) or self._docs(route) or self._status_site(route):
                return None
            if not self._authed:
                return self._unauthenticated(route, query)
            self._route_get(route, query)
        except MigrationError as exc:
            self._error(503, str(exc))
        except FileNotFoundError as exc:
            self._error(503, str(exc))
        except (ConnectionError, TimeoutError):
            # The tab closed mid-response, or stopped reading for longer than
            # `REQUEST_TIMEOUT_S`. Must stay ahead of the catch-all below: that one
            # tries to send a 500, and sending anything down a socket the peer has
            # already dropped raises again — which is what escaped to socketserver
            # and printed a second traceback under "Exception occurred during
            # processing of request".
            log.debug("GET %s: client went away", route)
        except ImportError as exc:
            self._stale_source(f"GET {route}", exc)
        except Exception as exc:
            log.exception("GET %s failed", route)
            if not (isinstance(exc, OperationalError) and _database_busy(exc)):
                self.console.faults.request(route, exc)
            self._error(500, "internal error; see the server log")

    do_HEAD = do_GET

    #: What a lazily-imported module failing to import almost always means here.
    #:
    #: This server reads its Python once, at startup, and its static files and
    #: migrations from disk on every request. Update the tree underneath a running
    #: instance — a merge, a pull — and the process is half of each: modules loaded
    #: at startup stay yesterday's, and any module first imported *after* the change
    #: is loaded fresh from today's files. The two then disagree.
    #:
    #: Observed exactly once and reported as a database fault, which cost an hour:
    #: a console published at 23:19 answered `/api/dataset` with "internal error"
    #: the next day. `capex` had never been imported, so the first request after
    #: the merge loaded the new one, which imports `tracker.pairs`, which imports
    #: `NotDuplicate` from a `tracker.models` that had been in memory since the
    #: previous evening and did not have it. Nothing was wrong with the database;
    #: it was read successfully on the same request.
    #:
    #: An `ImportError` reaching this handler is very nearly diagnostic: every
    #: import this codebase performs at request time is of a module that ships
    #: beside it, so the only ways to fail are a broken install — which would not
    #: have started — or a tree that moved.
    def _stale_source(self, what: str, exc: ImportError) -> None:
        log.exception("%s failed on an import; the source tree changed underneath", what)
        self._error(
            503,
            f"{exc}\n\n"
            "The console's source changed on disk after this process started, so its "
            "modules no longer agree with each other. Nothing is wrong with the "
            "database. Restart the console and this goes away.",
        )

    def _unauthenticated(self, route: str, query: dict[str, list[str]]) -> None:
        """What a request with no session gets: a public page, a public file, or a 401.

        In this order, and each rule is an exact comparison against a list rather
        than a pattern, so nothing added to the tree later becomes public by being
        put in the right directory:

        ================================  =========================================
        ``/api``, ``/api/*``              401 "sign in first"
        ``/static/<PUBLIC_STATIC entry>`` the file — two written for strangers
                                          (`public/site.css`, `public/site.js`) and
                                          the three Latin fonts they use
        ``/static/*`` otherwise           401
        a `PUBLIC_PAGES` route            that page (`_public_page`)
        ``/login``, ``/signup``           303 to `/signin`, `/register`
        a console page                    303 `/signin?next=<that page>`
        anything else                     the 404 page, as a 404
        ================================  =========================================

        **Why each public file is safe to hand to anybody.** The pages are fixed
        bytes plus asset stamps: nothing from the request, the database or the
        environment reaches them, so they describe nothing about the data and
        cannot reflect a crafted link back. `site.css` and `site.js` were written
        for those pages and carry no console code; the fonts are typefaces.

        The `/static/` path is compared **exactly as sent** — `urlsplit` does not
        percent-decode — and before the filesystem is touched. That matters on the
        case-folding filesystems both machines have, where `/static/PUBLIC/site.css`
        would resolve to a real file.

        `/api/` and `/static/` get a 401 rather than a page. Answering HTML with a
        200 to a request for `app.js` withholds the asset, which is the security
        part, but it also hands a browser a page where it asked for a script — so a
        session that expires mid-visit fails as a parse error instead of as "you are
        signed out". A signed-out console page is a redirect rather than a 401
        because a person, not a script, is on the other end of it.
        """
        if route == "/api" or route.startswith("/api/"):
            return self._error(401, "sign in first")
        if route.startswith("/static/"):
            relative = route[len("/static/") :]
            if relative in assets.PUBLIC_STATIC:
                return self._static(relative, query, anonymous=True)
            return self._error(401, "sign in first")
        page = route.strip("/")
        if page in assets.PUBLIC_PAGES:
            return self._public_page(page, query)
        if page == "login":
            return self._redirect("/signin")
        if page == "signup":
            return self._redirect("/register")
        if page == "help":
            return self._redirect(self._docs_home())
        if app := _app_path(route):
            return self._redirect("/signin?next=" + quote(app, safe="/"))
        self._serve_public(assets.NOT_FOUND_PAGE, status=404)

    def _docs(self, route: str) -> bool:
        """Answer `route` as the reader documentation if it is theirs. True if handled.

        ===========================  ============================================
        on the docs hostname         the whole host is the docs; nothing else
        anywhere else, ``/docs/*``   the same site, for a machine with no tunnel
        anywhere else, otherwise     not the docs: False, and routing goes on
        ===========================  ============================================

        Within the site, by the path after its base:

        ===================================  ======================================
        ``/``, ``/<lang>/``                  the shell, which opens that language's
                                             first page
        ``/<lang>/<slug>``                   the shell, or the shell with a 404 when
                                             the manifest has no such page
        ``/content/<file>``                  a content file in `docsite.site().files`
        ``/static/<PUBLIC_STATIC entry>``    on the docs hostname only, the file
        anything else                        the shell with a 404
        ===================================  ======================================

        Public for everybody, signed in or not, and safe to be: the shell is fixed
        bytes plus asset stamps and a base chosen here from two literals; the
        content is Markdown the repo ships, rendered by the browser with every
        character escaped. Nothing from the request reaches a response but the
        choice of file, and that choice is an exact match against the manifest —
        or, for the changelog's parts, a number checked against how many there are.
        """
        role = self._host_role()
        on_docs_host = role == "docs"
        if role in ("api", "status"):
            return False
        if on_docs_host:
            base, rest = "/", route
        elif route == "/docs":
            self._redirect("/docs/")
            return True
        elif route.startswith("/docs/"):
            base, rest = "/docs/", route[len("/docs") :]
        else:
            return False

        parts = [part for part in rest.split("/") if part]
        if not parts:
            self._docs_shell(base)
        elif parts[0] == "content" and len(parts) >= 2:
            self._docs_content("/".join(parts[1:]))
        elif parts[0] == "static" and on_docs_host:
            relative = rest[len("/static/") :]
            if relative in assets.PUBLIC_STATIC:
                self._static(relative, None, anonymous=True)
            else:
                self._error(404, "not part of the documentation")
        elif (len(parts) == 1 and parts[0] in docsite.LANGUAGES) or (
            len(parts) == 2 and docsite.is_page(parts[0], parts[1])
        ):
            self._docs_shell(base)
        else:
            self._docs_shell(base, status=404)
        return True

    def _host_role(self) -> str | None:
        """Which public site the request's hostname is — `"docs"`, `"api"`,
        or `"status"` — or None for the console's own address."""
        host = docsite.request_host(self.headers.get("Host"))
        for role, configured in (
            ("docs", self.console.docs_host),
            ("api", self.console.api_host),
            ("status", self.console.status_host),
        ):
            if configured and host == configured:
                return role
        return None

    def _api_home(self) -> str:
        """The API's base address: the API hostname if there is one."""
        return f"https://{self.console.api_host}/v1" if self.console.api_host else "/api/v1"

    def _api_json(
        self, payload: dict[str, Any], *, status: int = 200, extra: dict[str, str] | None = None
    ) -> None:
        """One API answer: JSON, never cached, never indexed."""
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        headers = {"X-Robots-Tag": "noindex", **(extra or {})}
        self._send(status, body, "application/json; charset=utf-8", cache="no-store", extra=headers)

    def _api_key(self) -> str | None:
        """The key a request presents: `Authorization: Bearer <key>`, or `X-API-Key`.

        Never a query parameter: a key in a URL ends up in logs, browser history
        and every proxy between the caller and here.
        """
        auth = (self.headers.get("Authorization") or "").strip()
        if auth[:7].lower() == "bearer ":
            return auth[7:].strip() or None
        return (self.headers.get("X-API-Key") or "").strip() or None

    def _public_api(self, route: str, query: dict[str, list[str]]) -> bool:
        """Answer `route` as the public API if it is the API's. True if handled.

        ===========================  ============================================
        on the API hostname          the whole host is the API, at `/v1/...`
        anywhere else, `/api/v1/*`   the same API, for a machine with no tunnel
        anywhere else, otherwise     not the API: False, and routing goes on
        ===========================  ============================================

        A key (`apikeys.verify`) is needed for everything but the index and
        `health`, and is rate limited per key. The console's session cookie is
        never consulted: a key is the only credential, so a page on another site
        cannot read the API with a reader's session.
        """
        role = self._host_role()
        if role in ("docs", "status"):
            return False
        if role == "api":
            if route in {"", "/"}:
                self._redirect("/v1")
                return True
            if route != "/v1" and not route.startswith("/v1/"):
                self._api_json(
                    publicapi.ApiError(404, "not_found", "the API lives under /v1").as_json(),
                    status=404,
                )
                return True
            prefix, rest = "/v1", route[len("/v1") :]
        elif route == "/api/v1" or route.startswith("/api/v1/"):
            prefix, rest = "/api/v1", route[len("/api/v1") :]
        else:
            return False
        parts = tuple(part for part in rest.split("/") if part)
        try:
            self._api_answer(prefix, parts, query)
        except publicapi.ApiError as exc:
            self._api_json(exc.as_json(), status=exc.status, extra=exc.headers)
        return True

    def _api_answer(self, prefix: str, parts: tuple[str, ...], query: dict[str, list[str]]) -> None:
        """Check the key, take a token, and send the endpoint's answer."""
        from tracker import __version__ as version

        # The index and health are open; everything else, a key.
        is_open = len(parts) <= 1 and (parts[0] if parts else "") in publicapi.OPEN
        caller = None if is_open else self._api_caller()
        extra: dict[str, str] = {}
        if caller is not None:
            allowed, remaining, retry = self.console.api_limiter.take(caller.key_id)
            extra = {
                "X-RateLimit-Limit": str(self.console.api_limiter.per_minute),
                "X-RateLimit-Remaining": str(remaining),
            }
            if not allowed:
                raise publicapi.ApiError(
                    429,
                    "rate_limited",
                    f"more than {publicapi.RATE_PER_MINUTE} requests a minute",
                    headers={**extra, "Retry-After": str(retry)},
                )

        req = publicapi.Request(parts=parts[1:], query=query, caller=caller, prefix=prefix)
        if not parts:
            return self._api_json(publicapi.index(prefix, self._docs_home() + "en/api"))
        if parts == ("health",):
            return self._api_json({"status": "ok", "version": version})
        if parts == ("capex",):
            payload, _positions = self._capex_bundle()
            return self._api_json(publicapi.capex(payload), extra=extra)
        # A company's figures are counted from the cached capex rollup, read before
        # the session opens so the two reads do not nest.
        tally = self._capex_tally() if len(parts) == 2 and parts[0] == "companies" else None
        with self.console.read_session() as session:
            if parts == ("me",):
                answer = publicapi.me(session, req)
            elif parts == ("projects",):
                answer = publicapi.projects(session, req)
            elif len(parts) == 2 and parts[0] == "projects":
                answer = {
                    "data": publicapi.project_detail(publicapi._project(session, parts[1]), prefix)
                }
            elif len(parts) == 3 and parts[0] == "projects" and parts[2] == "sources":
                project = publicapi._project(session, parts[1])
                answer = {"project_id": project.id, "data": publicapi.project_sources(project)}
            elif len(parts) == 3 and parts[0] == "projects" and parts[2] == "facts":
                project = publicapi._project(session, parts[1])
                answer = {
                    "project_id": project.id,
                    "data": publicapi.project_facts(session, project),
                }
            elif len(parts) == 2 and parts[0] == "companies":
                answer = {"data": publicapi.company(session, parts[1], prefix, tally=tally)}
            elif parts == ("updates",):
                answer = publicapi.updates(session, req)
            elif parts == ("conditions",):
                answer = publicapi.conditions_list(session, req)
            elif len(parts) == 2 and parts[0] == "conditions":
                answer = {"data": publicapi.condition_detail(session, parts[1], prefix)}
            else:
                raise publicapi.ApiError(
                    404, "not_found", f"no endpoint {prefix}/{'/'.join(parts)}"
                )
        self._api_json(answer, extra=extra)

    def _api_caller(self) -> Any:
        """The verified caller, or a 401. Records the key's use, at most every 10 min."""
        from tracker import apikeys

        key = self._api_key()
        if not key:
            raise publicapi.ApiError(
                401, "key_required", "send your API key as 'Authorization: Bearer <key>'"
            )
        with self.console.read_session() as session:
            caller = apikeys.verify(session, key)
        if caller is None:
            raise publicapi.ApiError(401, "key_invalid", "that API key is not valid or was revoked")
        if not caller.allowed:
            raise publicapi.ApiError(
                403,
                "api_access_off",
                "API access is off for this key's account; an administrator can turn it on",
            )
        if apikeys.needs_touch(caller.last_used_at):
            # Best effort: a read must not fail because the nightly loop is writing.
            try:
                with self.console.write_session(busy_timeout_ms=250) as session:
                    apikeys.touch(session, caller.key_id)
            except OperationalError as exc:
                if not _database_busy(exc):
                    raise
        return caller

    def _docs_home(self) -> str:
        """Where `/help` sends a reader: the docs hostname if there is one."""
        return f"https://{self.console.docs_host}/" if self.console.docs_host else "/docs/"

    def _docs_shell(self, base: str, *, status: int = 200) -> None:
        """The docs page shell under `PUBLIC_CSP`, told its base by a `dc-base` meta.

        A meta rather than `<base href>`: `PUBLIC_CSP` says `base-uri 'none'`, which
        a browser obeys by ignoring the element, and loosening the policy for one
        page would be the wrong trade. The viewer builds every address from it.

        `base` is one of two literals, `"/"` or `"/docs/"`, never request text.
        """
        path = assets.PUBLIC_ROOT / assets.DOCS_SHELL
        if not path.is_file():
            return self._error(500, "the documentation's page shell is missing from this install")
        # The console is the same host under `/docs/`, and another host on the docs
        # hostname — named only if `.env` names it, else the link is the docs' home.
        if base == "/":
            console = f"https://{self.console.console_host}/" if self.console.console_host else "/"
        else:
            console = "/"
        html = (
            assets.stamp(path.read_text(encoding="utf-8"))
            .replace(
                '<meta name="dc-base" content="/">', f'<meta name="dc-base" content="{base}">', 1
            )
            .replace(
                '<meta name="dc-console" content="/">',
                f'<meta name="dc-console" content="{console}">',
                1,
            )
            # The API's address, which the pages write as `{{api}}`. From `.env`
            # through `docsite.hostname`, so it is a checked hostname, not request text.
            .replace(
                '<meta name="dc-api" content="/api/v1">',
                f'<meta name="dc-api" content="{self._api_home()}">',
                1,
            )
            # The status page, written `{{status}}`.
            .replace(
                '<meta name="dc-status" content="/status/">',
                f'<meta name="dc-status" content="{self._site_link(self.console.status_host, "/status/")}">',
                1,
            )
        )
        self._send(
            status,
            html.encode("utf-8"),
            "text/html; charset=utf-8",
            cache=_PUBLIC_CACHE,
            csp=PUBLIC_CSP,
            extra={"Referrer-Policy": "no-referrer"},
        )

    def _docs_content(self, relative: str) -> None:
        """One file of the docs' content, if the manifest names it.

        `no-cache` rather than a version stamp: the browser asks again each load
        and a deploy's edits show at once, which matters more for a page of prose
        than the few kilobytes a cache would save.
        """
        if relative == "changelog.json" or relative.startswith("changelog/"):
            return self._docs_changelog(relative)
        try:
            path = docsite.content(relative)
        except (OSError, ValueError) as exc:
            log.error("docs: the manifest cannot be read: %s", exc)
            return self._error(500, "the documentation's manifest is broken")
        if path is None:
            return self._error(404, "not part of the documentation")
        kind = (
            "text/markdown; charset=utf-8"
            if path.suffix == ".md"
            else "application/json; charset=utf-8"
        )
        self._send(200, path.read_bytes(), kind, cache="no-cache", csp=PUBLIC_CSP)

    def _docs_changelog(self, relative: str) -> None:
        """The changelog behind the release notes: its index, or one part of it.

        ``changelog.json`` is the index the page loads first — every change's title,
        group and day, none of its text; ``changelog/<n>.json`` is part *n*'s entries,
        fetched when a reader opens one of them (`docsite.parse_changelog`). The part
        is a number compared against the parts there are, so no request text reaches
        the filesystem.
        """
        log = docsite.changelog()
        if log is None:
            return self._error(404, "this install has no changelog")
        if relative == "changelog.json":
            payload: dict[str, Any] = log.index()
        else:
            match = re.fullmatch(r"changelog/(\d{1,4})\.json", relative)
            if match is None or int(match.group(1)) >= len(log.parts):
                return self._error(404, "not part of the documentation")
            n = int(match.group(1))
            payload = {"id": n, "entries": list(log.parts[n].entries)}
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(200, body, "application/json; charset=utf-8", cache="no-cache", csp=PUBLIC_CSP)

    # --- hostnames this server does not serve -----------------------------------------

    @staticmethod
    def _is_address(host: str) -> bool:
        """Whether a request's host is an IP address (`[::1]:8765` included), not a name."""
        literal = host[1 : host.find("]")] if host.startswith("[") else host
        try:
            ipaddress.ip_address(literal)
        except ValueError:
            return False
        return True

    def _foreign_host(self, route: str, query: dict[str, list[str]]) -> bool:
        """Send a request for a hostname this server does not serve to the console.

        Every hostname routed to the tunnel reaches this process, including one whose
        site has been taken down while its DNS record still points here — the public
        map's, retired on 2026-10-17. Answering it as the console would serve the
        sign-in page, and set its cookie, under a name that is not the console's. So
        once the console's own hostname is known, any other *name* that is not one of
        this server's sites is redirected to the same path on the console. An address
        is never redirected (the deployer's health check asks `127.0.0.1`), and nor is
        `localhost`; with no console hostname set — a laptop, a quick tunnel — nothing
        is.

        Temporary (307), not permanent: the rule is about every unknown name, and a
        browser keeps a permanent redirect long after a hostname is given a site of
        its own.
        """
        console = self.console
        if not console.console_host:
            return False
        host = docsite.request_host(self.headers.get("Host"))
        known = {console.console_host, console.docs_host, console.api_host, console.status_host}
        if host in known or host in ("", "localhost") or self._is_address(host):
            return False
        target = f"https://{console.console_host}{route}"
        if query:
            from urllib.parse import urlencode

            target += "?" + urlencode(query, doseq=True)
        self._send(
            307,
            b"",
            "text/plain; charset=utf-8",
            cache=_PUBLIC_CACHE,
            extra={"Location": target},
        )
        return True

    # --- the status page ---------------------------------------------------------------

    def _public_site(self, role: str, route: str) -> tuple[str, str] | None:
        """(base, the path below it) when `route` belongs to the `role` site, else None.

        The same two addresses as the docs: on its own hostname the whole host is
        the site and nothing else answers; anywhere else it is under `/<role>/`.
        """
        current = self._host_role()
        if current == role:
            return "/", route or "/"
        if current is not None:
            return None
        prefix = role
        if route == f"/{prefix}":
            return f"/{prefix}/", ""
        if route.startswith(f"/{prefix}/"):
            return f"/{prefix}/", route[len(prefix) + 1 :]
        return None

    def _site_link(self, host: str | None, fallback: str) -> str:
        """Another public site's address: its hostname if `.env` names one."""
        return f"https://{host}/" if host else fallback

    def _status_site(self, route: str) -> bool:
        """Answer `route` as the status page if it is the status page's. True if handled.

        ``/`` is the page, ``/status.json`` its numbers, ``/static/<public file>`` on
        the status hostname its assets; anything else is a 404. Public, never
        indexed, and nothing from the request reaches a response but the choice
        among those.
        """
        found = self._public_site("status", route)
        if found is None:
            return False
        base, rest = found
        if base != "/" and rest == "":
            self._redirect(base)
            return True
        parts = [part for part in rest.split("/") if part]
        noindex = {"X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer"}
        if not parts:
            self._public_shell(
                assets.STATUS_SHELL,
                {"dc-base": base, **self._site_links()},
                extra=noindex,
            )
        elif parts == ["status.json"]:
            body = json.dumps(self._status_payload(), ensure_ascii=False).encode("utf-8")
            self._send(
                200,
                body,
                "application/json; charset=utf-8",
                cache="no-cache",
                csp=PUBLIC_CSP,
                extra={**noindex, "Access-Control-Allow-Origin": "*"},
            )
        elif (
            parts[0] == "static" and base == "/" and rest[len("/static/") :] in assets.PUBLIC_STATIC
        ):
            self._static(rest[len("/static/") :], None, anonymous=True)
        else:
            self._error(404, "not part of the status page")
        return True

    def _site_links(self) -> dict[str, str]:
        """The other public sites' addresses, for a page's `dc-*` metas."""
        console = self.console
        return {
            "dc-console": self._site_link(console.console_host, "/"),
            "dc-docs": self._docs_home(),
            "dc-api": self._api_home(),
            "dc-status": self._site_link(console.status_host, "/status/"),
        }

    def _status_payload(self) -> dict[str, Any]:
        """The status page's numbers, reused for half a minute."""
        from tracker.config import home

        console = self.console
        hosts = {
            "console": console.console_host,
            "api": console.api_host,
            "docs": console.docs_host,
        }
        checked = [service for service, _url in statussite.targets(hosts)]

        def fresh() -> dict[str, Any]:
            return statussite.payload(
                console.status_store,
                services=checked,
                interval_s=console.status_interval_s,
                nights=statussite.read_nights(home() / "data" / "runs"),
                data=self._freshness(),
                links={s: f"https://{h}/" if h else None for s, h in hosts.items()},
            )

        return statussite.cached(tuple(checked), fresh)

    def _freshness(self) -> dict[str, Any]:
        """When the data last moved (`statussite.freshness`), or nothing if unreadable."""
        try:
            with self.console.read_session() as session:
                return statussite.freshness(session)
        except Exception:  # the page must render when the database cannot be read
            log.exception("status: the database could not be read")
            return {"campuses": None, "last_read_at": None, "last_change_at": None}

    def _map_summary(self) -> dict[str, Any]:
        """The Map view's figures (`mapsummary.build`), recomputed when the data changes."""

        def fresh() -> dict[str, Any]:
            tally = self._capex_tally()
            with self.console.read_session() as session:
                return mapsummary.build(session, tally=tally)

        return self.console.cached(("map-summary",), fresh)

    def _public_shell(
        self,
        name: str,
        metas: dict[str, str],
        *,
        fill: dict[str, str] | None = None,
        extra: dict[str, str] | None = None,
    ) -> None:
        """A public page shell under `PUBLIC_CSP`, its `dc-*` metas filled in.

        Each meta is written `<meta name="dc-x" content="">` in the shell and given
        its value here — a checked hostname from `.env` or a literal, escaped all
        the same. `fill` replaces placeholder comments with markup built here.
        """
        path = assets.PUBLIC_ROOT / name
        if not path.is_file():
            return self._error(500, f"the page shell {name} is missing from this install")
        page = assets.stamp(path.read_text(encoding="utf-8"))
        for meta, value in metas.items():
            page = page.replace(
                f'<meta name="{meta}" content="">',
                f'<meta name="{meta}" content="{html_escape(value)}">',
                1,
            )
        for marker, markup in (fill or {}).items():
            page = page.replace(marker, markup, 1)
        self._send(
            200,
            page.encode("utf-8"),
            "text/html; charset=utf-8",
            cache=_PUBLIC_CACHE,
            csp=PUBLIC_CSP,
            extra=extra,
        )

    def _public_page(self, page: str, query: dict[str, list[str]]) -> None:
        """One of `assets.PUBLIC_PAGES`, after the two checks its address needs.

        A `next` that `safe_next` refuses is dropped by a redirect to the bare
        page, so a crafted link visibly loses its payload rather than carrying it
        into a form that would quietly ignore it.

        A mailed link opens `/reset` or `/confirm`, and neither spends its token on
        load: the GET serves fixed bytes, and the page posts the token only when
        the person presses its button. A GET that spent it would be spent by the
        first mail scanner to open the link, before the person ever saw it — and
        `/confirm` used to post on load, so a scanner that runs scripts confirmed
        the address for them. Served signed in too: the link is somebody's whether
        or not this browser is. With no token at all there is nothing to do there,
        so each goes to the page that gets one.
        """
        if (
            page in {"signin", "register"}
            and "next" in query
            and safe_next(query["next"][0]) is None
        ):
            return self._redirect("/" + page)
        if page in {"reset", "confirm"} and not (query.get("t") or [""])[0]:
            return self._redirect("/forgot" if page == "reset" else "/signin")
        self._serve_public(assets.PUBLIC_PAGES[page], vary=page in {"", "index.html"})

    def _serve_public(self, name: str, *, status: int = 200, vary: bool = False) -> None:
        """Send one public page under `PUBLIC_CSP`, never cached, no referrer.

        `vary` is for the front page: `/` is that page for a stranger and the
        console for a reader, so it says the answer depends on the cookie.
        """
        path = assets.PUBLIC_ROOT / name
        if not path.is_file():
            return self._error(500, "the console's public pages are missing from this install")
        html = assets.stamp(path.read_text(encoding="utf-8"))
        extra = {"Referrer-Policy": "no-referrer"}
        if vary:
            extra["Vary"] = "Cookie"
        self._send(
            status,
            html.encode("utf-8"),
            "text/html; charset=utf-8",
            cache=_PUBLIC_CACHE,
            csp=PUBLIC_CSP,
            extra=extra,
        )

    def _redirect(self, location: str) -> None:
        """A 303 to `location`, with a body length, so keep-alive keeps working.

        Built on `_send` for the `Content-Length: 0`: a hand-rolled 303 without one,
        on this HTTP/1.1 keep-alive server, would leave every client waiting for a
        body until `REQUEST_TIMEOUT_S`.

        `location` is only ever a string literal, `"/"` plus a canonical view name,
        a path built from an `int`, or `safe_next` output — never text copied from
        the request.
        """
        self._send(
            303, b"", "text/plain; charset=utf-8", cache=_PUBLIC_CACHE, extra={"Location": location}
        )

    def _route_get(self, route: str, query: dict[str, list[str]]) -> None:
        if route in {"/", "/index.html"}:
            return self._page()
        page = route.strip("/")
        # The account pages have nothing to offer somebody already in, so each goes
        # where that person was headed. `/login` and `/signup` are the old names,
        # sent on without their query, signed in or not.
        if page in {"login", "signup"}:
            return self._redirect("/signin" if page == "login" else "/register")
        # The Monitor page's old name. Every email sent before the rename links
        # here, and an inbox is not something a deploy can update.
        if page == "watch-for":
            return self._redirect("/monitor")
        # The Help view became the documentation site; old links and the nav's
        # Help item land on it.
        if page == "help":
            return self._redirect(self._docs_home())
        if page in {"signin", "register"}:
            return self._redirect(safe_next((query.get("next") or [""])[0]) or "/")
        if page == "forgot":
            return self._redirect("/account" if self._account_id is not None else "/")
        if page in {"reset", "confirm"}:
            # No accounts, so no token can exist; see `_public_page` otherwise.
            if not self.console.auth_required:
                return self._redirect("/")
            return self._public_page(page, query)
        # One shell per view, so a page can be linked to, refreshed and reached
        # with the back button. The server does not render them differently — it
        # tells the front end which to open, and the front end pushes the same
        # paths as you navigate. Anything else 404s rather than silently serving
        # the console, so a typo is visible instead of landing on Updates.
        if page in READ_VIEWS or page in ACCOUNT_VIEWS:
            return self._page(view=page)
        # One project, its own page. `READ_VIEWS` cannot express this: the check
        # above is a set membership over whole paths, and this one carries an id.
        #
        # Digits only, and that is both rules at once. It keeps the existing
        # promise that a typo 404s rather than landing on a default page — and it
        # is what makes `_page` safe, because the id reaches an unescaped
        # interpolation into a `<script>` tag. See `_page`.
        #
        # A well-formed id that no project has still gets the shell. Checking
        # would put a database read in the page handler to produce a worse error
        # than the client already gives: it fetches the project immediately and
        # can say "no project 41" in the console's own furniture.
        if match := _PROJECT_PATH.fullmatch(route):
            return self._page(view="projects", project=int(match.group(1)))
        if match := _PROJECT_SOURCES_PATH.fullmatch(route):
            return self._page(view="projects", project=int(match.group(1)), sub="sources")
        if match := _COMPANY_PATH.fullmatch(route):
            return self._page(view="company", company=match.group(1))
        if route == "/api":
            return self._api_index()
        if route.startswith("/static/"):
            return self._static(route[len("/static/") :], query)
        if route == "/api/dataset":
            return self._dataset()
        if route == "/api/projects":
            return self._projects(query)
        if route == "/api/capex":
            return self._capex()
        if route == "/api/articles":
            return self._articles(query)
        if route == "/api/claims":
            return self._claims(query)
        if route == "/api/project":
            return self._project(query)
        if route == "/api/company":
            return self._company(query)
        if route == "/api/company-logo":
            return self._company_logo(query)
        if route == "/api/article":
            return self._article(query)
        if route == "/api/publishers":
            return self._publishers()
        if route == "/api/updates":
            return self._updates(query)
        if route == "/api/new-parties":
            return self._new_parties(query)
        if route in {"/api/monitor", "/api/watch-for"}:
            # The second is the old name, for a tab still running the bundle
            # from before the rename.
            return self._monitor()
        if route == "/api/watch":
            return self._watch_state()
        if route == "/api/rules":
            return self._rules(query)
        if route == "/api/rule":
            return self._rule(query)
        if route == "/api/map":
            return self._json(self._map_summary())
        if route == "/api/health":
            return self._json({"ok": True, "version": __version__, "commit": deployed_commit()})
        if route == "/api/account/keys":
            return self._own_keys()
        if route == "/api/admin/users":
            return self._admin_users()
        if route == "/api/admin/checks":
            return self._admin_checks(query)
        self._error(404, f"no route {route!r}")

    def do_POST(self) -> None:
        parsed = urlsplit(self.path)
        try:
            body = self._body()
        except _BodyRefused as exc:
            # Unread, so what is left on the socket is not a request: close it.
            return self._error(exc.status, str(exc), close=True)
        except ValueError as exc:
            return self._error(400, str(exc))
        try:
            # The docs and API hostnames answer reads only. Neither is the console,
            # so neither may sign anybody in or change anything, whatever the path.
            role = self._host_role()
            if self._foreign_host(parsed.path, {}):
                return None
            if role == "api" or (role is None and parsed.path.startswith("/api/v1")):
                return self._api_json(
                    publicapi.ApiError(405, "read_only", "the API only answers GET").as_json(),
                    status=405,
                )
            if role in ("docs", "status"):
                return self._error(404, "this site answers reads only")
            if not self._same_origin():
                return self._error(403, "cross-site request refused")
            # Signing out needs no session, and is answered ahead of every check
            # that could refuse it. Behind the sign-in check, a session whose
            # account could not be re-read got a 401 — and kept both the session
            # and the cookie, so "Sign out" silently did nothing. Revoking a
            # missing or unknown token is a no-op, so this always ends signed out.
            if parsed.path == "/api/logout":
                self.console.gate.revoke(self._session)
                return self._json({"ok": True}, extra=self._set_session_cookie(None))
            # The unauthenticated POSTs: signing in, and the sign-up and reset forms
            # beside it. Every one goes through the gate's lockout counters, and the
            # ones that send mail through its mail budget too, because an
            # unauthenticated route that hands out a session, writes a row or sends
            # an email is exactly what a rate limit is for.
            if parsed.path == "/api/login":
                return self._login(body)
            if parsed.path == "/api/register":
                return self._register(body)
            if parsed.path == "/api/signup":
                return self._signup(body)
            if parsed.path == "/api/confirm":
                return self._confirm(body)
            if parsed.path == "/api/forgot":
                return self._forgot(body)
            if parsed.path == "/api/reset":
                return self._reset(body)
            if not self._authed:
                return self._error(401, "sign in first")
            # `body` everywhere below, never `self._body()`: the request body was
            # already read above, and reading it twice blocks on `rfile` waiting
            # for bytes that will never come — the request hangs until the
            # client's timeout rather than failing. The watchlist route was
            # written with a second `self._body()` and hung exactly like that.
            if parsed.path == "/api/watch":
                return self._watch(body)
            if parsed.path == "/api/account/password":
                return self._own_password(body)
            if parsed.path == "/api/account/keys/create":
                return self._key_create(body)
            if parsed.path == "/api/account/keys/revoke":
                return self._key_revoke(body)
            if parsed.path == "/api/admin/users/update":
                return self._admin_act("update", body)
            if parsed.path == "/api/admin/users/password":
                return self._admin_act("password", body)
            if parsed.path == "/api/admin/users/disable":
                return self._admin_act("disable", body)
            if parsed.path == "/api/admin/users/enable":
                return self._admin_act("enable", body)
            if parsed.path == "/api/admin/users/signout":
                return self._admin_act("signout", body)
            if parsed.path == "/api/admin/users/delete":
                return self._admin_act("delete", body)
            if parsed.path == "/api/admin/users/approve":
                return self._admin_act("approve", body)
            if parsed.path == "/api/admin/signups/approval":
                return self._admin_approval(body)
            if parsed.path == "/api/admin/tranches/rule":
                return self._admin_tranche("rule", body)
            if parsed.path == "/api/admin/tranches/undo":
                return self._admin_tranche("undo", body)
            if parsed.path == "/api/admin/checks/mark":
                return self._admin_check_mark(body)
            if parsed.path == "/api/infer":
                return self._infer(body)
            if parsed.path == "/api/overview":
                return self._overview(body)
            if parsed.path == "/api/overview/stream":
                return self._overview_stream(body)
            if parsed.path == "/api/capex/overview/stream":
                return self._capex_overview_stream(body)
            self._error(404, f"no route {parsed.path!r}")
        except (MigrationError, FileNotFoundError) as exc:
            # Same answer `do_GET` gives. Confirming a session reads the account
            # row, so a database that needs `tracker init` reaches this handler
            # too, and a 500 would hide the one-word fix.
            self._error(503, str(exc))
        except (ConnectionError, TimeoutError):
            log.debug("POST %s: client went away", parsed.path)
        except ImportError as exc:
            self._stale_source(f"POST {parsed.path}", exc)
        except Exception:
            log.exception("POST %s failed", parsed.path)
            self._error(500, "internal error; see the server log")

    # --- handlers ---------------------------------------------------------

    def _locked_out(self) -> dict[str, Any] | None:
        """The 429 body if this client may not try right now, else None.

        Says it is a lockout and for how long. Answering "wrong password" here
        would have somebody who mistyped twice sit there retyping a correct
        password and never getting in.
        """
        remaining = self.console.gate.locked_for(self._client())
        if not remaining:
            return None
        minutes = max(1, round(remaining / 60))
        unit = "minute" if minutes == 1 else "minutes"
        return {"error": f"Too many attempts. Locked for about {minutes} more {unit}."}

    def _login(self, body: dict[str, Any]) -> None:
        """Exchange an email and a password for a session cookie.

        On a console with no accounts there is nothing to sign in to, and saying so
        is better than a bare 401: it is a legitimate state (`tracker serve` on
        loopback needs no setup) and the page needs to know not to show a form.

        A *published* console with no accounts is the other case, and it refuses
        with the fix rather than "wrong email or password": nobody can sign in, no
        guess is being made, and the only person who can act on it is whoever runs
        the host. Answered before the lockout for the same reason — there is nothing
        to rate-limit.

        Both successes answer `next`: the page the sign-in was asked for from, if
        `safe_next` accepts it, else `/`. The page goes there, and only there.
        """
        if not self.console.auth_required:
            return self._json(
                {
                    "ok": True,
                    "note": "this console has no accounts",
                    "next": safe_next(body.get("next")) or "/",
                }
            )
        if self.console.published and not self.console.accounts_exist:
            return self._json(
                {
                    "error": "This console is published and has no accounts, so nobody can "
                    "sign in. Whoever runs it has to create one on the host, with "
                    "tracker users add and an email address."
                },
                status=503,
            )

        locked = self._locked_out()
        if locked:
            return self._json(locked, status=429)

        from tracker import accounts

        client = self._client()
        gate = self.console.gate
        # Read-only: checking a password is a read, and a WAL reader is never
        # blocked by a writer. A failed sign-in writes nothing, which is what keeps
        # a brute-force attempt from being a write per guess.
        with self.console.read_session() as session:
            account = accounts.verify(
                session, str(body.get("email") or ""), str(body.get("password") or "")
            )
            if account is None:
                gate.fail(client)
                log.warning("console: failed sign-in from %s", client)
                # One message for a wrong password and for an unknown address.
                # `accounts.verify` spends the same one scrypt either way, so
                # neither the wording nor the timing says which addresses exist.
                return self._json({"error": "Wrong email or password."}, status=401)
            # After the password check, so only somebody who knows the password
            # learns the account exists. Not failures for the lockout: nothing was
            # guessed.
            standing = accounts.status(account)
            if standing != "active":
                log.info("console: refused sign-in to %s account %s", standing, account.email)
                return self._json({"error": self._NOT_YET[standing]}, status=403)
            account_id = account.id
            email = account.email
            stamp = accounts.stamp_for(account)

        self._stamp_sign_in(account_id)
        gate.succeed(client)
        token = gate.grant(account_id, stamp=stamp)
        log.info("console: %s signed in from %s", email, client)
        self._json(
            {"ok": True, "next": safe_next(body.get("next")) or "/"},
            extra=self._set_session_cookie(token),
        )

    #: Why a correct password did not sign somebody in, as the page shows it.
    _NOT_YET: ClassVar[dict[str, str]] = {
        "disabled": "This account is disabled. Ask whoever runs the console.",
        "unconfirmed": "Confirm your email first: open the link we sent you. Didn't get "
        "it? Create an account again with the same address and we'll send a fresh one.",
        "pending": "Your account is waiting for an administrator to approve it. "
        "We'll email you when it's ready.",
    }

    #: How long a sign-in waits for SQLite's write lock to record `last_seen_at`.
    STAMP_WAIT_MS: ClassVar[int] = 250

    def _stamp_sign_in(self, account_id: int) -> None:
        """Record `last_seen_at` if the database will take a write now, else skip it.

        **A sign-in never waits on this, and never fails on it.** It used to be
        written in the sign-in's own transaction under the five-second busy
        timeout, and "database is locked" was not caught — so while a CLI command
        held the write lock, a correct password waited five seconds and got a 500.
        The stamp is a convenience for `tracker users`; the sign-in is the thing
        the reader asked for.

        Its own short-lived engine (`Console.write_session`), so the shortened busy
        timeout cannot leak into any other connection. A database busy for longer
        than `STAMP_WAIT_MS` just means this sign-in goes unrecorded, and says so in
        the log.
        """
        from tracker import accounts
        from tracker.models import Account

        try:
            with self.console.write_session(busy_timeout_ms=self.STAMP_WAIT_MS) as session:
                account = session.get(Account, account_id)
                if account is not None:
                    accounts.touch(session, account)
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            log.info(
                "console: account %d signed in; last-seen not recorded, the database is "
                "busy writing",
                account_id,
            )

    def _register(self, body: dict[str, Any]) -> None:
        """Spend an invite code and sign the new account straight in.

        The one route that creates an identity from the browser, and it can only do
        so with a code minted at a terminal by `tracker users invite`. Open
        registration would hand an account to anyone who finds the URL, and while
        an account can no longer run a command it can still read the whole dataset.

        Rate limited by the **same counters as `_login`**, deliberately shared: two
        separate budgets would let somebody exhaust one while guessing at the other,
        and a code is guessable in exactly the sense a password is (it is not, at
        160 bits — but the counter is what makes that claim true rather than
        assumed).
        """
        locked = self._locked_out()
        if locked:
            return self._json(locked, status=429)

        from tracker.accounts import AccountError, redeem, stamp_for

        client = self._client()
        try:
            with self.console.write_session() as session:
                account = redeem(
                    session,
                    str(body.get("code") or ""),
                    str(body.get("email") or ""),
                    str(body.get("password") or ""),
                    name=(str(body["name"]).strip() or None) if body.get("name") else None,
                )
                account_id, email = account.id, account.email
                stamp = stamp_for(account)
        except AccountError as exc:
            self.console.gate.fail(client)
            log.warning("console: refused registration from %s: %s", client, exc)
            return self._json({"error": str(exc)}, status=400)
        except OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            return self._json(
                {"error": "the database is busy writing; try again in a moment"}, status=503
            )

        # Signed in on the spot. Making somebody type the password they just chose
        # into a second form teaches them nothing and is one more place to fail.
        self.console.gate.succeed(client)
        token = self.console.gate.grant(account_id, stamp=stamp)
        log.info("console: %s registered from %s", email, client)
        self._json(
            {"ok": True, "next": safe_next(body.get("next")) or "/"},
            extra=self._set_session_cookie(token),
        )

    # --- the sign-up and reset forms -------------------------------------------
    #
    # Each answers the same sentence whatever it found, so none of them says which
    # addresses have accounts; the mail goes out on a thread (`Console.send_mail`)
    # so the answer's timing does not say it either.

    #: The one answer a sign-up gets, whether or not the address was new. Worded to
    #: be true in every branch — a new address gets a confirmation link, one that
    #: already has an account gets a reset link, and a request over the mail budget
    #: gets nothing — so it names what to do rather than which email was sent.
    _CHECK_INBOX: ClassVar[str] = (
        "Check your inbox: we've emailed that address with what to do next. A new "
        "account's confirmation link works for 24 hours; after that, an administrator "
        "reviews the request."
    )
    #: The same answer while approval is off (`tracker users approval off`). It turns
    #: on the switch alone, never on the address, so it still says nothing about which
    #: addresses have accounts.
    _CHECK_INBOX_OPEN: ClassVar[str] = (
        "Check your inbox: we've emailed that address with what to do next. A new "
        "account's confirmation link works for 24 hours and signs you straight in."
    )
    _RESET_SENT: ClassVar[str] = (
        "If an account uses that address, we've sent it a link to choose a new password. "
        "It works for one hour."
    )
    _NO_MAIL: ClassVar[str] = (
        "This console can't send email yet, so it can't take sign-ups or reset "
        "passwords. Ask whoever runs it for an invite code, or for a new password."
    )

    def _forms_open(self) -> tuple[str | None, dict[str, Any] | None, int]:
        """`(console_url, refusal, status)`: the address links are built on, or why not."""
        locked = self._locked_out()
        if locked:
            return None, locked, 429
        url = self.console.mail_ready()
        if url is None:
            # `reason` is for the page, which moves focus to the invite-code field —
            # the one way in that still works — without matching the sentence.
            return None, {"error": self._NO_MAIL, "reason": "mail_off"}, 503
        return url, None, 200

    def _signup(self, body: dict[str, Any]) -> None:
        """Ask for an account. With an invite code this is `_register`, as before.

        Without one, the address must be confirmed by a mailed link and, while
        approval is on, an administrator must approve the account before it can sign
        in (`accounts.sign_up`). With approval on, refused outright on a console with
        no administrator, since nobody could ever approve it.
        """
        if str(body.get("code") or "").strip():
            return self._register(body)
        from tracker import account_mail, accounts

        url, refusal, status = self._forms_open()
        if refusal:
            return self._json(refusal, status=status)
        with self.console.read_session() as session:
            approval = accounts.approval_required(session)
        check_inbox = self._CHECK_INBOX if approval else self._CHECK_INBOX_OPEN
        try:
            accounts.normalize_email(str(body.get("email") or ""))
            accounts.check_password_length(str(body.get("password") or ""))
        except accounts.AccountError as exc:
            # A bad address or a short password: a mistake to show, not a guess.
            return self._json({"error": str(exc)}, status=400)
        client = self._client()
        # Before anything is written: a visitor past the mail budget would otherwise
        # still leave a row per attempt, for a link nobody will ever be sent.
        if not self.console.gate.may_mail(client):
            log.info("console: sign-up from %s over the mail budget; nothing done", client)
            return self._json({"ok": True, "message": check_inbox})
        try:
            with self.console.write_session() as session:
                if approval and not self._admin_addresses(session):
                    return self._json(
                        {
                            "error": "This console isn't taking sign-ups. Ask whoever runs it for an invite code.",
                            "reason": "no_admin",
                        },
                        status=503,
                    )
                outcome = accounts.sign_up(
                    session,
                    str(body.get("email") or ""),
                    str(body.get("password") or ""),
                    name=str(body.get("name") or "") or None,
                )
                if outcome.pending is not None and outcome.token:
                    to = outcome.pending.email
                    notice = account_mail.confirm(url, outcome.token, approval=approval)
                elif outcome.existing is not None and outcome.existing_token:
                    to = outcome.existing.email
                    notice = account_mail.already_registered(
                        url,
                        outcome.existing_token,
                        waiting=accounts.status(outcome.existing) == "pending",
                    )
                else:
                    to, notice = None, None
        except accounts.Throttled:
            to, notice = None, None
        except accounts.SignUpsFull as exc:
            # Said plainly, and the same for every address: nothing was sent, so "check
            # your inbox" would leave a real person waiting for an email that is not
            # coming. `reason` sends the page to the invite-code field, which still works.
            log.info(
                "console: sign-up from %s refused: %d requests already wait on their link",
                client,
                accounts.MAX_UNCONFIRMED,
            )
            return self._json({"error": str(exc), "reason": "full"}, status=503)
        except accounts.AccountError as exc:
            # A bad address or a short password: a mistake to show, not a guess.
            return self._json({"error": str(exc)}, status=400)
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._json({"error": "the console is busy; try again in a moment"}, status=503)
        if to and notice:
            self.console.send_mail(to, notice)
            log.info("console: sign-up mail for %s from %s", to, client)
        self._json({"ok": True, "message": check_inbox})

    @staticmethod
    def _admin_addresses(session: Any) -> list[str]:
        """Where "a sign-up is waiting" goes: every admin who can still sign in."""
        from tracker import accounts

        return [a.email for a in accounts.admins(session) if accounts.status(a) == "active"]

    def _tell_admins(
        self, admins: list[str], email: str, name: str | None, *, joined: bool = False
    ) -> None:
        """Tell the administrators about a confirmed sign-up: waiting for them, or
        `joined` already because approval is off."""
        from tracker import account_mail

        compose = account_mail.joined_for_admin if joined else account_mail.pending_for_admin
        notice = compose(self.console.mail_ready(), email, name)
        for admin in admins:
            self.console.send_mail(admin, notice)
        log.info("console: %s confirmed; told %d administrator(s)", email, len(admins))

    def _confirm(self, body: dict[str, Any]) -> None:
        """Spend a confirmation link, and tell the administrators — once.

        With approval off the click also lets the account in, and signs this browser
        in with it: whoever pressed the button holds the link, which is the proof of
        the address the sign-up was waiting for. Only on the click that confirmed it —
        a used link pressed again answers as a success but grants nothing, or a
        confirmation email would be a sign-in link that never expires.
        """
        from tracker import accounts

        locked = self._locked_out()
        if locked:
            return self._json(locked, status=429)
        client = self._client()
        try:
            with self.console.write_session() as session:
                account, first = accounts.confirm_email(session, str(body.get("token") or ""))
                standing = accounts.status(account)
                account_id, email, name = account.id, account.email, account.name
                stamp = accounts.stamp_for(account)
                admins = self._admin_addresses(session)
        except accounts.AccountError as exc:
            # A link that does not work is the one thing here that can be guessed.
            self.console.gate.fail(client)
            return self._json({"error": str(exc)}, status=400)
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._json({"error": "the console is busy; try again in a moment"}, status=503)
        if first and standing == "pending":
            self._tell_admins(admins, email, name)
        if first and standing == "active":
            self._tell_admins(admins, email, name, joined=True)
            self.console.gate.succeed(client)
            token = self.console.gate.grant(account_id, stamp=stamp)
            log.info("console: %s confirmed and signed in from %s", email, client)
            return self._json(
                {
                    "ok": True,
                    "status": standing,
                    "signed_in": True,
                    "message": "Your email is confirmed and you're signed in.",
                },
                extra=self._set_session_cookie(token),
            )
        message = (
            "Your email is confirmed. You can sign in now."
            if standing == "active"
            else "Your email is confirmed. An administrator will review your account, and "
            "we'll email you when it's ready."
        )
        self._json({"ok": True, "status": standing, "signed_in": False, "message": message})

    def _forgot(self, body: dict[str, Any]) -> None:
        """Mail a reset link if the address has an account. Answers the same either way."""
        from tracker import account_mail, accounts

        url, refusal, status = self._forms_open()
        if refusal:
            return self._json(refusal, status=status)
        client = self._client()
        if not self.console.gate.may_mail(client):
            log.info("console: reset request from %s over the mail budget; nothing done", client)
            return self._json({"ok": True, "message": self._RESET_SENT})
        try:
            with self.console.write_session() as session:
                found = accounts.request_reset(session, str(body.get("email") or ""))
                if found is not None:
                    to, notice = found[0].email, account_mail.reset(url, found[1])
                else:
                    to, notice = None, None
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._json({"error": "the console is busy; try again in a moment"}, status=503)
        if to and notice:
            self.console.send_mail(to, notice)
            log.info("console: reset mail for %s from %s", to, client)
        self._json({"ok": True, "message": self._RESET_SENT})

    def _reset(self, body: dict[str, Any]) -> None:
        """Set a new password from a reset link, and sign in if the account may."""
        from tracker import accounts

        locked = self._locked_out()
        if locked:
            return self._json(locked, status=429)
        password = str(body.get("password") or "")
        try:
            accounts.check_password_length(password)
        except accounts.AccountError as exc:
            return self._json({"error": str(exc)}, status=400)
        client = self._client()
        try:
            with self.console.write_session() as session:
                account, first = accounts.finish_reset(
                    session, str(body.get("token") or ""), password
                )
                standing = accounts.status(account)
                account_id, email, name = account.id, account.email, account.name
                stamp = accounts.stamp_for(account)
                admins = self._admin_addresses(session)
        except accounts.AccountError as exc:
            self.console.gate.fail(client)
            return self._json({"error": str(exc)}, status=400)
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._json({"error": "the console is busy; try again in a moment"}, status=503)
        log.info("console: %s set a new password from a reset link (%s)", email, client)
        if first and standing in ("pending", "active"):
            # The reset link confirmed the address, so this is the moment the
            # confirmation link would have been — and with approval off, the moment
            # it let them in.
            self._tell_admins(admins, email, name, joined=standing == "active")
        if standing != "active":
            return self._json(
                {
                    "ok": True,
                    "signed_in": False,
                    "message": "Password set. " + self._NOT_YET[standing],
                }
            )
        self.console.gate.succeed(client)
        token = self.console.gate.grant(account_id, stamp=stamp)
        self._json({"ok": True, "signed_in": True}, extra=self._set_session_cookie(token))

    # --- accounts: one's own, and the admin page's -------------------------------

    def _own_password(self, body: dict[str, Any]) -> None:
        """Set the signed-in account's password. Being signed in is the authentication.

        **No current password is asked for**, by the operator's decision: a person
        at their own open session changes it in one step. What keeps that from
        leaving a stolen password useful is the other half — every *other* session
        of the account ends (its stamp no longer matches), while this one is handed
        the new stamp and stays signed in (`Gate.restamp`).
        """
        account_id = self._account_id
        if account_id is None:
            return self._error(403, "a password belongs to an account, and this console has none")
        password = body.get("password")
        if not isinstance(password, str):
            return self._error(400, "password is required")

        from tracker import accounts

        try:
            with self.console.write_session() as session:
                row = accounts.by_id(session, account_id)
                if row is None or accounts.is_disabled(row):
                    return self._error(403, "this account can no longer sign in")
                accounts.reset_password(session, row, password)
                stamp, email = accounts.stamp_for(row), row.email
        except accounts.AccountError as exc:
            return self._error(400, str(exc))
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._error(503, "the database is busy writing; try again in a moment")
        self.console.gate.restamp(self._session, stamp)
        log.info("console: %s changed their own password", email)
        self._json({"ok": True, "note": "Password changed. Every other device is signed out."})

    def _own_keys(self) -> None:
        """The signed-in account's API keys, for its Account page. Never a key."""
        from tracker import apikeys

        account_id = self._account_id
        if account_id is None:
            return self._error(403, "API keys belong to an account, and this console has none")
        from tracker import accounts

        with self.console.read_session() as session:
            rows = [apikeys.as_json(row) for row in apikeys.listed(session, account_id)]
            account = accounts.by_id(session, account_id)
            allowed = bool(account is not None and account.api_allowed)
        self._json(
            {
                "allowed": allowed,
                "keys": rows,
                "max_active": apikeys.MAX_ACTIVE,
                "api": self._api_home(),
                "docs": self._docs_home() + "en/api",
            }
        )

    def _key_create(self, body: dict[str, Any]) -> None:
        """Make an API key for the signed-in account and hand it over once.

        The reply is the only place the key ever appears: the database keeps its
        hash. `no-store` is `_json`'s default, so no cache keeps the reply either.
        """
        from tracker import apikeys

        account_id = self._account_id
        if account_id is None:
            return self._error(403, "API keys belong to an account, and this console has none")
        try:
            with self.console.write_session() as session:
                row, key = apikeys.create(session, account_id, str(body.get("name") or ""))
                listed = apikeys.as_json(row)
        except apikeys.ApiKeyError as exc:
            return self._error(400, str(exc))
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._error(503, "the database is busy writing; try again in a moment")
        log.info(
            "console: account %s made API key %s (%s)", account_id, listed["prefix"], listed["name"]
        )
        self._json({"key": key, "api_key": listed})

    def _key_revoke(self, body: dict[str, Any]) -> None:
        """Turn off one of the signed-in account's API keys."""
        from tracker import apikeys

        account_id = self._account_id
        if account_id is None:
            return self._error(403, "API keys belong to an account, and this console has none")
        try:
            key_id = int(body.get("id"))
        except (TypeError, ValueError):
            return self._error(400, "id must be a key id")
        try:
            with self.console.write_session() as session:
                row = apikeys.revoke(session, account_id, key_id)
                listed = apikeys.as_json(row)
        except apikeys.ApiKeyError as exc:
            return self._error(404, str(exc))
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._error(503, "the database is busy writing; try again in a moment")
        log.info("console: account %s revoked API key %s", account_id, listed["prefix"])
        self._json({"api_key": listed})

    def _admin(self, session: Any) -> Any:
        """The signed-in account if it may use the admin page, else None.

        Read from the row on every call, never remembered in the session: revoking
        admin at the terminal takes effect on the next request, not the next
        sign-in.
        """
        account_id = self._account_id
        if account_id is None:
            return None
        from tracker import accounts

        row = accounts.by_id(session, account_id)
        if row is None or not row.is_admin or accounts.is_disabled(row):
            return None
        return row

    def _admin_users(self) -> None:
        from tracker import accounts

        with self.console.read_session() as session:
            if self._admin(session) is None:
                return self._error(403, "the admin page is for admins")
            rows = [accounts.detail(session, row) for row in accounts.listing(session)]
            invites = [
                {"note": i.note, "expires_at": i.expires_at.isoformat()}
                for i in accounts.outstanding(session)
            ]
            approval = accounts.approval_required(session)
        self._json(
            {
                "accounts": rows,
                "invites": invites,
                "approval": "on" if approval else "off",
                "faults": [faults.as_json(f) for f in self.console.faults.open()],
            }
        )

    def _admin_approval(self, body: dict[str, Any]) -> None:
        """Switch sign-up approval on or off from the admin page.

        The same switch as `tracker users approval`, with the same consequence:
        switching off lets in everyone already confirmed and waiting, since nobody
        is left to review them, and emails each of them that they are in.
        """
        from tracker import accounts

        required = body.get("required")
        if not isinstance(required, bool):
            return self._error(400, "required must be true or false")
        try:
            with self.console.write_session() as session:
                admin = self._admin(session)
                if admin is None:
                    return self._error(403, "the admin page is for admins")
                changed = accounts.set_approval_required(session, required, by=admin.email)
                admitted = (
                    [] if required else [(r.email, r.name) for r in accounts.admit_waiting(session)]
                )
                who = admin.email
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._error(503, "the database is busy writing; try again in a moment")
        if changed:
            log.info(
                "console: admin %s switched sign-up approval %s",
                who,
                "on" if required else "off",
            )
        mailed = 0
        url = self.console.mail_ready()
        for email, name in admitted:
            log.info("console: admin %s's switch let in %s", who, email)
            if url is not None:
                from tracker import account_mail

                self.console.send_mail(email, account_mail.approved(url, name))
                mailed += 1
        self._json(
            {
                "ok": True,
                "approval": "on" if required else "off",
                "changed": changed,
                "admitted": [email for email, _ in admitted],
                "mailed": mailed,
            }
        )

    def _admin_tranche(self, action: str, body: dict[str, Any]) -> None:
        """An admin's ruling on how one tranche nests, or taking one back.

        What `tracker tranches rule` and `undo` do at the terminal (`nesting.rule`),
        from the project page. Admins only: it is a write to a fact about a project,
        the one kind the console otherwise never makes, and a person's ruling outranks
        the model's and every automatic rule. Recorded under the admin's name, so the
        page can say who decided, and logged.
        """
        from tracker import nesting

        project_id, key = body.get("project_id"), body.get("key")
        if not isinstance(project_id, int) or isinstance(project_id, bool):
            return self._error(400, "project_id must be a project id")
        if not isinstance(key, str) or not key:
            return self._error(400, "key must name a tranche")
        relation = body.get("relation")
        target = body.get("target") or None
        reason = body.get("reason") or ""
        if action == "rule" and not isinstance(relation, str):
            return self._error(400, "relation is required")
        if target is not None and not isinstance(target, str):
            return self._error(400, "target must name a tranche")
        if not isinstance(reason, str):
            return self._error(400, "reason must be a string")
        try:
            with self.console.write_session() as session:
                admin = self._admin(session)
                if admin is None:
                    return self._error(403, "ruling on tranches is for admins")
                project = nesting.project_with_rulings(session, project_id)
                if project is None:
                    return self._error(404, f"no project #{project_id}")
                who = (admin.name or "").strip() or admin.email.split("@", 1)[0]
                if action == "rule":
                    try:
                        nesting.rule(session, project, key, relation, target, by=who, reason=reason)
                    except nesting.RulingError as exc:
                        return self._error(400, str(exc))
                    done = f"{relation} {target or ''}".strip()
                else:
                    if not nesting.undo(session, project, key):
                        return self._error(404, f"{key} carries no ruling")
                    done = "ruling taken back"
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._error(503, "the database is busy writing; try again in a moment")
        log.info("console: %s ruled #%s %s: %s", who, project_id, key, done)
        self._json({"ok": True, "project_id": project_id, "key": key, "done": done})

    def _admin_checks(self, query: dict[str, list[str]]) -> None:
        """One night's spot check and the score so far (`tracker.spotcheck`).

        Admins only, like every page that judges the data: the score is only worth
        anything if the people answering are the ones trusted to know. `night` picks a
        night; the latest by default.
        """
        from tracker import spotcheck

        wanted = (query.get("night") or [""])[0]
        try:
            night = dt.date.fromisoformat(wanted) if wanted else None
        except ValueError:
            return self._error(400, "night must be YYYY-MM-DD")
        with self.console.read_session() as session:
            if self._admin(session) is None:
                return self._error(403, "the spot check is for admins")
            held = spotcheck.nights(session)
            night = night or (held[0] if held else None)
            checks = (
                [spotcheck.as_dict(c) for c in spotcheck.listing(session, night)] if night else []
            )
            today = dt.date.today()
            week = spotcheck.score(session, since=today - dt.timedelta(days=7))
            ever = spotcheck.score(session)
        self._json(
            {
                "nights": [n.isoformat() for n in held],
                "night": night.isoformat() if night else None,
                "checks": checks,
                "week": spotcheck.tally_dict(week.total),
                "ever": spotcheck.tally_dict(ever.total),
                "by_field": {k: spotcheck.tally_dict(v) for k, v in sorted(ever.by_field.items())},
            }
        )

    def _admin_check_mark(self, body: dict[str, Any]) -> None:
        """An admin's answer to one spot check, recorded under their name."""
        from tracker import spotcheck

        check_id, verdict, note = body.get("id"), body.get("verdict"), body.get("note") or ""
        if not isinstance(check_id, int) or isinstance(check_id, bool):
            return self._error(400, "id must be a check id")
        if not isinstance(verdict, str) or not isinstance(note, str):
            return self._error(400, "verdict and note must be strings")
        try:
            with self.console.write_session() as session:
                admin = self._admin(session)
                if admin is None:
                    return self._error(403, "the spot check is for admins")
                who = (admin.name or "").strip() or admin.email.split("@", 1)[0]
                try:
                    check = spotcheck.mark(session, check_id, verdict, by=who, note=note)
                except spotcheck.CheckError as exc:
                    return self._error(400, str(exc))
                got = spotcheck.as_dict(check)
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._error(503, "the database is busy writing; try again in a moment")
        log.info("console: %s judged check #%s %s", who, check_id, verdict)
        self._json({"ok": True, "check": got})

    def _admin_act(self, action: str, body: dict[str, Any]) -> None:
        """One change to one account, by an admin.

        Two refusals that are about the admin themselves rather than the target:
        they cannot disable or delete their own account here, since that is the
        one edit that could leave nobody able to open this page — the terminal
        (`tracker users`) still can. Every change is logged with who made it.
        """
        from tracker import accounts

        target = body.get("id")
        if not isinstance(target, int) or isinstance(target, bool):
            return self._error(400, "id must be an account id")
        try:
            with self.console.write_session() as session:
                admin = self._admin(session)
                if admin is None:
                    return self._error(403, "the admin page is for admins")
                row = accounts.by_id(session, target)
                if row is None:
                    return self._error(404, f"no account {target}")
                if row.id == admin.id and action in {"disable", "delete"}:
                    return self._error(
                        400, f"you cannot {action} your own account here; use the terminal"
                    )
                changes: list[str] = []
                approved_now = False
                if action == "update":
                    watch_all = body.get("watch_all")
                    if watch_all is not None and not isinstance(watch_all, bool):
                        return self._error(400, "watch_all must be true or false")
                    ai = body.get("ai")
                    if ai is not None and not isinstance(ai, bool):
                        return self._error(400, "ai must be true or false")
                    api = body.get("api")
                    if api is not None and not isinstance(api, bool):
                        return self._error(400, "api must be true or false")
                    email, name = body.get("email"), body.get("name")
                    if email is not None and not isinstance(email, str):
                        return self._error(400, "email must be a string")
                    if name is not None and not isinstance(name, str):
                        return self._error(400, "name must be a string")
                    changes = accounts.update(
                        session,
                        row,
                        email=email,
                        name=name,
                        clear_name=name is not None and not name.strip(),
                        watch_all=watch_all,
                        ai=ai,
                        api=api,
                    )
                elif action == "approve":
                    ai = body.get("ai")
                    if ai is not None and not isinstance(ai, bool):
                        return self._error(400, "ai must be true or false")
                    if accounts.approve(session, row):
                        approved_now = True
                        changes = ["approved; they can sign in"]
                    if ai is not None:
                        changes += accounts.update(session, row, ai=ai)
                elif action == "password":
                    password = body.get("password")
                    if not isinstance(password, str):
                        return self._error(400, "password is required")
                    accounts.reset_password(session, row, password)
                    changes = ["password reset; its sessions end"]
                elif action in {"disable", "enable"}:
                    if accounts.set_disabled(session, row, action == "disable"):
                        changes = [f"{action}d"]
                elif action == "signout":
                    accounts.sign_out_everywhere(session, row)
                    changes = ["signed out everywhere"]
                elif action == "delete":
                    email = row.email
                    accounts.delete(session, row.email)
                    log.info("console: admin %s deleted account %s", admin.email, email)
                    return self._json({"ok": True, "deleted": email})
                result = accounts.detail(session, row)
                who = admin.email
                # Acting on yourself ends your other sessions, not this one: the
                # same rule as changing your own password.
                own = accounts.stamp_for(row) if row.id == admin.id else None
        except accounts.AccountError as exc:
            return self._error(400, str(exc))
        except OperationalError as exc:
            if not _database_busy(exc):
                raise
            return self._error(503, "the database is busy writing; try again in a moment")
        if own is not None:
            self.console.gate.restamp(self._session, own)
        for change in changes:
            log.info("console: admin %s changed %s: %s", who, result["email"], change)
        if approved_now and self.console.mail_ready() is not None:
            from tracker import account_mail

            self.console.send_mail(
                result["email"], account_mail.approved(self.console.mail_ready(), result["name"])
            )
            changes.append("told them by email")
        self._json({"ok": True, "account": result, "changes": changes})

    def _page(
        self,
        *,
        view: str = "",
        project: int | None = None,
        sub: str = "",
        company: str = "",
    ) -> None:
        """The console shell. One face now.

        There used to be two — `/` read the dataset and `/dev` ran commands, chosen
        by a `window.DC_MODE` flag on one bundle. The runner is gone, so the flag
        and the second view set went with it, and what is left is a reader.

        `view` is the page the URL asked for, injected as `window.DC_VIEW` so the
        front end opens on it directly. Without it a deep link would paint the
        default view first and then swap, which reads as a flash of the wrong page.

        `project` does the same for `/projects/<id>`, as `window.DC_PROJECT`;
        `sub` is `"sources"` for `/projects/<id>/sources` (`window.DC_SUB`), and
        `company` is the slug of `/companies/<slug>` (`window.DC_COMPANY`).

        **Both are interpolated into a `<script>` unescaped, and each is safe for
        its own reason.** `view` is only ever a member of `READ_VIEWS`, a frozen
        set of six literals. `project` is an `int` rather than a string that looks
        like one, because `_PROJECT_PATH` matched digits and `_route_get` called
        `int()` on the match. Widening either of those, or passing a value from
        anywhere else, turns this line into script injection — so
        `tests/test_webui.py` pins the case rather than trusting the comment.
        """
        index = assets.STATIC_ROOT / "index.html"
        if not index.is_file():
            return self._error(
                500,
                f"the console's static files are missing from {assets.STATIC_ROOT}. "
                "This is an incomplete install, not a configuration problem.",
            )
        # Stamped on the way out, so every asset URL carries its file's version.
        # The page itself is `no-store`, so the tokens are never stale.
        html = assets.stamp(index.read_text(encoding="utf-8"))
        # `project` is an int or None, so nothing but digits can reach the string;
        # `null` is what JavaScript reads as "no project was asked for".
        # `sub` is one of two literals and `company` has matched `_COMPANY_PATH`
        # (letters, digits, hyphens); both are re-checked here rather than trusted,
        # because this line is where a looser caller would become an injection.
        if sub not in ("", "sources"):
            raise ValueError(f"unexpected page sub-view {sub!r}")
        if company and not _COMPANY_PATH.fullmatch(f"/companies/{company}"):
            raise ValueError("unexpected company slug")
        stamp = (
            f'window.DC_VIEW="{view}";window.DC_PROJECT={project or "null"};'
            f'window.DC_SUB="{sub}";window.DC_COMPANY="{company}"'
        )
        html = html.replace(
            '<div id="root"></div>',
            f'<script>{stamp}</script>\n<div id="root"></div>',
        )
        # `/` is this shell for a reader and the public front page for anybody
        # else. `no-store` already keeps either out of every cache; `Vary` says why.
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8", extra={"Vary": "Cookie"})

    def _static(
        self,
        relative: str,
        query: dict[str, list[str]] | None = None,
        *,
        anonymous: bool = False,
    ) -> None:
        """One file under `/static/`. `anonymous` when there is no session behind it.

        `_unauthenticated` has already checked `relative` is in
        `assets.PUBLIC_STATIC`; what it cannot see from the path is what a
        stylesheet pulls in, since `bundle_css` folds every `@import` into the
        answer. So an anonymous stylesheet whose layers are not all public is
        refused outright — loudly, in the log, and with nothing of the layer in the
        response — rather than quietly handing a stranger a private file inside a
        public one.
        """
        path = assets.resolve(relative)
        if path is None:
            return self._error(404, f"no asset {relative!r}")
        if anonymous and path.suffix.lower() == ".css":
            root = assets.STATIC_ROOT.resolve()
            private = [
                part
                for part in assets.css_parts(path)
                if part.relative_to(root).as_posix() not in assets.PUBLIC_STATIC
            ]
            if private:
                log.error(
                    "console: public stylesheet %s imports files that are not public: %s",
                    relative,
                    ", ".join(p.relative_to(root).as_posix() for p in private),
                )
                return self._error(500, "a public stylesheet pulls in a file that is not public")

        # A request carrying the right version token can be cached hard, because
        # the URL changes whenever the file does — `index.html` is `no-store`, so
        # a new token always reaches the browser. This used to be `no-cache` for
        # everything, on the reasoning that the files are versioned by content
        # rather than by URL and `immutable` would strand a browser on last
        # month's bundle. Stamping the URLs is what removed that objection; it
        # also removed the cost, which was re-fetching three megabytes of vendored
        # JavaScript on every page load, since nothing here sends an ETag.
        #
        # **`private` for everything a stranger may not have.** An edge cache in
        # front of a published console stores a `public` answer and serves it to
        # whoever asks for that URL next, session or not — so `app.js` marked
        # `public` was one cached copy away from being handed to anybody.
        asked = (query or {}).get("v", [""])[0]
        fresh = asked and asked == assets.version_token(path)
        if not fresh:
            cache = "no-cache"
        elif relative in assets.PUBLIC_STATIC:
            cache = "public, max-age=31536000, immutable"
        else:
            cache = "private, max-age=31536000, immutable"
        # A stylesheet is served with its `@import`s already folded in, so the
        # version token on the URL covers every layer rather than only the file
        # that lists them. See `assets.bundle_css`: unversioned children behind a
        # versioned parent is how the console ended up rendering with its form
        # styles missing while everything else was current.
        if path.suffix.lower() == ".css":
            body = assets.bundle_css(path).encode("utf-8")
        else:
            body = path.read_bytes()
        self._send(200, body, assets.content_type(path), cache=cache)

    def _dataset_shared(self) -> dict[str, Any]:
        """The part of `/api/dataset` that is the same for every reader, cached."""
        from tracker import delays
        from tracker.webui import dataset

        def fresh() -> dict[str, Any]:
            with self.console.read_session() as session:
                return dataset.light(session, schema_version=self.console.schema_version)

        return self.console.cached(("dataset", delays.as_of()), fresh)

    def _dataset(self) -> None:
        """The shell payload: a light index of every project, plus the aggregates.

        **Not every project in full.** It was, and that is what made the console
        slower with every ingest: 9.7 KB of wire per project, two thirds of it
        detail no list view can show, all of it required to land before the first
        row could be drawn. `dataset.light` is the same object with the per-project
        detail and the capex rollup taken out; the table asks `/api/projects` for
        thirty rows at a time and the capex view asks `/api/capex` when it opens.

        The index it does still carry is not optional — the Map view plots every
        project at once by definition.

        **Cached until the database changes**, and only the part that is the same
        for everybody. The reader's own four keys are added to a copy per request,
        so one account's name can never reach another's page from the cache.

        Keyed on the day as well, like the capex rollup: each row says whether its
        campus is a suspected delay and by how many days, and a quiet night with no
        commit would otherwise serve yesterday's count all of today.
        """

        shared = self._dataset_shared()
        with self.console.read_session() as session:
            # Who is reading, so the header can say so and the watchlist knows
            # whether it has an owner. None on an open console with no accounts,
            # which the page reads as "no watchlist here" rather than "signed out".
            #
            # Resolved before `allow_watch`, because that flag depends on it.
            account = self._account_json(session)
        payload = dict(shared)
        # The panels are drawn only where they would answer: the console's `--ai`
        # and this reader's own switch (`_ai_refused` enforces the same pair).
        payload["allow_ai"] = self.console.allow_ai and (account is None or account["ai"])
        # And, when they are off, which of the two switches is off, in words a reader
        # can act on. The page used to say "started with --no-ai" in both cases, so a
        # reader whose account simply had them off was told the console lacked them.
        if not self.console.allow_ai:
            payload["ai_off"] = "The AI panels are switched off on this console."
        elif not payload["allow_ai"]:
            payload["ai_off"] = (
                "The AI panels are not switched on for your account. "
                "An administrator can turn them on."
            )
        else:
            payload["ai_off"] = None
        payload["auth_required"] = self.console.auth_required
        payload["account"] = account
        # **`allow_watch` answers "may *this reader* edit a watchlist", not "is the
        # feature on".** A visitor with no account has no list to edit — `_watch`
        # refuses them — so sending the server's bare flag would draw an editable
        # box that 403s on use. The same rule is applied in `_updates`, and it has
        # to be applied in both: whichever payload the page believed would
        # otherwise decide, and they would disagree.
        payload["allow_watch"] = self.console.allow_watch and account is not None
        self._json(payload)

    def _account_json(self, session: Any) -> dict[str, Any] | None:
        """The signed-in account as the page needs it, or None for nobody.

        Takes the caller's session rather than opening one. Its only caller is
        `/api/dataset`, the request every redraw makes; this is the part of that
        response the cache must never hold, so it is read fresh every time.

        This used to be the *only* place a deleted account's session died, which
        is why every other route kept serving one. `_account_id` confirms the
        session against the row on every route now (`Console.account_holds`); the
        revoke below is for the account deleted in the moment between that
        confirmation and this read.
        """
        account_id = self._account_id
        if account_id is None:
            return None
        from tracker.models import Account

        row = session.get(Account, account_id)
        if row is None:
            self.console.gate.revoke(self._session)
            return None
        return {
            "id": row.id,
            "email": row.email,
            "name": row.name,
            "admin": bool(row.is_admin),
            "ai": bool(row.ai_allowed),
        }

    def _ai_refused(self, session: Any) -> str | None:
        """Why this reader may not use the model panels, or None if they may.

        Two switches, both needed: the console's `--ai`, which decides whether the
        panels exist at all, and the account's own `ai_allowed` (0030), because a
        panel spends tokens on every click and a stranger's sign-up should not be
        able to run up that bill. An open console has no accounts to ask.
        """
        if not self.console.allow_ai:
            return "this console was started with --no-ai"
        account_id = self._account_id
        if account_id is None:
            return None
        from tracker.models import Account

        row = session.get(Account, account_id)
        if row is None or not row.ai_allowed:
            return "the AI panels are not switched on for your account; ask an administrator"
        return None

    #: Every route, what it answers, and what it costs. Hand-written on purpose,
    #: for the reason `catalog.GROUPS` is: a derived list describes the code, and
    #: what a caller needs is what the route is *for*. A test asserts that every
    #: route the handler dispatches appears here, so it cannot silently rot.
    API: ClassVar[dict[str, dict[str, Any]]] = {
        "GET /api": {"answers": "this index", "reads": None},
        "GET /api/health": {"answers": "liveness and version", "reads": None},
        "GET /api/map": {
            "answers": "the Map view's totals, stage counts and states, counted like Capex",
            "reads": "projects",
        },
        "GET /api/article": {
            "answers": "the text behind one cited URL, with its stored quotes located in it",
            "reads": "the article cache, and the network on a miss",
            "note": "?url=<url>. Refused unless that URL is already cited in the "
            "database. Ten of the fifteen most-cited publishers refuse to be framed, "
            "so the modal reads our own copy rather than the live page.",
        },
        "GET /api/claims": {
            "answers": "every claim any citation made about one project, field by field",
            "reads": "one project and its sources",
            "note": "?project=<id>. Split out of /api/dataset, where it was 48% of 19 MB",
        },
        "GET /api/articles": {
            "answers": "every cited article, grouped by publisher, with what each supports",
            "reads": "the sources table and the project each row belongs to",
            "note": "Bare: the publisher list, with a count each. ?host=<host>: that "
            "publisher's articles. ?q=<text>: the first 100 articles whose publisher, URL "
            "or excerpt contains it, newest first, returned expanded; `totals.matched` is "
            "how many there are. ?url=<url>: one article, with the sentence behind each "
            "field. Grouped by the same registrable domain the CLI prints. "
            "Split off /api/dataset, where the citations were 30% of the payload for "
            "one view of six. The resting list and each publisher's are cached until "
            "the database changes; a search is not.",
        },
        "GET /api/capex": {
            "answers": "capacity by the company buying it, with the duplicate warning",
            "reads": "capex.rollup and capex.suspected_duplicates",
            "note": "~0.4 s and ~20 statements on a copy of production when the database "
            "has changed (it was ~1.0 s and 2,031); a few ms from the cache otherwise, "
            "and the hover card's briefing shares it. Its own route so the other five "
            "views stop paying for it.",
        },
        "GET /api/dataset": {
            "answers": "a light index of every project, plus field gaps, totals and vocabularies",
            "reads": "the whole database, shallowly",
            "note": "refetched after every run; cached until the database changes, with "
            "the reader's own account added per request. Carries no citations, "
            "milestones, tranches or provenance — see /api/projects for a page of table "
            "rows and /api/project for one project whole.",
        },
        "GET /api/projects": {
            "answers": "one page of the projects table, filtered and sorted",
            "reads": "the ids matching the filter, then only the page's rows in full",
            "note": "?q=&state=&phase=&conf=&risk=&severity=&quoted=&sort=&dir=&offset=&limit= "
            "(30 by default, 200 at most). `total` counts the whole filter, not the page. "
            "An unknown sort key is a 400, not a silent default.",
        },
        "GET /api/project": {
            "answers": "one project, everything about it, for that project's own page",
            "reads": "one project with its sources, events, risks, blocks and parties",
            "note": "?id=<id>. Includes claims_by_field, which /api/dataset omits: "
            "a page about one project is not bound by what keeps a 300-row table small. "
            "Read fresh, because the page is where somebody goes to check a figure. "
            "`exposures`, beside `project` and never inside it, are the rules for its "
            "place that reach it, each with its fit, why, articles and what would "
            "clear it; no count, blocker or confidence reads them.",
        },
        "GET /api/rules": {
            "answers": "rules that apply to a place, how many projects each reaches, and "
            "the nationwide and whole-industry ones apart as market context",
            "reads": "conditions.listing, reach_counts and market",
            "note": "?state=TX (that state's rules and its grid region's), ?cleared=1 "
            "(adds lifted and voted-down rules). Thirty at a time: the opening has the "
            "counts, the states and the first 30 of `rules` and `market`; "
            "?section=rules|market&offset=30 is the next 30 of one, ?limit= up to 100. "
            "`totals` gives each list's length. The same for every reader; cached until "
            "the database changes.",
        },
        "GET /api/rule": {
            "answers": "one rule, its articles with their verified sentences, and every "
            "project it reaches with the fit and why",
            "reads": "one condition, its sources and its exposures",
            "note": "?id=<id>. Exact matches first. Cached until the database changes.",
        },
        "GET /api/publishers": {
            "answers": "which publishers actually decide a stored value",
            "reads": "sources.survey",
            "note": "~0.24s, then cached until the database changes. Its own route so "
            "/api/dataset stays fast.",
        },
        "GET /api/updates": {
            "answers": "what changed on the watchlist, signed good or bad, most material first",
            "reads": "feed.digest — every project with its events, risks and citations — "
            "plus this reader's email ledger and the Monitor tally",
            "note": "?days=<n> or ?since=<iso>, ?limit=<n>. The window is on when a "
            "fact was reported (the article's publish date, else its own date, else "
            "when we stored it), never more than 60 days: see tracker/feed.py. Each "
            "signal says whether it was emailed to this reader, and `last_email` says "
            "when their last one went, so the page can split 'new since your email' "
            "from the rest.",
        },
        "GET /api/new-parties": {
            "answers": "companies a source named on a campus for the first time in the "
            "window — suppliers first — one entry per company, each campus with its role, "
            "date, sentence and source",
            "reads": "parties.newly_named — the citations of the campuses a citation in the "
            "window touches, and those campuses' current parties: two queries and the "
            "one-name table, whatever the fleet's size",
            "note": "?days=<n> (30 by default, 1 to 365), ?role=contractor,utility (any of "
            "the party roles; all by default). Dated by first citation, publication date "
            "first, as the project page's 'new' mark is. Every campus tracked, not only the "
            "watchlist. Cached until the database changes or the day turns.",
        },
        "GET /api/monitor": {
            "answers": "every followed project's open obstacles reported in the last "
            "60 days and the milestone that would clear each, most obstructed first, "
            "plus the watchlist itself, and apart from the obstacles the rules for "
            "their places that reach them and what would clear each",
            "reads": "watchfor.report — the followed projects with their events, risks "
            "and exposures",
            "note": "The page the daily email links to. Older open obstacles are "
            "counted, not listed; unconfirmed ones apart and labelled. `rules` lists "
            "each rule once with the followed projects it reaches; a rule makes no "
            "project 'blocked'. /api/watch-for is the old name.",
        },
        "GET /api/company": {
            "answers": "one company's campuses, as builder or tenant, and their updates "
            "reported in the last 60 days",
            "reads": "company.profile — matched the way a watchlist entry matches, "
            "megawatts counted as on Capex (capex.credits over the cached rollup)",
            "note": "?slug=compass-datacenters. The page is /companies/<slug>. "
            "`new_parties` is /api/new-parties for its campuses over 30 days, the "
            "company itself left out.",
        },
        "GET /api/company-logo": {
            "answers": "the company's own site icon, as an image; 404 when none is found",
            "reads": "company_logo.logo — the cited domain matching the name, cached 30 days",
            "note": "?slug=compass-datacenters. Fetched by the server; never a row.",
        },
        "GET /api/watch": {
            "answers": "which projects this reader follows, and which by an exact watch",
            "reads": "watchlist.watched",
            "note": "For the watch buttons on the Projects table and a project's page.",
        },
        "POST /api/watch": {
            "answers": "adds or drops one watchlist entry; returns the list",
            "writes": True,
            "note": "Body: {action: add|remove, entry | project_id, note?}. "
            "project_id watches exactly that project. The ONLY route here "
            "that writes, because a watch is a statement about whose news to show "
            "and nothing derives from it. Acts on the signed-in account's list, so "
            "it needs an account and not merely a session. Refused under "
            "--no-watch-edits.",
        },
        # The three that spend a token and write nothing. `tracker infer` has never
        # stored its answer anywhere, which is why spending and writing were two
        # separate flags even when this console could still do both.
        "POST /api/infer": {"answers": "one project's inferred analysis", "spends": True},
        "POST /api/overview": {"answers": "one project's AI reading", "spends": True},
        "POST /api/overview/stream": {
            "answers": "that reading as it is generated",
            "spends": True,
        },
        "POST /api/capex/overview/stream": {
            "answers": "an AI reading of one capex position, streamed",
            "spends": True,
        },
        "POST /api/login": {
            "answers": "exchanges an email and password for a session cookie",
            "note": "Body: {email, password, next?}. Answers {ok, next}: `next` is the "
            "console page to go to — the one asked for if it is one of the console's "
            "own page paths, else /.",
        },
        "POST /api/register": {
            "answers": "spends an invite code, creates the account, signs it in",
            "writes": True,
            "note": "Body: {code, email, password, name?, next?}. Answers {ok, next}, as "
            "/api/login does. Unauthenticated by necessity and rate limited by the same "
            "counters as /api/login. Codes come from `tracker users invite`, at a "
            "terminal.",
        },
        "POST /api/logout": {
            "answers": "ends the session and clears the cookie",
            "note": "Needs no session: answered 200 whatever the cookie holds, so "
            "signing out always works.",
        },
        "POST /api/account/password": {
            "answers": "sets the signed-in account's own password",
            "writes": True,
            "note": "Body: {password}. No current password is asked: being signed in "
            "is the authentication. Every other session of the account ends; this one "
            "stays signed in.",
        },
        "GET /api/account/keys": {
            "answers": "the signed-in account's API keys, active first",
            "reads": "the api_key table",
            "note": "Never the key itself: only its name, prefix and dates.",
        },
        "POST /api/account/keys/create": {
            "answers": "a new API key for the signed-in account, shown this once",
            "writes": True,
            "note": "Body: {name}. The key is in the reply and nowhere else; only its "
            "sha256 is stored. At most five active keys per account.",
        },
        "POST /api/account/keys/revoke": {
            "answers": "turns one of the signed-in account's keys off",
            "writes": True,
            "note": "Body: {id}. The row stays, marked revoked, so the list still shows it.",
        },
        "GET /api/admin/users": {
            "answers": "every account in full, the unredeemed invites, whether sign-ups wait "
            "for approval, and what the console could not show",
            "reads": "the account table, and `status.db`",
            "note": "Admins only. Never a password hash. `approval` is `on` or `off`; "
            "`faults` is empty when every page can be built.",
        },
        "POST /api/admin/signups/approval": {
            "answers": "switches whether a sign-up waits for an admin's approval",
            "writes": True,
            "note": "Admins only. Body: {required}. `false` lets in everyone confirmed and "
            "waiting, and emails them. The same as `tracker users approval on|off`.",
        },
        "GET /api/admin/checks": {
            "answers": "one night's spot check — changed values drawn at random for a person "
            "to judge — and the share judged right so far",
            "reads": "the spot_check table",
            "note": "Admins only. `?night=YYYY-MM-DD`, the latest by default. The same as "
            "`tracker checks show` and `tracker checks`.",
        },
        "POST /api/admin/checks/mark": {
            "answers": "records an admin's answer to one spot check",
            "writes": True,
            "note": "Admins only. Body: {id, verdict, note?}; `verdict` one of right, wrong, "
            "unsure. A second answer replaces the first. The same as `tracker checks mark`.",
        },
        "POST /api/admin/users/update": {
            "answers": "changes one account's email, name or whole-database reach",
            "writes": True,
            "note": "Admins only. Body: {id, email?, name?, watch_all?}. Returns what "
            "changed, in words.",
        },
        "POST /api/admin/users/password": {
            "answers": "sets one account's password",
            "writes": True,
            "note": "Admins only. Body: {id, password}. Its sessions end.",
        },
        "POST /api/admin/users/disable": {
            "answers": "switches one account off; it keeps its watchlist",
            "writes": True,
            "note": "Admins only. Body: {id}. Not your own account.",
        },
        "POST /api/admin/users/enable": {
            "answers": "switches one account back on",
            "writes": True,
            "note": "Admins only. Body: {id}.",
        },
        "POST /api/admin/users/signout": {
            "answers": "ends every session one account has open",
            "writes": True,
            "note": "Admins only. Body: {id}. The password is unchanged.",
        },
        "POST /api/admin/users/delete": {
            "answers": "deletes one account and its watchlist",
            "writes": True,
            "note": "Admins only. Body: {id}. Not your own account. Also how a sign-up is "
            "turned down.",
        },
        "POST /api/admin/users/approve": {
            "answers": "lets a waiting sign-up sign in, and emails them",
            "writes": True,
            "note": "Admins only. Body: {id, ai?}. Refused until the address is confirmed. "
            "`ai: true` switches the model panels on in the same step.",
        },
        "POST /api/admin/tranches/rule": {
            "answers": "records an admin's ruling on how one tranche nests in its campus",
            "writes": True,
            "note": "Admins only. Body: {project_id, key, relation, target?, reason?}; "
            "`key` and `target` are `sections[].tranche`, `relation` one of part_of, "
            "same_as, separate, superseded, elsewhere. Outranks the model's and every "
            "automatic rule. The same as `tracker tranches rule`.",
        },
        "POST /api/admin/tranches/undo": {
            "answers": "takes back the ruling on one tranche, whoever made it",
            "writes": True,
            "note": "Admins only. Body: {project_id, key}. 404 when it carried none.",
        },
        "POST /api/signup": {
            "answers": "asks for an account; with an invite code, is /api/register",
            "writes": True,
            "note": "Body: {email, password, name?, code?, next?}. Without a code the "
            "address is confirmed by a mailed link and, unless `tracker users approval "
            "off`, an administrator approves the account; answers the same sentence "
            "whether or not the address was new. A "
            "refusal because sign-ups are closed carries `reason`: mail_off, no_admin, "
            "or full (too many sign-ups already wait on their confirmation link).",
        },
        "POST /api/confirm": {
            "answers": "spends a confirmation link and tells the administrators",
            "writes": True,
            "note": "Body: {token}. The link in the email opens /confirm, which posts it "
            "when the person presses its button — never on load. With approval off, the "
            "press that confirms the address also signs that browser in (`signed_in`).",
        },
        "POST /api/forgot": {
            "answers": "mails a password-reset link if the address has an account",
            "writes": True,
            "note": "Body: {email}. Answers the same either way. One hour, one use. "
            "Refused with `reason: mail_off` when this console cannot send email.",
        },
        "POST /api/reset": {
            "answers": "sets a new password from a reset link, and signs in if allowed",
            "writes": True,
            "note": "Body: {token, password}. Every other session of the account ends.",
        },
    }

    def _api_index(self) -> None:
        """The route map, so a caller does not have to read `_route_get`.

        Written for an agent as much as for a person: the console is driven from a
        terminal as often as from a browser, and "what can I ask this server?" had
        no answer short of reading the source.
        """
        self._json(
            {
                "service": "dc-tracker console",
                "version": __version__,
                "note": (
                    "a reader. Nothing here changes a project, a citation or a "
                    "figure — that is the CLI's job. `tracker tui` has the commands."
                ),
                "allow_ai": self.console.allow_ai,
                "allow_watch": self.console.allow_watch,
                "auth_required": self.console.auth_required,
                "routes": self.API,
            }
        )

    def _claims(self, query: dict[str, list[str]]) -> None:
        """Every claim any citation made about one project, field by field.

        Split out of `/api/dataset` because it was **48% of a 19 MB payload** —
        9.2 MB shipped on every load for a table that renders one project at a
        time, inside a drawer most visits never open. One project's worth is a few
        kilobytes and arrives while the drawer is animating.
        """
        raw = (query.get("project") or [""])[0]
        try:
            project_id = int(raw)
        except ValueError:
            return self._error(400, "project must be an integer id")

        from tracker.export import claims_for

        with self.console.read_session() as session:
            payload = claims_for(session, project_id)
        if payload is None:
            return self._error(404, f"no project {project_id}")
        self._json({"project": project_id, "claims_by_field": payload})

    def _projects(self, query: dict[str, list[str]]) -> None:
        """One page of the projects table, filtered and sorted by the server.

        The table used to be handed every project and do this itself, which meant
        the whole database had to land before the first row could be drawn. Now it
        asks a question. See `webui/query.py` for why the id list is resolved
        before anything is hydrated, and for which predicate mirrors which
        control.

        `total` counts the whole filter, not the page: the reader is told "30 of
        412" and the scroll knows when to stop asking.
        """
        from tracker.webui import query as projects_query

        try:
            filters, offset, limit = projects_query.parse(query)
        except projects_query.BadQuery as exc:
            return self._error(400, str(exc))

        with self.console.read_session() as session:
            total, rows = projects_query.page(
                session, filters, offset=offset, limit=limit, built=self._project_rows()
            )
        self._json(
            {
                "total": total,
                "offset": offset,
                "limit": limit,
                "rows": rows,
                # Echoed so a late response can be recognised as late. The table
                # refetches on every keystroke after a debounce, and a reply that
                # arrives out of order must not be allowed to paint.
                "sort": filters.sort,
                "dir": filters.direction,
                "q": filters.q,
            }
        )

    def _project_rows(self) -> dict[int, dict[str, Any]]:
        """Built table rows by project id, for the database as it is now."""
        from tracker import delays

        # One map of built rows per database version and day (a row says how many
        # days late its campus is), filled as pages are asked for. The map itself
        # is the cached value, so a commit swaps in an empty one.
        return self.console.cached(("project-rows", delays.as_of()), dict)

    def _first_projects_page(self) -> None:
        """Build the rows of the Projects table as it opens, for the warmer, and any
        campus that was last shown with a part missing, wherever that was."""
        from tracker.webui import dataset
        from tracker.webui import query as projects_query

        filters, offset, limit = projects_query.parse({})
        with self.console.read_session() as session:
            projects_query.page(
                session, filters, offset=offset, limit=limit, built=self._project_rows()
            )
            self.console.faults.check(lambda ids: dataset.shown_without(session, ids))

    def _capex(self) -> None:
        """The capex rollup, on its own route.

        It was a key on `/api/dataset`, 304 ms of that payload's 406 ms at the
        time, so every visit to every other view paid for a rollup it does not
        draw. One view reads this, and it asks when it opens.

        Measured on a copy of production, best of seven: ~390 ms and 21
        statements, from ~1,000 ms and 2,031 — see `dataset._capex` for where the
        difference went. And that is the first visit after a change: the answer is
        cached until the database changes (`_capex_bundle`).
        """
        payload, _positions = self._capex_bundle()
        self._json(payload)

    def _capex_bundle(self) -> tuple[dict[str, Any], list[Any]]:
        """The capex payload and its positions, from the cache when nothing changed.

        Keyed on the day as well as the database, because the year and quarter
        columns start at today's date: a rollup cached before midnight would
        otherwise keep last year's first column after New Year until something
        was committed.
        """
        from tracker import capex as capex_mod
        from tracker.webui import dataset

        def fresh() -> tuple[dict[str, Any], list[Any]]:
            with self.console.read_session() as session:
                return dataset.capex_bundle(session)

        return self.console.cached(("capex", capex_mod.as_of()), fresh)

    def _capex_tally(self) -> Any:
        """The cached capex rollup read back as rows (`capex.tally`).

        What the company pages and the map count by, so they count the rows the
        Capex page counts — from the same rollup, not a second run of it.
        """
        from tracker import capex as capex_mod

        payload, positions = self._capex_bundle()
        return capex_mod.tally(positions, payload["duplicates"]["groups"])

    def _articles(self, query: dict[str, list[str]]) -> None:
        """Every cited article, grouped by publisher.

        Also moved off `/api/dataset`, and for a sharper reason than size: the
        browser was regrouping every project's citations to build this list, so
        the citations had to be in the list payload — 75.6 KB of a 252 KB fixture
        response — for one view of six.

        Three sizes. Bare, it is the publisher list: a name, a count and a date
        each. `?host=` is one publisher's articles, asked for when a reader
        expands that card, and `?q=` searches across all of them and returns the
        first hundred matches expanded, with how many there are. `?url=` is one
        article opened: the sentence behind each field it supports.
        """
        from tracker.webui import dataset

        q = (query.get("q") or [""])[0]
        host = (query.get("host") or [""])[0]
        url = (query.get("url") or [""])[0]
        if url:
            with self.console.read_session() as session:
                found = dataset.article(session, url)
            if found is None:
                return self._error(404, "nothing here cites that url")
            return self._json({"article": found})

        # The resting list and each publisher's expansion are asked for again and
        # again, so they are cached. A search is not: the box refetches as it is
        # typed, every keystroke a new question, and caching those would only push
        # the answers worth keeping out of a bounded cache.
        if q.strip():
            with self.console.read_session() as session:
                return self._json(dataset.articles(session, q=q, host=host))
        self._json(self._articles_shared(host))

    def _articles_shared(self, host: str = "") -> dict[str, Any]:
        """The citations list with no search typed, the same for every reader, cached."""
        from tracker.webui import dataset

        def fresh() -> dict[str, Any]:
            with self.console.read_session() as session:
                return dataset.articles(session, q="", host=host)

        return self.console.cached(("articles", host), fresh)

    def _project(self, query: dict[str, list[str]]) -> None:
        """One project, everything about it, for that project's own page.

        The page at `/projects/<id>` is the reason this exists. It replaced a
        drawer that read the project out of the already-loaded list payload — so
        it could only ever show what that payload carried, which is deliberately
        less than a project *is*: `claims_by_field` alone is 48% of it and is left
        out. A page whose subject is one project should not be limited by a
        decision made to keep a 300-row table small.

        Read fresh per visit rather than from the list. The list is a snapshot
        taken when the console loaded; an ingest run on the host moves values
        underneath it, and the page is where somebody goes to *check* a figure.

        Deliberately the whole object rather than a cheaper subset. It is a few
        kilobytes for one row, the shape is already defined and tested, and
        `dataset.project_payload` is the same function the list uses — so the page
        cannot disagree with the row the reader clicked.
        """
        raw = (query.get("id") or [""])[0]
        try:
            project_id = int(raw)
        except ValueError:
            return self._error(400, "id must be an integer project id")

        from tracker.models import Project
        from tracker.webui import rules
        from tracker.webui.dataset import project_payload

        with self.console.read_session() as session:
            project = session.get(Project, project_id)
            if project is None:
                return self._error(404, f"no project {project_id}")
            # Inside the session: the payload walks `sources`, `risks`, `blocks`
            # and `parties`, and a detached instance raises on the first of them.
            payload = project_payload(project, claims=True)
            # Beside the project, never inside it: a rule for its place is not a
            # fact about this campus, and the project's own payload is what every
            # count, the blocker and the confidence are read from.
            exposures = rules.exposures(session, project_id)
        self._json({"project": payload, "exposures": exposures})

    def _company(self, query: dict[str, list[str]]) -> None:
        """One company's campuses and recent updates, for `/companies/<slug>`.

        `watching` says whether this reader follows the company as a whole — the
        page's Watch button — and is False with nobody signed in. The megawatts are
        counted from the cached capex rollup (`_capex_tally`), so they are the
        Capex page's own figures rather than a second count of the same rows.
        """
        from tracker import company, watchlist

        wanted = (query.get("slug") or [""])[0]
        if not company.SLUG.fullmatch(wanted):
            return self._error(400, "slug must be lowercase letters, digits and hyphens")
        account_id = self._account_id
        tally = self._capex_tally()
        with self.console.read_session() as session:
            payload = company.profile(session, wanted, tally=tally)
            if payload is None:
                return self._error(404, f"no project is built or occupied by {wanted!r}")
            payload["watching"] = account_id is not None and any(
                row.company_key == payload["key"] and not row.project_key
                for row in watchlist.entries(session, account_id=account_id)
            )
        payload["allow_watch"] = self.console.allow_watch and account_id is not None
        self._json(payload)

    def _company_logo(self, query: dict[str, list[str]]) -> None:
        """A company's own icon, fetched from its website once and cached on disk.

        The server fetches it because the console's policy loads images only from
        itself. The image is sent under its own policy with `sandbox` and nothing
        allowed, so an SVG opened directly in a tab cannot run a script under this
        origin; inside the page's `<img>` it could not anyway. 404 when the company
        has no findable website or icon, and the page draws initials instead.
        """
        from tracker import company, company_logo
        from tracker.config import cache_dir, get_settings

        wanted = (query.get("slug") or [""])[0]
        if not company.SLUG.fullmatch(wanted):
            return self._error(400, "slug must be lowercase letters, digits and hyphens")
        tally = self._capex_tally()
        with self.console.read_session() as session:
            payload = company.profile(session, wanted, tally=tally)
        domain = payload and payload.get("domain")
        found = (
            company_logo.logo(
                wanted, domain, cache=cache_dir("logos"), user_agent=get_settings().user_agent
            )
            if domain
            else None
        )
        if found is None:
            return self._error(404, f"no logo found for {wanted!r}")
        data, kind = found
        self._send(
            200,
            data,
            kind,
            cache="private, max-age=86400",
            csp="default-src 'none'; style-src 'unsafe-inline'; sandbox",
        )

    def _article(self, query: dict[str, list[str]]) -> None:
        """Reader view of one cited article, for the sources modal's frame.

        Serves a whole document rather than JSON because that is what the frame
        loads. Same-origin, so the parent's `default-src 'self'` already permits
        it; the document then carries its own `default-src 'none'`, and the frame
        that holds it carries `sandbox` with no `allow-` tokens.

        **The console reads a page the pipeline already chose, and nothing else.**
        `article.load` refuses any URL that is not a stored `source.url` — the
        allowlist is the database itself. Without that rule a console reachable
        from a network is a request forwarder aimed at whatever sits behind it,
        and being read-only says nothing about where it may be pointed.

        A cache miss costs one ordinary request and is written back, so the second
        reader of an article waits for nothing. A refusal is written back too, for
        half an hour (`article.REFUSAL_TTL_S`): a publisher that blocks us costs one
        wait on the network, not one per open. It writes files, never a row.
        """
        url = (query.get("url") or [""])[0].strip()
        if not url:
            return self._error(400, "url is required")
        if urlsplit(url).scheme not in {"http", "https"}:
            return self._error(400, "url must be http or https")

        from tracker.config import home
        from tracker.webui import article as article_mod

        root = home() / ".cache"
        with self.console.read_session() as session:
            found = article_mod.load(
                session, url, cache_dir=root / "articles", reader_dir=root / "reader"
            )
        if found.error and not found.body:
            return self._error(404, found.error)
        dark = (query.get("theme") or [""])[0] == "dark"
        page = article_mod.render(found, dark=dark).encode("utf-8")
        self._send(
            200,
            page,
            "text/html; charset=utf-8",
            # Its own policy, not the console's: this document is somebody else's
            # markup. Nothing may load except images, and no script at all — which
            # is the third of three independent guards, after sanitising the HTML
            # and sandboxing the frame that holds it.
            csp="default-src 'none'; img-src https: data:; style-src 'unsafe-inline'",
        )

    def _publishers(self) -> None:
        self._json(self._publishers_shared())

    def _publishers_shared(self) -> dict[str, Any]:
        """Which publishers actually decide a stored value.

        **Its own route, and that is not a style choice.** `/api/dataset` is
        refetched on every redraw and after every run, so a scan belongs anywhere
        but there. Measured on the live database: `sources.survey` 0.24s. Fetched
        once, when Sources opens, and the page renders what it already has from the
        dataset while this arrives.

        Named `_publishers` rather than `_landing`, because it no longer answers
        for the landing page. That page used to ask "can I trust these numbers?"
        and answered it with an evidence census and a tier sweep costing 3.5
        seconds between them; it is now the Updates page, and the census and the
        sweep are `tracker stats` and `tracker clean`, where they always also were.
        A route named for a page it does not serve is how a name goes stale.

        Nothing is computed here. The survey is the same function the CLI calls,
        for the reason `docs/architecture.md` states: the console makes no
        judgements of its own. It is cached until the database changes.
        """
        from tracker import sources

        def fresh() -> dict[str, Any]:
            with self.console.read_session() as session:
                survey = sources.survey(session)
            return {
                "sources": {
                    "publishers": len(survey.hosts),
                    "citations": survey.sources_read,
                    "decisions": survey.decisions,
                    "contested": survey.contested,
                    # Every publisher that decided anything, most first, and only what
                    # the page reads of each. It was the top eight, and the page took
                    # their sum for the total: on 2026-12-23 it said 41% of the values
                    # rest on one publisher where 13% do, and "nothing rests on it yet"
                    # beside 1,505 publishers that do decide values.
                    "deciding": [
                        {"host": h.host, "decisive": h.decisive, "contested": h.contested}
                        for h in survey.ranked(by="decisive")
                        if h.decisive
                    ],
                },
            }

        return self.console.cached(("publishers",), fresh)

    def _updates(self, query: dict[str, list[str]]) -> None:
        """What changed on the watchlist, and whether it was good news.

        The Updates page, the console's first. Everything on it is derived —
        `tracker.feed` stores nothing — so this route is a read like any other and
        is safe on a console started `--no-run`.

        **Not folded into `/api/dataset`.** The dataset already ships every
        project's events and risks, so a page *could* assemble this in the
        browser, and an earlier draft did. Two things decided against it: the
        window has to be applied to `recorded_at`, which means re-deriving in
        JavaScript the one rule this feature exists to get right, and
        `feed.digest` calls `tracks.standing` per project to find what a blocked
        track was waiting for — the judgement `docs/architecture.md` says the
        console must never make for itself.

        `?days=` and `?since=` are the same knob, and `?since=` wins when both are
        given. An unparseable value is a 400 rather than a silent fallback to a
        week, because "no updates" and "your filter was ignored" look identical on
        the page.
        """

        from tracker import feed

        since: dt.datetime | None = None
        raw = (query.get("since") or [""])[0]
        if raw:
            try:
                since = dt.datetime.fromisoformat(raw)
            except ValueError:
                return self._error(400, f"since must be an ISO date or datetime, not {raw!r}")

        days = feed.DEFAULT_DAYS
        raw_days = (query.get("days") or [""])[0]
        if raw_days:
            try:
                days = int(raw_days)
            except ValueError:
                return self._error(400, f"days must be a whole number, not {raw_days!r}")
            if days < 1:
                return self._error(400, "days must be at least 1")

        limit: int | None = None
        raw_limit = (query.get("limit") or [""])[0]
        if raw_limit:
            try:
                limit = max(1, int(raw_limit))
            except ValueError:
                return self._error(400, f"limit must be a whole number, not {raw_limit!r}")

        # One session for both, because both walk the same projects: the digest to
        # find what changed, the watchlist to say which entry each one came from.
        #
        # `account_id` is this reader's, so two people on one console get two
        # different pages. None — nobody signed in, on a console with no accounts
        # at all — reaches `feed.digest`'s existing "no watchlist, read everything"
        # path, so the anonymous case needed no branch of its own.
        #
        # The watchlist is resolved once and handed to the digest. Both need it,
        # and resolving it walks every project's company keys — 35-85 ms each on a
        # copy of production — so the route used to pay that twice. With nobody
        # signed in there is no list to draw, and the digest resolves its own
        # every-account view exactly as it always has.
        from tracker import watchfor

        account_id = self._account_id
        with self.console.read_session() as session:
            entities = self._watched(session, account_id) if account_id is not None else None
            payload = feed.digest(
                session,
                since=since,
                days=days,
                limit=limit,
                account_id=account_id,
                entities=entities,
            ).as_json()
            payload["watchlist"] = self._watchlist_json(session, account_id, entities=entities)
            # So the toggle can show its own state. `watching_everything` in the
            # digest says what this *view* is; this says what the person asked for,
            # and with no account there is nobody to have asked.
            payload["watch_all"] = (
                bool(feed.watches_all(session, account_id)) if account_id is not None else False
            )
            payload.update(self._email_json(session, account_id, payload))
            payload["watch"] = watchfor.report(
                session, account_id=account_id, entities=entities
            ).as_json()["counts"]

        payload["days"] = days
        payload["allow_watch"] = self.console.allow_watch and account_id is not None
        self._json(payload)

    def _new_parties(self, query: dict[str, list[str]]) -> None:
        """Companies newly named on a campus, across every campus tracked.

        The Updates page's "Newly mentioned suppliers", asked for with the page's own
        window. Its own route rather than a key of `/api/updates`: that answer is per
        reader and never cached, this one is the same for everybody, so it is cached
        until the database changes — and the day turns, because the window moves
        with it. A failure costs the page one section, not its updates.

        Every role comes back and the page filters, because each role's chip shows
        its count; `?role=` is for a caller that wants one kind.
        """
        from tracker import delays, parties
        from tracker.vocab import PARTY_ROLES

        days = parties.NEW_DAYS
        raw_days = (query.get("days") or [""])[0]
        if raw_days:
            try:
                days = int(raw_days)
            except ValueError:
                return self._error(400, f"days must be a whole number, not {raw_days!r}")
            if not 1 <= days <= 365:
                return self._error(400, "days must be from 1 to 365")
        roles: tuple[str, ...] | None = None
        raw_roles = (query.get("role") or [""])[0].strip()
        if raw_roles:
            roles = tuple(r.strip().lower() for r in raw_roles.split(",") if r.strip())
            unknown = [r for r in roles if r not in PARTY_ROLES]
            if unknown:
                return self._error(
                    400, f"role {unknown[0]!r} is not one of {', '.join(PARTY_ROLES)}"
                )
            roles = tuple(sorted(set(roles)))
        today = delays.as_of()

        def fresh() -> dict[str, Any]:
            with self.console.read_session() as session:
                return parties.newly_named(session, days=days, roles=roles, today=today)

        self._json(self.console.cached(("new_parties", days, roles, today), fresh))

    def _email_json(
        self, session: Any, account_id: int | None, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """This reader's last email, and which of the listed signals it carried.

        Marks each signal in place with `emailed`, from the mailer's own ledger,
        so the page can say "new since your email" and "already in your inbox"
        without guessing from dates. Nobody signed in has no inbox.
        """
        from tracker import notify

        last = notify.last_email(session, account_id) if account_id is not None else None
        sent = notify.sent_keys(session, account_id) if account_id is not None else set()
        for group in ("signals", "held"):
            for item in payload.get(group, []):
                keys = item.get("keys") or ([item["key"]] if item.get("key") else [])
                item["emailed"] = any(k in sent for k in keys)
        return {
            "last_email": (
                {
                    "at": last.prepared_at.isoformat(),
                    "sent_at": last.sent_at.isoformat() if last.sent_at else None,
                    "kind": last.kind,
                    "updates": last.updates,
                }
                if last is not None
                else None
            )
        }

    def _monitor(self) -> None:
        """Every followed project's recent open obstacles, what would clear each,
        and the watchlist itself — the Monitor page is where the list is edited.

        The page the daily email's "see the full list" button opens. Derived like
        `/api/updates` — `tracker.watchfor` stores nothing — and per reader, so
        never cached across accounts.
        """
        from tracker import feed, notify, watchfor

        account_id = self._account_id
        with self.console.read_session() as session:
            entities = self._watched(session, account_id) if account_id is not None else None
            payload = watchfor.report(session, account_id=account_id, entities=entities).as_json()
            payload["watchlist"] = self._watchlist_json(session, account_id, entities=entities)
            payload["watch_all"] = (
                bool(feed.watches_all(session, account_id)) if account_id is not None else False
            )
            payload["allow_watch"] = self.console.allow_watch and account_id is not None
            last = notify.last_email(session, account_id) if account_id is not None else None
            # Read inside the block. A read session rolls back on the way out, which
            # expires every row it loaded, so `last.prepared_at` after it raised
            # DetachedInstanceError — the page failed for anyone who had been emailed.
            payload["last_email"] = last.prepared_at.isoformat() if last is not None else None
        self._json(payload)

    def _watched(self, session: Any, account_id: int) -> list[Any]:
        """One account's watchlist, matched against the shared campus index.

        The index — every campus with the company keys it answers to — is the same
        for every reader, so it is built once per database version
        (`watchlist.load_index`, about half a second on production's 1,600
        campuses) instead of once per Updates, Monitor or Projects request. Only
        the matching, which is per reader, runs each time.
        """
        from tracker import watchlist

        return watchlist.watched(session, account_id=account_id, index=self._watch_index())

    def _watch_index(self) -> Any:
        """`watchlist.load_index`, shared by every reader until the data changes."""
        from tracker import watchlist

        def fresh() -> Any:
            with self.console.read_session() as session:
                return watchlist.load_index(session)

        return self.console.cached(("watchlist-index",), fresh)

    def _watch_state(self) -> None:
        """Which projects this reader follows, and which of those by an exact watch.

        What the Projects table and a project's own page need to draw their watch
        buttons, without the digest or the obstacle report behind it. `watched` is
        every project any entry covers; `exact` is the ones a button can turn off —
        a project covered only by a company-wide entry is turned off on Monitor.
        """
        from tracker import feed

        account_id = self._account_id
        if account_id is None:
            return self._json(
                {"watched": [], "exact": [], "watch_all": False, "allow_watch": False}
            )
        with self.console.read_session() as session:
            entities = self._watched(session, account_id)
            covered: dict[int, str] = {}
            for entity in entities:
                for pid in entity.matches:
                    covered.setdefault(pid, entity.entry)
            payload = {
                "watched": sorted(covered),
                "via": {str(pid): entry for pid, entry in covered.items()},
                "exact": sorted(e.project_id for e in entities if e.project_id is not None),
                "watch_all": bool(feed.watches_all(session, account_id)),
                "allow_watch": self.console.allow_watch,
            }
        self._json(payload)

    def _rules(self, query: dict[str, list[str]]) -> None:
        """The Rules view: rules for a place, how many projects each reaches, the market.

        The same for every reader, so cached until the database changes. `?state=`
        is a two-letter code and takes in the rules of the grid region that state is
        mostly in (`webui/rules.listing`); `?cleared=1` adds lifted and voted-down
        rules. An unknown state is a 400 rather than an empty page, because "no
        rules" and "your filter was not understood" look the same.

        Sent a page at a time (`webui/rules.page`): the opening carries the first
        thirty of each list, and `?section=rules&offset=30` the next thirty of one.
        The whole list stays in the cache, so the next part costs no query.
        """
        from tracker.webui import rules

        state = (query.get("state") or [""])[0].strip().upper() or None
        if state is not None and not re.fullmatch(r"[A-Z]{2}", state):
            return self._error(400, f"state must be a two-letter code, not {state!r}")
        cleared = (query.get("cleared") or [""])[0] in {"1", "true", "yes"}
        section = (query.get("section") or [""])[0] or None
        if section is not None and section not in rules.SECTIONS:
            return self._error(400, f"section must be rules or market, not {section!r}")
        try:
            offset = int((query.get("offset") or ["0"])[0] or 0)
            limit = int((query.get("limit") or [str(rules.PAGE)])[0] or rules.PAGE)
        except ValueError:
            return self._error(400, "offset and limit must be whole numbers")
        if offset < 0 or not 1 <= limit <= rules.PAGE_MOST:
            return self._error(400, f"offset must be 0 or more and limit 1 to {rules.PAGE_MOST}")

        listed = self._rules_shared(state, cleared)
        self._json(rules.page(listed, section=section, offset=offset, limit=limit))

    def _rules_shared(self, state: str | None = None, cleared: bool = False) -> dict[str, Any]:
        """The Rules view for one filter, the same for every reader, cached."""
        from tracker.webui import rules

        def fresh() -> dict[str, Any]:
            with self.console.read_session() as session:
                return rules.listing(session, state=state, cleared=cleared)

        return self.console.cached(("rules", state, cleared), fresh)

    def _rule(self, query: dict[str, list[str]]) -> None:
        """One rule, its articles, and every project it reaches with the fit and why.

        Asked for when a rule is opened on the Rules view, so the list does not
        carry two hundred projects per statewide rule. Cached like `/api/rules`.
        """
        from tracker.webui import rules

        raw = (query.get("id") or [""])[0]
        try:
            condition_id = int(raw)
        except ValueError:
            return self._error(400, "id must be an integer rule id")

        def fresh() -> dict[str, Any] | None:
            with self.console.read_session() as session:
                return rules.one(session, condition_id)

        payload = self.console.cached(("rule", condition_id), fresh)
        if payload is None:
            return self._error(404, f"no rule {condition_id}")
        self._json(payload)

    def _set_watch_all(self, account_id: int, value: bool) -> None:
        """Turn "read the whole database" on or off for the signed-in account.

        Stored rather than held in the page, because it decides what the *server*
        reads: `feed.digest` consults it, and a preference the browser kept would
        be a second opinion about which rows a person watches.
        """
        from tracker.models import Account

        try:
            with self.console.write_session() as session:
                account = session.get(Account, account_id)
                if account is None:
                    return self._error(404, "that account no longer exists; sign in again")
                account.watch_all = bool(value)
                session.flush()
                result = {
                    "watch_all": bool(account.watch_all),
                    "watchlist": self._watchlist_json(session, account_id),
                }
        except OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            return self._error(503, "the database is busy writing; try again in a moment")
        return self._json(result)

    def _watchlist_json(
        self, session: Any, account_id: int | None, *, entities: list[Any] | None = None
    ) -> list[dict[str, Any]]:
        """One account's watchlist as the page renders it, against today's projects.

        The page needs more than the digest's per-entity tally: the note, and the
        project count, so an entry matching nothing can say so rather than looking
        like a quiet week.

        Empty for `account_id=None`, and that is not the same as "no entries". A
        visitor to an open console has no list because there is nobody to own one;
        the page reads `account` from `/api/dataset` to tell the two apart.

        `entities` is the list already resolved for this account, when the caller
        has it — see `_updates`.
        """
        if account_id is None:
            return []
        if entities is None:
            entities = self._watched(session, account_id)
        return [entity.as_json() for entity in entities]

    def _watch(self, body: dict[str, Any]) -> None:
        """Add or drop one entry on the signed-in account's watchlist.

        **The one write this console performs**, and the narrowness is the argument
        for it. `watch` rows say whose news to show; nothing derives from them, no
        ingest reads them, and dropping the table would lose a preference rather
        than a fact.

        **It needs an account, not merely a session.** On a console with no accounts
        every request is anonymous and allowed — but a watchlist with no owner is
        the shared list that accounts exist to replace, so there is nothing here for
        that visitor to edit and saying so is better than inventing an owner.

        Opened read-write for the duration, rather than through
        `console.read_session`. The single-writer FILE lock that `tracker` commands
        take is deliberately *not* acquired: it is held for the hours a crawl runs,
        and a watchlist edit that fails because the nightly ingest is halfway
        through would be a worse answer than waiting. SQLite's `busy_timeout` (5s,
        set in `db._apply_pragmas`) is the right instrument for a single-row insert,
        and a genuine contention still surfaces as an error rather than a silent
        no-op.
        """
        if not self.console.allow_watch:
            return self._error(403, "this console was started with --no-watch-edits")

        account_id = self._account_id
        if account_id is None:
            return self._error(
                403,
                "a watchlist belongs to an account, and this console has none. "
                "Create one with `tracker users add` and sign in.",
            )

        from tracker.watchlist import WatchError, add, add_project, remove, remove_project

        action = str(body.get("action") or "").strip()
        entry = str(body.get("entry") or "").strip()
        note = body.get("note")
        # The button on a Projects row or a project's page names the row by id,
        # which watches exactly that project (migration 0033). A bool is an int in
        # Python, so it is refused by name rather than silently read as #1.
        project_id = body.get("project_id")
        if project_id is not None and (
            isinstance(project_id, bool) or not isinstance(project_id, int)
        ):
            return self._error(400, "project_id must be a whole number")
        if action not in {"add", "remove", "watch_all"}:
            return self._error(400, "action must be 'add', 'remove' or 'watch_all'")
        if action == "watch_all":
            # The toggle behind "watch everything". Same gate and same owner as an
            # entry edit, because it is the same kind of statement: which rows this
            # person's page reads. It grants nothing — the Projects page already
            # shows every row to anybody signed in.
            wanted = body.get("value")
            if not isinstance(wanted, bool):
                return self._error(400, "value must be true or false")
            return self._set_watch_all(account_id, wanted)
        if not entry and project_id is None:
            return self._error(400, "entry or project_id is required")
        if len(entry) > 200:
            return self._error(400, "entry is too long")
        if note is not None and not isinstance(note, str):
            return self._error(400, "note must be a string")

        try:
            with self.console.write_session() as session:
                if project_id is not None and action == "add":
                    row, created = add_project(
                        session, project_id, account_id=account_id, note=(note or None)
                    )
                    result = {"entry": row.entry, "project_id": project_id, "created": created}
                elif project_id is not None:
                    result = {
                        "project_id": project_id,
                        "removed": remove_project(session, project_id, account_id=account_id),
                    }
                elif action == "add":
                    row, created = add(session, entry, account_id=account_id, note=(note or None))
                    result = {"entry": row.entry, "created": created}
                else:
                    result = {
                        "entry": entry,
                        "removed": remove(session, entry, account_id=account_id),
                    }
                # Read back inside the same session, so the response describes the
                # list as this write left it rather than as a second connection
                # happened to find it.
                result["watchlist"] = self._watchlist_json(session, account_id)
        except WatchError as exc:
            return self._error(400, str(exc))
        except OperationalError as exc:
            # "database is locked": something else is writing. Actionable, and not
            # a 500 — the request was fine, the moment was not.
            if "locked" not in str(exc).lower():
                raise
            return self._error(503, "the database is busy writing; try again in a moment")

        self._json(result)

    def _infer(self, body: dict[str, Any]) -> None:
        """Run `tracker infer` for one project and return it as structured JSON.

        A POST, and gated on a confirmation string, for the same reason the
        briefing is: it spends LLM tokens, and a GET that spends money is a GET a
        browser will re-issue on a back button.

        **Deliberately not cached and deliberately not stored.** The briefing is
        cached by content fingerprint because it describes the row as it stands;
        an inference is a judgement about what might go wrong next, its value is
        that somebody asked for it just now, and `tracker infer` has never written
        one to the database. So the panel behind it is a button, not something
        that runs when a drawer opens — the one place in this console where a cost
        is paid only on a deliberate click.

        The response shape is `infer.Analysis` with nothing added: obstacles,
        signals, whatever the model tried to assert and was refused, and the model
        that said it. The refusals are included rather than dropped because a
        model reaching for `investment_usd` is something the operator should see.
        """
        from tracker.infer import analyse
        from tracker.models import Project

        try:
            project_id = int(body.get("project_id"))
        except (TypeError, ValueError):
            return self._error(400, "project_id must be an integer")

        with self.console.read_session() as session:
            project = session.get(Project, project_id)
            if project is None:
                return self._error(404, f"no project #{project_id}")

            refused = self._ai_refused(session)
            if refused:
                return self._error(403, refused)
            if str(body.get("confirm") or "").strip() != "infer":
                return self._error(
                    400, 'Running an inference spends LLM tokens. Re-send with confirm="infer".'
                )

            from tracker.config import get_settings
            from tracker.llm import LLMUnavailable, reasoning_extractor

            try:
                extractor = reasoning_extractor(get_settings())
            except LLMUnavailable as exc:
                return self._error(503, str(exc))

            analysis = analyse(project, extractor=extractor)
            payload = {
                "project_id": project.id,
                "model": analysis.model,
                "rejected": list(analysis.rejected),
                "obstacles": [
                    {
                        "category": r.category,
                        "severity": r.severity,
                        "confidence": round(r.confidence, 2),
                        "reasoning": r.reasoning,
                    }
                    for r in analysis.obstacles
                ],
                "signals": [
                    {
                        "signal": s.signal,
                        "confidence": round(s.confidence, 2),
                        "reasoning": s.reasoning,
                    }
                    for s in analysis.signals
                ],
            }
        if analysis.empty:
            payload["empty"] = True
        self._json(payload)

    def _overview(self, body: dict[str, Any]) -> None:
        """Write, or return, the briefing for one project.

        A POST rather than a GET because it can spend money, and a GET that costs
        money is a GET a browser will happily make twice on a back button.

        Reads the database `mode=ro` like every other read path — the briefing is
        never stored, so there is nothing to write. Served from cache whenever the
        row has not changed since it was written; the fingerprint covers the
        sources too, because gaining a citation changes how trustworthy a row is
        without moving any value.
        """
        from tracker import overview as overview_mod
        from tracker.models import Project

        try:
            project_id = int(body.get("project_id"))
        except (TypeError, ValueError):
            return self._error(400, "project_id must be an integer")

        with self.console.read_session() as session:
            project = session.get(Project, project_id)
            if project is None:
                return self._error(404, f"no project #{project_id}")

            ready = overview_mod.cached(project)
            if ready is not None:
                return self._json({**ready.as_json(), "cached": True})

            refused = self._ai_refused(session)
            if refused:
                return self._error(403, refused)
            if str(body.get("confirm") or "").strip() != "overview":
                return self._error(
                    400, 'Writing a briefing spends LLM tokens. Re-send with confirm="overview".'
                )

            from tracker.config import get_settings
            from tracker.llm import LLMUnavailable, fast_extractor

            try:
                extractor = fast_extractor(get_settings())
            except LLMUnavailable as exc:
                return self._error(503, str(exc))

            written = overview_mod.write(project, extractor=extractor)

        if written is None:
            return self._error(502, "the model did not return a usable briefing")
        self._json({**written.as_json(), "cached": False})

    def _overview_stream(self, body: dict[str, Any]) -> None:
        """The briefing, sent as it is written.

        Server-sent events over a POST, which `EventSource` cannot do — the client
        reads the body with `fetch`. Worth the small awkwardness: the alternative
        is a GET that spends money, and a browser will re-issue a GET on a back
        button without asking anybody.

        A cached briefing is sent as one frame. Nothing is generated twice, and the
        panel does not perform a typewriter animation over text it already had.
        """
        from tracker import overview as overview_mod
        from tracker.models import Project

        try:
            project_id = int(body.get("project_id"))
        except (TypeError, ValueError):
            return self._error(400, "project_id must be an integer")

        with self.console.read_session() as session:
            project = session.get(Project, project_id)
            if project is None:
                return self._error(404, f"no project #{project_id}")

            ready = overview_mod.cached(project)
            if ready is not None:
                return self._send(
                    200,
                    (
                        _sse({"type": "text", "text": ready.text})
                        + _sse({"type": "end", **ready.as_json(), "cached": True})
                    ).encode("utf-8"),
                    "text/event-stream; charset=utf-8",
                )

            refused = self._ai_refused(session)
            if refused:
                return self._error(403, refused)
            if str(body.get("confirm") or "").strip() != "overview":
                return self._error(
                    400, 'Writing a briefing spends LLM tokens. Re-send with confirm="overview".'
                )

            from tracker.config import get_settings
            from tracker.llm import LLMUnavailable, fast_extractor

            try:
                extractor = fast_extractor(get_settings())
            except LLMUnavailable as exc:
                return self._error(503, str(exc))

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()

            wrote = False
            failed: str | None = None
            try:
                for piece in overview_mod.stream(project, extractor=extractor):
                    wrote = True
                    self.wfile.write(_sse({"type": "text", "text": piece}).encode("utf-8"))
                    self.wfile.flush()
            except overview_mod.BriefingFailed as exc:
                failed = str(exc)

            done = overview_mod.cached(project)
            tail = (
                {"type": "end", **done.as_json(), "cached": False}
                if done is not None
                else {"type": "error", "error": "the model did not return a usable briefing"}
            )
            if failed is not None:
                # Why, in words: a provider that is down for a minute is not a row
                # with nothing to say, and "try again" means something different.
                tail = {"type": "error", "error": failed}
            elif not wrote and done is None:
                tail = {
                    "type": "error",
                    "error": "the model answered with nothing usable — try again",
                }
            self.wfile.write(_sse(tail).encode("utf-8"))
            self.wfile.flush()

    def _capex_overview_stream(self, body: dict[str, Any]) -> None:
        """A buyer-position briefing for the capex table's hover card.

        Same contract as `_overview_stream` — POST because it can spend, a
        confirm token, cached briefings sent as one frame — over a derived
        subject: the position comes from the same rollup the table was drawn
        from, so the reading can never describe a rollup the table is not showing.

        It used to recompute that rollup on every hover — the card fires 450 ms
        after the pointer settles, so sweeping down the table cost half a second
        per row. The rollup is the cached one now (`_capex_bundle`), recomputed
        only when the database changes; the projects are read fresh, a few rows.
        """
        from tracker import overview as overview_mod
        from tracker.models import Project

        if "key" not in body:
            return self._error(400, "key is required (the position's buyer key; empty is valid)")
        key = str(body.get("key") or "")

        _payload, positions = self._capex_bundle()
        with self.console.read_session() as session:
            position = next((p for p in positions if p.key == key), None)
            if position is None:
                return self._error(404, f"no buyer position {key!r}")
            projects = [
                row
                for pid in position.project_ids
                if (row := session.get(Project, pid)) is not None
            ]

            ready = overview_mod.cached_position(position, projects)
            if ready is not None:
                return self._send(
                    200,
                    (
                        _sse({"type": "text", "text": ready.text})
                        + _sse({"type": "end", **ready.as_json(), "cached": True})
                    ).encode("utf-8"),
                    "text/event-stream; charset=utf-8",
                )

            refused = self._ai_refused(session)
            if refused:
                return self._error(403, refused)
            if str(body.get("confirm") or "").strip() != "overview":
                return self._error(
                    400, 'Writing a briefing spends LLM tokens. Re-send with confirm="overview".'
                )

            from tracker.config import get_settings
            from tracker.llm import LLMUnavailable, fast_extractor

            try:
                extractor = fast_extractor(get_settings())
            except LLMUnavailable as exc:
                return self._error(503, str(exc))

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()

            wrote = False
            failed: str | None = None
            try:
                for piece in overview_mod.stream_position(position, projects, extractor=extractor):
                    wrote = True
                    self.wfile.write(_sse({"type": "text", "text": piece}).encode("utf-8"))
                    self.wfile.flush()
            except overview_mod.BriefingFailed as exc:
                failed = str(exc)

            done = overview_mod.cached_position(position, projects)
            tail = (
                {"type": "end", **done.as_json(), "cached": False}
                if done is not None
                else {"type": "error", "error": "the model did not return a usable briefing"}
            )
            if failed is not None:
                # Why, in words: a provider that is down for a minute is not a row
                # with nothing to say, and "try again" means something different.
                tail = {"type": "error", "error": failed}
            elif not wrote and done is None:
                tail = {
                    "type": "error",
                    "error": "the model answered with nothing usable — try again",
                }
            self.wfile.write(_sse(tail).encode("utf-8"))
            self.wfile.flush()


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


class _Offline(Handler):
    """A handler with no request behind it, for building the shared pages.

    The `_*_shared` methods, `_capex_bundle`, `_map_summary`, `_watch_index` and
    `_first_projects_page` read only `self.console`, which is what lets the warmer call them; anything
    that reads a request — headers, the cookie, who is signed in — must not be
    called on this.
    """

    def __init__(self, console: Console) -> None:  # no socket, so no super()
        self.console = console


def serve(
    db_path: Path,
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
    allow_ai: bool = True,
    allow_watch: bool = True,
    published: bool = False,
) -> None:
    """Run the console until interrupted.

    `published` is True behind a tunnel, and makes the console require a sign-in
    for as long as it runs — see `Console.published`.
    """
    from tracker import accounts, mailwatch
    from tracker.config import get_settings

    settings = get_settings()
    console = Console(
        db_path,
        allow_ai=allow_ai,
        allow_watch=allow_watch,
        published=published,
        docs_host=docsite.hostname(settings.docs_hostname),
        console_host=docsite.hostname(settings.tunnel_hostname),
        api_host=docsite.hostname(settings.api_hostname),
        status_host=docsite.hostname(settings.status_hostname),
        status_interval_s=settings.status_interval_s,
    )
    # The status page's checks, only where there is a status page to show them: a
    # console on a laptop has no public address to check.
    prober = None
    addresses = statussite.targets(
        {
            "console": console.console_host,
            "api": console.api_host,
            "docs": console.docs_host,
        }
    )
    # Made now rather than on the first sign-in to an unknown address, which
    # would otherwise cost two scrypts where every later one costs one.
    accounts.decoy_hash()
    handler = type("BoundHandler", (Handler,), {"console": console})
    httpd = ThreadingHTTPServer((host, port), handler)
    httpd.daemon_threads = True
    # Started once the port is bound, so a request the first round sends waits in
    # the listen queue instead of meeting a closed port: the first deploy started it
    # before, and its first round recorded the server's own restart as an outage.
    if console.status_host and addresses:
        prober = statussite.Prober(
            console.status_store,
            addresses,
            interval_s=console.status_interval_s,
            first_delay_s=statussite.FIRST_DELAY_S,
        )
        prober.start()
        log.info(
            "status: checking %d public address(es) every %ds", len(addresses), prober.interval_s
        )
    # The watch on the morning email and on the console's own pages, only on the
    # published console that can mail: a laptop's console reads a copy of the database,
    # whose "today" never had a run, and whose faults are for the person at it.
    watch = None
    due = mailwatch.deadline(settings.notify_deadline)
    if published and console.mail_ready() is not None:
        watch = mailwatch.Watchdog(
            read=console.read_session, write=console.write_session, due=due, pages=console.faults
        )
        watch.start()
        log.info(
            "mail watch: checks the console's pages%s",
            f", and the morning email from {due:%H:%M}" if due else "",
        )

    # The shared pages, rebuilt after each change before a reader asks (`webui/warm.py`).
    offline = _Offline(console)
    warmer = warm.Warmer(
        console.reads.generation,
        [
            ("dataset", offline._dataset_shared),
            ("capex", offline._capex_bundle),
            ("map", offline._map_summary),
            ("publishers", offline._publishers_shared),
            ("articles", offline._articles_shared),
            ("rules", offline._rules_shared),
            ("watchlist index", offline._watch_index),
            (faults.PROJECTS, offline._first_projects_page),
        ],
        outcome=console.faults.page,
    )
    warmer.start()

    url = f"http://{host}:{port}/"
    log.info("console on %s", url)
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if prober is not None:
            prober.stop()
        if watch is not None:
            watch.stop()
        warmer.stop()
        httpd.server_close()
        console.close()


__all__ = ["DEFAULT_HOST", "DEFAULT_PORT", "Console", "Handler", "serve"]
