"""LLM access behind a protocol: DeepSeek over the API, or Ollama on this machine.

Two implementations of one `Extractor` protocol, chosen by
:data:`Settings.llm_provider` or per run with `--llm-provider`. Everything downstream —
the JSON contract, the thinking filter, the tier policy in the factories — is
provider-independent, which is the property that makes the switch a setting
rather than a fork.

**The JSON contract is still enforced here, not by the provider.** DeepSeek does
support ``response_format={"type": "json_object"}`` — unlike MiniMax, which
accepted it and silently ignored it — but the docs attach two conditions to it
that make it the wrong foundation for this codebase: the literal word ``json``
must appear in the prompt (ours say ``JSON``, and the requirement is documented
case-sensitively), and the endpoint "has a probability of returning empty
content" in that mode. An extraction run that occasionally returns *nothing* is
worse than one that returns prose-wrapped JSON, because the tolerant reader below
recovers from the second and cannot recover from the first. So the contract stays
where it has always been: parse → repair → validate → one corrective retry, in
code we can test. :data:`Settings.deepseek_json_mode` turns the provider flag on
for anyone who wants to measure it; it is off by default.

Three DeepSeek details worth writing down, because two of them are the opposite
of what this file used to do:

* the parameter is ``max_tokens`` — MiniMax wanted ``max_completion_tokens``;
* thinking is a **request flag**, ``thinking={"type": "enabled"|"disabled"}`` with
  ``reasoning_effort``. It is honoured, which is why there is no longer a separate
  no-think model in the roster (see `Settings.deepseek_fast_model`);
* reasoning may come back either in its own ``reasoning_content`` field or inline
  in ``<think>`` tags depending on the surface. Both are handled — the field is
  read where the API offers it, and :func:`split_thinking` / :class:`_ThinkFilter`
  still strip the tags, so neither shape can leak a model's deliberation into a
  stored value or onto the page.

**Every API call streams, and is read as though it had not.** A reply sent whole
says nothing until it is finished, so a connection that had died could not be
told from a long answer for ten minutes. Streamed, a live reply sends something every
fraction of a second, and three minutes of silence (`deepseek_idle_timeout_s`) ends
the attempt; :func:`assemble_stream` puts the chunks back into the whole-reply shape,
token counts included, so no caller reads anything new. `deepseek_stream = false`
turns it off.

One platform, one host (``https://api.deepseek.com``), OpenAI-compatible.
"""

from __future__ import annotations

import atexit
import contextvars
import hashlib
import itertools
import json
import logging
import os
import random
import re
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Final, Protocol

import httpx

from tracker.config import Settings, get_settings

log = logging.getLogger(__name__)

KEY_HELP = """TRACKER_DEEPSEEK_API_KEY is not set.

  Recommended -- add it to the .env file beside pyproject.toml, which is
  gitignored and is read no matter which directory you run `tracker` from:
    TRACKER_DEEPSEEK_API_KEY=your-key

  Or just for this shell:
    PowerShell   $env:TRACKER_DEEPSEEK_API_KEY = 'your-key'
    Git Bash     export TRACKER_DEEPSEEK_API_KEY=your-key

  Note the TRACKER_ prefix: every setting this tool reads carries it.

Keys are issued at platform.deepseek.com and work against the one host,
https://api.deepseek.com. A MiniMax key will NOT work here: this tool moved off
MiniMax, and TRACKER_MINIMAX_* settings are no longer read at all.

Check connectivity without ingesting anything:
  tracker ingest crawl --check

No key at all? A local model works instead of the API: `--llm-provider ollama` on any
command that spends LLM calls, against an Ollama server. See docs/ingesting.md.
"""

#: HTTP statuses worth retrying: the provider is busy or down, or the gateway in front
#: of it says so, and the same request may go through in a moment.
#:
#: 520 to 530 are the gateway's own words for it: "web server is down" (521), "a timeout
#: occurred" (524). Left out, they read as the request's fault: on 2026-12-16 a 521
#: ended five rule comparisons and eight duplicate pairs, and none was asked twice.
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504, *range(520, 531)})

#: What a 404 says when it is the model that is missing, and not the address.
_MODEL_MISSING = re.compile(
    r"model_not_found"
    r"|\bmodel\b[^{}]{0,120}?\b(?:not (?:found|available|exist)|unavailable|does not exist)",
    re.IGNORECASE,
)


def providers_trouble(status: int, text: str) -> bool:
    """Whether an error answer is the provider's trouble, to be asked again, and not the
    request's, which no asking mends.

    A 404 is a wrong address and stays one, unless it says the *model* is missing: a
    gateway that has lost its way to a model it served a minute earlier answers so.
    OpenKodo did for up to twelve minutes on 2026-12-19, and 166 calls of one enrich pass
    were failed on the spot: 85 pages, nine disputes and 72 of its 75 agent rows.
    """
    return status in RETRYABLE_STATUS or (status == 404 and bool(_MODEL_MISSING.search(text)))


#: DeepSeek's answer when the account's balance is empty. Not retried — waiting
#: does not refill it — and the one status that moves a process onto the reserve
#: (`Settings.opencode_go_api_key`) when one is configured.
INSUFFICIENT_BALANCE = 402

#: Set by the first empty-balance answer in this process, so every later call goes
#: straight to the reserve instead of asking DeepSeek again and being refused.
#: Per process, not stored anywhere: each `tracker` command the nightly loop runs
#: asks DeepSeek once, so the first command after a top-up is back on it.
_ON_RESERVE = threading.Event()

#: Set when a streamed reply came back without its token counts, so the ledger
#: could only estimate what it cost; every later call in the process is sent whole,
#: which always carries them. Per process, like :data:`_ON_RESERVE`.
_STREAM_OFF = threading.Event()

#: The `.env` line holding each subscription's key (`Settings.plan_provider`).
PLAN_KEY_VARS = {"opencode": "TRACKER_OPENCODE_GO_API_KEY", "openkodo": "TRACKER_OPENKODO_API_KEY"}

#: Why a model call refused with no subscription key, under `reserve_when = always`.
GO_ONLY_HELP = (
    "Model calls go to the subscription only (TRACKER_RESERVE_WHEN=always, the "
    "default), and the one in use ({name}, `tracker provider`) has no key: set "
    "{var}. DeepSeek's own key is kept for its Fetch tool, so its balance is not "
    "spent on a model call. Set the key, switch with `tracker provider`, or set "
    "TRACKER_RESERVE_WHEN=low_balance to let model calls use DeepSeek directly."
)

#: Set once this process has asked DeepSeek's balance endpoint whether it can pay
#: (`Settings.reserve_when = "low_balance"`), so the question is asked once per
#: `tracker` command, not once per call. See `choose_route`.
_ROUTE_CHOSEN = threading.Event()
_ROUTE_LOCK = threading.Lock()

#: What OpenCode Go asks of every client, and refuses a request without (HTTP 400,
#: `MissingSessionID`): a stable session ID per conversation, which it routes and
#: caches by, and a user agent naming the client rather than the HTTP library.
#: One session per process — one `tracker` command — and the name is this tool's
#: own. Go describes itself as meant for coding agents; the tool says what it is.
_RESERVE_SESSION = uuid.uuid4().hex

RESERVE_HELP = (
    "DeepSeek's balance is empty (HTTP 402). Top it up at platform.deepseek.com, or "
    "set TRACKER_OPENCODE_GO_API_KEY in .env so calls move to OpenCode Go when it "
    "runs out."
)


#: The providers `--llm` and TRACKER_LLM_PROVIDER accept.
LLM_PROVIDERS = ("deepseek", "ollama")


# --- one client per destination ---------------------------------------------
#
# Every call used to go out through the module-level `httpx.post`, which opens a
# connection, completes a TLS handshake and throws both away. That was invisible
# while one call was in flight at a time and is not once `llm_concurrency` of them
# are: a pooled client amortises the handshake and, more importantly, bounds the
# sockets a fanned-out run may open.
#
# Two clients rather than one, because `trust_env` is the difference between them
# and it is a *constructor* argument. That is the point. It used to be passed on
# each individual local call, which meant the guarantee held only as long as every
# future call site remembered it; a client that was built with proxies off cannot
# forget. `test_ollama_traffic_never_transits_a_proxy` pins it — see that test for
# the failure it comes from, a system proxy answering 502 for a loopback address.


_LIMITS = httpx.Limits(max_connections=32, max_keepalive_connections=16)

#: How long a request waits for a free connection in the pool, in seconds.
#:
#: Separate from the read timeout on purpose. It used to be the same number —
#: `deepseek_timeout_s`, ten minutes, which a slow model reply needs — so when a
#: proxy outage on 2026-10-07 left the pool's connections leaked, every later call
#: waited ten minutes for a slot, three times, and enrich sat at 0% CPU for three
#: hours writing nothing. A healthy pool hands out a connection in milliseconds;
#: thirty seconds without one means the pool is broken, and `_post` rebuilds it.
POOL_WAIT_S: float = 30.0

#: Every client in use. A plain dict rather than `lru_cache` so shutdown can
#: enumerate it — `lru_cache` offers no way to reach its values.
_CLIENTS: dict[tuple[str, float], httpx.Client] = {}

#: Clients a network failure took out of use, oldest first, each with the moment
#: (`time.monotonic`) from which it may be closed. See :func:`reset_client`.
_RETIRED: list[tuple[float, httpx.Client]] = []

#: The most retired clients kept open at once; one more closes the oldest early.
#:
#: Each holds up to two megabytes and a few idle sockets, and a network that answers
#: some calls and drops others goes on retiring them: with six workers and every new
#: connection refused, 41 to 45 in one minute in a test on 2026-12-23. Closing one early
#: cuts off the replies still arriving on it, so the limit sits well above that.
MAX_RETIRED: int = 128

#: Guards `_CLIENTS` and `_RETIRED`.
_CLIENTS_LOCK = threading.Lock()


def api_client(timeout_s: float = 600.0) -> httpx.Client:
    """Pooled client for the API provider.

    Keeps httpx's default proxy handling: reaching a remote API may be exactly what
    a configured proxy is for. The timeout is `deepseek_timeout_s`, passed in by the
    caller; see that setting for why two minutes was too short.
    """
    return _client("api", timeout_s, trust_env=True)


def local_client(timeout_s: float) -> httpx.Client:
    """Pooled client for a local model, with proxies off in the constructor.

    Keyed on the timeout as well as the kind, because `ollama_timeout_s` is a
    setting and one process may legitimately see more than one value.
    """
    return _client("local", timeout_s, trust_env=False)


def _client(kind: str, timeout_s: float, *, trust_env: bool) -> httpx.Client:
    """The shared client of this kind and timeout, built the first time it is asked for.

    Under the lock, because building one is slow (it loads the certificate bundle):
    workers that asked at the same moment, at the start of a run or after a failure,
    each built their own and all but the last were used once and forgotten.
    """
    with _CLIENTS_LOCK:
        client = _CLIENTS.get((kind, timeout_s))
        if client is None or client.is_closed:
            client = _CLIENTS[(kind, timeout_s)] = httpx.Client(
                timeout=httpx.Timeout(timeout_s, connect=10.0, pool=POOL_WAIT_S),
                limits=_LIMITS,
                trust_env=trust_env,
            )
        return client


def reset_client(client: httpx.Client, *, keep_s: float) -> None:
    """Take a pooled client out of use after a network failure; the next call gets a fresh one.

    Only if it is still the one in use: thirty workers that all saw the same outage
    rebuild the pool once, not thirty times.

    **It is set aside, not closed, because other workers are still reading from it.** It
    used to be closed, on the belief that they were all waiting on sockets the proxy had
    already dropped. But one failed connection says nothing about the others: seven in
    ten of the 332 rebuilds between 2026-11-24 and 12-23 were set off by a connection
    that would not open, or was dropped before it answered. And macOS does not wake a
    thread whose socket is closed under it, so on the production host the healthy
    replies beside a failure sat out the three-minute silence limit, were thrown away
    half-read, and were asked for and paid for again: 31 minutes and 42 replies a night
    in the week to 12-22. A worker whose own connection really has died still ends at
    that limit, which is set on its request and not on the pool.

    `keep_s` is how long a reply can still be arriving (:func:`_longest_reply_s`). After
    that the client is closed by the next failure, or at exit: what one holds meanwhile
    is small (:data:`MAX_RETIRED`), and not worth a thread to wait for it.
    """
    with _CLIENTS_LOCK:
        key = next((key for key, used in _CLIENTS.items() if used is client), None)
        if key is None:
            return
        del _CLIENTS[key]
        now = time.monotonic()
        _RETIRED.append((now + keep_s, client))
        ended = []
        while _RETIRED and (_RETIRED[0][0] <= now or len(_RETIRED) > MAX_RETIRED):
            ended.append(_RETIRED.pop(0)[1])
    for old in ended:
        _close(old)
    log.warning("rebuilt the %s HTTP connection pool after a network failure", key[0])


