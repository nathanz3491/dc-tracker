"""The reserve: OpenCode Go, used when DeepSeek cannot pay.

An empty balance used to end a night where it happened — every later call failed
the same way, and a loop that had spent half its budget stopped with half its work
undone. The properties, in the order a mistake would cost (the first group under the
old `reserve_when=empty` rule, which conftest sets; then the default since
2026-10-19, every call to the reserve, and the balance check at the end):

* nothing goes to the reserve until DeepSeek answers 402 — no other error moves it;
* with no reserve configured, a 402 fails as before, and says what to do;
* the two never bounce: a 402 from the reserve itself is an error, not a switch back;
* once switched, the process stays switched, so it does not pay a refusal per call;
* the request is DeepSeek's own, with only the address, key and model name changed --
  and, with reasoning switched off, the plans' own word for it added.
"""

from __future__ import annotations

import json

import pytest
import respx

DEEPSEEK = "https://api.deepseek.com/chat/completions"
RESERVE = "https://opencode.ai/zen/go/v1/chat/completions"

EMPTY = {"error": {"message": "Insufficient Balance", "type": "unknown_error"}}


def _reply(model: str, text: str = "{}") -> dict:
    return {
        "model": model,
        "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2, "prompt_cache_hit_tokens": 4},
    }


@pytest.fixture
def settings(monkeypatch, tmp_path):
    from tracker.config import get_settings

    monkeypatch.setenv("TRACKER_DEEPSEEK_API_KEY", "deepseek-test-key")
    monkeypatch.setenv("TRACKER_OPENCODE_GO_API_KEY", "reserve-test-key")
    monkeypatch.setenv("TRACKER_SPEND_LEDGER", str(tmp_path / "spend.tsv"))
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


@pytest.fixture
def no_reserve(monkeypatch):
    from tracker.config import get_settings

    monkeypatch.setenv("TRACKER_DEEPSEEK_API_KEY", "deepseek-test-key")
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


def test_an_empty_balance_moves_the_same_request_to_the_reserve(settings):
    from tracker import llm

    with respx.mock:
        first = respx.post(DEEPSEEK).respond(402, json=EMPTY)
        reserve = respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash", "ok"))
        extractor = llm.DeepSeekExtractor(settings, effort="high")
        reply = extractor.complete(system="s", user="u")

    assert reply.text == "ok" and first.call_count == 1 and reserve.call_count == 1
    sent = json.loads(reserve.calls[0].request.content)
    asked = json.loads(first.calls[0].request.content)
    assert sent["model"] == "deepseek-v4.1-flash"
    assert {k: v for k, v in sent.items() if k != "model"} == {
        k: v for k, v in asked.items() if k != "model"
    }, "only the model's name changes; the thinking settings travel with it"
    assert reserve.calls[0].request.headers["Authorization"] == "Bearer reserve-test-key"
    assert extractor.provider == "opencode-go (reserve)"


def test_reasoning_switched_off_is_said_both_ways_to_the_reserve_only(settings):
    """Some of a plan's servers have ignored DeepSeek's switch; both plans document
    `reasoning_effort: none` beside it. DeepSeek's own API is sent what it documents."""
    from tracker import llm

    with respx.mock:
        first = respx.post(DEEPSEEK).respond(402, json=EMPTY)
        reserve = respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash"))
        llm.DeepSeekExtractor(settings).complete(system="s", user="u")
        llm.DeepSeekExtractor(settings, effort="high").complete(system="s", user="u")
    quiet, thinking = (json.loads(call.request.content) for call in reserve.calls)
    assert quiet["thinking"] == {"type": "disabled"} and quiet["reasoning_effort"] == "none"
    assert thinking["reasoning_effort"] == "high"
    assert "reasoning_effort" not in json.loads(first.calls[0].request.content)


