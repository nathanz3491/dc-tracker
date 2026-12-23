"""The agent loop: what it runs, what it refuses to die on, and how it stops.

No network and no API key anywhere here. `_ToolModel` plays the provider by
handing back a scripted list of turns, which is the only way to assert that a
tool result actually reaches the model's next request — the property the whole
loop rests on and the one a live call cannot demonstrate.
"""

from __future__ import annotations

import copy
import itertools
import json

import pytest

from tracker import agent
from tracker.llm import LLMError, LLMReply, ToolCall


class _ToolModel:
    """A provider that replays scripted turns and records what it was sent."""

    def __init__(self, *turns: LLMReply):
        self.turns = list(turns)
        self.seen: list[list[dict]] = []
        self.tools_offered: list[list[dict]] | None = None

    def converse(self, *, system, messages, tools=None, max_tokens=None):
        self.seen.append([dict(m) for m in messages])
        self.tools_offered = tools
        if not self.turns:
            return LLMReply(text="nothing further")
        return self.turns.pop(0)


def _call(name: str, **arguments) -> ToolCall:
    import json as _json

    return ToolCall(
        id=f"c{abs(hash(name)) % 1000}",
        name=name,
        arguments=arguments,
        raw_arguments=_json.dumps(arguments),
    )


def _answer_tool() -> agent.Tool:
    return agent.Tool(
        name="decide",
        description="state the conclusion",
        parameters={"type": "object", "properties": {"verdict": {"type": "string"}}},
        terminal=True,
    )


def test_a_terminal_tool_ends_the_run_and_its_arguments_are_the_answer():
    """The whole contract in one test: what the model asked for IS what it decided.

    A terminal tool is never executed, so it needs no `run`. If the loop tried to
    call one it would raise here rather than return.
    """
    model = _ToolModel(LLMReply(text="", tool_calls=(_call("decide", verdict="same"),)))

    result = agent.run("settle it", tools=[_answer_tool()], extractor=model, system="s")

    assert result.outcome == "answered"
    assert result.answer == {"verdict": "same"}
    assert result.tool_name == "decide"


def test_a_tool_result_reaches_the_models_next_turn():
    """The property the loop exists for. Without it the model reads nothing back."""
    looked = agent.Tool(
        name="look",
        description="look something up",
        parameters={"type": "object", "properties": {"q": {"type": "string"}}},
        run=lambda q: f"the answer to {q} is 42",
    )
    model = _ToolModel(
        LLMReply(text="", tool_calls=(_call("look", q="width"),)),
        LLMReply(text="", tool_calls=(_call("decide", verdict="done"),)),
    )

    result = agent.run("go", tools=[looked, _answer_tool()], extractor=model, system="s")

    assert result.answered
    second_request = model.seen[1]
    tool_turns = [m for m in second_request if m.get("role") == "tool"]
    assert tool_turns and "the answer to width is 42" in tool_turns[0]["content"]
    # The assistant's own request has to be echoed back or the provider rejects a
    # `tool` message as answering something it never asked.
    assert any(m.get("role") == "assistant" and m.get("tool_calls") for m in second_request)


def test_a_tool_that_raises_is_reported_to_the_model_not_raised_at_the_caller():
    """A 404 mid-run should cost one step, not the whole run.

    This is the difference between an agent that recovers and a command that dies
    on the third row of a two-hundred-row sweep.
    """

    def boom(**_):
        raise RuntimeError("upstream said no")

    exploding = agent.Tool(
        name="fetch",
        description="fetch",
        parameters={"type": "object", "properties": {"url": {"type": "string"}}},
        run=boom,
    )
    model = _ToolModel(
        LLMReply(text="", tool_calls=(_call("fetch", url="http://x"),)),
        LLMReply(text="", tool_calls=(_call("decide", verdict="anyway"),)),
    )

    result = agent.run("go", tools=[exploding, _answer_tool()], extractor=model, system="s")

    assert result.answered
    assert result.steps[0].failed
    assert "upstream said no" in result.steps[0].result


