"""What becomes of a run's work when the model provider goes away.

On 2026-12-01 the provider was gone for some eighteen minutes, and the night put its
whole queue through in the first of them: 156 pages, 68 rule pages, 34 obstacles and 36
findings failed. On 12-19 a gateway answered 404 "model_not_found" for twelve minutes,
which was not even retried: 85 pages and 72 agent rows. In the order a mistake costs:

* the provider's trouble is told from the request's, whatever number it comes with;
* a command waits, loses nothing, and asks a provider that is down one word at a time;
* a provider that answers the word and none of the questions is waited for like one that is
  gone, and never fails a whole queue try by try;
* it does not wait for ever, nor past the night, nor for one bad request;
* nothing waits holding the database;
* whoever cannot wait, the console first, is told at once, as before.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
import time

import httpx
import pytest
import respx

from tracker import llm
from tracker.config import get_settings

ENDPOINT = "https://api.deepseek.com/chat/completions"

#: OpenKodo's answer on 2026-12-19, for a model it served a minute before and after.
MODEL_GONE = (
    '{"error":{"code":"model_not_found","message":"Model \\"deepseek-v4.1-flash-1214\\" is '
    'not available.","type":"invalid_request_error"}}'
)
#: And on 12-16, from the gateway in front of it.
GATEWAY = "<!DOCTYPE html>\n<title>openkodo.ai | 521: Web server is down</title>"

_OK = {
    "model": "deepseek-flash",
    "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 2},
}


class Provider:
    """A provider that answers `trouble` (a response, or an error to raise) while it has
    any, and comes back once it has been asked `back_after` words."""

    def __init__(self, trouble=None, *, back_after: int | None = None):
        self.trouble = trouble
        self.back_after = back_after
        self.asked: list[str] = []
        self.at_once = 0
        self.most_words_at_once = 0
        self.lock = threading.Lock()
        #: Called on every word asked, while the calls wait.
        self.on_word = lambda: None

    @property
    def words(self) -> int:
        return self.asked.count("ping")

    @property
    def questions(self) -> list[str]:
        return [user for user in self.asked if user != "ping"]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        user = json.loads(request.content)["messages"][-1]["content"]
        word = user == "ping"
        with self.lock:
            self.asked.append(user)
            if word:
                self.at_once += 1
                self.most_words_at_once = max(self.most_words_at_once, self.at_once)
                if self.back_after is not None and self.words >= self.back_after:
                    self.trouble = None
            trouble = self.trouble
        if word:
            self.on_word()
            time_passes(0.005)
            with self.lock:
                self.at_once -= 1
        if isinstance(trouble, Exception):
            raise trouble
        return trouble or httpx.Response(200, json=_OK)


#: The clock's own sleep: the fixtures below take it out of the client's backoff.
time_passes = time.sleep


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setenv("TRACKER_DEEPSEEK_API_KEY", "test-key-not-real")
    get_settings.cache_clear()
    monkeypatch.setattr(llm.time, "sleep", lambda _s: None)  # no backoff between attempts
    yield get_settings()
    get_settings.cache_clear()


@pytest.fixture
def patient(settings, monkeypatch):
    """A command: it waits, for a provider asked every hundredth of a second here."""
    monkeypatch.setattr(llm, "OUTAGE_PATIENCE_S", 20.0)
    monkeypatch.setattr(llm, "OUTAGE_GAPS_S", (0.01,))
    llm.arm_patience()
    return settings


def _served(provider: Provider):
    router = respx.mock(assert_all_called=False)
    router.post(ENDPOINT).mock(side_effect=provider)
    return router


def _ask(settings, user: str = "a question") -> str:
    return llm.DeepSeekExtractor(settings, effort="high").complete(system="s", user=user).text


# --- whose trouble it is -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "text", "passing"),
    [
        *[(status, "", True) for status in (408, 425, 429, 500, 502, 503, 504)],
        *[(status, GATEWAY, True) for status in (520, 521, 522, 523, 524, 525, 527, 529, 530)],
        (404, MODEL_GONE, True),
        (404, '{"error":{"message":"The model `x` does not exist"}}', True),
        (404, "Not Found", False),
        (404, '{"error":{"message":"Invalid URL (POST /v1/chat/completion)"}}', False),
        (400, '{"error":{"message":"Model Not Exist"}}', False),
        *[(status, "", False) for status in (400, 401, 402, 403, 405, 413, 422, 451)],
    ],
)
def test_the_providers_trouble_is_told_from_the_requests(status, text, passing):
    assert llm.providers_trouble(status, text) is passing


@pytest.mark.parametrize(
    "trouble", [httpx.Response(404, text=MODEL_GONE), httpx.Response(521, text=GATEWAY)]
)
def test_a_gateways_refusal_is_asked_again(settings, trouble):
    with respx.mock:
        route = respx.post(ENDPOINT).mock(side_effect=[trouble, httpx.Response(200, json=_OK)])
        assert _ask(settings) == "{}"
    assert route.call_count == 2


def test_a_wrong_address_is_not_asked_twice(settings):
    with respx.mock:
        route = respx.post(ENDPOINT).respond(404, text="Not Found")
        with pytest.raises(llm.LLMError, match="HTTP 404: Not Found"):
            _ask(settings)
    assert route.call_count == 1


def test_a_provider_refusing_everything_counts_as_gone(settings):
    """Refusals reached the caller one by one without the breaker ever hearing of them;
    only a connection that failed counted."""
    provider = Provider(httpx.Response(404, text=MODEL_GONE))
    with _served(provider):
        for _ in range(llm.OUTAGE_FAILURES):
            with pytest.raises(llm.LLMError, match="model_not_found"):
                _ask(settings)
        asked = len(provider.asked)
        with pytest.raises(llm.LLMError, match="provider unreachable"):
            _ask(settings)
    assert len(provider.asked) == asked == 3 * llm.OUTAGE_FAILURES, "failing fast: no request"


# --- a command waits ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "trouble",
    [
        httpx.ConnectError("SSL EOF"),
        httpx.Response(404, text=MODEL_GONE),
        httpx.Response(503),
        httpx.Response(521, text=GATEWAY),
    ],
    ids=["no connection", "model gone", "503", "521"],
)
def test_an_outage_costs_a_run_time_and_none_of_its_work(patient, trouble, caplog):
    """Six workers on a queue of twenty, the provider gone from the first call: every one
    of the twenty is answered, and nothing but one word at a time was asked meanwhile."""
    from tracker.parallel import map_ordered

    provider = Provider(trouble, back_after=5)
    with _served(provider):
        got = dict(map_ordered(range(20), lambda n: _ask(patient, f"q{n}"), limit=6))
    assert got == dict.fromkeys(range(20), "{}"), "none lost"
    assert provider.words == 5 and provider.most_words_at_once == 1
    # Three attempts by each of the six in flight at most, then the twenty, once each.
    assert len(provider.questions) <= 6 * 3 + 20
    assert caplog.text.count("LLM provider unreachable") == 1, "said once, not per call"
    assert "answering again" in caplog.text


def test_a_conversation_goes_on_where_it_was(patient):
    """An agent's run is a dozen turns, each paid for; an outage on one of them threw the
    rest away. 72 of 75 rows on 12-19, their pages already read."""
    from tracker import agent

    provider = Provider()
    turns = iter(["look", "decide"])

    def converse(request: httpx.Request) -> httpx.Response:
        answer = provider(request)
        if answer.status_code != 200 or provider.asked[-1] == "ping":
            return answer
        call = {"id": "c1", "function": {"name": next(turns), "arguments": "{}"}}
        message = {"content": "", "tool_calls": [call]}
        return httpx.Response(200, json={**_OK, "choices": [{"message": message}]})

    def look() -> str:
        provider.trouble, provider.back_after = httpx.Response(503), 3
        return "a page"

    none = {"type": "object", "properties": {}}
    tools = [
        agent.Tool("look", "look", none, run=look),
        agent.Tool("decide", "decide", none, terminal=True),
    ]
    with respx.mock(assert_all_called=False) as router:
        router.post(ENDPOINT).mock(side_effect=converse)
        extractor = llm.DeepSeekExtractor(patient, effort="high")
        result = agent.run("the question", tools=tools, extractor=extractor, system="s")
    assert result.answered and [s.name for s in result.steps] == ["look", "decide"]
    assert provider.words == 3


def test_a_command_gives_up_when_its_patience_is_out_and_says_so_once(patient, monkeypatch, caplog):
    monkeypatch.setattr(llm, "OUTAGE_PATIENCE_S", 0.3)
    provider = Provider(httpx.Response(503))
    began = time.monotonic()
    with _served(provider):
        with pytest.raises(llm.LLMError, match="HTTP 503"):
            _ask(patient)
        assert 0.3 <= time.monotonic() - began < 5
        asked = len(provider.asked)
        for _ in range(3):  # and from there on as before there was a wait
            with pytest.raises(llm.LLMError, match="provider unreachable"):
                _ask(patient)
        assert len(provider.asked) == asked
    assert caplog.text.count("not waiting for the LLM provider") == 1


def test_every_outage_a_command_meets_comes_out_of_one_patience(patient, monkeypatch):
    provider = Provider(httpx.Response(503), back_after=2)
    with _served(provider):
        assert _ask(patient) == "{}"
        assert llm._OUTAGE.waited > 0
        monkeypatch.setattr(llm, "OUTAGE_PATIENCE_S", llm._OUTAGE.waited)
        provider.trouble, provider.back_after = httpx.Response(503), provider.words + 2
        with pytest.raises(llm.LLMError):
            _ask(patient)


def test_no_call_waits_past_the_night(patient, monkeypatch, caplog):
    """The loop looks at its clock only between rounds, so a round of waits could run into
    the morning's email."""
    now = dt.datetime.now(dt.UTC)
    monkeypatch.setattr(patient, "night_ends_at", now + dt.timedelta(seconds=0.2))
    with _served(Provider(httpx.Response(503))), pytest.raises(llm.LLMError):
        _ask(patient)
    assert (dt.datetime.now(dt.UTC) - now).total_seconds() < 5
    assert "the night is over" in caplog.text