def _longest_reply_s(settings: Settings) -> float:
    """How long after it was asked a reply can still be arriving, in seconds.

    A streamed one is held to `deepseek_timeout_s`, but that clock is only looked at when
    something arrives, so it can end one whole silence (`deepseek_idle_timeout_s`) later.
    One sent whole gets `deepseek_timeout_s` once it has a connection, which it may
    wait `POOL_WAIT_S` for. The three together outlast either.
    """
    return settings.deepseek_timeout_s + settings.deepseek_idle_timeout_s + POOL_WAIT_S


def _close(client: httpx.Client) -> None:
    try:
        client.close()
    except Exception:  # pragma: no cover - best effort, on a broken pool or at shutdown
        log.debug("could not close an HTTP client", exc_info=True)


#: Failures that say the connection, not the request, is broken. A pool that saw
#: one is replaced before the next attempt.
_BROKEN_CONNECTION = (
    httpx.PoolTimeout,
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.WriteError,
)

#: How long a command sits out an outage before it gives up, in seconds, every outage
#: it meets added together.
#:
#: Twenty minutes. On 2026-12-01 the provider was gone for some eighteen from the news
#: read's first lost call. That step and the ones after it each put a whole queue
#: through in under a minute: 156 pages, 68 rule pages, 34 obstacles and 36 findings
#: failed, in a night that then ended seven hours early. On 12-19 it was twelve minutes.
#: One outage since October was longer, 39 minutes on 11-02: there the next command
#: arrives with twenty minutes of its own, and the pages the first one lost come back
#: the next night (`discover.requeue_lost`).
OUTAGE_PATIENCE_S: float = 1200.0

#: Seconds between one try at a silent provider and the next, the last repeated.
OUTAGE_GAPS_S: tuple[float, ...] = (10.0, 20.0, 40.0, 60.0)

#: How long a waiting call puts up with the database being held, in seconds. Another
#: thread saving an answer holds it for a moment; a write still open after this long is
#: one that is waiting for us.
_HELD_S: float = 5.0

#: Calls in a row that must fail, every attempt, before the provider is taken to answer
#: no questions at all. A caller that does not wait then stops asking; one that does no
#: longer takes a word for proof that it is there.
OUTAGE_FAILURES: int = 6

#: How long a caller that does not wait leaves such a provider alone, in seconds, before
#: one call tries again. Five minutes: a proxy that restarts is back well inside it, and a
#: run that waited ten minutes per call for three hours is the thing this replaces.
OUTAGE_COOLDOWN_S: float = 300.0

#: Set by every command that spends (:func:`arm_patience`), cleared when one is stopped.
_PATIENT = threading.Event()


def arm_patience() -> None:
    """Have this process sit out an outage instead of failing its work, from here on.

    For a command, whose work is lost when a call fails and which has hours to spare. The
    console never calls it, because a reader is waiting, and neither does the night's own
    process, whose director has minutes of its own.
    """
    _PATIENT.set()


def stop_waiting() -> None:
    """Fail the calls now sitting out an outage, and let no later one wait.

    For a command stopped at the keyboard: its main thread waits for its workers before
    it ends, and they would otherwise sit there for the rest of the outage.
    """
    _PATIENT.clear()
    with _OUTAGE.turn:
        _OUTAGE.turn.notify_all()


#: One word, and the caller's own question: each asks once and says whether an answer came.
_Probes = tuple[Callable[[], bool], Callable[[], bool]]


class _Outage:
    """Process-wide memory of a provider that has stopped answering, and the wait for it.

    **A command waits** (:func:`arm_patience`). The first call to fail every attempt asks
    the provider one word. With no answer the whole process stops where it is: one thread
    goes on asking, at growing gaps, the others sleep until it hears something, and then
    each puts its own question again. So an outage costs a run its length and none of its
    work: an agent eleven turns into a row goes on to its twelfth. One small question at a
    time, and not the calls themselves, because one of those may be what is failing. After
    :data:`OUTAGE_PATIENCE_S`, or when the night ends (`Settings.night_ends_at`), it gives
    up, and calls fail as below.

    **A word is no proof that it answers questions.** A server short of room can take a
    short prompt and refuse a long one ("prefill_cap_refused: the cell is at capacity",
    2026-11-07), or take the long one and never begin. So once :data:`OUTAGE_FAILURES`
    calls in a row have failed every attempt although the word was answered, what is asked
    at those gaps is the waiting call's own question, one at a time, until one is answered.
    Otherwise every call fails by itself, after six attempts and up to eighteen minutes:
    the news read's 900 pages would take 45 hours over it, six at a time, past the night's
    end and the next night's start, where this count used to stop them after six.

    **Anyone else is told at once**: after :data:`OUTAGE_FAILURES` calls in a row have
    each failed every attempt, calls fail unsent, an `LLMError` every caller handles per
    item, for :data:`OUTAGE_COOLDOWN_S`. Then one is let through; if it answers everything
    resumes, and if not, the wait starts again.

    **Nothing waits holding the database.** SQLite has one writer, and the console's
    sign-in gives up on it after five seconds. A real run saves every answer before the
    next question, but a dry run keeps its writes open to the end, so a wait that finds
    this process holding a write (`db.writing`) ends there, and the call fails.
    """

    def __init__(self) -> None:
        #: Guards the rest; notified whenever a waiter may have something to do.
        self.turn = threading.Condition()
        #: Calls in a row that have failed every attempt. A word answered does not end the
        #: row, unless the word itself had gone unanswered before.
        self.failures = 0
        #: When a call may next be let through, while the provider is unreachable.
        self.until = 0.0
        #: When the provider was first found gone; None while it answers.
        self.since: float | None = None
        #: Whether it answers a word and none of its questions.
        self.words_only = False
        #: Answers heard so far. A waiter goes on when it moves.
        self.heard = 0
        #: Whether a thread is asking the provider for all of them.
        self.asking = False
        #: Seconds spent waiting in the outages already over.
        self.waited = 0.0

    def check(self, probes: _Probes | None = None, ends: Any = None) -> None:
        """Before a call: wait out an outage already known of, or fail at once.

        `probes` are the caller's two ways to find out whether the provider is back: one
        word, and the caller's own question. None for a caller that does not wait.
        """
        if self.since is None or (probes is not None and self.sit_out(probes, ends)):
            return
        with self.turn:
            now = time.monotonic()
            if self.since is None:
                return
            if now < self.until:
                raise LLMError(
                    f"provider unreachable for {now - self.since:.0f}s; "
                    f"not asking again for {self.until - now:.0f}s"
                )
            # Cool-down over: this call is the probe. Re-arm at once so the other
            # workers keep failing fast until it reports back.
            self.until = now + OUTAGE_COOLDOWN_S

    def failed(self, why: str = "", probes: _Probes | None = None, ends: Any = None) -> str:
        """After a call failed every attempt, `why`: whether to put it again.

        "up" when the provider answers and was there all along, "back" when it answers
        after an outage, and "" when it does not and this caller waits no longer.
        """
        with self.turn:
            self.failures += 1
        if probes is not None and (came := self.sit_out(probes, ends, why)):
            return came
        with self.turn:
            if self.failures >= OUTAGE_FAILURES or self.since is not None:
                now = time.monotonic()
                if not self.until:
                    log.error(
                        "LLM provider unreachable: %d call(s) in a row failed; "
                        "failing fast for %.0fs before trying again",
                        self.failures,
                        OUTAGE_COOLDOWN_S,
                    )
                self.since = self.since or now
                self.until = now + OUTAGE_COOLDOWN_S
        return ""

    def answered(self, *, word: bool = False) -> None:
        """The provider answered a question; with `word`, only that much is known of it."""
        with self.turn:
            if self.since is not None:
                gone = time.monotonic() - self.since
                self.waited += gone
                log.warning("LLM provider answering again after %.0fs; resuming", gone)
            if not word or self.since is not None:
                self.failures = 0
            self.until = 0.0
            self.since = None
            self.words_only = False
            self.heard += 1
            self.turn.notify_all()

    def sit_out(self, probes: _Probes, ends: Any = None, why: str = "") -> str:
        """Wait until the provider answers: "up", "back" or "", as :meth:`failed` says."""
        word, question = probes
        began = time.monotonic()
        limits = self._limits(ends)
        with self.turn:
            if limits():  # this run's waiting is done, and was said to be
                return ""
            heard = self.heard
            away = False
            while self.asking:
                away = away or self.since is not None
                self.turn.wait(1.0)
                if self.heard != heard:
                    return "back" if away else "up"
                if limits():
                    return ""
            self.asking = True
        try:
            for gap in itertools.chain((0.0,), OUTAGE_GAPS_S, itertools.repeat(OUTAGE_GAPS_S[-1])):
                if over := self._pause(gap, heard, limits):
                    log.error("not waiting for the LLM provider: %s; its calls fail", over)
                    return ""
                away = self.since is not None
                if self.heard == heard and (question if self.words_only else word)():
                    # An answer, or a refusal that is about us; either way it is there,
                    # unless a word is all it has answered for a while.
                    if away or self.failures < OUTAGE_FAILURES:
                        self.answered(word=True)
                    else:
                        self.words_only = True
                with self.turn:
                    if self.heard != heard:
                        return "back" if away else "up"
                    if not away:
                        self.since = began
                if not away:
                    log.error(
                        "LLM provider %s, calls wait for it up to %.0f minutes: %s",
                        "answers a word and none of its questions"
                        if self.words_only
                        else "unreachable",
                        (OUTAGE_PATIENCE_S - self.waited) / 60,
                        " ".join(why.split())[:200],
                    )
            return ""  # pragma: no cover - the gaps never end
        finally:
            with self.turn:
                self.asking = False
                self.turn.notify_all()

    def _pause(self, seconds: float, heard: int, limits: Callable[[], str]) -> str:
        """Sleep `seconds`, or until an answer comes in, or the database is let go.
        Returns why to wait no longer, or ""."""
        from tracker import db

        until = time.monotonic() + seconds
        with self.turn:
            while self.heard == heard:
                if why := limits():
                    return why
                left = until - time.monotonic()
                if left <= 0 and not db.writing():
                    return ""
                self.turn.wait(min(1.0, max(left, 0.05)))
        return ""

    def _limits(self, ends: Any) -> Callable[[], str]:
        """What ends one call's wait, as a test to repeat: the reason, or "" to go on."""
        import datetime as dt

        from tracker import db

        held: list[float] = []

        def reached() -> str:
            now = time.monotonic()
            if not _PATIENT.is_set():
                return "the command was stopped"
            if ends is not None and dt.datetime.now(dt.UTC) >= ends:
                return "the night is over"
            if self.waited + (now - self.since if self.since is not None else 0.0) > (
                OUTAGE_PATIENCE_S
            ):
                return f"{OUTAGE_PATIENCE_S / 60:.0f} minutes are up"
            if not db.writing():
                held.clear()
            elif not held:
                held.append(now)
            elif now - held[0] > _HELD_S:
                return "this run is holding the database"
            return ""

        return reached


_OUTAGE = _Outage()


@atexit.register
def close_clients() -> None:
    """Close what was opened, the clients :func:`reset_client` set aside included.

    Not required for correctness — the process is ending — but it keeps a
    long-lived `tracker serve` from accumulating a pool it will never use again,
    and stops the test suite emitting unclosed-socket warnings. No reply is cut off by
    it: the interpreter waits for a worker pool's threads before it runs this.
    """
    with _CLIENTS_LOCK:
        clients = [*_CLIENTS.values(), *(client for _, client in _RETIRED)]
        _CLIENTS.clear()
        _RETIRED.clear()
    for client in clients:
        _close(client)


def _backoff(attempt: int, *, settings: Settings, after: float | None = None) -> float:
    """Seconds to wait before retrying, with jitter.

    `after` is the server's own `Retry-After` and wins on magnitude — it is an
    instruction, not an estimate — but still gets the jitter, because the point of
    the jitter is that N workers told the same thing must not act in unison.
    """
    base = after if after is not None else min(2**attempt, 30)
    spread = settings.llm_retry_jitter
    return base * (1 + random.random() * spread) if spread else base


