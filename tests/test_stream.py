"""Streaming the briefing, and the reasoning block that must not reach the reader.

`split_thinking` handles the whole-reply case and is tested with the JSON paths.
A stream is the harder version of the same problem: `<think>` arrives split across
frames, so the decision to hide a character has to be made before the tag that
would justify it has finished arriving.
"""

from __future__ import annotations

import json

import pytest

from tracker import overview
from tracker.llm import _held_back, _sse_delta, _ThinkFilter
from tracker.models import Project


def drain(chunks: list[str]) -> str:
    filter_ = _ThinkFilter()
    out: list[str] = []
    for chunk in chunks:
        out += list(filter_.feed(chunk))
    out += list(filter_.finish())
    return "".join(out)


def test_a_reasoning_block_is_stripped_from_a_stream():
    assert drain(["<think>deliberating</think>Meta is building"]) == "Meta is building"


@pytest.mark.parametrize(
    "chunks",
    [
        ["<th", "ink>hid", "den</thi", "nk>", "visible"],
        ["<", "think>", "hidden", "<", "/", "think>", "visible"],
        ["<think>hidden</think>vis", "ible"],
    ],
)
def test_a_tag_split_across_frames_is_still_recognised(chunks):
    """The whole reason this is a state machine rather than a regex.

    Emitting the first half of `<think>` means the reader watches an angle bracket
    appear and then get taken away — and worse, the reasoning behind it arrives
    before the close tag can retract anything.
    """
    assert drain(chunks) == "visible"


def test_text_without_any_reasoning_passes_through_unchanged():
    assert drain(["no think block ", "at all"]) == "no think block at all"


def test_a_lone_angle_bracket_is_not_held_forever():
    """`a<b` must not be mistaken for the start of a tag and swallowed."""
    assert drain(["a<", "b"]) == "a<b"


@pytest.mark.parametrize(
    "chunks",
    [
        ["<think>never closed and then the budget ran out"],
        # Cut off while the close tag itself was arriving, so the buffer is not
        # empty at the end. This is the case that catches an unconditional flush.
        ["<think>reasoning that stops right at the tag</"],
        ["<think>and here</thi"],
    ],
)
def test_a_reply_cut_off_inside_its_own_reasoning_yields_nothing(chunks):
    """Honest: there was no answer, only a truncated thought.

    Flushing the buffer here would print the model's private deliberation into the
    drawer as though it were the briefing.
    """
    assert drain(chunks) == ""


def test_nothing_is_emitted_before_it_is_known_to_be_safe():
    """A partial tag is held, not guessed at."""
    filter_ = _ThinkFilter()
    assert list(filter_.feed("Meta is building<thi")) == ["Meta is building"]
    assert list(filter_.feed("nk>secret</think> more")) == [" more"]


@pytest.mark.parametrize(
    ("text", "tag", "expected"),
    [("abc<thi", "<think>", 4), ("abc", "<think>", 0), ("x<", "<think>", 1)],
)
def test_held_back_measures_the_partial_tag(text, tag, expected):
    assert _held_back(text, tag) == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ('data: {"choices":[{"delta":{"content":"hi"}}]}', "hi"),
        ("data: [DONE]", ""),
        ("data: not json", ""),
        ("event: ping", ""),
        ('data: {"choices":[]}', ""),
        ('data: {"choices":[{"delta":{}}]}', ""),
    ],
)
def test_sse_frames_are_read_leniently(line, expected):
    """One torn frame costs a few words of prose, not the run."""
    assert _sse_delta(line) == expected


# --- the overview stream ----------------------------------------------------


class _Streamer:
    model = "test-model"

    def __init__(self, pieces: list[str]) -> None:
        self._pieces = pieces
        self.calls = 0

    def stream(self, *, system, user, max_tokens=None):
        self.calls += 1
        yield from self._pieces


class _NonStreamer:
    def __init__(self, body: str) -> None:
        self._body = body
        self.calls = 0

    def complete(self, *, system, user, max_tokens=None):
        self.calls += 1

        class R:
            text = self._body
            model = "fallback-model"

        return R()


BODY = [
    "Meta is building a 1 GW campus in New Albany.\n\n",
    "Power is the binding constraint here.\n\n",
    "Watch for an interconnection agreement.\n\n",
    "One trade-press source sits behind most of this.",
]