def test_a_request_that_always_fails_does_not_hold_up_the_rest(patient, caplog):
    """Its own fault, not the provider's: the word asked is answered. It gets one more set
    of attempts, for the call that was only unlucky, and is then reported."""

    class Picky(Provider):
        def __call__(self, request):
            answer = super().__call__(request)
            if self.asked[-1] == "bad":
                raise httpx.RemoteProtocolError("Server disconnected")
            return answer

    provider = Picky()
    with _served(provider):
        with pytest.raises(llm.LLMError, match="RemoteProtocolError"):
            _ask(patient, "bad")
        assert (len(provider.questions), provider.words) == (6, 2)
        assert _ask(patient, "good") == "{}"
    assert "unreachable" not in caplog.text and llm._OUTAGE.waited == 0


class Overfull(Provider):
    """Takes one word, and refuses every question until it has refused `room_after` of them.

    `callers` ask at once, and nobody's second set of tries is refused before everybody's
    first has been, so that how the threads happen to run decides nothing."""

    def __init__(self, room_after: int | None = None, *, callers: int = 1):
        super().__init__()
        self.room_after = room_after
        self.callers = callers
        self.refused = self.being_asked = self.most_at_once_late = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        user = json.loads(request.content)["messages"][-1]["content"]
        question = user != "ping"
        with self.lock:
            self.asked.append(user)
            again = question and self.asked.count(user) > 3
            full = question and (self.room_after is None or self.refused < self.room_after)
            self.refused += full
            self.being_asked += question
            if full and self.refused > 3 * 2 * self.callers:  # both sets of tries of each
                self.most_at_once_late = max(self.most_at_once_late, self.being_asked)
        late = time.monotonic() + 5
        while again and self.refused < 3 * self.callers and time.monotonic() < late:
            time_passes(0.001)
        time_passes(0.02 if again and self.callers > 1 else 0.002)
        with self.lock:
            self.being_asked -= question
        if full:
            return httpx.Response(429, text="[prefill_cap_refused] the cell is at capacity")
        return httpx.Response(200, json=_OK)