@pytest.mark.parametrize(
    ("message", "tokens", "said"),
    [
        ({"content": "{}"}, 2, "off"),
        ({"content": "{}", "reasoning_content": "Let me see"}, 40, "ignored"),
        ({"content": "<think>\nLet me see"}, 40, "ignored"),
        ({"content": "{}"}, 3_000, "ignored"),
        ({"content": "x" * 6_000}, 1_500, "off"),
    ],
    ids=["none", "returned", "in the text", "billed, not returned", "a long answer"],
)
def test_the_ledger_says_whether_reasoning_stayed_off(settings, caplog, message, tokens, said):
    from tracker import llm

    llm._IGNORED_SWITCH.clear()
    body = {**_reply("deepseek-v4.1-flash"), "usage": {"completion_tokens": tokens}}
    body["choices"] = [{"message": message, "finish_reason": "stop"}]
    with respx.mock:
        respx.post(DEEPSEEK).respond(402, json=EMPTY)
        respx.post(RESERVE).respond(200, json=body)
        llm.DeepSeekExtractor(settings)._post(
            {"model": "m", "messages": [], "thinking": {"type": "disabled"}}
        )
        llm.DeepSeekExtractor(settings)._post(
            {"model": "m", "messages": [], "thinking": {"type": "enabled"}}
        )
    off, on = settings.spend_ledger.read_text(encoding="utf-8").splitlines()
    assert off.split("\t")[9] == said
    assert len(on.split("\t")) == 9, "a call that asked for reasoning says nothing"
    warned = [r for r in caplog.records if "asked for without reasoning" in r.getMessage()]
    assert len(warned) == (said == "ignored")
    llm._IGNORED_SWITCH.clear()


def test_the_reserve_is_told_the_session_and_who_is_asking(settings):
    """Go refuses a request without `x-opencode-session` (HTTP 400, MissingSessionID)."""
    from tracker import __version__, llm

    with respx.mock:
        first = respx.post(DEEPSEEK).respond(402, json=EMPTY)
        reserve = respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash"))
        llm.DeepSeekExtractor(settings).complete(system="s", user="u")
        llm.DeepSeekExtractor(settings).complete(system="s", user="u")
    one, two = (call.request.headers for call in reserve.calls)
    assert one["x-opencode-session"] and one["x-opencode-session"] == two["x-opencode-session"]
    assert one["User-Agent"] == f"dc-tracker/{__version__}"
    assert "x-opencode-session" not in first.calls[0].request.headers, "DeepSeek is not told"


def test_the_ledger_names_the_reserve_model(settings):
    from tracker import llm

    with respx.mock:
        respx.post(DEEPSEEK).respond(402, json=EMPTY)
        respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash"))
        llm.DeepSeekExtractor(settings).complete(system="s", user="u")
    (line,) = settings.spend_ledger.read_text(encoding="utf-8").splitlines()
    assert line.split("\t")[3] == "deepseek-v4.1-flash"


def test_once_switched_the_process_does_not_ask_deepseek_again(settings):
    from tracker import llm

    with respx.mock:
        first = respx.post(DEEPSEEK).respond(402, json=EMPTY)
        respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash"))
        llm.DeepSeekExtractor(settings).complete(system="s", user="u")
        # A second extractor, as another phase of the same command would build.
        llm.DeepSeekExtractor(settings).complete(system="s", user="u")
    assert first.call_count == 1


def test_without_a_reserve_an_empty_balance_fails_and_says_what_to_do(no_reserve):
    from tracker import llm

    with respx.mock:
        respx.post(DEEPSEEK).respond(402, json=EMPTY)
        with pytest.raises(llm.LLMError, match="TRACKER_OPENCODE_GO_API_KEY"):
            llm.DeepSeekExtractor(no_reserve).complete(system="s", user="u")
    assert not llm._ON_RESERVE.is_set()