def _project(session) -> Project:
    row = Project(
        name="Prometheus",
        company="Meta",
        city="New Albany",
        state="OH",
        dedup_key="meta|prometheus",
        phase="construction",
        confidence=2,
        mw_planned=1000.0,
    )
    session.add(row)
    session.flush()
    return row


def test_a_streamed_briefing_arrives_in_pieces_and_is_then_cached(session):
    project = _project(session)
    pieces = list(overview.stream(project, extractor=_Streamer(BODY)))

    assert len(pieces) > 1, "the point is that it does not arrive all at once"
    assert "".join(pieces).startswith("Meta is building")

    ready = overview.cached(project)
    assert ready is not None
    assert ready.text == "".join(BODY).strip()
    assert ready.model == "test-model"


def test_a_stream_that_dies_partway_is_not_cached(session):
    """Half a briefing must not become this row's reading forever.

    It stops mid-sentence, and the cache is keyed on content that has not changed,
    so nothing would ever invalidate it.
    """
    project = _project(session)

    class _Dies:
        model = "test-model"

        def stream(self, *, system, user, max_tokens=None):
            yield "Meta is building a 1 GW campus in New Albany and then"
            raise __import__("tracker.llm", fromlist=["LLMError"]).LLMError("connection reset")

    got = []
    # What arrived is shown, and the break is then said rather than swallowed: the
    # console puts the reason under the partial text (`overview.BriefingFailed`).
    with pytest.raises(overview.BriefingFailed, match="try again"):
        for piece in overview.stream(project, extractor=_Dies()):
            got.append(piece)
    assert got, "what did arrive is still shown"
    assert overview.cached(project) is None


def test_an_empty_stream_caches_nothing(session):
    project = _project(session)
    assert list(overview.stream(project, extractor=_Streamer(["", " "]))) == ["", " "]
    assert overview.cached(project) is None


def test_an_extractor_that_cannot_stream_still_produces_a_briefing(session):
    """The protocol is optional, so a fake in a test does not have to implement it."""
    project = _project(session)
    writer = _NonStreamer("Meta is building a 1 GW campus in New Albany, and that is that.")
    got = "".join(overview.stream(project, extractor=writer))

    assert writer.calls == 1
    assert got.startswith("Meta is building")
    assert overview.cached(project) is not None


def test_the_streamed_briefing_never_becomes_data(session):
    """Same guarantee as the non-streaming path, checked separately.

    Streaming added a second way in, and it would be an easy one to write without
    the constraint the first one was built under.
    """
    project = _project(session)
    list(overview.stream(project, extractor=_Streamer(BODY)))

    assert project.notes is None
    assert list(project.sources) == []
    assert project.confidence == 2


# --- which model writes it --------------------------------------------------


def test_the_briefing_uses_the_fast_model_not_the_reasoning_one():
    """Latency is this call's whole constraint.

    The panel generates when a row is opened, so the model's speed is the page's
    speed. Measured on the same project: the reasoning model took 46.6s to its
    first word and returned nothing, the default 2.7s. `infer` keeps the reasoning
    model — it is one call nobody is watching, and there depth is worth the wait.
    """
    from tracker.config import Settings
    from tracker.llm import fast_extractor, reasoning_extractor

    settings = Settings(deepseek_api_key="test-key")
    assert fast_extractor(settings).model == settings.deepseek_fast_model
    assert reasoning_extractor(settings).model == settings.deepseek_reasoning_model


def test_the_tiers_differ_by_thinking_not_by_model_name():
    """What separates the three tiers on DeepSeek, now that it is not the roster.

    On MiniMax the fast tier had to be a *different and less accurate model*,
    because `thinking` was accepted and ignored and `M2-her` was the only model
    that did not deliberate. DeepSeek honours the flag, so all three tiers run the
    same model and the tier is entirely a matter of whether it reasons.

    Extraction reasons: it is the path where a wrong value gets STORED, and
    deciding which of three megawatt figures belongs to the data center is not
    transcription. The briefing does not: nothing it writes is stored, and there
    latency is the feature. If this ever silently inverts, the cheap panel starts
    costing reasoning tokens and the expensive extraction stops getting any.
    """
    from tracker.config import Settings
    from tracker.llm import default_extractor, fast_extractor, reasoning_extractor

    settings = Settings(deepseek_api_key="test-key")
    assert default_extractor(settings).thinking is True
    assert reasoning_extractor(settings).thinking is True
    assert fast_extractor(settings).thinking is False