def test_a_provider_that_answers_a_word_and_no_question_is_waited_for(patient, caplog):
    """A word is short and a page is not: a server short of room can take the one and
    refuse the other. None of the queue is lost to it, the waiting call's own question is
    what goes out meanwhile, one at a time, and the answer that ends the wait is used."""
    from tracker.parallel import map_ordered

    provider = Overfull(room_after=50, callers=6)
    with _served(provider):
        got = dict(map_ordered(range(20), lambda n: _ask(patient, f"q{n}"), limit=6))
        assert got == dict.fromkeys(range(20), "{}"), "none lost"
        assert len(provider.questions) == 50 + 20, "nothing answered was asked for again"
        assert provider.most_at_once_late == 1
        assert caplog.text.count("answers a word and none of its questions, calls wait") == 1
        # And it is over then: for the next call that fails, a word is proof again.
        provider.asked.clear()
        provider.room_after = provider.refused + 3
        assert _ask(patient, "later") == "{}"
    assert provider.asked == [*["later"] * 3, "ping", "later"]


def test_a_queue_is_not_put_through_a_provider_that_answers_only_words(patient, monkeypatch):
    """Six tries a call, three minutes each when it is silent: 900 pages would take 45
    hours over it, past the night's end. Six calls in a row have always been enough."""
    monkeypatch.setattr(llm, "OUTAGE_PATIENCE_S", 0.3)
    monkeypatch.setattr(llm, "OUTAGE_GAPS_S", (0.05,))
    provider = Overfull()
    with _served(provider):
        for n in range(30):
            with pytest.raises(llm.LLMError):
                _ask(patient, f"q{n}")
    # Three calls of two sets of three, then the third call's own question at the gaps.
    assert len(set(provider.questions)) == 3 and len(provider.questions) < 3 * 6 + 10