class LLMUnavailable(RuntimeError):
    """The configured provider cannot answer; the message says how to fix it.

    The parent every call site catches. Before Ollama existed here the only way a
    provider failed *before spending anything* was a missing key, so twenty call
    sites caught :class:`MissingApiKey` by name. A local server adds a second way
    — not running, model not pulled — and teaching each site both names would
    guarantee the next provider misses one. They all catch this instead.
    """


class MissingApiKey(LLMUnavailable):
    """No API key configured. Message is operator-facing."""


class LLMError(RuntimeError):
    """The provider call failed after retries."""


class _Unanswered(LLMError):
    """Every attempt failed on the provider or on the way to it, none on the request."""


class LLMJsonError(ValueError):
    """The reply could not be parsed as a JSON object.

    Says *which* failure it was, because the two need opposite responses and the
    generic message sent a real investigation down the wrong path. A reply that
    opens `<think>` and never closes it did not "fail to return JSON" — it never
    got as far as answering, having spent the whole completion budget reasoning.
    Retrying that verbatim reproduces it, and so does more room; the fix is to ask
    again with reasoning off (:func:`complete_json`). Every path that parses JSON
    raises this, so naming the cause here names it in all of them.

    `cut_off` is the third case and wants the same response: the answer had begun
    — after any reasoning and code fence its first character opens an object or a
    list — and is not one valid object, which in a long reply means it stopped
    short. Four replies on 2026-10-19 began `{"projects": [{"name": ...` and did
    not parse, the provider reporting no truncation; each was retried with the
    identical request, and one article ended as a parse error that way.
    """

    def __init__(self, head: str) -> None:
        self.ran_out_thinking = "<think>" in head.lower() and "</think>" not in head.lower()
        self.cut_off = not self.ran_out_thinking and began_json(head)
        if self.ran_out_thinking:
            message = (
                "model never finished thinking, so it never answered — its reasoning "
                f"used the whole completion budget; reply began: {head[:200]!r}"
            )
        elif self.cut_off:
            message = (
                "model began a JSON answer and did not finish a valid one — cut off, "
                f"most likely; reply began: {head[:300]!r}"
            )
        else:
            message = f"model did not return a JSON object; reply began: {head[:300]!r}"
        super().__init__(message)
        self.head = head


#: The start of an answer that is JSON: an object or a list, after optional
#: whitespace and an opening code fence.
_JSON_START = re.compile(r"\s*(?:```(?:json|JSON)?\s*)?[{\[]")


def began_json(text: str) -> bool:
    """Whether a reply's answer opens a JSON object or list.

    Read after any complete `<think>` block, so a reasoning model's answer is judged
    and not its deliberation.
    """
    return bool(_JSON_START.match(_THINK.sub("", text)))


class ResponseTruncated(LLMError):
    """The model hit its token ceiling mid-object."""


# --- peak hours ----------------------------------------------------------------
#
# DeepSeek bills a call made between 09:00 and 12:00 or 14:00 and 18:00, Beijing
# time, Monday to Friday, at twice the rate of the same call at any other hour
# (`tracker.spend`), and so does OpenCode Go, the reserve, in the same hours (01-04
# and 06-10 UTC on its pricing page, checked 2026-10-18). The overnight loop starts
# at 18:00 for that reason. The runs that paid double were the ones started by hand
# in the day: on 2026-09-25 three `logic conflicts` passes and two `sync`s cost ¥18
# for what would have been ¥9.
#
# So a command that spends refuses to start a DeepSeek extractor in those hours,
# exactly the way it refuses without a key — `PeakHours` is an `LLMUnavailable`, and
# every paid path already handles that before it spends anything. Commands arm the
# guard (`cli._shared._use_llm`, the first line of every command that spends); the
# console never does, because a reader opening a row's briefing is not a batch job
# that could have waited. `TRACKER_PEAK_GUARD=warn` lets it through with a warning,
# `off` silently; per run, prefix the command with it.

_PEAK_GUARD = threading.Event()
_PEAK_WARNED = threading.Event()


def arm_peak_guard() -> None:
    """Refuse DeepSeek extractors built in peak hours for the rest of this process."""
    _PEAK_GUARD.set()


class PeakHours(LLMUnavailable):
    """Started in DeepSeek's peak hours, when every call costs double."""


def check_peak(settings: Settings, *, now: Any = None) -> None:
    """Raise :class:`PeakHours` when an armed process builds a paid extractor at peak."""
    import datetime as dt

    from tracker import spend

    if not _PEAK_GUARD.is_set() or settings.peak_guard == "off":
        return
    when = now or dt.datetime.now(dt.UTC)
    if not spend.is_peak(when):
        return
    # The reserve is no way round it: OpenCode Go and OpenKodo double in the same
    # hours, both billing at DeepSeek's own rates. Until
    # 2026-10-18 a run the reserve would answer was let through, on the belief that
    # Go did not, and since October every night has gone to Go.
    resume = spend.next_off_peak(when).strftime("%H:%M")
    if settings.peak_guard == "warn":
        if not _PEAK_WARNED.is_set():
            _PEAK_WARNED.set()
            log.warning(
                "peak hours: every DeepSeek call, direct or through %s, costs "
                "double until %s Beijing",
                settings.plan_name(),
                resume,
            )
        return
    raise PeakHours(
        f"DeepSeek, direct or through {settings.plan_name()}, bills double until {resume} Beijing "
        "time (peak is 09-12 and 14-18, "
        "Monday to Friday), so this command will not start paying now. Run it after "
        f"{resume}, or prefix it with TRACKER_PEAK_GUARD=off to pay the peak rate "
        "deliberately. `--llm-provider ollama` is never refused."
    )


# --- starting on the reserve --------------------------------------------------
#
# The reserve used to be reached only by failing: every `tracker` command asked
# DeepSeek first and moved to OpenCode Go when DeepSeek answered 402. A night is
# twenty-odd commands, so an empty balance meant twenty-odd refused requests before
# any work, each logged as an error, and a balance of ¥0.73 is not empty — it
# answers until it runs out part-way through a command. So by default a process asks
# DeepSeek's balance endpoint once, which costs nothing, and starts on the reserve
# when the balance is below `Settings.deepseek_min_balance`. A 402 still moves it,
# as before, for a balance that runs out mid-run.


def deepseek_balance(settings: Settings) -> tuple[bool, float] | None:
    """`(is_available, balance)` from DeepSeek's balance endpoint, or None if unreadable.

    The endpoint is free. The balance is the CNY entry when there is one, else the
    first currency listed. Any failure — network, an unexpected shape — is None, and
    the caller carries on as though it had not asked: the 402 fallback still works.
    """
    if not settings.has_api_key():
        return None
    try:
        response = api_client(20.0).get(
            settings.deepseek_base_url.rstrip("/") + "/user/balance",
            headers={"Authorization": f"Bearer {settings.deepseek_api_key.get_secret_value()}"},
        )
        response.raise_for_status()
        data = response.json()
        infos = data.get("balance_infos") or []
        chosen = next((b for b in infos if b.get("currency") == "CNY"), infos[0] if infos else {})
        return bool(data.get("is_available")), float(chosen.get("total_balance") or 0)
    except Exception as exc:  # best effort by design: see the docstring
        log.debug("could not read the DeepSeek balance: %s", exc)
        return None


def choose_route(settings: Settings) -> None:
    """Start this process on the reserve when DeepSeek cannot pay for it. Once a process.

    Only when a reserve is configured and `Settings.reserve_when` is `low_balance`.
    `always` needs no question, and `empty` is the old rule: DeepSeek until a 402.
    """
    if _ROUTE_CHOSEN.is_set():
        return
    with _ROUTE_LOCK:
        if _ROUTE_CHOSEN.is_set():
            return
        try:
            _decide_route(settings)
        finally:
            # Only once the answer is in: set any earlier and a second worker thread
            # takes the fast path above and asks DeepSeek while this one is waiting on
            # the balance endpoint.
            _ROUTE_CHOSEN.set()


def _decide_route(settings: Settings) -> None:
    if settings.reserve_when != "low_balance" or not settings.has_reserve_key():
        return
    balance = deepseek_balance(settings)
    if balance is None:
        return
    available, amount = balance
    if available and amount >= settings.deepseek_min_balance:
        return
    log.warning(
        "DeepSeek's balance is %.2f (floor %.2f)%s; this run uses %s (%s) from the start",
        amount,
        settings.deepseek_min_balance,
        "" if available else ", and DeepSeek says it is not available",
        settings.plan_name(),
        settings.plan_model(),
    )
    _ON_RESERVE.set()


@dataclass(frozen=True)
class ToolCall:
    """One request from the model to run one tool.

    `arguments` is already parsed. The provider sends it as a JSON *string* and a
    model that emits malformed JSON is a normal event rather than an exception —
    the agent runner turns a parse failure into a tool result saying so, which the
    model can read and correct. Raising here would end the run instead.
    """

    id: str
    name: str
    arguments: dict[str, Any]
    #: The raw string, kept for the error path: a tool result that says "your
    #: arguments were not JSON" is only useful if it can show what arrived.
    raw_arguments: str = ""
    #: Set when `raw_arguments` would not parse. Explicit rather than inferred
    #: from `not arguments`, because `{}` is both what a failed parse falls back
    #: to *and* what a correct call to a no-argument tool looks like — reading
    #: emptiness as failure broke every such tool.
    parse_failed: bool = False


@dataclass(frozen=True)
class LLMReply:
    text: str
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    model: str = "unknown"
    #: Tools the model asked to run, in the order it asked. Empty on every reply
    #: from `complete`, which sends no tools and so can never receive a call.
    tool_calls: tuple[ToolCall, ...] = ()
    #: Prompt tokens served from the provider's prefix cache, and those that were
    #: not. DeepSeek bills a hit at a fraction of a miss, which is the whole reason
    #: `agent.run` only ever appends to its history: an edited prefix cannot hit.
    #: None when the provider reported nothing, which is not the same as zero.
    cache_hit_tokens: int | None = None
    cache_miss_tokens: int | None = None
    #: A tool-calling turn's reasoning, exactly as the provider returned it, so the
    #: caller can echo it back. DeepSeek's thinking mode refuses the next turn with
    #: HTTP 400 when an assistant turn that called tools arrives without its
    #: `reasoning_content`; on 2026-10-13 that lost a duplicate ruling already paid
    #: for. Set only by `converse`; `complete` folds reasoning into `text` instead.
    reasoning: str = ""


def cache_counts(usage: dict[str, Any]) -> tuple[int | None, int | None]:
    """`(hit, miss)` prompt tokens out of a provider `usage` object.

    Several field spellings are accepted deliberately. The names belong to the
    provider and have not been stable; picking one and reading nothing would
    report a 0% cache rate, which is indistinguishable from caching being broken —
    and that is the exact number this exists to watch. `--verbose` logs the whole
    usage object, so an unrecognised spelling is visible rather than silent.
    """
    hit = miss = None
    for key in ("prompt_cache_hit_tokens", "prompt_cached_tokens", "cached_tokens"):
        value = usage.get(key)
        if isinstance(value, int):
            hit = value
            break
    details = usage.get("prompt_tokens_details")
    if hit is None and isinstance(details, dict) and isinstance(details.get("cached_tokens"), int):
        hit = details["cached_tokens"]
    for key in ("prompt_cache_miss_tokens", "prompt_uncached_tokens"):
        value = usage.get(key)
        if isinstance(value, int):
            miss = value
            break
    if hit is not None and miss is None and isinstance(usage.get("prompt_tokens"), int):
        miss = max(usage["prompt_tokens"] - hit, 0)
    return hit, miss


# --- the spend ledger ---------------------------------------------------------
#
# One line per paid call, written at the one place every paid call passes through.
# The nightly loop (`tracker/overnight.py`) sums it to enforce its ceilings, and it used to sum
# something else: the `~N tokens` lines three commands happen to print. Five of the
# loop's paid phases printed none — duplicate pairs, audit, risks, enrich's article
# reads and its settle step — so the ceiling could not see most of what a round
# spent. A ledger written here cannot drift that way: a new command, or a phase that
# forgets its summary line, is counted anyway.

_LEDGER_LOCK = threading.Lock()