def test_infer_thinks_harder_than_extraction():
    """The two reasoning tiers have opposite cost shapes, so they differ in effort.

    Extraction runs once per article, so its effort multiplies by the size of the
    corpus. `infer` runs once per project against a whole row, which makes it the
    cheapest place in the tool to pay for depth. A single shared setting would have
    to be wrong for one of them.
    """
    from tracker.config import Settings
    from tracker.llm import default_extractor, reasoning_extractor

    settings = Settings(deepseek_api_key="test-key")
    assert reasoning_extractor(settings).effort == "max"
    assert default_extractor(settings).effort == settings.deepseek_extraction_effort
    assert default_extractor(settings).effort != "max", (
        "the high-volume path must not silently inherit the expensive setting"
    )


def test_the_per_item_judgements_do_not_pay_the_per_project_price():
    """`max` is `infer`'s tier because `infer` is one call per project. Obstacles,
    audit findings, contested fields and settle disagreements are one call each —
    up to a hundred a round overnight — and they had all inherited `max` by reusing
    `infer`'s factory, the mistake the agent tier was split out to fix."""
    import inspect

    from tracker.cli import _shared, duplicates, logic, quality
    from tracker.config import Settings
    from tracker.ingest import enrich
    from tracker.llm import judgement_extractor, reasoning_extractor

    settings = Settings(deepseek_api_key="test-key")
    assert judgement_extractor(settings).effort == "high"
    assert judgement_extractor(settings).model == settings.deepseek_reasoning_model
    assert reasoning_extractor(settings).effort == "max", "infer keeps its depth"

    for command in (
        quality.risks_confirm,
        quality.audit_resolve,
        logic.logic_conflicts,
        logic.logic_resolve,
        duplicates.duplicates_resolve,
    ):
        source = inspect.getsource(command)
        # `_model("judgement")` is the shared spelling of the same factory call
        # (`cli._shared._model`), moved out of each command with the paid-pass runner.
        assert "judgement_extractor" in source or '_model("judgement")' in source, command.__name__
        assert "reasoning_extractor" not in source, command.__name__
    shared = inspect.getsource(_shared._model)
    assert "judgement_extractor" in shared and "reasoning_extractor" not in shared
    assert "_judgement_extractor(settings)" in inspect.getsource(enrich)