def test_a_word_is_proof_enough_after_an_outage(patient):
    """It had gone unanswered too, so what failed was the provider and not the questions,
    and a question that is itself at fault cannot hold up the rest."""
    outage = llm._Outage()
    outage.failures = 3 * llm.OUTAGE_FAILURES
    words = iter([False, False, True])

    def question() -> bool:
        raise AssertionError("asked a question of a provider that had only been gone")

    assert outage.failed("gone", (lambda: next(words), question)) == "back"
    assert outage.failures == 0


def test_a_call_that_was_only_unlucky_is_not_lost(patient):
    """Three failures in a row while the provider was answering everybody else: up to four
    a night, each a page or an agent's row."""
    with respx.mock:
        dropped = httpx.RemoteProtocolError("Server disconnected")
        ok = httpx.Response(200, json=_OK)
        route = respx.post(ENDPOINT).mock(side_effect=[dropped] * 3 + [ok, ok])
        assert _ask(patient) == "{}"
    assert route.call_count == 5


def test_a_refused_key_is_an_answer_not_an_outage(patient):
    """Waiting mends a provider that is down, not a key it no longer takes."""

    def answers(request: httpx.Request) -> httpx.Response:
        user = json.loads(request.content)["messages"][-1]["content"]
        return httpx.Response(401 if user == "ping" else 503)

    with respx.mock:
        route = respx.post(ENDPOINT).mock(side_effect=answers)
        with pytest.raises(llm.LLMError, match="HTTP 503"):
            _ask(patient)
    assert route.call_count == 2 * (3 + 1) and llm._OUTAGE.waited == 0


def test_ctrl_c_ends_a_wait_on_every_thread(patient):
    """The signal reaches the main thread, which then waits for its workers before the
    command ends; one of them may be sitting out an outage, or about to."""
    import signal

    from tracker.cli._shared import _use_llm
    from tracker.parallel import map_ordered

    provider = Provider(httpx.Response(503))
    waiting = threading.Event()
    provider.on_word = waiting.set
    # A suite started in the background by a shell without job control ignores it.
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    began = time.monotonic()
    try:
        _use_llm(None)
        with _served(provider), pytest.raises(KeyboardInterrupt):
            for n, _ in map_ordered(
                range(4), lambda n: _ask(patient, f"q{n}") if n else waiting.wait(5), limit=4
            ):
                assert n == 0
                signal.raise_signal(signal.SIGINT)
    finally:
        signal.signal(signal.SIGINT, before)
    assert time.monotonic() - began < 8, "of the twenty seconds this command would wait"
    assert not llm._PATIENT.is_set(), "and nothing begun since waits either"


# --- the database is free meanwhile ------------------------------------------------------------