#: Which part of a command is spending, for the ledger's ninth column. One command
#: can run several paid stages — `enrich` reads articles, settles disputes and runs
#: an agent — and with only the command name the morning report could say that
#: enrich cost ¥14 but not which of the three it was. A process-wide value rather
#: than a context variable, because a pass's worker threads (`judged.run`) do not see
#: one set on the main thread, and one process runs its stages one after another.
_STAGE: list[str] = [""]


@contextmanager
def spend_stage(name: str) -> Iterator[None]:
    """Label every paid call inside this block `name` in the spend ledger."""
    previous = _STAGE[0]
    _STAGE[0] = name
    try:
        yield
    finally:
        _STAGE[0] = previous


#: The page and the campus this thread's calls are about, for the ledger's last column
#: (:func:`spend_about`). A context variable where the stage is not: a pass has one stage
#: at a time, and six pages or campuses at once, each named on the thread that asks.
_ABOUT: contextvars.ContextVar[tuple[str, str]] = contextvars.ContextVar(
    "spend_about", default=("", "")
)


@contextmanager
def spend_about(*, url: str = "", projects: Iterable[int] = ()) -> Iterator[None]:
    """Name the page, or the campus, that the paid calls inside this block are about.

    A page by the first twelve digits of its address's sha1, the name its saved text goes
    by (`fetch.cache_path`); a campus as `#12`, a pair as `#12#34`. Whichever a block does
    not name stands as the block around it had it, so a page enrich reads for a campus is
    both, `0f1e2d3c4b5a#12`. Reading those pages is 71% of what enrich spends (¥8.68 of
    ¥12.18 a night in the week to 2026-12-22), so without the second half most of what a
    campus cost would be on lines that do not say so.
    """
    page, campuses = _ABOUT.get()
    if url:
        page = hashlib.sha1(url.encode("utf-8"), usedforsecurity=False).hexdigest()[:12]
    campuses = "".join(f"#{n}" for n in projects) or campuses
    before = _ABOUT.set((page, campuses))
    try:
        yield
    finally:
        _ABOUT.reset(before)


#: A command name that replaces argv's for the ledger: the loop director's calls are
#: made by the loop's own process, whose argv says `run`.
_COMMAND: list[str] = [""]


@contextmanager
def spend_command(name: str) -> Iterator[None]:
    """Record every paid call inside this block under command `name` in the ledger."""
    previous = _COMMAND[0]
    _COMMAND[0] = name
    try:
        yield
    finally:
        _COMMAND[0] = previous


def _command() -> str:
    """The `tracker` subcommand this process is running, for the ledger's third column.

    Leading words of argv up to the first option, at most two: `logic resolve`,
    `duplicates resolve`, `enrich`. Enough to attribute a night's spend to a phase,
    which is the question the morning report answers with it.
    """
    if _COMMAND[0]:
        return _COMMAND[0]
    words: list[str] = []
    for arg in sys.argv[1:]:
        if arg.startswith("-") or len(words) == 2:
            break
        words.append(arg)
    return " ".join(words) or "-"


def reasoning_off(body: dict[str, Any]) -> bool:
    """Whether a request switched the model's reasoning off."""
    return (body.get("thinking") or {}).get("type") == "disabled"


#: A reply this many tokens longer than its own text accounts for has reasoned, even
#: when the provider returns none of the reasoning. Well above what counting tokens by
#: characters gets wrong on a long JSON answer (`estimated_usage` overstates by a third).
UNSEEN_REASONING_TOKENS: Final = 400