def test_reasoning_off_and_an_effort_cannot_disagree():
    """`thinking` is derived from `effort`, so the invalid pair cannot be built.

    Two independent fields would allow "reasoning on, no effort" — which the API
    cannot express — and would let one be changed without the other.
    """
    from tracker.config import Settings
    from tracker.llm import DeepSeekExtractor

    settings = Settings(deepseek_api_key="test-key")
    off = DeepSeekExtractor(settings)
    assert off.thinking is False
    payload = off._payload(system="s", user="u", max_tokens=8, stream=False)
    assert payload["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in payload
    on = DeepSeekExtractor(settings, effort="max")
    assert on.thinking is True
    payload = on._payload(system="s", user="u", max_tokens=8, stream=False)
    assert payload["thinking"] == {"type": "enabled"}
    assert payload["reasoning_effort"] == "max"


def test_the_effort_is_a_top_level_field_on_both_request_paths():
    """Where DeepSeek's thinking-mode guide puts it: beside `model`, not inside
    `thinking`. It was sent inside `thinking`, where nothing checked the API read it,
    so every tier may have been answering at the provider's default effort — and the
    reply is most of the bill."""
    import respx

    from tracker.config import Settings
    from tracker.llm import DeepSeekExtractor

    extractor = DeepSeekExtractor(Settings(deepseek_api_key="test-key"), effort="low")
    reply = {
        "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }
    with respx.mock:
        route = respx.post("https://api.deepseek.com/chat/completions").respond(200, json=reply)
        extractor.complete(system="s", user="u")
        extractor.converse(system="s", messages=[{"role": "user", "content": "u"}], tools=[])
    for call in route.calls:
        body = json.loads(call.request.content)
        assert body["reasoning_effort"] == "low"
        assert body["thinking"] == {"type": "enabled"}


def test_a_typo_in_the_effort_setting_fails_at_config_time():
    """Not at request time, three hundred articles into a run.

    `reasoning_effort` is a closed set of three values. An unrecognised one is the
    kind of mistake that gets made in a .env file and discovered by an HTTP 400 in
    the middle of a paid crawl.
    """
    import pytest as _pytest
    from pydantic import ValidationError

    from tracker.config import Settings

    with _pytest.raises(ValidationError):
        Settings(deepseek_api_key="test-key", deepseek_infer_effort="maximum")


def test_every_tier_may_answer_at_the_providers_maximum():
    """The owner asked on 2026-12-19 for the provider's maximum instead of tight limits:
    reasoning is spent from the same room as the answer, before a character of it."""
    from tracker.config import Settings
    from tracker.llm import (
        agent_extractor,
        default_extractor,
        fast_extractor,
        judgement_extractor,
        reasoning_extractor,
    )

    settings = Settings(deepseek_api_key="test-key")
    assert settings.max_completion_tokens == 65_536
    for tier in (
        default_extractor,
        reasoning_extractor,
        judgement_extractor,
        agent_extractor,
        fast_extractor,
    ):
        sent = tier(settings)._payload(system="s", user="u", max_tokens=None, stream=False)
        assert sent["max_tokens"] == 65_536, tier.__name__


def test_no_step_sets_a_reply_length_of_its_own():
    """`Settings.max_completion_tokens` is the one place. A dozen steps had their own,
    and 25 replies a night ended exactly on one of them, paid for and thrown away; only
    the morning review had been given the maximum the owner asked for."""
    import ast

    from tracker.config import package_root

    #: The review's own `--max-tokens`, None unless a person gives it for one run.
    passes_it_on = {"night/analyst.py"}
    found = []
    for path in sorted(package_root().rglob("*.py")):
        where = path.relative_to(package_root()).as_posix()
        if where == "llm.py" or where in passes_it_on:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"complete", "converse", "stream"}
                and any(k.arg == "max_tokens" for k in node.keywords)
            ):
                found.append(f"{where}:{node.lineno}")
    assert found == []


def test_thinking_reaches_the_wire_as_the_documented_shape():
    """`thinking` is a request flag, and both states have to be sent explicitly.

    Omitting it on the disabled path would leave the provider's default in charge
    of the one property the drawer's latency depends on.
    """
    from tracker.config import Settings
    from tracker.llm import DeepSeekExtractor

    settings = Settings(deepseek_api_key="test-key")
    off = DeepSeekExtractor(settings)._payload(system="s", user="u", max_tokens=64, stream=False)
    # Both states are sent explicitly. Omitting the disabled one would leave the
    # provider's default in charge of the drawer's latency.
    assert off["thinking"] == {"type": "disabled"}
    # max_tokens, not max_completion_tokens: the rename was the whole migration.
    assert off["max_tokens"] == 64
    assert "max_completion_tokens" not in off
    # Off by default, and never on a stream.
    assert "response_format" not in off
    streamed = DeepSeekExtractor(settings, effort="max")._payload(
        system="s", user="u", max_tokens=64, stream=True
    )
    assert "response_format" not in streamed


def test_the_console_asks_for_the_fast_model():
    """The setting is only worth having if the route that waits actually uses it."""
    import inspect

    from tracker.webui import server

    source = inspect.getsource(server.Handler._overview_stream)
    assert "fast_extractor" in source
    assert "reasoning_extractor" not in source


def test_the_briefing_prompt_asks_for_structured_markdown(session):
    """The things the panel's shape depends on, asserted against the prompt.

    **The length rule here has been reversed once, and the reason it was imposed
    still stands.** A 231-word briefing was scrolled past, so it was cut to 110
    words — but the fault measured at the time was that it rendered as "one grey
    slab", which is a *structure* problem wearing a length problem's clothes. The
    panel now renders headings, tables and nested lists, so `overview-v3` asks for
    220 to 400 words in three named sections. Length came back; the slab did not.

    These are prompt properties rather than code properties, so this is where they
    can be checked.
    """
    from tracker.prompts import load_prompt

    prompt = load_prompt("overview-v3")
    system = prompt.system.lower()
    assert "markdown" in system
    assert "220 to 400 words" in system
    # Sections, not a wall: the renderer only helps if the prompt asks for them.
    for section in ("## read of the build", "## what would move it", "## how much to trust this"):
        assert section in system
    assert "nothing reached" in system, "the track-reading rule must survive edits"
    # A longer answer is a larger surface for confident padding, which is the
    # failure this panel has always been able to produce.
    assert "say when you do not know" in system