def _another_writer_can_write(db_path) -> bool:
    """What a console sign-in needs: the write lock, now, with no patience."""
    import sqlite3

    other = sqlite3.connect(db_path, timeout=0)
    try:
        other.execute("BEGIN IMMEDIATE")
        other.execute("ROLLBACK")
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        other.close()


def _campus(n: int = 0):
    from tracker.models import Project

    return Project(
        dedup_key=f"k{n}", name=f"C{n}", company="Co", city="Waco", state="TX", phase="announced"
    )


def test_a_pass_that_waits_leaves_the_database_to_others(patient, session, db_path):
    """Six questions, the provider gone after the first answer is saved: while the pass
    waits another process can write, and in the end every answer is saved."""
    from tracker import judged

    rows = [_campus(n) for n in range(6)]
    session.add_all(rows)
    session.commit()
    provider = Provider()
    free: list[bool] = []
    provider.on_word = lambda: free.append(_another_writer_can_write(db_path))

    def apply(project, _asked, _answer) -> judged.Done:
        project.notes = "answered"
        session.flush()
        if project is rows[0]:
            provider.trouble, provider.back_after = httpx.Response(503), 4
        return judged.Done(project.name)

    with _served(provider):
        got = judged.run(
            session,
            rows,
            kind="test",
            subject=lambda p: str(p.id),
            fingerprint=lambda p: "",
            projects=lambda p: [p.id],
            prepare=lambda p: p.name,
            ask=lambda name, _db: _ask(patient, name),
            apply=apply,
            workers=2,
        )
    assert sorted(got.results) == [f"C{n}" for n in range(6)] and not got.failed
    assert free and all(free), "another writer was locked out while the pass waited"


def test_a_run_holding_the_database_does_not_wait(patient, session, monkeypatch, caplog):
    """A dry run keeps its writes open to the end. It fails its call, as it always did,
    rather than lock everyone else out for as long as the provider is gone."""
    monkeypatch.setattr(llm, "_HELD_S", 0.2)
    session.add(_campus())
    session.flush()
    provider = Provider(httpx.Response(503))
    began = time.monotonic()
    with _served(provider), pytest.raises(llm.LLMError, match="HTTP 503"):
        _ask(patient)
    assert time.monotonic() - began < 5
    assert provider.words == 0, "nothing asked while the lock was held"
    assert "this run is holding the database" in caplog.text


def test_the_process_knows_when_it_holds_the_write_lock(session):
    from tracker import db

    session.commit()
    assert not db.writing()
    session.add(_campus())
    session.flush()
    seen: list[bool] = []
    other = threading.Thread(target=lambda: seen.append(db.writing()))
    other.start()
    other.join()
    assert seen == [True], "asked from the thread that waits, not the one that writes"
    session.rollback()
    assert not db.writing()


# --- those who cannot wait -------------------------------------------------------------------------


def test_the_connection_test_reports_an_outage_instead_of_waiting_for_it(patient):
    provider = Provider(httpx.Response(503))
    with _served(provider), pytest.raises(llm.LLMError, match="HTTP 503"):
        llm.DeepSeekExtractor(patient).check()
    assert provider.asked == ["ping"] * 3


def test_only_commands_wait():
    """The console has a reader at the other end of every call, and the night's own
    process a director with minutes of its own."""
    from tracker.cli._shared import _use_llm
    from tracker.config import package_root

    _use_llm(None)
    assert llm._PATIENT.is_set()
    arms = {
        path.relative_to(package_root()).as_posix()
        for path in package_root().rglob("*.py")
        if "arm_patience()" in path.read_text(encoding="utf-8")
    }
    assert arms == {"cli/_shared.py", "llm.py"}


def test_a_reader_is_told_a_gateways_refusal_will_pass():
    """The panel said the provider "refused the request (HTTP 521)", which is what it says
    of a request nothing will mend."""
    from tracker.overview import reader_reason

    for status, text in ((521, GATEWAY), (404, MODEL_GONE)):
        told = reader_reason(llm.LLMError(f"OpenKodo returned HTTP {status}: {text}"))
        assert "not answering right now" in told and str(status) in told
    assert "refused the request" in reader_reason(
        llm.LLMError("OpenKodo returned HTTP 404: Not Found")
    )