def test_an_unknown_tool_name_is_answered_with_the_list_of_real_ones():
    model = _ToolModel(
        LLMReply(text="", tool_calls=(_call("teleport"),)),
        LLMReply(text="", tool_calls=(_call("decide", verdict="ok"),)),
    )

    result = agent.run("go", tools=[_answer_tool()], extractor=model, system="s")

    assert result.answered
    assert "no such tool: teleport" in result.steps[0].result
    assert "decide" in result.steps[0].result


def test_unparseable_arguments_are_handed_back_for_the_model_to_correct():
    """A malformed call is a recoverable event, not a failed run."""
    looked = agent.Tool(
        name="look",
        description="look",
        parameters={"type": "object", "properties": {}},
        run=lambda: "fine",
    )
    bad = ToolCall(id="c2", name="look", arguments={}, raw_arguments="{not json", parse_failed=True)
    model = _ToolModel(
        LLMReply(text="", tool_calls=(bad,)),
        LLMReply(text="", tool_calls=(_call("decide", verdict="ok"),)),
    )

    result = agent.run("go", tools=[looked, _answer_tool()], extractor=model, system="s")

    assert result.answered
    assert "not a JSON object" in result.steps[0].result


def test_a_no_argument_tool_still_runs():
    """The bug this pins: `{}` is what a failed parse falls back to *and* what a
    correct call to a no-argument tool looks like. Reading emptiness as failure
    broke every such tool."""
    looked = agent.Tool(
        name="look",
        description="look",
        parameters={"type": "object", "properties": {}},
        run=lambda: "it ran",
    )
    model = _ToolModel(
        LLMReply(text="", tool_calls=(_call("look"),)),
        LLMReply(text="", tool_calls=(_call("decide", verdict="ok"),)),
    )

    result = agent.run("go", tools=[looked, _answer_tool()], extractor=model, system="s")

    assert result.steps[0].result == "it ran"
    assert not result.steps[0].failed


def test_a_run_that_never_decides_is_exhausted_rather_than_looping_forever():
    forever = agent.Tool(
        name="look",
        description="look",
        parameters={"type": "object", "properties": {}},
        run=lambda: "still nothing",
    )
    model = _ToolModel(*[LLMReply(text="", tool_calls=(_call("look"),)) for _ in range(10)])

    result = agent.run(
        "go", tools=[forever, _answer_tool()], extractor=model, system="s", max_steps=3
    )

    assert result.outcome == "exhausted"
    assert len(result.steps) == 3
    assert "3 steps" in result.note


def test_prose_with_no_tool_call_stops_and_keeps_what_it_said():
    """The most useful thing a run that decided nothing produces is its reason."""
    model = _ToolModel(LLMReply(text="The sources contradict each other and I cannot tell."))

    result = agent.run("go", tools=[_answer_tool()], extractor=model, system="s")

    assert result.outcome == "stopped"
    assert "cannot tell" in result.note


def test_a_provider_without_tool_support_fails_loudly_rather_than_silently():
    """Dropping the tools and answering anyway would look like a cautious model."""

    class OldProvider:
        def complete(self, *, system, user, max_tokens=None):
            return LLMReply(text="{}")

    result = agent.run("go", tools=[_answer_tool()], extractor=OldProvider(), system="s")

    assert result.outcome == "error"
    assert "cannot use tools" in result.note


def test_a_provider_error_ends_the_run_with_its_message():
    class Failing:
        def converse(self, **_kwargs):
            raise LLMError("429 from upstream")

    result = agent.run("go", tools=[_answer_tool()], extractor=Failing(), system="s")

    assert result.outcome == "error"
    assert "429" in result.note