def test_the_default_prompt_is_the_analytical_one(session):
    """`write` and `stream` must not drift apart on which prompt they use."""
    import inspect

    for fn in (overview.write, overview.stream):
        assert inspect.signature(fn).parameters["prompt_name"].default == "overview-v3"


# --- stopping a model that will not stop -------------------------------------


class _Runaway:
    """Answers, then keeps going. Exactly what `M2-her` did on this prompt."""

    model = "test-model"

    def __init__(self) -> None:
        self.pieces_read = 0

    def stream(self, *, system, user, max_tokens=None):
        for piece in [
            "Meta is building a 1 GW campus in New Albany, now in construction.\n\n",
            "- **power gap** — no interconnection agreement is on file\n",
            "[[END]]\n",
            "Total word count: **75** (markdown consumed)\n",
            "Final answer (last round): Meta is building a 1 GW campus...\n",
        ]:
            self.pieces_read += 1
            yield piece


def test_a_model_that_carries_on_past_its_answer_is_cut_off(session):
    """The API's own `stop` is accepted and ignored, so this is the only tap.

    Cutting the *stream* rather than the finished text is the point: abandoning
    the generator closes the connection, and not waiting for the tokens after the
    answer is where the time is saved.
    """
    project = _project(session)
    extractor = _Runaway()
    got = "".join(overview.stream(project, extractor=extractor))

    assert got.strip().endswith("no interconnection agreement is on file")
    assert "[[END]]" not in got
    assert "Total word count" not in got
    assert "Final answer" not in got
    assert extractor.pieces_read == 3, "reading must stop at the sentinel, not run to the end"


def test_what_survives_the_cut_is_what_gets_cached(session):
    project = _project(session)
    list(overview.stream(project, extractor=_Runaway()))
    ready = overview.cached(project)
    assert ready is not None
    assert "[[END]]" not in ready.text
    assert "Total word count" not in ready.text


@pytest.mark.parametrize(
    "tail",
    ["[[END]]", "\nTotal word count: 80", "\n]\n", "\nFinal answer: again", "\nOne last time:"],
)
def test_each_runaway_marker_ends_the_briefing(tail):
    assert overview.RUNAWAY.search("A real briefing." + tail)


def test_ordinary_prose_is_not_mistaken_for_a_runaway():
    """The guard must not eat a briefing that simply uses one of these words."""
    for text in (
        "The final answer to the interconnection question is not on file.",
        "Here the power track is the gap.",
        "A list ] of things",
    ):
        cut = overview.RUNAWAY.search(text)
        assert cut is None or cut.start() > 0, text


def test_a_models_token_ceiling_is_respected(session, monkeypatch):
    """A model that rejects the budget the rest accept gets a shorter ask, not a 400.

    `MODEL_TOKEN_CAP` is empty: what is asked for is what the model in use will give
    (`Settings.max_completion_tokens`), so the ceiling is injected rather than named.
    The mechanism is what is under test: MiniMax's `M2-her` answered HTTP 400 to
    anything over 2048, which meant no briefing at all rather than a shorter one,
    and a roster that gains such a model again should not have to rediscover that.
    """
    from tracker.config import Settings
    from tracker.llm import MODEL_TOKEN_CAP, DeepSeekExtractor

    monkeypatch.setitem(MODEL_TOKEN_CAP, "tiny-model", 2048)
    settings = Settings(deepseek_api_key="test-key")
    assert DeepSeekExtractor(settings, model="tiny-model")._budget(4096) == 2048
    assert DeepSeekExtractor(settings, model="deepseek-v4-flash")._budget(4096) == 4096
    assert DeepSeekExtractor(settings, model="tiny-model")._budget(512) == 512, (
        "a smaller ask stands"
    )