def test_an_empty_reserve_is_an_error_not_a_switch_back(settings):
    from tracker import llm

    with respx.mock:
        first = respx.post(DEEPSEEK).respond(402, json=EMPTY)
        reserve = respx.post(RESERVE).respond(402, json=EMPTY)
        with pytest.raises(llm.LLMError, match="balance is empty"):
            llm.DeepSeekExtractor(settings).complete(system="s", user="u")
    assert first.call_count == 1 and reserve.call_count == 1


@pytest.mark.parametrize("status", [400, 429, 500])
def test_no_other_error_touches_the_reserve(settings, monkeypatch, status):
    from tracker import llm

    monkeypatch.setattr(llm.time, "sleep", lambda _s: None)
    with respx.mock:
        respx.post(DEEPSEEK).respond(status, json={"error": {"message": "no"}})
        reserve = respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash"))
        with pytest.raises(llm.LLMError, match=f"DeepSeek returned HTTP {status}"):
            llm.DeepSeekExtractor(settings).complete(system="s", user="u")
    assert reserve.call_count == 0 and not llm._ON_RESERVE.is_set()


def test_a_rejected_reserve_key_names_the_reserve(settings):
    from tracker import llm

    with respx.mock:
        respx.post(DEEPSEEK).respond(402, json=EMPTY)
        respx.post(RESERVE).respond(401, json={"error": "bad key"})
        with pytest.raises(llm.LLMUnavailable, match="OpenCode Go rejected"):
            llm.DeepSeekExtractor(settings).complete(system="s", user="u")


def test_the_tool_loop_moves_too(settings):
    """`converse` is the agent's path, and the heaviest spender at night."""
    from tracker import llm

    with respx.mock:
        respx.post(DEEPSEEK).respond(402, json=EMPTY)
        reserve = respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash", "done"))
        reply = llm.DeepSeekExtractor(settings, effort="high").converse(
            system="s", messages=[{"role": "user", "content": "u"}], tools=[]
        )
    assert reply.text == "done" and reserve.call_count == 1


def test_a_stream_moves_before_anything_is_shown(settings):
    from tracker import llm

    body = (
        'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"lo"}}]}\n\n'
        "data: [DONE]\n\n"
    )
    with respx.mock:
        respx.post(DEEPSEEK).respond(402, json=EMPTY)
        respx.post(RESERVE).respond(200, text=body, headers={"Content-Type": "text/event-stream"})
        text = "".join(llm.DeepSeekExtractor(settings).stream(system="s", user="u"))
    assert text == "Hello"


# --- starting on the reserve, rather than failing onto it ----------------------------

BALANCE = "https://api.deepseek.com/user/balance"


def _balance(amount: str, *, available: bool = True) -> dict:
    return {
        "is_available": available,
        "balance_infos": [{"currency": "CNY", "total_balance": amount}],
    }


@pytest.fixture
def low_balance_rule(settings, monkeypatch):
    from tracker.config import get_settings

    monkeypatch.setenv("TRACKER_RESERVE_WHEN", "low_balance")
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


def test_a_balance_too_low_to_pay_starts_the_run_on_the_reserve(low_balance_rule):
    """Every command of a night used to open with a refused request. One free
    question to the balance endpoint, once a process, and DeepSeek is never asked."""
    from tracker import llm

    with respx.mock:
        balance = respx.get(BALANCE).respond(200, json=_balance("0.73"))
        deepseek = respx.post(DEEPSEEK).respond(200, json=_reply("deepseek-flash"))
        reserve = respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash", "ok"))
        extractor = llm.DeepSeekExtractor(low_balance_rule)
        extractor.complete(system="s", user="u")
        extractor.complete(system="s", user="u")
    assert balance.call_count == 1, "asked once a process, not once a call"
    assert deepseek.call_count == 0 and reserve.call_count == 2
    assert extractor.provider == "opencode-go (reserve)"