def test_an_oversized_tool_result_is_clipped_so_one_article_cannot_eat_the_context():
    """Cached articles run to 24,000 characters; six of them would be the whole run."""
    huge = agent.Tool(
        name="look",
        description="look",
        parameters={"type": "object", "properties": {}},
        run=lambda: "x" * (agent.MAX_RESULT_CHARS + 5000),
    )
    model = _ToolModel(
        LLMReply(text="", tool_calls=(_call("look"),)),
        LLMReply(text="", tool_calls=(_call("decide", verdict="ok"),)),
    )

    result = agent.run("go", tools=[huge, _answer_tool()], extractor=model, system="s")

    assert len(result.steps[0].result) < agent.MAX_RESULT_CHARS + 200
    assert "truncated" in result.steps[0].result


class _BudgetModel:
    """Records the budget of every turn and can be told to truncate the first."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.budgets: list[int] = []

    def converse(self, *, system, messages, tools=None, max_tokens=None):
        self.budgets.append(max_tokens)
        return self.turns.pop(0) if self.turns else LLMReply(text="done")


def test_a_truncated_turn_is_retried_once_at_the_bigger_budget():
    """Truncation is the one failure worth paying twice for: the model had the
    answer and ran out of room saying it, so a retry at the same budget would
    stop in the same place."""
    model = _BudgetModel(
        LLMReply(text="I was mid-sente", finish_reason="length"),
        LLMReply(text="", tool_calls=(_call("decide", verdict="same"),)),
    )

    result = agent.run("go", tools=[_answer_tool()], extractor=model, system="s")

    assert result.answered
    assert model.budgets == [agent.MAX_TOKENS, agent.MAX_TOKENS_ESCALATED]
    assert result.escalations == 1


def test_the_bigger_budget_is_not_carried_into_the_next_step():
    """One long deliberation must not raise the price of every step behind it."""
    model = _BudgetModel(
        LLMReply(text="cut off", finish_reason="length"),
        LLMReply(text="", tool_calls=(_call("look"),)),
        LLMReply(text="", tool_calls=(_call("decide", verdict="ok"),)),
    )
    looked = agent.Tool(
        name="look",
        description="look",
        parameters={"type": "object", "properties": {}},
        run=lambda: "fine",
    )

    agent.run("go", tools=[looked, _answer_tool()], extractor=model, system="s")

    assert model.budgets == [
        agent.MAX_TOKENS,
        agent.MAX_TOKENS_ESCALATED,
        agent.MAX_TOKENS,
    ]


def test_a_truncated_reply_that_still_carried_a_tool_call_is_not_retried():
    """It is usable as it stands; paying twice for it would be waste."""
    model = _BudgetModel(
        LLMReply(text="", finish_reason="length", tool_calls=(_call("decide", verdict="ok"),)),
    )

    result = agent.run("go", tools=[_answer_tool()], extractor=model, system="s")

    assert result.answered
    assert result.escalations == 0
    assert model.budgets == [agent.MAX_TOKENS]


def test_the_default_budgets_are_the_ones_that_were_asked_for():
    assert agent.MAX_TOKENS == 20_000
    assert agent.MAX_TOKENS_ESCALATED == 50_000


def test_the_tools_are_offered_to_the_provider_as_schemas():
    model = _ToolModel(LLMReply(text="", tool_calls=(_call("decide", verdict="x"),)))

    agent.run("go", tools=[_answer_tool()], extractor=model, system="s")

    assert model.tools_offered
    assert model.tools_offered[0]["function"]["name"] == "decide"


# --- the provider seam -------------------------------------------------------
#
# `converse` is what sets `parse_failed`, and the runner is what reads it. Tested
# together here so the two cannot drift into disagreeing about what an empty
# argument dict means.


def _keyed_settings(monkeypatch):
    """Settings carrying a fake key.

    The suite is keyless by design (`_fast_and_keyless_settings`), and
    `DeepSeekExtractor.__init__` refuses without one. These tests never reach the
    network — `_post` is replaced — but the constructor still has to be satisfied.
    """
    from tracker.config import get_settings

    monkeypatch.setenv("TRACKER_DEEPSEEK_API_KEY", "test-key-not-real")
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture(autouse=True)
def _reset_settings_cache():
    from tracker.config import get_settings

    yield
    get_settings.cache_clear()


def _deepseek(monkeypatch, body: dict):
    from tracker.llm import DeepSeekExtractor

    extractor = DeepSeekExtractor(_keyed_settings(monkeypatch))
    monkeypatch.setattr(extractor, "_post", lambda payload, **_: body)
    return extractor


def _reply_with(arguments: str) -> dict:
    return {
        "choices": [
            {
                "message": {
                    "content": "",
                    "tool_calls": [
                        {"id": "c1", "function": {"name": "look", "arguments": arguments}}
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }


def test_converse_marks_malformed_arguments_and_leaves_valid_ones_alone(monkeypatch):
    broken = _deepseek(monkeypatch, _reply_with("{not json"))
    call = broken.converse(system="s", messages=[], tools=[]).tool_calls[0]
    assert call.parse_failed and call.arguments == {}

    empty = _deepseek(monkeypatch, _reply_with("{}"))
    call = empty.converse(system="s", messages=[], tools=[]).tool_calls[0]
    assert not call.parse_failed and call.arguments == {}

    real = _deepseek(monkeypatch, _reply_with('{"url": "http://x"}'))
    call = real.converse(system="s", messages=[], tools=[]).tool_calls[0]
    assert not call.parse_failed and call.arguments == {"url": "http://x"}


def test_converse_sends_tools_and_never_forces_a_json_response_format(monkeypatch):
    """Forcing `response_format` alongside tools is how you get a model that
    *describes* the call it wanted to make instead of making it."""
    from tracker.llm import DeepSeekExtractor

    sent: dict = {}
    extractor = DeepSeekExtractor(_keyed_settings(monkeypatch))
    monkeypatch.setattr(extractor.settings, "deepseek_json_mode", True, raising=False)

    def capture(payload, **_):
        sent.update(payload)
        return _reply_with("{}")

    monkeypatch.setattr(extractor, "_post", capture)
    extractor.converse(
        system="s",
        messages=[{"role": "user", "content": "hi"}],
        tools=[{"type": "function", "function": {"name": "look"}}],
    )

    assert "response_format" not in sent
    assert sent["tool_choice"] == "auto"
    assert sent["messages"][0]["role"] == "system"


def test_a_tool_turns_reasoning_goes_back_with_it(monkeypatch):
    """DeepSeek's thinking mode answers HTTP 400 — "The `reasoning_content` in the
    thinking mode must be passed back" — when a tool-calling turn returns without
    it. On 2026-10-13 that cost a duplicate ruling already paid for."""
    body = _reply_with('{"q": "width"}')
    body["choices"][0]["message"]["reasoning_content"] = "first I should look"
    reply = _deepseek(monkeypatch, body).converse(system="s", messages=[], tools=[])
    assert reply.reasoning == "first I should look"

    looked = agent.Tool(
        name="look",
        description="look something up",
        parameters={"type": "object", "properties": {"q": {"type": "string"}}},
        run=lambda q: "42",
    )
    model = _ToolModel(
        LLMReply(text="", tool_calls=(_call("look", q="width"),), reasoning="first I should look"),
        LLMReply(text="", tool_calls=(_call("decide", verdict="done"),)),
    )
    agent.run("go", tools=[looked, _answer_tool()], extractor=model, system="s")

    echoed = next(m for m in model.seen[1] if m.get("role") == "assistant")
    assert echoed["reasoning_content"] == "first I should look"


def test_a_turn_without_reasoning_sends_no_empty_field():
    """A provider that never reasons is not sent a field it did not offer."""
    model = _ToolModel(
        LLMReply(text="", tool_calls=(_call("look"),)),
        LLMReply(text="", tool_calls=(_call("decide", verdict="done"),)),
    )
    looked = agent.Tool(
        name="look", description="d", parameters={"type": "object"}, run=lambda: "x"
    )
    agent.run("go", tools=[looked, _answer_tool()], extractor=model, system="s")
    echoed = next(m for m in model.seen[1] if m.get("role") == "assistant")
    assert "reasoning_content" not in echoed


# --- the evidence gate -------------------------------------------------------


_ARTICLE = (
    "Construction began in March at the Mount Pleasant site. "
    "The campus will draw 250 MW of grid power at full build, the operator said. "
    "A second phase remains unfunded."
)


def test_verbatim_accepts_a_sentence_the_article_really_contains():
    accepted, refusal = agent.verbatim(
        "The campus will draw 250 MW of grid power at full build", _ARTICLE
    )
    assert refusal == ""
    assert "250 MW" in accepted


def test_verbatim_refuses_a_paraphrase():
    """The reason the gate is here at all: an unquoted edit stores as `inferred`,
    and `capex` does not sum `inferred`."""
    accepted, refusal = agent.verbatim(
        "the site is a quarter-gigawatt facility drawing power from the regional grid", _ARTICLE
    )
    assert accepted == ""
    assert refusal


def test_a_short_exact_fragment_comes_back_as_its_whole_sentence():
    """A table cell or a dateline is real evidence, so an exact fragment is accepted —
    but what is stored is the article's sentence around it, which is what ties the
    figure to a campus and what a reader judges."""
    accepted, refusal = agent.verbatim("250 MW", _ARTICLE)
    assert refusal == ""
    assert accepted == "The campus will draw 250 MW of grid power at full build, the operator said."


def test_verbatim_refuses_a_bare_token():
    """Below `MIN_EXACT_CHARS` a match is a token that says nothing about where it sat."""
    accepted, refusal = agent.verbatim("250", _ARTICLE)
    assert accepted == ""
    assert refusal


@pytest.mark.parametrize(
    ("quote", "article", "expected"),
    [
        ("", "some text", "no quote offered"),
        ("something", "", "no article text"),
    ],
)
def test_verbatim_says_which_side_was_missing(quote, article, expected):
    accepted, refusal = agent.verbatim(quote, article)
    assert accepted == ""
    assert expected in refusal


# --- the shared toolkit ------------------------------------------------------


def test_the_toolkit_reads_a_real_row(session):
    from tracker.models import Project

    session.add(
        Project(
            name="Fairwater",
            company="Microsoft",
            city="Mount Pleasant",
            state="WI",
            dedup_key="microsoft|city:mount pleasant|WI",
        )
    )
    session.flush()

    tools = {t.name: t for t in agent.evidence_toolkit(session)}
    assert {"list_sources", "read_article", "show_project", "find_projects"} <= set(tools)

    found = tools["find_projects"].run(query="Fairwater")
    assert "Fairwater" in found and "Microsoft" in found

    row = session.scalars(__import__("sqlalchemy").select(Project)).one()
    card = tools["show_project"].run(project_id=row.id)
    assert "Mount Pleasant" in card


def test_the_toolkit_answers_for_a_row_that_does_not_exist(session):
    tools = {t.name: t for t in agent.evidence_toolkit(session)}
    assert "no project #9999" in tools["show_project"].run(project_id=9999)
    assert "no project #9999" in tools["list_sources"].run(project_id=9999)


def test_the_shared_tools_are_four_and_the_search_that_can_be_withheld(session):
    """Every tool's description is sent again on every turn, so one that changes nothing
    costs on every run: agents asked a fifth, the suspicion score, 35 times a night, and
    18 of 2,408 written reasons mentioned it."""
    reading = ["list_sources", "read_article", "show_project", "find_projects"]
    assert [t.name for t in agent.evidence_toolkit(session, allow_search=False)] == reading
    assert [t.name for t in agent.evidence_toolkit(session)] == [*reading, "search_web"]


def test_a_search_put_off_through_every_wait_was_never_made(monkeypatch):
    """`gapfill` records no look for a run whose searches were refused. A rate limit that
    outlasts its waits is one: read as a search that failed, "nothing found" after it
    counted as a look, and two of those give a field up as unpublished."""
    import httpx

    from tracker.config import Settings
    from tracker.ingest import search

    provider = search.SerperProvider(Settings(_env_file=None, serper_api_key="k"))
    monkeypatch.setattr(search, "build_provider", lambda *a, **k: provider)
    monkeypatch.setattr(search.time, "sleep", lambda seconds: None)
    for status, said in ((429, agent.SEARCH_REFUSED), (503, "search failed:")):
        monkeypatch.setattr(provider, "_send", lambda *a, s=status: httpx.Response(s))
        assert agent._search_web(f"campus {status}").startswith(said)


# --- the cost property -------------------------------------------------------


def test_the_history_is_append_only_so_the_prefix_stays_cacheable():
    """The whole cost argument for the loop.

    DeepSeek bills a prompt token served from its prefix cache at a fraction of an
    uncached one, and turn N's request is turn N-1's plus an append — an exact
    prefix match. Editing any earlier message changes the prefix and makes every
    later turn a full-price miss. Shortening stale tool results was implemented for
    exactly the opposite reason and reverted; this stops it coming back.
    """
    prefixes: list[list[dict]] = []

    def _read(url):
        return "The campus totals 230 MW. " * 200

    tools = [
        agent.Tool(
            name="read_article",
            description="read",
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
            run=_read,
        ),
        agent.Tool(
            name="done",
            description="finish",
            parameters={"type": "object", "properties": {}},
            terminal=True,
        ),
    ]

    class _Model:
        def __init__(self):
            self.turn = 0

        def converse(self, *, system, messages, tools=None, max_tokens=None):
            # Deep-copied: we are asserting about what was sent, and the caller
            # keeps mutating the same list by appending.
            prefixes.append(copy.deepcopy(messages))
            self.turn += 1
            if self.turn <= 4:
                args = {"url": f"https://example.test/{self.turn}"}
                return LLMReply(
                    text="",
                    tool_calls=(
                        ToolCall(
                            id=str(self.turn),
                            name="read_article",
                            arguments=args,
                            raw_arguments=json.dumps(args),
                        ),
                    ),
                )
            return LLMReply(
                text="",
                tool_calls=(ToolCall(id="z", name="done", arguments={}, raw_arguments="{}"),),
            )

    result = agent.run("check it", tools=tools, extractor=_Model(), system="stable system prompt")

    assert result.answered
    assert len(prefixes) >= 3
    # Every send must begin with the previous send, byte for byte.
    for earlier, later in itertools.pairwise(prefixes):
        assert later[: len(earlier)] == earlier, (
            "an earlier message was edited — the prefix cache cannot hit on this"
        )


def test_cache_tokens_are_totalled_across_turns():
    """A run reports its own cache rate, so the next night is measured not guessed."""

    class _Model:
        def __init__(self):
            self.turn = 0

        def converse(self, *, system, messages, tools=None, max_tokens=None):
            self.turn += 1
            if self.turn == 1:
                return LLMReply(
                    text="",
                    prompt_tokens=1000,
                    cache_hit_tokens=0,
                    cache_miss_tokens=1000,
                    tool_calls=(ToolCall(id="a", name="noop", arguments={}, raw_arguments="{}"),),
                )
            return LLMReply(
                text="",
                prompt_tokens=1200,
                cache_hit_tokens=1000,
                cache_miss_tokens=200,
                tool_calls=(ToolCall(id="b", name="done", arguments={}, raw_arguments="{}"),),
            )

    tools = [
        agent.Tool(
            name="noop",
            description="n",
            parameters={"type": "object", "properties": {}},
            run=lambda: "ok",
        ),
        agent.Tool(
            name="done",
            description="d",
            parameters={"type": "object", "properties": {}},
            terminal=True,
        ),
    ]

    result = agent.run("t", tools=tools, extractor=_Model(), system="s")

    assert result.cache_hit_tokens == 1000
    assert result.cache_miss_tokens == 1200
    assert result.cache_rate == pytest.approx(1000 / 2200)


def test_an_article_is_shown_by_its_head_and_its_tail():
    """The close of a news piece carries its timeline; a front-only clip dropped it,
    while extraction has always read articles through `crawl.truncate`."""
    from tracker.agent import MAX_RESULT_CHARS, _article_view

    article = "LEAD. " + "filler " * 3000 + "Completion is scheduled for 2028."
    shown = _article_view(article)
    assert len(shown) <= MAX_RESULT_CHARS
    assert shown.startswith("LEAD.")
    assert shown.endswith("Completion is scheduled for 2028.")
    assert _article_view("short") == "short"


def test_an_extraction_call_reports_its_cache_hits(monkeypatch):
    """`complete` is the highest-volume call in the tool and never read the counts."""
    reply = {
        "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": 10_000,
            "completion_tokens": 50,
            "prompt_cache_hit_tokens": 9_000,
            "prompt_cache_miss_tokens": 1_000,
        },
    }
    got = _deepseek(monkeypatch, reply).complete(system="s", user="u")
    assert (got.cache_hit_tokens, got.cache_miss_tokens) == (9_000, 1_000)


def test_the_citation_list_says_what_each_claims_and_what_is_already_ruled_out(session):
    """Without it the model named citations already filed `misread`, and the rail
    refused the answer after a full paid run: 7 of 10 findings on one night."""
    from tracker.models import Project, Source

    project = Project(
        name="Campus",
        company="Acme",
        state="WI",
        city="Racine",
        dedup_key="acme|city:racine|WI",
        phase="announced",
    )
    session.add(project)
    session.flush()
    session.add_all(
        [
            Source(
                project_id=project.id,
                url="https://a.example/1",
                source_type="trade_press",
                claims=json.dumps({"mw_planned": 300.0, "investment_usd": 2_500_000_000}),
                unconfirmed_reasons=json.dumps({"mw_planned": "misread"}),
            ),
            Source(
                project_id=project.id,
                url="https://a.example/2",
                source_type="trade_press",
                claims=json.dumps({"mw_planned": 1400.0}),
            ),
        ]
    )
    session.flush()

    listed = agent._list_sources(session, project.id)
    assert "claims: mw_planned 300.0 (ruled out: misread) · investment_usd 2500000000" in listed
    assert "claims: mw_planned 1400.0" in listed
    assert listed.count("ruled out") == 1


def _many_citations(session, n: int):
    from tracker.models import Project, Source

    project = Project(
        name="Big Campus",
        company="Acme",
        state="WI",
        city="Racine",
        dedup_key="acme|city:racine|WI|big",
        phase="announced",
        investment_usd=3_300_000_000,
    )
    session.add(project)
    session.flush()
    for i in range(n):
        claims = {"phase": "announced"}
        quotes = {}
        if i % 4 == 0:
            claims["investment_usd"] = 3_300_000_000 if i % 8 == 0 else 7_300_000_000
            quotes["investment_usd"] = (
                f"Article {i} says the campus costs ${3.3 if i % 8 == 0 else 7.3} billion."
            )
        session.add(
            Source(
                project_id=project.id,
                url=f"https://news.example/{i}",
                source_type="general_media",
                claims=json.dumps(claims),
                quotes=json.dumps(quotes),
                excerpt="x" * 290,
            )
        )
    session.flush()
    session.refresh(project)
    return project


def test_a_field_lists_only_the_citations_that_claim_it_with_their_sentences(session):
    """28 re-reads of a value in ten nights could not find the citation behind a figure
    in a list cut off at 8,000 characters, and left the figure alone."""
    project = _many_citations(session, 40)

    listed = agent._list_sources(session, project.id, field="investment_usd")

    assert listed.startswith("10 citation(s) on")
    assert listed.count("- [") == 10, "only the ten that claim it"
    assert listed.count("THE VALUE THE ROW HOLDS") == 5
    assert "Article 0 says the campus costs $3.3 billion." in listed
    assert "truncated" not in listed
    assert "unknown field" in agent._list_sources(session, project.id, field="nonsense")


def test_a_long_list_comes_in_pages_and_none_is_cut(session):
    project = _many_citations(session, 40)

    seen: list[str] = []
    offset, pages = 0, 0
    while True:
        page = agent._list_sources(session, project.id, offset=offset)
        pages += 1
        assert len(page) <= agent.MAX_RESULT_CHARS, "the run's own clip never fires"
        seen += [line for line in page.splitlines() if line.startswith("- [")]
        last = page.splitlines()[-1]
        if "offset=" not in last:
            break
        offset = int(last.split("offset=")[1].split()[0])
    assert pages > 1
    assert len(seen) == 40 and len(set(seen)) == 40, "every citation once, none lost"


# --- what a run costs --------------------------------------------------------------


class _ThinkingModel(_BudgetModel):
    """A provider with a reasoning dial, recording the effort of every turn."""

    def __init__(self, *turns):
        super().__init__(*turns)
        self.effort = "high"
        self.efforts: list[str | None] = []

    def converse(self, *, system, messages, tools=None, max_tokens=None):
        self.efforts.append(self.effort)
        return super().converse(
            system=system, messages=messages, tools=tools, max_tokens=max_tokens
        )


def test_a_turn_cut_off_mid_reasoning_is_retried_without_reasoning_at_the_same_budget():
    """A turn that spent its budget deliberating was not short of room. The retry at
    50,000 was measured running to that ceiling too; with reasoning off the reply is
    the tool call itself."""
    model = _ThinkingModel(
        LLMReply(text="", finish_reason="length"),
        LLMReply(text="", tool_calls=(_call("decide", verdict="same"),)),
    )
    result = agent.run("go", tools=[_answer_tool()], extractor=model, system="s")

    assert result.answered
    assert model.budgets == [agent.MAX_TOKENS, agent.MAX_TOKENS]
    assert model.efforts == ["high", None]
    assert model.effort == "high", "the caller's extractor is not changed"


def _look_tool(name: str = "read_article") -> agent.Tool:
    return agent.Tool(
        name=name,
        description="read",
        parameters={"type": "object", "properties": {"url": {"type": "string"}}},
        run=lambda url="": f"text of {url}",
    )


def test_a_run_is_told_to_answer_before_it_runs_out_of_steps():
    """Running out of steps throws away everything the run spent; an honest
    'could not decide' is an answer the ledgers remember."""
    turns = [LLMReply(text="", tool_calls=(_call("read_article", url=f"u{i}"),)) for i in range(4)]
    model = _ToolModel(*turns, LLMReply(text="", tool_calls=(_call("decide", verdict="unsure"),)))

    result = agent.run(
        "go", tools=[_look_tool(), _answer_tool()], extractor=model, system="s", max_steps=6
    )

    assert result.answered
    warned = [m for m in model.seen[4] if m["role"] == "user" and "turns left" in m["content"]]
    assert len(warned) == 1 and "decide" in warned[0]["content"]
    assert not any("turns left" in m.get("content", "") for m in model.seen[3]), "not early"
    first = model.seen[0]
    assert model.seen[4][: len(first)] == first, "appended, never edited in: the prefix cache"


def test_each_tool_has_a_ration_per_question():
    """One finding read seventeen articles for ~360,000 tokens. Past the ration the
    tool answers that it is used up, and the run decides with what it has."""
    reads = tuple(_call("read_article", url=f"u{i}") for i in range(3))
    model = _ToolModel(
        LLMReply(text="", tool_calls=reads),
        LLMReply(text="", tool_calls=(_call("decide", verdict="same"),)),
    )
    result = agent.run(
        "go",
        tools=[_look_tool(), _answer_tool()],
        extractor=model,
        system="s",
        limits={"read_article": 2},
    )

    assert [s.failed for s in result.steps[:3]] == [False, False, True]
    assert "used up" in result.steps[2].result and "decide" in result.steps[2].result
    assert agent.TOOL_LIMITS["read_article"] >= 6, "generous: a thorough answer reads three"