def reasoned(body: dict[str, Any], data: dict[str, Any]) -> bool:
    """Whether a reply holds reasoning, returned or only billed for."""
    message = ((data.get("choices") or [{}])[0] or {}).get("message") or {}
    if message.get("reasoning_content") or message.get("reasoning"):
        return True
    if _THINK_OPEN in str(message.get("content") or "")[:200].lower():
        return True
    usage = data.get("usage") or {}
    if (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"):
        return True
    said = estimated_usage(body, data)["completion_tokens"]
    return int(usage.get("completion_tokens") or 0) > said + UNSEEN_REASONING_TOKENS


#: Set once this process has said that a provider reasoned when told not to.
_IGNORED_SWITCH = threading.Event()


def _switch(settings: Settings, body: dict[str, Any], data: dict[str, Any]) -> str:
    """What the ledger says of the reasoning switch: `off`, `ignored`, or "" when the
    request asked for reasoning. Says so in the log the first time it is ignored.

    Five of the first seven nights on OpenKodo reasoned through every article the news
    read and the re-read had asked it to read without: ¥4 and 26 minutes a night, seen
    only when somebody compared the lengths of replies a week later.
    """
    if not reasoning_off(body):
        return ""
    if not reasoned(body, data):
        return "off"
    if not _IGNORED_SWITCH.is_set():
        _IGNORED_SWITCH.set()
        log.warning(
            "%s reasoned through a reply that was asked for without reasoning; it is billed, "
            "and the morning report counts how many",
            settings.plan_name(),
        )
    return "ignored"


def record_spend(settings: Settings, data: dict[str, Any], model: str, *, switch: str = "") -> None:
    """Append one paid call's token counts to :data:`Settings.spend_ledger`.

    One line a call, tab-separated: UTC time, pid, command, model, prompt tokens,
    completion tokens, cached prompt tokens, uncached prompt tokens, stage
    (:func:`spend_stage`); then, when there is something to say, whether a call sent with
    reasoning switched off was answered without it (`off`) or reasoned all the same
    (`ignored`), and what the call was about (:func:`spend_about`). Unknown counts are 0
    and an empty column before a full one is `-`, so that a line splits the same way by
    any tool. `tracker.spend` reads it back, and turns it into money.

    The last column is what makes the cost of one page or one campus a fact. Matching
    replies to pages by the clock tied 1,356 of 7,536 readings to a line.
    """
    if not isinstance(data, dict):
        return
    usage = data.get("usage") or {}
    hit, miss = cache_counts(usage)
    counts = (usage.get("prompt_tokens"), usage.get("completion_tokens"), hit, miss)
    _write_ledger(settings, data.get("model") or model, counts, _STAGE[0], switch)


def record_search(settings: Settings, kind: str, *, model: str | None = None) -> None:
    """Append one web search to :data:`Settings.spend_ledger`: model `serper`, no tokens.

    `model` names another paid tool the same way -- `spend.FETCH_MODEL` for a page
    DeepSeek's Fetch tool returned -- so it is counted, and kept out of the search
    cap and the model's money.

    Same format as :func:`record_spend`, so one file says what a night asked as well
    as what it paid for; `tracker.spend` counts these apart from the model bill. The
    stage is the one set by :func:`spend_stage`, or `kind` ("search", "news").
    """
    from tracker.spend import SEARCH_MODEL

    _write_ledger(settings, model or SEARCH_MODEL, (0, 0, 0, 0), _STAGE[0] or kind)


def _write_ledger(
    settings: Settings, model: str, counts: Iterable[int | None], stage: str, switch: str = ""
) -> None:
    """One line, in the columns :func:`record_spend` lists.

    **A failure to write is logged, never raised.** The call has already been paid
    for and its answer is in hand; losing the answer because a log file could not be
    opened would be paying twice for one piece of bookkeeping.
    """
    path = settings.spend_ledger
    if path is None:
        return
    fields = [
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        os.getpid(),
        _command(),
        model,
        *(count or 0 for count in counts),
        stage or "-",
    ]
    if about := "".join(_ABOUT.get()):
        fields += [switch or "-", about]
    elif switch:
        fields.append(switch)
    try:
        # One short write under a lock: `llm_concurrency` workers share a process,
        # and O_APPEND keeps separate processes' lines whole.
        with _LEDGER_LOCK, open(path, "a", encoding="utf-8") as handle:
            handle.write("\t".join(map(str, fields)) + "\n")
    except OSError as exc:
        log.warning("could not append to the spend ledger %s: %s", path, exc)


class Extractor(Protocol):
    """Anything that can turn a system+user prompt into text.

    Narrow on purpose: tests inject a fake in one line, and swapping the provider
    touches only this file. The MiniMax → DeepSeek move proved it — outside this
    module and `config`, the change was a rename.
    """

    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMReply: ...


class ToolExtractor(Extractor, Protocol):
    """An extractor that can also run a multi-turn conversation with tools.

    Separate from `Extractor` rather than widening it, for the reason `Extractor`
    is narrow in the first place: every existing caller sends one prompt and wants
    one answer, and a dozen fakes in the test suite implement exactly that. A
    caller that needs tools asks for this protocol and gets a clear failure from a
    provider that cannot do it, instead of a silent one where the tools were
    quietly dropped from the request and the model answered without them.
    """

    def converse(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> LLMReply: ...


class StreamingExtractor(Extractor, Protocol):
    """An extractor that can also hand back the answer as it arrives.

    Separate from `Extractor` because only one caller needs it. Everything that
    parses JSON wants the whole reply before it can do anything, so streaming
    would buy those paths nothing; the drawer's briefing is prose a person reads
    top to bottom, and there the wait is the entire cost.
    """

    def stream(self, *, system: str, user: str, max_tokens: int | None = None) -> Iterator[str]: ...


# --- JSON recovery ----------------------------------------------------------

_THINK = re.compile(r"<think>(.*?)</think>", re.DOTALL | re.IGNORECASE)
_FENCE_OPEN = re.compile(r"^\s*```(?:json|JSON)?\s*", re.MULTILINE)
_FENCE_CLOSE = re.compile(r"\s*```\s*$", re.MULTILINE)


_THINK_OPEN = "<think>"
_THINK_CLOSE = "</think>"


class StreamCut(httpx.TransportError):
    """A streamed reply that ended, or broke off, before its last chunk.

    A transport failure rather than an `LLMError`, so `_post` retries it like the
    dropped connection it almost always is. Not in `_BROKEN_CONNECTION`: one reply
    cut short says nothing about the other connections in the pool.
    """


def assemble_stream(
    lines: Iterator[str], *, deadline: float | None = None, clock: Any = None
) -> dict[str, Any]:
    """An OpenAI-style stream, put back together in the shape a whole reply has.

    `{"model", "choices": [{"message": {...}, "finish_reason"}], "usage"}` — the
    content and the reasoning joined, each tool call's fragments joined by its index
    — so `complete`, `converse` and the spend ledger read a streamed reply exactly as
    they read a whole one. The token counts arrive in the last chunk when the request
    asked for them (`stream_options.include_usage`); a reply without them comes back
    with `usage` empty and the caller decides.

    **A reply still being written at `deadline` is cut off there**, and says so the way
    the provider says it of one that reached its length: `finish_reason` "length". It is
    the same event by another clock, and every caller already knows what to do with it,
    which is to ask again with reasoning off. It used to be raised as a network failure,
    so the same request went out twice more, and a model that had rambled for ten
    minutes was paid to ramble for thirty.

    Raises :class:`StreamCut` for a stream that stops before saying it is finished,
    or that carries an error part-way. Any transport error raised here carries what had
    arrived as `partial`, in the same shape: the provider bills a reply it had begun, so
    the caller still owes the ledger for it (`DeepSeekExtractor._owe`).
    """
    content: list[str] = []
    reasoning: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    finish: str | None = None
    usage: dict[str, Any] = {}
    model: str | None = None
    ident: str | None = None
    done = False
    now = clock or time.monotonic

    def reply() -> dict[str, Any]:
        message: dict[str, Any] = {"role": "assistant", "content": "".join(content)}
        if reasoning:
            message["reasoning_content"] = "".join(reasoning)
        if calls:
            message["tool_calls"] = [calls[i] for i in sorted(calls)]
        return {
            "id": ident,
            "model": model,
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": usage,
        }

    try:
        for raw in lines:
            if deadline is not None and now() > deadline:
                finish = finish or "length"
                break
            line = raw.strip()
            # Blank lines separate events; a line starting ":" is a keep-alive comment.
            if not line.startswith("data:"):
                continue
            body = line[len("data:") :].strip()
            if body == "[DONE]":
                done = True
                break
            try:
                chunk = json.loads(body)
            except ValueError as exc:
                raise StreamCut(f"unreadable chunk in the reply: {body[:120]!r}") from exc
            if not isinstance(chunk, dict):
                continue
            if chunk.get("error"):
                raise StreamCut(f"the provider broke off the reply: {str(chunk['error'])[:300]}")
            model = chunk.get("model") or model
            ident = chunk.get("id") or ident
            if isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
            for choice in chunk.get("choices") or ():
                if not isinstance(choice, dict) or choice.get("index", 0) != 0:
                    continue
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    content.append(delta["content"])
                if delta.get("reasoning_content"):
                    reasoning.append(delta["reasoning_content"])
                for fragment in delta.get("tool_calls") or ():
                    index = fragment.get("index", len(calls))
                    call = calls.setdefault(
                        index,
                        {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                    )
                    if fragment.get("id"):
                        call["id"] = fragment["id"]
                    if fragment.get("type"):
                        call["type"] = fragment["type"]
                    function = fragment.get("function") or {}
                    if function.get("name"):
                        call["function"]["name"] += function["name"]
                    if function.get("arguments"):
                        call["function"]["arguments"] += function["arguments"]
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
        if not done and finish is None:
            raise StreamCut("the reply stopped before it was finished")
    except httpx.TransportError as exc:
        # The connection's own errors (a read timeout, a dropped stream) arrive from
        # `lines`; ours above. Either way the part that arrived was paid for.
        exc.partial = reply()  # type: ignore[attr-defined]
        raise
    return reply()


def estimated_usage(body: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Token counts guessed from the text, for a reply that did not report them.

    Three characters a token, which overstates English (about four) and leaves room
    for the Chinese in a prompt; the prompt is counted as uncached. Overstating is
    the safe side: these numbers are what the night's money ceiling is measured in.
    """
    sent = sum(
        len(m.get("content") or "") if isinstance(m.get("content"), str) else 0
        for m in body.get("messages") or ()
        if isinstance(m, dict)
    )
    message = ((data.get("choices") or [{}])[0] or {}).get("message") or {}
    said = len(message.get("content") or "") + len(message.get("reasoning_content") or "")
    said += sum(
        len((call.get("function") or {}).get("arguments") or "")
        for call in message.get("tool_calls") or ()
    )
    prompt = sent // 3 + 1
    return {
        "prompt_tokens": prompt,
        "completion_tokens": said // 3 + 1,
        "prompt_cache_miss_tokens": prompt,
        "estimated": True,
    }


def _sse_delta(line: str) -> str:
    """The content fragment in one `data:` line of an OpenAI-style stream."""
    if not line.startswith("data:"):
        return ""
    payload = line[len("data:") :].strip()
    if not payload or payload == "[DONE]":
        return ""
    try:
        choices = json.loads(payload).get("choices") or []
        return (choices[0].get("delta") or {}).get("content") or ""
    except (json.JSONDecodeError, AttributeError, IndexError, TypeError, KeyError):
        # A malformed frame is not worth killing a stream over; the reply is prose
        # and one dropped fragment costs a few words, not correctness.
        return ""


def _held_back(text: str, tag: str) -> int:
    """How much of `text`'s tail could still turn out to be the start of `tag`.

    `split_thinking` gets the whole reply and can just regex it. A stream cannot:
    `<think>` arrives as `<th` then `ink>`, and emitting the first half means the
    reader watches an angle bracket appear and then get taken away again.
    """
    for size in range(min(len(text), len(tag) - 1), 0, -1):
        if text[-size:].lower() == tag[:size]:
            return size
    return 0


class _ThinkFilter:
    """Strips `<think>` blocks from a stream, across chunk boundaries."""

    def __init__(self) -> None:
        self._buffer = ""
        self._inside = False

    def feed(self, chunk: str) -> Iterator[str]:
        self._buffer += chunk
        while True:
            if self._inside:
                cut = self._buffer.lower().find(_THINK_CLOSE)
                if cut == -1:
                    keep = _held_back(self._buffer, _THINK_CLOSE)
                    self._buffer = self._buffer[len(self._buffer) - keep :] if keep else ""
                    return
                self._buffer = self._buffer[cut + len(_THINK_CLOSE) :]
                self._inside = False
                continue

            cut = self._buffer.lower().find(_THINK_OPEN)
            if cut != -1:
                head = self._buffer[:cut]
                self._buffer = self._buffer[cut + len(_THINK_OPEN) :]
                self._inside = True
                if head:
                    yield head
                continue

            hold = _held_back(self._buffer, _THINK_OPEN)
            ready = self._buffer[: len(self._buffer) - hold]
            self._buffer = self._buffer[len(self._buffer) - hold :] if hold else ""
            if ready:
                yield ready
            return

    def finish(self) -> Iterator[str]:
        """Flush the tail.

        A reply truncated inside its own reasoning yields nothing, which is the
        honest outcome: there was no answer, only a cut-off thought.
        """
        if not self._inside and self._buffer:
            yield self._buffer
        self._buffer = ""


def split_thinking(text: str) -> tuple[str, str]:
    """Separate a reply into (answer, chain-of-thought).

    Reasoning reaches this function as a ``<think>`` block inside the text either
    because the model emitted it inline or because :meth:`DeepSeekExtractor.complete`
    folded a ``reasoning_content`` field back into that shape. One reader for both.

    Returned rather than discarded so `--check` can report whether the model is
    spending completion tokens on reasoning — which is what decides whether the JSON
    budget needs raising, and, since DeepSeek actually honours `thinking:
    disabled`, whether the flag is taking effect at all.
    """
    thinking = " ".join(m.strip() for m in _THINK.findall(text))
    answer = _THINK.sub("", text).strip()
    if not thinking and "<think>" in text:
        # An unterminated block: the reply was cut off mid-thought.
        thinking = text.split("<think>", 1)[1].strip()
        answer = text.split("<think>", 1)[0].strip()
    return answer, thinking


def _outermost_object(text: str) -> str:
    """The first balanced ``{...}`` span, ignoring braces inside strings.

    A brace counter rather than a regex because the payload legitimately contains
    nested objects, and because article text quoted inside it contains braces and
    escaped quotes.
    """
    start = text.find("{")
    if start == -1:
        raise LLMJsonError(text)
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    # Unbalanced: the reply was cut off mid-object.
    raise LLMJsonError(text)


def _repair(text: str) -> str:
    """Fix the malformations these models actually emit."""
    fixed = text.replace("“", '"').replace("”", '"')
    fixed = fixed.replace("‘", "'").replace("’", "'")
    # Trailing commas before a closing bracket or brace.
    fixed = re.sub(r",\s*([}\]])", r"\1", fixed)
    # A reported M2.5 failure: the opening brace of the first object inside an
    # array is dropped, giving `[ "name": ... }` instead of `[ {"name": ... } ]`.
    #
    # Anchored to `[` only, never to `,`. A comma followed by a key is the normal
    # shape of every field inside an object, so including it would insert a brace
    # before every property and destroy well-formed sections of the reply. A `[`
    # followed directly by a key, by contrast, cannot occur in valid JSON at all.
    fixed = re.sub(r'(\[)(\s*)"(\w+)"\s*:', r'\1\2{"\3":', fixed)
    return fixed


def parse_json_object(text: str) -> Any:
    """Extract a JSON object from a reply that may be wrapped in prose.

    Tolerant by necessity: without provider-side schema enforcement, replies
    arrive fenced, prefaced, or with a trailing pleasantry.
    """
    cleaned = _THINK.sub("", text)
    cleaned = _FENCE_OPEN.sub("", cleaned)
    cleaned = _FENCE_CLOSE.sub("", cleaned)

    # Order matters. Brace-scanning a *malformed* document goes wrong: a dropped
    # opening brace makes the depth counter reach zero early, so the scan returns
    # a span that stops short of the real end of the object. Repairing the whole
    # text before scanning is therefore tried as its own candidate, not only after.
    for candidate in _candidates(cleaned):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise LLMJsonError(text)


def _candidates(cleaned: str) -> list[str]:
    """Progressively more aggressive readings of a reply, cheapest first."""
    out: list[str] = []

    def add(value: str | None) -> None:
        if value and value not in out:
            out.append(value)

    add(_scan(cleaned))  # well-formed object inside prose
    add(_scan(_repair(cleaned)))  # repair first, then locate
    scanned = _scan(cleaned)
    if scanned:
        add(_repair(scanned))  # span was right, contents needed fixing
    return out


def _scan(text: str) -> str | None:
    try:
        return _outermost_object(text)
    except LLMJsonError:
        return None


# --- DeepSeek ---------------------------------------------------------------


#: Models that reject the budget the rest accept.
#:
#: Empty against the current roster, and kept anyway. It exists because the budget
#: is chosen for the *task* while the ceiling belongs to the *model*, and nothing
#: that picks a budget should have to know the roster — MiniMax's `M2-her` answered
#: HTTP 400 to anything over 2048, so a caller asking for the ordinary 4096 got
#: nothing at all rather than a shorter reply. Every caller now asks for the most the
#: model in use will give (`Settings.max_completion_tokens`), so today the clamp is a
#: no-op.
MODEL_TOKEN_CAP: dict[str, int] = {}

#: One word, to see whether a provider answers. Not a tiny reply: reasoning is off, so it
#: should take a few tokens, but a limit of 16 would report a truncated thought rather
#: than the answer the moment anything is thinking; 512 is enough to see a real reply
#: and still costs almost nothing.
_PING: Final[dict[str, Any]] = {
    "system": "Reply with the single word OK.",
    "user": "ping",
    "max_tokens": 512,
}


class DeepSeekExtractor:
    """OpenAI-compatible chat completions against DeepSeek.

    The key check lives in ``__init__``, deliberately not at module import: the
    test suite must be importable and runnable on a machine with no key.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        model: str | None = None,
        effort: str | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        # With every call going to OpenCode Go, its key alone is enough: DeepSeek's is
        # then wanted only by the fetch tool.
        go_only = self.settings.reserve_when == "always" and self.settings.has_reserve_key()
        if not (self.settings.has_api_key() or go_only):
            raise MissingApiKey(KEY_HELP)
        # Here, where a missing key is refused, so every path that already copes with
        # "no key" copes with "not now" — before it has fetched or spent anything.
        check_peak(self.settings)
        self.base_url = self.settings.deepseek_base_url.rstrip("/")
        # `model` overrides the configured extraction model. On DeepSeek the
        # tiers differ by reasoning rather than by model name, but the override
        # stays: an operator can point one tier at `deepseek-v4-pro` without moving
        # the high-volume path onto it too.
        self.model = model or self.settings.deepseek_model
        #: Reasoning effort, or None for no reasoning at all. ONE field rather than
        #: a `thinking` flag beside it, because the two are not independent: an
        #: effort is meaningless with reasoning off, and reasoning on without one
        #: is a state the API has no way to express. Collapsing them means the
        #: invalid combination cannot be constructed. The three factories below are
        #: where the actual per-tier policy lives.
        self.effort = effort

    @property
    def thinking(self) -> bool:
        """Whether this tier reasons. Derived, so it cannot disagree with `effort`."""
        return self.effort is not None

    def _budget(self, max_tokens: int | None) -> int:
        """The completion budget, clamped to what this model will accept."""
        asked = max_tokens or self.settings.max_completion_tokens
        return min(asked, MODEL_TOKEN_CAP.get(self.model, asked))

    def _reasoning(self) -> dict[str, Any]:
        """The request fields that turn reasoning on or off and set how hard it works.

        **`reasoning_effort` is a top-level field**, a sibling of `model` and
        `messages`; only the on/off switch lives inside `thinking`. That is how
        DeepSeek's thinking-mode guide writes the request. This file used to send the
        effort *inside* the `thinking` object, where the guide does not put it, and
        no test or measurement ever checked that the API honoured it there — so every
        tier may have been answering at the provider's default, `high`, whatever
        `TRACKER_DEEPSEEK_*_EFFORT` said. The reply is about 93% of what a night
        costs, so the effort dial is the largest lever there is, and it has to reach
        the provider to be one. `scripts/probe_effort.py` measures whether it does.
        """
        if self.effort is None:
            return {"thinking": {"type": "disabled"}}
        return {"thinking": {"type": "enabled"}, "reasoning_effort": self.effort}

    def _payload(self, *, system: str, user: str, max_tokens: int | None, stream: bool) -> dict:
        """The request body both `complete` and `stream` send.

        One builder rather than two near-identical literals: the pair drifted under
        MiniMax, and a `thinking` flag set on one path and not the other is exactly
        the kind of difference that shows up as "the drawer is slow" months later.
        """
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                # "system", never "developer": DeepSeek documents system/user/
                # assistant/tool and no developer role.
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.1,
            "top_p": 0.9,
            # max_tokens — MiniMax wanted max_completion_tokens.
            "max_tokens": self._budget(max_tokens),
            "stream": stream,
            **self._reasoning(),
        }
        # Off by default; see `Settings.deepseek_json_mode` for why. Never on the
        # streaming path, which returns prose a person reads, not an object.
        if self.settings.deepseek_json_mode and not stream:
            payload["response_format"] = {"type": "json_object"}
        return payload

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}/chat/completions"

    # --- which provider answers ---------------------------------------------
    #
    # DeepSeek, until it says the balance is empty; then the reserve, for the rest
    # of the process. Resolved per request rather than in `__init__`, because the
    # switch happens mid-run and an extractor built before it must follow it too.

    @property
    def on_reserve(self) -> bool:
        if not self.settings.has_reserve_key():
            return False
        return self.settings.reserve_when == "always" or _ON_RESERVE.is_set()

    @property
    def provider(self) -> str:
        if not self.on_reserve:
            return "deepseek"
        name = "opencode-go" if self.settings.plan_provider == "opencode" else "openkodo"
        return f"{name} (reserve)"

    def _route(self, payload: dict[str, Any]) -> tuple[str, dict[str, str], dict[str, Any]]:
        """`(endpoint, headers, body)` for whichever provider answers now."""
        if self.settings.reserve_when == "always" and not self.settings.has_reserve_key():
            # Since 2026-10-19 DeepSeek's own balance pays for its Fetch tool only.
            raise LLMUnavailable(
                GO_ONLY_HELP.format(
                    name=self.settings.plan_name(),
                    var=PLAN_KEY_VARS[self.settings.plan_provider],
                )
            )
        choose_route(self.settings)
        if self.on_reserve:
            from tracker import __version__

            url = self.settings.plan_base_url() + "/chat/completions"
            key = self.settings.plan_key()
            payload = {**payload, "model": self.settings.plan_model()}
            if reasoning_off(payload):
                # Both plans document `reasoning_effort: none` beside DeepSeek's own
                # switch, and some of OpenKodo's servers have ignored the switch alone.
                payload["reasoning_effort"] = "none"
            extra = {"User-Agent": f"dc-tracker/{__version__}"}
            if self.settings.plan_provider == "opencode":
                extra["x-opencode-session"] = _RESERVE_SESSION
        else:
            url, key, extra = self.endpoint, self.settings.deepseek_api_key, {}
        headers = {
            "Authorization": f"Bearer {key.get_secret_value()}",
            "Content-Type": "application/json",
            **extra,
        }
        return url, headers, payload

    def _fall_back(self, response: httpx.Response) -> None:
        """Move this process onto the reserve after DeepSeek's empty-balance answer.

        Raises when there is nowhere to go — no reserve configured, or the reserve
        itself answered 402 — so the caller never loops between the two.
        """
        if self.on_reserve or not self.settings.has_reserve_key():
            raise LLMError(f"{RESERVE_HELP}\n{response.text[:300]}")
        if not _ON_RESERVE.is_set():
            log.warning(
                "DeepSeek's balance is empty; this run continues on %s (%s)",
                self.settings.plan_name(),
                self.settings.plan_model(),
            )
        _ON_RESERVE.set()

    def _refused(self, response: httpx.Response) -> Exception:
        """The exception for a non-retryable error status, named for who sent it."""
        if response.status_code == 401 and self.on_reserve:
            return LLMUnavailable(
                f"{self.settings.plan_name()} rejected the reserve key (HTTP 401). Check "
                f"{PLAN_KEY_VARS[self.settings.plan_provider]} in .env."
            )
        if response.status_code == 401:
            return MissingApiKey(
                "DeepSeek rejected the key (HTTP 401).\n\n"
                f"Base URL in use: {self.base_url}\n"
                "The most common cause after the MiniMax migration is a "
                "leftover MiniMax key in TRACKER_DEEPSEEK_API_KEY: the two "
                "providers issue their own keys and neither accepts the "
                "other's.\n\n" + KEY_HELP
            )
        who = self.settings.plan_name() if self.on_reserve else "DeepSeek"
        return LLMError(f"{who} returned HTTP {response.status_code}: {response.text[:500]}")

    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMReply:
        return self._reply(
            self._post(self._payload(system=system, user=user, max_tokens=max_tokens, stream=False))
        )

    def _reply(self, data: dict[str, Any]) -> LLMReply:
        """A finished answer out of the provider's JSON."""
        try:
            choice = data["choices"][0]
            message = choice["message"]
            content = message.get("content")
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"unexpected response shape from {self.endpoint}: {data!r}") from exc

        # DeepSeek may return reasoning in its own field rather than inline in
        # `<think>` tags. Folded back into the text in the tag form the rest of this
        # module already understands, so `split_thinking` keeps working and
        # `--check` can still report whether tokens went to deliberation. Doing it
        # the other way — teaching every caller about a second field — would put
        # the same knowledge in a dozen places.
        reasoning = message.get("reasoning_content")
        text = content or ""
        if reasoning:
            text = f"{_THINK_OPEN}{reasoning}{_THINK_CLOSE}{text}"

        usage = data.get("usage") or {}
        # Read here too, not only on `converse`. Extraction is the highest-volume
        # path in the tool — a ~10k-token system prompt on every article — and a
        # broken prefix there was invisible because nothing ever asked.
        hit, miss = cache_counts(usage)
        return LLMReply(
            text=text,
            finish_reason=choice.get("finish_reason"),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            model=data.get("model") or self.model,
            cache_hit_tokens=hit,
            cache_miss_tokens=miss,
        )

    def converse(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> LLMReply:
        """One turn of a tool-using conversation.

        `messages` is the whole history after the system prompt — user turns, the
        assistant's own tool requests, and the `tool` results answering them. The
        caller owns that list, because the caller is the loop: this method keeps no
        memory between calls and cannot know when the conversation should end.

        Deliberately not folded into `complete`. That promises "one prompt, one
        answer", and a dozen fakes in the test suite implement exactly that
        signature; widening it would have made every one of them wrong to satisfy
        the two callers that need tools.

        Reasoning is *not* folded into `text` here, unlike `complete`. There the
        `<think>` wrapper exists so `split_thinking` keeps working for callers that
        parse a JSON object out of the answer. Here the answer is `tool_calls`,
        and prepending a think block to `content` would corrupt the assistant turn
        the next request has to echo back.
        """
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *messages],
            "temperature": 0.1,
            "top_p": 0.9,
            "max_tokens": self._budget(max_tokens),
            "stream": False,
            **self._reasoning(),
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        # No `response_format` even when `deepseek_json_mode` is set: a request
        # carrying tools must be free to answer with a tool call, and forcing a
        # JSON object is how you get a model that describes the call it wanted to
        # make instead of making it.

        data = self._post(payload)
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"unexpected response shape from {self.endpoint}: {data!r}") from exc

        calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or ():
            function = raw.get("function") or {}
            arguments = function.get("arguments")
            failed = False
            if isinstance(arguments, dict):
                parsed, as_text = arguments, json.dumps(arguments)
            else:
                as_text = str(arguments or "")
                try:
                    parsed = json.loads(as_text) if as_text.strip() else {}
                except ValueError:
                    # Handed on unparsed. The runner answers with a tool result
                    # saying the arguments were not JSON, which the model can fix
                    # on its next turn — a recoverable event, not a failed run.
                    parsed, failed = {}, True
                if not isinstance(parsed, dict):
                    parsed, failed = {}, True
            calls.append(
                ToolCall(
                    id=str(raw.get("id") or ""),
                    name=str(function.get("name") or ""),
                    arguments=parsed,
                    raw_arguments=as_text,
                    parse_failed=failed,
                )
            )

        usage = data.get("usage") or {}
        # Logged whole, because `cache_counts` guesses among field spellings and a
        # spelling it does not know looks exactly like a 0% cache rate.
        log.debug("converse usage: %s", usage)
        hit, miss = cache_counts(usage)
        return LLMReply(
            text=message.get("content") or "",
            finish_reason=choice.get("finish_reason"),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            model=data.get("model") or self.model,
            tool_calls=tuple(calls),
            cache_hit_tokens=hit,
            cache_miss_tokens=miss,
            reasoning=message.get("reasoning_content") or "",
        )

    def stream(self, *, system: str, user: str, max_tokens: int | None = None) -> Iterator[str]:
        """Yield the answer as it is generated.

        Retried only before the first token, the way `_post` retries: a refusal the
        provider may lift (:func:`providers_trouble`) or a connection that failed, with
        nothing yet on the reader's screen. Once a token has been shown a retry
        would restart the paragraph mid-sentence, so a stream that breaks after that
        is reported as broken and the caller can ask again. It used to retry nothing:
        on 2026-10-21 OpenCode Go answered 503 "Endpoint is unavailable" for minutes
        on end, a request two seconds later went through, and the project page's
        briefing failed three times running while the night's calls, which do retry,
        carried on.

        Reasoning is filtered out *as it arrives*. With `thinking` disabled — which
        is how the drawer calls this — there should be none to filter, but the
        filter stays: it is cheap, and a naive passthrough would type a model's
        private deliberation into the drawer and then have to erase it.
        """
        payload = self._payload(system=system, user=user, max_tokens=max_tokens, stream=True)
        attempts = 3
        for attempt in range(1, attempts + 1):
            url, headers, body = self._route(payload)
            filter_ = _ThinkFilter()
            shown = False
            wait: float | None = None
            try:
                with api_client(self.settings.deepseek_timeout_s).stream(
                    "POST",
                    url,
                    json=body,
                    headers=headers,
                ) as response:
                    if response.status_code == INSUFFICIENT_BALANCE:
                        response.read()
                        # Nothing has been shown yet, so moving to the reserve and
                        # asking again cannot restart a paragraph mid-sentence.
                        self._fall_back(response)
                        break
                    if response.status_code >= 400:
                        response.read()
                        passing = providers_trouble(response.status_code, response.text)
                        if not passing or attempt == attempts:
                            raise self._refused(response)
                        wait = _backoff(
                            attempt, settings=self.settings, after=_retry_after(response)
                        )
                        log.warning(
                            "LLM stream HTTP %d, retrying in %.1fs (attempt %d/%d)",
                            response.status_code,
                            wait,
                            attempt,
                            attempts,
                        )
                    else:
                        for line in response.iter_lines():
                            piece = _sse_delta(line)
                            if piece:
                                for text in filter_.feed(piece):
                                    shown = True
                                    yield text
                        yield from filter_.finish()
                        return
            except httpx.RequestError as exc:
                if shown or attempt == attempts:
                    raise LLMError(f"LLM stream failed: {exc}") from exc
                wait = _backoff(attempt, settings=self.settings)
                log.warning(
                    "LLM stream error before the first token, retrying in %.1fs "
                    "(attempt %d/%d): %s %s",
                    wait,
                    attempt,
                    attempts,
                    type(exc).__name__,
                    exc,
                )
            time.sleep(wait or 0)
        else:  # every attempt returned or raised; only the move to the reserve gets here
            return
        yield from self.stream(system=system, user=user, max_tokens=max_tokens)

    def _streams(self) -> bool:
        """Whether this call streams its reply (`Settings.deepseek_stream`)."""
        return self.settings.deepseek_stream and not _STREAM_OFF.is_set()

    def _send(
        self,
        client: httpx.Client,
        streams: bool,
        url: str,
        headers: dict[str, str],
        body: dict[str, Any],
    ) -> tuple[httpx.Response, dict[str, Any] | None]:
        """One request: `(response, reply)`, the reply None when it is to be read off
        the response — an error status, or a provider that answered whole.

        Streamed, the client's read timeout is the silence allowed between chunks and
        `deepseek_timeout_s` the deadline for the whole reply; sent whole, the read
        timeout is the whole reply, because nothing arrives until it is done.
        """
        if not streams:
            return client.post(url, json=body, headers=headers), None
        streamed = {**body, "stream": True, "stream_options": {"include_usage": True}}
        deadline = time.monotonic() + self.settings.deepseek_timeout_s
        try:
            with client.stream("POST", url, json=streamed, headers=headers) as response:
                if response.status_code >= 400 or "text/event-stream" not in (
                    response.headers.get("content-type", "")
                ):
                    response.read()
                    return response, None
                data = assemble_stream(response.iter_lines(), deadline=deadline)
        except httpx.ReadTimeout as exc:
            # httpx's own message is empty or generic; say which wait ran out.
            idle = self.settings.deepseek_idle_timeout_s
            again = httpx.ReadTimeout(f"nothing sent for {idle:.0f}s")
            again.partial = getattr(exc, "partial", None)  # type: ignore[attr-defined]
            raise again from exc
        if not data.get("usage"):
            data["usage"] = estimated_usage(body, data)
            if time.monotonic() > deadline:
                # Cut off by us, before the chunk that carries the counts.
                log.warning(
                    "a reply still being written after %.0fs was cut off there",
                    self.settings.deepseek_timeout_s,
                )
            elif not _STREAM_OFF.is_set():
                log.warning(
                    "a streamed reply came back without its token counts; the ledger "
                    "estimates this one, and the rest of this run is sent whole"
                )
                _STREAM_OFF.set()
        return response, data

    def _owe(self, exc: Exception, body: dict[str, Any]) -> None:
        """Put a streamed reply that broke off part-way in the ledger, as an estimate.

        The provider bills a reply it had begun, and the attempt that follows is
        billed again, so a cut reply left out of the ledger is money the night's
        ceiling never sees: the night spends past it. A stream that sent nothing
        (refused, or silent from the first byte) is left out: there is nothing to
        estimate it from. Estimated as :func:`estimated_usage` estimates, on the high
        side.
        """
        partial = getattr(exc, "partial", None)
        if not isinstance(partial, dict):
            return
        if not partial.get("usage"):
            message = ((partial.get("choices") or [{}])[0] or {}).get("message") or {}
            if not (
                message.get("content")
                or message.get("reasoning_content")
                or message.get("tool_calls")
            ):
                return
            partial["usage"] = estimated_usage(body, partial)
        record_spend(self.settings, partial, body["model"])

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        """One call, waiting for the provider if it goes away meanwhile (:class:`_Outage`).

        Asked again after an outage, as often as there are outages. With none, once: a
        call that fails three times while the provider is there is usually unlucky, up to
        four times a night, and one that then fails again is itself at fault.
        """
        #: The answer, when this question was the one that found the provider back.
        got: list[dict[str, Any]] = []
        probes = (self._word, lambda: self._answers(payload, got)) if _PATIENT.is_set() else None
        ends = self.settings.night_ends_at
        unlucky = False
        while True:
            _OUTAGE.check(probes, ends)
            if got:
                return got[0]
            try:
                return self._ask(payload)
            except _Unanswered as exc:
                came = _OUTAGE.failed(str(exc), probes, ends)
                if not came or (came == "up" and unlucky):
                    raise
                unlucky = unlucky or came == "up"

    def _word(self) -> bool:
        """Whether the provider answers one word, asked the way every call is."""
        quiet = without_thinking(self) or self
        return quiet._answers(quiet._payload(**_PING, stream=False))

    def _answers(self, payload: dict[str, Any], got: list[dict[str, Any]] | None = None) -> bool:
        """Whether the provider answers this, asked once. A question's answer goes in `got`;
        without one it is the word that is asked.

        A refusal that is about us, a bad key or an empty balance, is an answer: the call
        that wanted to know will be told the same, and will say so.
        """
        try:
            answer = self._ask(payload, attempts=1, word=got is None)
        except _Unanswered:
            return False
        except (LLMError, LLMUnavailable):
            return True
        if got is not None:
            got.append(answer)
        return True

    def _ask(
        self, payload: dict[str, Any], *, attempts: int = 3, word: bool = False
    ) -> dict[str, Any]:
        """The attempts one call gets; :class:`_Unanswered` when the provider failed them all.

        `word`: this is the one small question of a wait, whose answer says only that the
        provider answers small questions (:class:`_Outage`).
        """
        last = ""
        for attempt in range(1, attempts + 1):
            # Inside the loop: another worker in this process may have moved it
            # onto the reserve while this one was waiting out a backoff.
            url, headers, body = self._route(payload)
            streams = self._streams()
            client = api_client(
                self.settings.deepseek_idle_timeout_s
                if streams
                else self.settings.deepseek_timeout_s
            )
            try:
                response, streamed = self._send(client, streams, url, headers, body)
            except httpx.RequestError as exc:
                last = (
                    f"LLM request failed after {attempts} attempts: {type(exc).__name__} {exc}"
                ).rstrip()
                self._owe(exc, body)
                if isinstance(exc, _BROKEN_CONNECTION):
                    reset_client(client, keep_s=_longest_reply_s(self.settings))
                # By type as well: a timeout's message is empty, and "LLM request
                # error: " with nothing after it hid which failure this was.
                log.warning(
                    "LLM request error (attempt %d/%d): %s %s",
                    attempt,
                    attempts,
                    type(exc).__name__,
                    exc,
                )
            else:
                if response.status_code >= 400 and providers_trouble(
                    response.status_code, response.text
                ):
                    last = str(self._refused(response))
                    if attempt < attempts:
                        delay = _backoff(
                            attempt, settings=self.settings, after=_retry_after(response)
                        )
                        log.warning(
                            "LLM HTTP %d, retrying in %.1fs (attempt %d/%d)",
                            response.status_code,
                            delay,
                            attempt,
                            attempts,
                        )
                        time.sleep(delay)
                    continue
                if response.status_code == INSUFFICIENT_BALANCE:
                    # Raises unless there is a reserve to move to. The retry is a
                    # fresh set of attempts there, not one of DeepSeek's.
                    self._fall_back(response)
                    return self._ask(payload, attempts=attempts, word=word)
                if response.status_code >= 400:
                    raise self._refused(response)
                if not word:
                    _OUTAGE.answered()
                data = streamed if streamed is not None else response.json()
                record_spend(
                    self.settings, data, body["model"], switch=_switch(self.settings, body, data)
                )
                return data
            if attempt < attempts:
                time.sleep(_backoff(attempt, settings=self.settings))
        raise _Unanswered(last)

    def check(self) -> dict[str, Any]:
        """Cheap round-trip, for `tracker ingest crawl --check`.

        Worth having on day one: it distinguishes "bad key" from "wrong host" from
        "no network" before an operator spends a run's worth of fetches. After the
        MiniMax migration it also answers the first question anyone will have —
        `thinking_tokens` reports whether `thinking: disabled` is actually being
        honoured, which MiniMax never did.

        Asked without the wait for a provider that is down: that is what it is here to
        report.
        """
        started = time.monotonic()
        reply = self._reply(self._ask(self._payload(**_PING, stream=False)))
        answer, thinking = split_thinking(reply.text)
        return {
            "provider": self.provider,
            "base_url": self.settings.plan_base_url() if self.on_reserve else self.base_url,
            "model": reply.model,
            "latency_s": round(time.monotonic() - started, 2),
            "reply": (answer or "(empty)")[:80],
            "finish_reason": reply.finish_reason,
            "thinking_tokens": "yes" if thinking else "no",
            "prompt_tokens": reply.prompt_tokens,
            "completion_tokens": reply.completion_tokens,
        }