def test_a_balance_that_can_pay_stays_on_deepseek(low_balance_rule):
    from tracker import llm

    with respx.mock:
        respx.get(BALANCE).respond(200, json=_balance("25.00"))
        deepseek = respx.post(DEEPSEEK).respond(200, json=_reply("deepseek-flash"))
        reserve = respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash"))
        llm.DeepSeekExtractor(low_balance_rule).complete(system="s", user="u")
    assert deepseek.call_count == 1 and reserve.call_count == 0


def test_an_unreadable_balance_changes_nothing_and_a_402_still_moves(low_balance_rule):
    from tracker import llm

    with respx.mock:
        respx.get(BALANCE).respond(500, text="down")
        deepseek = respx.post(DEEPSEEK).respond(402, json=EMPTY)
        reserve = respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash", "ok"))
        reply = llm.DeepSeekExtractor(low_balance_rule).complete(system="s", user="u")
    assert reply.text == "ok" and deepseek.call_count == 1 and reserve.call_count == 1


def test_always_sends_every_call_to_the_reserve_without_asking(settings, monkeypatch):
    from tracker import llm
    from tracker.config import get_settings

    monkeypatch.setenv("TRACKER_RESERVE_WHEN", "always")
    get_settings.cache_clear()
    with respx.mock:
        reserve = respx.post(RESERVE).respond(200, json=_reply("deepseek-v4.1-flash"))
        llm.DeepSeekExtractor(get_settings()).complete(system="s", user="u")
    assert reserve.call_count == 1, "no balance request and no DeepSeek request were mocked"


def test_every_model_call_goes_to_opencode_go_by_default():
    """Since 2026-10-19 DeepSeek's own balance pays for its Fetch tool only."""
    from tracker.config import Settings

    # The field's own default: conftest sets the old rule in the environment.
    assert Settings.model_fields["reserve_when"].default == "always"


def test_with_no_go_key_a_model_call_refuses_rather_than_spend_deepseeks_balance():
    from tracker import llm
    from tracker.config import Settings

    settings = Settings(_env_file=None, deepseek_api_key="k", reserve_when="always")
    extractor = llm.DeepSeekExtractor(settings)
    with respx.mock(assert_all_called=False) as router:
        route = router.post(url__regex=r".*").respond(200, json={})
        with pytest.raises(llm.LLMUnavailable, match="TRACKER_OPENCODE_GO_API_KEY"):
            extractor._route({"model": "deepseek-v4-flash"})
        assert route.call_count == 0


def test_a_go_key_alone_is_enough_for_model_calls():
    from tracker import llm
    from tracker.config import Settings

    settings = Settings(_env_file=None, opencode_go_api_key="g", reserve_when="always")
    url, headers, body = llm.DeepSeekExtractor(settings)._route({"model": "deepseek-v4-flash"})
    assert url == RESERVE
    assert headers["Authorization"] == "Bearer g"
    assert body["model"] == settings.opencode_go_model


def test_a_run_on_the_reserve_is_held_at_peak_too(low_balance_rule):
    """OpenCode Go doubles in DeepSeek's peak hours as well, so the reserve is no way
    round the guard."""
    import datetime as dt

    from tracker import llm, spend

    llm.arm_peak_guard()
    try:
        peak = dt.datetime(2026, 9, 30, 15, 0, tzinfo=spend.BEIJING)
        settings = low_balance_rule.model_copy(update={"peak_guard": "refuse"})
        with pytest.raises(llm.PeakHours, match="OpenCode Go"):
            llm.check_peak(settings.model_copy(update={"reserve_when": "always"}), now=peak)
    finally:
        llm._PEAK_GUARD.clear()


# --- a stream the provider refuses before it starts ------------------------------------

UNAVAILABLE = {
    "error": {
        "type": "server_error",
        "message": "Upstream request failed: Endpoint is unavailable.",
    }
}
STREAMED = (
    'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
    'data: {"choices":[{"delta":{"content":"lo"}}]}\n\n'
    "data: [DONE]\n\n"
)


def test_a_stream_refused_before_its_first_token_is_asked_again(settings, monkeypatch):
    """2026-10-21: OpenCode Go answered 503 for minutes and a retry two seconds later
    went through, but the briefing's stream retried nothing and failed three times."""
    from tracker import llm

    monkeypatch.setattr(llm.time, "sleep", lambda _s: None)
    with respx.mock:
        route = respx.post(DEEPSEEK).mock(
            side_effect=[
                respx.MockResponse(503, json=UNAVAILABLE),
                respx.MockResponse(
                    200, text=STREAMED, headers={"Content-Type": "text/event-stream"}
                ),
            ]
        )
        text = "".join(llm.DeepSeekExtractor(settings).stream(system="s", user="u"))
    assert text == "Hello" and route.call_count == 2


def test_a_stream_still_refused_after_three_tries_says_who_refused(settings, monkeypatch):
    from tracker import llm

    monkeypatch.setattr(llm.time, "sleep", lambda _s: None)
    with respx.mock:
        route = respx.post(DEEPSEEK).respond(503, json=UNAVAILABLE)
        with pytest.raises(llm.LLMError, match="returned HTTP 503"):
            "".join(llm.DeepSeekExtractor(settings).stream(system="s", user="u"))
    assert route.call_count == 3


def test_a_stream_refused_for_good_is_not_asked_again(settings, monkeypatch):
    from tracker import llm

    monkeypatch.setattr(llm.time, "sleep", lambda _s: None)
    with respx.mock:
        route = respx.post(DEEPSEEK).respond(400, json={"error": {"message": "bad request"}})
        with pytest.raises(llm.LLMError, match="returned HTTP 400"):
            "".join(llm.DeepSeekExtractor(settings).stream(system="s", user="u"))
    assert route.call_count == 1


# --- the subscription: OpenCode Go or OpenKodo -------------------------------------


def test_openkodo_gets_the_same_request_at_its_own_address_key_and_model():
    """2026-12-15: OpenKodo names the DeepSeek build in its model id, and has no use
    for OpenCode's session header."""
    from tracker import llm
    from tracker.config import Settings

    settings = Settings(
        _env_file=None,
        opencode_go_api_key="g",
        openkodo_api_key="ok_test",
        plan_provider="openkodo",
        reserve_when="always",
    )
    url, headers, body = llm.DeepSeekExtractor(settings)._route(
        {"model": "deepseek-flash", "thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    )
    assert url == "https://api.openkodo.ai/v1/chat/completions"
    assert headers["Authorization"] == "Bearer ok_test"
    assert "x-opencode-session" not in headers
    assert body["model"] == "deepseek-v4.1-flash-1214"
    assert body["reasoning_effort"] == "high", "the request is otherwise untouched"


def test_openkodo_without_its_key_refuses_and_names_the_line_to_set():
    from tracker import llm
    from tracker.config import Settings

    settings = Settings(
        _env_file=None,
        deepseek_api_key="k",
        opencode_go_api_key="g",
        plan_provider="openkodo",
        reserve_when="always",
    )
    with pytest.raises(llm.LLMUnavailable, match="TRACKER_OPENKODO_API_KEY"):
        llm.DeepSeekExtractor(settings)._route({"model": "deepseek-flash"})


def test_an_openkodo_refusal_is_named_for_openkodo(monkeypatch):
    from tracker import llm
    from tracker.config import get_settings

    monkeypatch.setenv("TRACKER_OPENKODO_API_KEY", "ok_test")
    monkeypatch.setenv("TRACKER_PLAN_PROVIDER", "openkodo")
    monkeypatch.setenv("TRACKER_RESERVE_WHEN", "always")
    get_settings.cache_clear()
    try:
        with respx.mock:
            respx.post("https://api.openkodo.ai/v1/chat/completions").respond(401, json={})
            with pytest.raises(llm.LLMUnavailable, match="OpenKodo rejected"):
                llm.DeepSeekExtractor(get_settings()).complete(system="s", user="u")
    finally:
        get_settings.cache_clear()