OLLAMA_HELP = """the local LLM server did not answer at {base_url}.

  Is it running?     The Ollama app starts it; headless, `ollama serve`.
  Is the model there?  `ollama list` should show {model}; if not:
    ollama pull {model}
  Serving from another machine?  Point this tool at it:
    TRACKER_OLLAMA_BASE_URL=http://that-host:11434

This run asked for the local provider (`--llm-provider ollama`, or
TRACKER_LLM_PROVIDER=ollama in the environment or .env). The API provider
still works in the meantime: pass `--llm-provider deepseek`.
"""


class OllamaUnavailable(LLMUnavailable):
    """The Ollama server did not answer, or does not have the model."""


class OllamaExtractor:
    """Chat against a local Ollama server, through its native ``/api/chat``.

    Native rather than Ollama's OpenAI-compatible shim, for two properties the
    shim does not expose. ``options.num_ctx`` is settable per request — Ollama's
    default context is a few thousand tokens and input beyond it is TRUNCATED
    SILENTLY, which against this codebase's article-sized prompts would mean
    extractions quietly reading half the article and the evidence gate rejecting
    quotes that were never seen. And ``think`` is a first-class flag, so the
    no-think tier is a request parameter here exactly as it is on DeepSeek.

    The reachability probe lives in ``__init__`` for the same reason DeepSeek's
    key check does: every caller wants to fail before polling feeds or fetching
    pages, not after. One GET against ``/api/version``, about a millisecond when
    the server is local and a fast refusal when it is not.

    **Every request here sets ``trust_env=False``, and it was measured, not
    guessed.** httpx with its default honours not only ``HTTP_PROXY`` but the
    operating system's proxy configuration — `urllib.request.getproxies()` reads
    macOS's SystemConfiguration — so on a machine running a system-wide proxy,
    requests to ``127.0.0.1:11434`` were routed to the proxy at 127.0.0.1:7897,
    which answered 502 for a loopback destination it cannot reach. curl worked
    and httpx failed on the same URL, with ``os.environ`` showing no proxy at
    all. Local inference must never transit a proxy; the API provider keeps the
    default, because reaching the API may be exactly what the proxy is for.

    The JSON contract stays in code here too — parse, repair, validate, one
    corrective retry — rather than on Ollama's ``format: json`` mode, for the
    same reason it is not on DeepSeek's: a provider-side mode that constrains
    decoding can starve a thinking model into emptiness, and the tolerant reader
    recovers from prose-wrapped JSON but not from nothing.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        model: str | None = None,
        effort: str | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.base_url = self.settings.ollama_base_url.rstrip("/")
        self.model = model or self.settings.ollama_model
        #: Same field the DeepSeek extractor carries, collapsed to a boolean at
        #: request time: qwen-class models think or do not, there is no dial. Kept
        #: as the string so the factories apply ONE tier policy to both providers.
        self.effort = effort
        try:
            # 5.0 rather than the run timeout: this is a liveness probe, and a
            # server that has not answered in five seconds is not up. It gets its
            # own client for that reason, and inherits `trust_env=False` from the
            # constructor like every other local call.
            local_client(5.0).get(f"{self.base_url}/api/version").raise_for_status()
        except (httpx.RequestError, httpx.HTTPStatusError) as exc:
            probe = f"(probe failed: {exc})"
            raise OllamaUnavailable(f"{self._help()}{probe}") from exc

    def _help(self) -> str:
        return OLLAMA_HELP.format(base_url=self.base_url, model=self.model)

    @property
    def thinking(self) -> bool:
        """Whether this tier reasons. Derived, so it cannot disagree with `effort`."""
        return self.effort is not None

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}/api/chat"

    def _payload(self, *, system: str, user: str, max_tokens: int | None, stream: bool) -> dict:
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": stream,
            "think": self.thinking,
            "options": {
                # The same sampling the DeepSeek payload asks for, so switching
                # provider does not also switch temperament.
                "temperature": 0.1,
                "top_p": 0.9,
                # Held to the window, which the API's replies are not: here the prompt
                # and the reply share it, and one that outgrows it pushes the
                # instructions out to make room and writes on without them, at tens of
                # tokens a second.
                "num_predict": min(
                    max_tokens or self.settings.max_completion_tokens,
                    self.settings.ollama_num_ctx,
                ),
                # The silent-truncation guard this class exists for.
                "num_ctx": self.settings.ollama_num_ctx,
            },
        }

    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMReply:
        data = self._post(
            self._payload(system=system, user=user, max_tokens=max_tokens, stream=False)
        )
        message = data.get("message")
        if not isinstance(message, dict):
            raise LLMError(f"unexpected response shape from {self.endpoint}: {data!r}")

        # Ollama returns thinking in its own field when `think` is on. Folded back
        # into the tag form the rest of this module already understands, exactly as
        # DeepSeek's `reasoning_content` is, and for the same reason: one place
        # knows about provider shapes, and `split_thinking` keeps working.
        text = message.get("content") or ""
        reasoning = message.get("thinking")
        if reasoning:
            text = f"{_THINK_OPEN}{reasoning}{_THINK_CLOSE}{text}"

        return LLMReply(
            text=text,
            finish_reason=data.get("done_reason"),
            prompt_tokens=data.get("prompt_eval_count"),
            completion_tokens=data.get("eval_count"),
            model=data.get("model") or self.model,
        )

    def stream(self, *, system: str, user: str, max_tokens: int | None = None) -> Iterator[str]:
        """Yield the answer as it is generated. NDJSON, not SSE.

        Same non-retry contract as the DeepSeek stream: once the first token has
        reached a reader, a replay would restart the paragraph mid-sentence.
        """
        payload = self._payload(system=system, user=user, max_tokens=max_tokens, stream=True)
        filter_ = _ThinkFilter()
        try:
            with local_client(self.settings.ollama_timeout_s).stream(
                "POST",
                self.endpoint,
                json=payload,
            ) as response:
                if response.status_code >= 400:
                    response.read()
                    raise LLMError(
                        f"Ollama returned HTTP {response.status_code}: {response.text[:500]}"
                    )
                for line in response.iter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError:
                        continue
                    piece = (chunk.get("message") or {}).get("content")
                    if piece:
                        yield from filter_.feed(piece)
        except httpx.RequestError as exc:
            raise LLMError(f"LLM stream failed: {exc}") from exc
        yield from filter_.finish()

    def _post(self, payload: dict[str, Any], *, attempts: int = 3) -> dict[str, Any]:
        """POST with the same retry discipline as the API provider.

        A local server earns fewer excuses than a remote one, but model loading is
        real: the first request after an idle period can 503 while 18 GB maps in,
        and retrying through that is strictly better than failing an ingest on it.
        """
        last: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                response = local_client(self.settings.ollama_timeout_s).post(
                    self.endpoint,
                    json=payload,
                )
            except httpx.RequestError as exc:
                last = exc
                log.warning("Ollama request error (attempt %d/%d): %s", attempt, attempts, exc)
            else:
                if response.status_code in RETRYABLE_STATUS and attempt < attempts:
                    delay = _backoff(attempt, settings=self.settings, after=_retry_after(response))
                    log.warning(
                        "Ollama HTTP %d, retrying in %.1fs (attempt %d/%d)",
                        response.status_code,
                        delay,
                        attempt,
                        attempts,
                    )
                    time.sleep(delay)
                    continue
                if response.status_code == 404:
                    # The one status with an unambiguous meaning here: the server is
                    # up and the model is not on it.
                    detail = (
                        f"(the server answered, but not for {self.model!r}: {response.text[:200]})"
                    )
                    raise OllamaUnavailable(f"{self._help()}{detail}")
                if response.status_code >= 400:
                    raise LLMError(
                        f"Ollama returned HTTP {response.status_code}: {response.text[:500]}"
                    )
                return response.json()
            if attempt < attempts:
                time.sleep(_backoff(attempt, settings=self.settings))
        tail = f"(last error: {last})"
        raise OllamaUnavailable(f"{self._help()}{tail}")

    def check(self) -> dict[str, Any]:
        """Cheap round-trip, shaped exactly like the DeepSeek one.

        Same keys on purpose: `tracker ingest crawl --check` prints whatever this
        returns, and the operator comparing providers should be reading one table.
        """
        started = time.monotonic()
        reply = self.complete(**_PING)
        answer, thinking = split_thinking(reply.text)
        return {
            "base_url": self.base_url,
            "model": reply.model,
            "latency_s": round(time.monotonic() - started, 2),
            "reply": (answer or "(empty)")[:80],
            "finish_reason": reply.finish_reason,
            "thinking_tokens": "yes" if thinking else "no",
            "prompt_tokens": reply.prompt_tokens,
            "completion_tokens": reply.completion_tokens,
        }


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if not raw:
        return None
    try:
        return min(float(raw), 60.0)
    except ValueError:
        return None


def build_extractor(
    settings: Settings | None = None,
    *,
    model: str | None = None,
    effort: str | None = None,
) -> Extractor:
    """The configured provider, with no tier policy applied.

    `--llm-provider` and :data:`Settings.llm_provider` decide which class this returns;
    `model` and `effort` pass through to it unchanged, so `effort=None` still
    means "no thinking" on both. Every call site that used to name
    `DeepSeekExtractor` directly goes through here instead — choosing a provider
    has to be one setting, not twenty constructor sites.

    The three factories below stay the tier policy; this is only the switch.
    """
    settings = settings or get_settings()
    if settings.llm_provider == "ollama":
        return OllamaExtractor(settings, model=model, effort=effort)
    return DeepSeekExtractor(settings, model=model, effort=effort)


def without_thinking(extractor: Any) -> Any | None:
    """The same extractor with reasoning switched off, or None if it has none to switch.

    For the retry after a reply ran out of room inside its own reasoning. The retry
    used to be the same request with a bigger budget and a line asking the model
    not to deliberate — and a model with reasoning on reasons anyway, so on the
    nights measured the retry hit the ceiling as often as the first try did: 31
    calls at the 32,768-token limit in four nights, each an answer paid for and
    thrown away, most of them twice. With reasoning off the reply *is* the answer,
    a few hundred tokens of JSON.

    A shallow copy: same settings, same client, same model; only `effort` differs.
    Anything without an `effort` attribute — every fake in the test suite — has no
    reasoning to switch off and gets None, so callers keep their old retry.
    """
    import copy

    if getattr(extractor, "effort", None) is None:
        return None
    quiet = copy.copy(extractor)
    quiet.effort = None
    return quiet


def ran_out_of_room(reply: Any) -> bool:
    """Did a limit cut this reply off, rather than the model finishing badly?

    `finish_reason == "length"` is the provider saying so, and it is the only signal
    that works wherever the cut landed. The first version of this sniffed for an
    unclosed `<think>` tag, which catches a reply severed mid-reasoning and misses one
    severed mid-JSON — and the second is indistinguishable from a model that simply
    returned prose. Observed live: a reply that had closed its reasoning and was then
    cut off got reported as "unusable JSON", sending the reader to look at the prompt
    when the answer was the room it had.

    The tag check stays as a fallback for a provider that omits the field.
    """
    if (getattr(reply, "finish_reason", None) or "").lower() in {"length", "max_tokens"}:
        return True
    lowered = (getattr(reply, "text", "") or "").lower()
    return _THINK_OPEN in lowered and _THINK_CLOSE not in lowered


def complete_json(extractor: Extractor, *, system: str, user: str) -> LLMReply:
    """One question whose answer is a JSON object, asked once more with reasoning off
    when the reply holds none.

    A model that is still reasoning when its reply is cut off, by its length or by its
    time, never reached the answer, and asked the same way again it reasons as long
    again. With reasoning off the reply *is* the answer (:func:`without_thinking`). One
    rule for every such question, because only the article reader, the rule reader and
    the agent had it: an obstacle, an implausible figure or a campus's tranches whose
    reply ran out was paid for and dropped, about seven a night in the week to
    2026-12-22.

    Returns the reply for the caller to parse, and to report when the second one holds no
    answer either (:func:`ran_out_of_room` says which way it failed).
    """
    reply = extractor.complete(system=system, user=user)
    quiet = without_thinking(extractor)
    if quiet is not None:
        try:
            parse_json_object(reply.text)
        except ValueError:
            return quiet.complete(system=system, user=user)
    return reply


def default_extractor(settings: Settings | None = None) -> Extractor:
    """Extraction, **with reasoning on**.

    Reading an article for twelve fields is not transcription. It is deciding
    which of three megawatt figures is the data center's rather than the utility's,
    which of four dollar figures is this site's rather than the programme's, and
    whether "since breaking ground" describes a building site or a running one. The
    `_industry.txt` block gives the model what it needs to make those calls;
    thinking is what lets it actually make them instead of pattern-matching the
    nearest number.

    The evidence for turning it on is indirect but points one way: the only
    accuracy comparison this project has measured is a no-think model against a
    thinking one on the briefing prompt, and the no-think model inverted a track
    reading and invented a utility. Extraction is the path where a wrong value gets
    *stored*, so it is the last place to economise.

    Runs at `high`, not `max`, and that is the one place the two reasoning tiers
    part company: this is the high-volume path, so effort here multiplies by the
    size of the corpus. `high` buys the judgement the job needs without paying
    `max` several thousand times over.

    Costs completion tokens. See `Settings.max_completion_tokens`, which was raised
    to leave room for it, and `crawl.py`'s starvation retry for what happens when
    there still is not enough.
    """
    settings = settings or get_settings()
    return build_extractor(settings, effort=settings.deepseek_extraction_effort)


def reasoning_extractor(settings: Settings | None = None) -> Extractor:
    """The tier for judgement rather than transcription. See `tracker.infer`.

    ONE call per project, against a whole row, asking for the conclusion the
    database cannot look up: which obstacle actually binds, and what would show the
    project still moving. The most reasoning-shaped question in the tool and the
    cheapest place to pay for depth — one call per project rather than one per
    article — so it runs at `max` while extraction runs at `high`.
    """
    settings = settings or get_settings()
    if settings.llm_provider == "ollama":
        # One local model plays every tier — there is one installed — so the
        # DeepSeek-specific reasoning-model name must not leak through here. The
        # effort still does: on Ollama it collapses to think-or-not.
        return OllamaExtractor(settings, effort=settings.deepseek_infer_effort)
    return DeepSeekExtractor(
        settings,
        model=settings.deepseek_reasoning_model,
        effort=settings.deepseek_infer_effort,
    )


def judgement_extractor(settings: Settings | None = None) -> Extractor:
    """The tier for a per-item pick from a closed menu: the reasoning model at `high`.

    Split from `reasoning_extractor` for the reason `agent_extractor` was: that
    factory's case for `max` is "one call per project", and `risks confirm`,
    `audit resolve`, `logic conflicts` and enrich's settle step make one call per
    obstacle, finding, field or disagreement — up to a hundred a round overnight.
    See `Settings.deepseek_judgement_effort`.

    `Settings.judgement_provider` can send this tier alone to a local model while
    everything else stays on the API: a pick from a short menu against evidence
    already in the prompt is the least demanding question the tool asks, so it is
    the first place a free model is worth trying.
    """
    settings = settings or get_settings()
    if (settings.judgement_provider or settings.llm_provider) == "ollama":
        return OllamaExtractor(settings, effort=settings.deepseek_judgement_effort)
    return DeepSeekExtractor(
        settings,
        model=settings.deepseek_reasoning_model,
        effort=settings.deepseek_judgement_effort,
    )


def agent_extractor(settings: Settings | None = None) -> Extractor:
    """The tier for a tool-using loop: same reasoning model, effort paid per turn.

    Split from `reasoning_extractor` because the argument for `max` there is
    "**one call per project**", and an agent makes nine to twelve calls per
    finding. Reusing that factory meant paying the `max` tier on every turn of
    every loop — measured at ~264,000 tokens a finding against an estimated
    45,000. See `Settings.deepseek_agent_effort`.
    """
    settings = settings or get_settings()
    if settings.llm_provider == "ollama":
        return OllamaExtractor(settings, effort=settings.deepseek_agent_effort)
    return DeepSeekExtractor(
        settings,
        model=settings.deepseek_reasoning_model,
        effort=settings.deepseek_agent_effort,
    )


def fast_extractor(settings: Settings | None = None) -> Extractor:
    """The tier for the one call a person sits and waits for. **The only one that
    does not think.**

    Used by the drawer's briefing, where latency *is* the feature: the panel
    generates when a row is opened, so the model's speed is the page's speed. This
    is the role `M2-her` played on MiniMax and it is kept unchanged — the briefing
    is a reading of values already on the page, it is labelled as a model's
    opinion, it is never stored, and it cannot move confidence. Nothing here
    reaches the database, so speed is worth more than depth.

    On DeepSeek the same behaviour is a request flag rather than a different and
    less accurate model, which is the one part of the arrangement that improves.
    """
    settings = settings or get_settings()
    if settings.llm_provider == "ollama":
        # No effort means no thinking, on both providers: this is the tier a
        # person sits and waits for, and a local model at tens of tokens a second
        # needs the no-think flag more than the API does, not less.
        return OllamaExtractor(settings)
    return DeepSeekExtractor(settings, model=settings.deepseek_fast_model)


__all__ = [
    "KEY_HELP",
    "LLM_PROVIDERS",
    "OLLAMA_HELP",
    "RETRYABLE_STATUS",
    "DeepSeekExtractor",
    "Extractor",
    "LLMError",
    "LLMJsonError",
    "LLMReply",
    "LLMUnavailable",
    "MissingApiKey",
    "OllamaExtractor",
    "OllamaUnavailable",
    "PeakHours",
    "ResponseTruncated",
    "arm_patience",
    "arm_peak_guard",
    "began_json",
    "build_extractor",
    "check_peak",
    "choose_route",
    "complete_json",
    "deepseek_balance",
    "default_extractor",
    "fast_extractor",
    "judgement_extractor",
    "parse_json_object",
    "providers_trouble",
    "ran_out_of_room",
    "reasoning_extractor",
    "spend_about",
    "spend_command",
    "spend_stage",
    "split_thinking",
    "stop_waiting",
    "without_thinking",
]
