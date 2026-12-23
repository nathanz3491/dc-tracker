"""A tool-using agent loop, and the evidence tools every caller of it needs.

**Why this exists as its own module.** Four commands already ask a model to check
something against the sources — `logic resolve`, `duplicates resolve`, `audit
resolve`, `risks confirm` — and each was written as a single `complete()` call
with a hand-built context block and a hand-written menu of answers. That shape has
two costs, both measured on the live database:

* **The menu is the ceiling.** `logic.decide` returns "nothing to choose between"
  before it ever calls the model whenever `ACTIONS[code]` is empty, and it is empty
  for 11 of the 16 rule codes — **432 of 526 findings**, of which 334 are block
  problems. The model was never the bottleneck; the list of things it was allowed
  to say was.
* **The context is a fragment.** `_triage_context` shows a 280-character excerpt
  per field. The article behind it is usually on disk, or one HTTP request away,
  and nothing was asking for it.

So the answer is not a better prompt in four places. It is one loop that hands a
model the tools to go and look — read the article, search the web, pull up a
neighbouring row — and lets it say what it concluded rather than picking a letter.

**What this module does not decide.** It runs the loop and returns what the model
asked for. Whether an answer is *believed* is the caller's business, because the
bar differs: a duplicate verdict needs a confidence and a distance check, a field
edit needs a quote that survives :func:`verbatim`. Putting that here would make one
policy serve four questions, which is how `check_collisions` and `_resolve` ended
up disagreeing about `phase` and reporting 48 repairs that never landed.

**Terminal tools are how a run ends.** A tool marked terminal is not executed —
its arguments *are* the answer, and the loop stops. That keeps "what the model
decided" in the same shape as "what the model asked for", so a caller parses one
thing and the model has one way to speak.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Final

log = logging.getLogger(__name__)

#: Steps before a run is abandoned. Generous: a thorough answer on a thin row is
#: `list_sources`, three `read_article`s, a `search_web`, one more read, then the
#: verdict — seven. The cap is a runaway guard, not a budget.
MAX_STEPS: int = 12

#: Tokens per turn. Well above `logic.MAX_TOKENS` (8000), which was measured
#: truncating replies mid-reasoning — one unusable answer in a 63-finding run, and
#: a duplicates verdict lost outright to "the reply was cut off while reasoning".
#: An agent turn also carries the whole tool transcript, so it needs more than a
#: one-shot call ever did.
MAX_TOKENS: int = 20_000

#: The retry budget when a turn comes back `finish_reason == "length"`. Truncation
#: is the one failure worth paying twice for: the model had the answer and ran out
#: of room saying it, and a second try at the same budget would stop in the same
#: place. Applied per turn and reset after, so one long deliberation does not
#: raise the price of every step behind it.
MAX_TOKENS_ESCALATED: int = 50_000

#: Turns left when the model is told to stop gathering and answer.
#:
#: Without it a run that has not converged simply stops at `MAX_STEPS`, and every
#: token it spent is thrown away: on the night of 2026-09-29 the enrich agent ended
#: "reached 12 steps without deciding" twelve times — about ¥0.2 each — and found one
#: fact all night. Every caller offers a terminal tool that means "I could not
#: settle this" (`nothing_found`, `leave_alone`, `unsure`), which is a paid-for answer
#: the declines and attempts ledgers can remember; running out of steps is not.
WRAP_UP_TURNS: int = 2

#: How many times one run may call a tool, by tool name. A run that asks past this
#: is told it has had its share and to decide with what it has read.
#:
#: Every article read is re-sent on every later turn, so reading is what makes a
#: long run dear: one `logic resolve` finding read seventeen articles and three
#: searches for ~360,000 tokens. The thorough answer this loop was sized for is
#: three reads and a search (see `MAX_STEPS`); eight reads is still more than twice
#: that.
TOOL_LIMITS: dict[str, int] = {"read_article": 8, "search_web": 4}

#: Characters of any single tool result handed back to the model. An uncapped
#: article is ~9,300 characters median and 24,000 at the top of the range, and a
#: run that reads six of them would spend its whole context on one row.
MAX_RESULT_CHARS: int = 8000

#: **The history is APPEND-ONLY, and that is a cost decision, not laziness.**
#:
#: The obvious optimisation is to shorten old tool results, since the whole
#: conversation is re-sent every turn and an article read on turn 3 goes over the
#: wire again on turns 4 through 10. That optimisation is WRONG on this provider.
#: DeepSeek caches on the message *prefix*: turn N's request is turn N-1's plus an
#: append, an exact prefix match, so everything re-sent bills at the cache-hit
#: rate. Editing an old message changes the prefix and makes every later turn a
#: full-price miss — the trim would raise the bill it was written to lower. This
#: was implemented, measured against the docs, and reverted.
#:
#: What follows, and must not be broken:
#:   * never mutate `messages`, only append;
#:   * keep the system prompt and tool schemas byte-identical across findings, so
#:     even the first turn of the next finding hits on that prefix;
#:   * put variable content — the project, the question — LAST.
#: `AgentResult.cache_hit_tokens` is what proves it is working.


@dataclass(frozen=True)
class Tool:
    """One capability offered to the model.

    `parameters` is a JSON Schema object, passed to the provider verbatim. `run`
    receives the parsed arguments as keywords and returns the text the model will
    read; raising is fine and is reported to the model rather than ending the run.
    """

    name: str
    description: str
    parameters: dict[str, Any]
    run: Callable[..., str] | None = None
    #: A terminal tool is never executed. Its arguments are the answer and the
    #: loop stops, so `run` is left None for them.
    terminal: bool = False

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class Step:
    """One tool call and what came back, for the transcript."""

    name: str
    arguments: dict[str, Any]
    result: str = ""
    failed: bool = False


@dataclass
class AgentResult:
    """What a run concluded, and the trail it left getting there."""

    #: "answered" — a terminal tool was called; its arguments are `answer`.
    #: "exhausted" — MAX_STEPS reached with no terminal call.
    #: "stopped" — the model replied with prose and asked for nothing.
    #: "error" — the provider failed in a way retrying did not fix.
    outcome: str
    answer: dict[str, Any] | None = None
    tool_name: str | None = None
    note: str = ""
    steps: list[Step] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    #: Turns that were retried at the bigger budget after being cut off.
    escalations: int = 0
    #: Prompt tokens the provider served from its prefix cache, and those it did
    #: not. A healthy agent run is mostly hits after turn one — the loop appends
    #: and never edits precisely so that holds. A low rate here means either the
    #: prefix is being disturbed or `cache_counts` does not know the provider's
    #: field names; `--verbose` shows the raw usage object either way.
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0

    @property
    def answered(self) -> bool:
        return self.outcome == "answered"

    @property
    def cache_rate(self) -> float | None:
        """Share of prompt tokens served from cache, or None if unreported."""
        total = self.cache_hit_tokens + self.cache_miss_tokens
        return self.cache_hit_tokens / total if total else None

    @property
    def tool_names(self) -> list[str]:
        """What it actually looked at, in order — the useful half of a transcript."""
        return [s.name for s in self.steps]


def _wrap_up(terminal: list[str]) -> str:
    """The turn that tells a run it is nearly out of steps."""
    return (
        f"You have {WRAP_UP_TURNS} turns left. Stop gathering evidence and answer now "
        f"by calling {' or '.join(terminal)}. If what you have read does not settle "
        "the question, say so in that answer: an honest 'could not decide' is recorded "
        "and not asked again, but running out of turns is lost."
    )


def _director_note() -> str:
    """The loop director's note for this step's agents, set as an environment variable
    by the nightly loop (`tracker.night.steps.NOTE_ENV`), or "".

    Last in the task, after everything the caller wrote, so the system prompt and the
    task's own text keep their cached prefix. It says where to look; the caller's own
    checks — the quote gate, the confidence floor — decide what is believed, and a note
    cannot reach them.
    """
    from tracker.night.steps import NOTE_CHARS, NOTE_ENV

    note = " ".join(os.environ.get(NOTE_ENV, "").split())[:NOTE_CHARS]
    if not note:
        return ""
    return (
        "\n\n=== A NOTE FROM TONIGHT'S LOOP DIRECTOR: where to look. It does not change "
        f"what counts as evidence. ===\n{note}"
    )


def _clip(text: str, limit: int = MAX_RESULT_CHARS) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n[... truncated at {limit} characters of {len(text)}]"


def run(
    task: str,
    *,
    tools: list[Tool],
    extractor: Any,
    system: str,
    max_steps: int = MAX_STEPS,
    max_tokens: int = MAX_TOKENS,
    escalated: int = MAX_TOKENS_ESCALATED,
    on_step: Callable[[Step], None] | None = None,
    limits: dict[str, int] | None = None,
) -> AgentResult:
    """Let a model work `task` with `tools` until it calls a terminal one.

    `extractor` must satisfy `llm.ToolExtractor`. A provider without `converse`
    fails here with a clear message rather than silently answering without tools,
    which would look like a cautious model and be a dropped request.

    Every failure a tool can produce becomes a tool *result* the model reads — bad
    arguments, an unknown name, an exception. A model that asks for a page that
    404s should try another, not have the run torn down around it.

    Three things bound what a run costs without cutting one short: `limits` (default
    :data:`TOOL_LIMITS`) caps how often each tool may be called; with
    :data:`WRAP_UP_TURNS` turns left the model is told to answer; and a turn cut off
    mid-reasoning is retried with reasoning off rather than at a bigger budget.
    """
    from tracker.llm import LLMError, without_thinking

    if not hasattr(extractor, "converse"):
        return AgentResult(
            outcome="error",
            note=(
                f"{type(extractor).__name__} cannot use tools: it has no `converse`. "
                "Use --llm-provider deepseek, or the non-agent path."
            ),
        )

    by_name = {t.name: t for t in tools}
    schemas = [t.schema() for t in tools]
    messages: list[dict[str, Any]] = [{"role": "user", "content": task + _director_note()}]
    result = AgentResult(outcome="exhausted")
    limits = TOOL_LIMITS if limits is None else limits
    used: dict[str, int] = {}
    terminal = sorted(t.name for t in tools if t.terminal)
    quiet = without_thinking(extractor)

    for turn in range(max_steps):
        if terminal and max_steps > WRAP_UP_TURNS + 1 and turn == max_steps - WRAP_UP_TURNS:
            # Appended, never edited in: the history is append-only for the prefix
            # cache (see the note above `Tool`). Only reached after a tool turn, so
            # the message before it is a tool result, which a user turn may follow.
            messages.append({"role": "user", "content": _wrap_up(terminal)})
        try:
            reply = extractor.converse(
                system=system, messages=messages, tools=schemas, max_tokens=max_tokens
            )
            result.prompt_tokens += reply.prompt_tokens or 0
            result.completion_tokens += reply.completion_tokens or 0
            result.cache_hit_tokens += reply.cache_hit_tokens or 0
            result.cache_miss_tokens += reply.cache_miss_tokens or 0
            if reply.finish_reason == "length" and not reply.tool_calls:
                # It ran out of room before it said anything usable. Retried once,
                # and only when there are no tool calls: a truncated reply that still
                # produced a complete call is usable as it stands.
                #
                # With reasoning off where the provider allows it, at the same
                # budget: a turn that spent 20,000 tokens deliberating was not short
                # of room, and the old retry — the same request at 50,000 — was
                # measured running to that ceiling too. Without reasoning the reply
                # is the tool call itself. The bigger budget stays for an extractor
                # with no reasoning to switch off.
                result.escalations += 1
                if quiet is not None:
                    log.debug("turn truncated at %s tokens; retrying without reasoning", max_tokens)
                    reply = quiet.converse(
                        system=system, messages=messages, tools=schemas, max_tokens=max_tokens
                    )
                else:
                    log.debug("turn truncated at %s tokens; retrying at %s", max_tokens, escalated)
                    reply = extractor.converse(
                        system=system, messages=messages, tools=schemas, max_tokens=escalated
                    )
                result.prompt_tokens += reply.prompt_tokens or 0
                result.completion_tokens += reply.completion_tokens or 0
                # Counted like any other turn: the retry re-sends the same prefix and
                # is exactly the call a cache hit should make cheap.
                result.cache_hit_tokens += reply.cache_hit_tokens or 0
                result.cache_miss_tokens += reply.cache_miss_tokens or 0
        except LLMError as exc:
            result.outcome, result.note = "error", str(exc)
            return result

        if not reply.tool_calls:
            # Prose and no request. Usually the model explaining why it cannot
            # answer, which is worth keeping verbatim — it is the most useful
            # thing a run that decided nothing produces.
            result.outcome, result.note = "stopped", (reply.text or "").strip()
            return result

        # Echo the assistant turn back verbatim next time, or the provider rejects
        # the `tool` results as answering a request it never saw. Its reasoning too,
        # when there was any: DeepSeek's thinking mode answers HTTP 400 without it.
        turn: dict[str, Any] = {
            "role": "assistant",
            "content": reply.text or "",
            "tool_calls": [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.name, "arguments": c.raw_arguments or "{}"},
                }
                for c in reply.tool_calls
            ],
        }
        if getattr(reply, "reasoning", ""):
            turn["reasoning_content"] = reply.reasoning
        messages.append(turn)

        for call in reply.tool_calls:
            tool = by_name.get(call.name)

            if tool is not None and tool.terminal:
                step = Step(name=call.name, arguments=call.arguments)
                result.steps.append(step)
                if on_step:
                    on_step(step)
                result.outcome = "answered"
                result.answer = call.arguments
                result.tool_name = call.name
                return result

            cap = limits.get(call.name)
            if tool is not None and cap is not None:
                used[call.name] = used.get(call.name, 0) + 1
            if tool is None:
                payload, failed = (
                    f"no such tool: {call.name}. Available: {', '.join(sorted(by_name))}",
                    True,
                )
            elif cap is not None and used[call.name] > cap:
                payload, failed = (
                    f"{call.name} is used up: this question allows {cap} calls to it. "
                    "Decide with what you have already read"
                    + (f", using {' or '.join(terminal)}." if terminal else "."),
                    True,
                )
            elif call.parse_failed:
                # `parse_failed`, never `not call.arguments`: an empty dict is
                # also what a correct call to a no-argument tool looks like.
                payload, failed = (
                    f"your arguments were not a JSON object: {call.raw_arguments[:200]}",
                    True,
                )
            else:
                try:
                    payload, failed = _clip(tool.run(**call.arguments) if tool.run else ""), False
                except TypeError as exc:
                    payload, failed = f"wrong arguments for {call.name}: {exc}", True
                except Exception as exc:
                    log.debug("tool %s failed", call.name, exc_info=True)
                    payload, failed = f"{call.name} failed: {exc}", True

            step = Step(name=call.name, arguments=call.arguments, result=payload, failed=failed)
            result.steps.append(step)
            if on_step:
                on_step(step)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": payload})

    result.note = f"reached {max_steps} steps without deciding"
    return result


# --- verification -----------------------------------------------------------


def verbatim(quote: str, article: str) -> tuple[str, str]:
    """Return `(the sentence as the article words it, refusal)`. One is empty.

    The field-agnostic half of `riskcheck.verify_quote`, which also asks whether
    the sentence states an obstacle *of a named category* — right for a risk and
    meaningless for `mw_planned`. Both call the same `_verbatim_run`, so a quote
    accepted here is accepted by the extraction path's gate on the same terms.

    Why any of this. The evidence tier is computed from whether a quote backs the
    value: an edit with one stores as `reported`, an edit without stores as
    `inferred`, and **`capex` does not sum `inferred`**. An agent writing freely
    without quotes would do correct work that never reaches a published total.

    An exact copy is accepted from `crawl.MIN_EXACT_CHARS` (5) characters — a table
    line or a dateline is real evidence — and an edited quote when the article's
    words cover nearly all of it. Either way what is returned is the article's
    whole sentence or line around the match, so a short quote is stored with the
    context a reader needs to judge it. Callers prompting an agent should still ask
    for a whole sentence: it is what ties a figure to one campus.
    """
    from tracker.ingest.crawl import _verbatim_run

    if not (quote or "").strip():
        return "", "no quote offered"
    if not (article or "").strip():
        return "", "no article text to check the quote against"
    run_ = _verbatim_run(quote, article)
    if not run_.text:
        return "", "that sentence is not in the source text"
    return run_.text, ""


# --- the shared toolkit -----------------------------------------------------


def evidence_toolkit(
    session: Any, *, cache_dir: Any = None, allow_search: bool = True
) -> list[Tool]:
    """The tools any caller checking a claim against sources wants.

    Bound to a session so they read the live database, and returned as a plain
    list so a caller can drop one it does not want and append its own terminal
    tool. Nothing here writes.
    """
    tools = [
        Tool(
            name="list_sources",
            description=(
                "The citations attached to a project: id, publisher, date, url, what each "
                "claims, and the stored excerpt. Start here — it tells you which articles "
                "are worth reading. Pass `field` to list only the citations claiming that "
                "field, each with the sentence it was quoted from and whether its claim is "
                "the value the row holds. A long list comes in pages; its last line gives "
                "the `offset` of the next page."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "project_id": {"type": "integer"},
                    "field": {
                        "type": "string",
                        "enum": list(_LISTED_CLAIMS),
                        "description": "Only the citations that claim this field.",
                    },
                    "offset": {
                        "type": "integer",
                        "description": "Where the page starts; default 0.",
                    },
                },
                "required": ["project_id"],
            },
            run=lambda project_id, field=None, offset=0: _list_sources(
                session, int(project_id), field=field or None, offset=int(offset or 0)
            ),
        ),
        Tool(
            name="read_article",
            description=(
                "The full text behind a url. Served from the local article cache, and "
                "fetched and cached on a miss. Use it when an excerpt is too short to "
                "settle the question."
            ),
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
            run=lambda url: _article_view(_read_article(str(url), cache_dir=cache_dir)),
        ),
        Tool(
            name="show_project",
            description=(
                "One project row in full: every tracked field, its tranches, milestones, "
                "open obstacles and notes."
            ),
            parameters={
                "type": "object",
                "properties": {"project_id": {"type": "integer"}},
                "required": ["project_id"],
            },
            run=lambda project_id: _show_project(session, int(project_id)),
        ),
        Tool(
            name="find_projects",
            description=(
                "Search stored projects by name, company, city, county or state. Use it to "
                "check whether a site is already held under another name."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "description": "default 10"},
                },
                "required": ["query"],
            },
            run=lambda query, limit=10: _find_projects(session, str(query), int(limit)),
        ),
        Tool(
            name="check_suspicion",
            description=(
                "How likely each stored value on a row is to be wrong, by the suspicion "
                "score's two models (a logistic regression and a small transformer), with "
                "what drives it. A pointer to where to look, never a verdict; reliable only "
                "for mw_planned, investment_usd and expected_online. Free."
            ),
            parameters={
                "type": "object",
                "properties": {"project_id": {"type": "integer"}},
                "required": ["project_id"],
            },
            run=lambda project_id: _check_suspicion(session, int(project_id)),
        ),
    ]
    if allow_search:
        tools.append(
            Tool(
                name="search_web",
                description=(
                    "Search the web for pages this database has never read. Use it only "
                    "when the stored sources cannot settle the question; then read_article "
                    "a result to quote from it."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer", "description": "default 5"},
                    },
                    "required": ["query"],
                },
                run=lambda query, limit=5: _search_web(str(query), int(limit)),
            )
        )
    return tools


#: The claims `list_sources` shows beside each citation: the figures and dates a
#: ruling can take out of the merge, and the two identity-adjacent fields a reader
#: of a contradiction needs. Not every claim — the list is re-sent every turn.
_LISTED_CLAIMS: tuple[str, ...] = (
    "mw_planned",
    "mw_built",
    "investment_usd",
    "first_announced",
    "expected_online",
    "phase",
    "customer",
)


def _claims_line(src: Any) -> str:
    """What one citation claims, and which of those claims are already ruled out.

    **The agent could not see either, and paid for it.** `list_sources` showed a
    citation's link and excerpt, so a model settling a contradiction picked
    citations by reading them — and on one night 7 of the 10 findings it read came
    back unusable, because the citations it named were already filed `misread` and
    ruling them out again changes nothing. A claim already out of the merge is now
    marked as such, so the model can pick among the ones still in it.
    """
    import json

    try:
        claims = json.loads(src.claims or "{}")
        reasons = json.loads(src.unconfirmed_reasons or "{}")
    except (TypeError, ValueError):
        return ""
    if not isinstance(claims, dict):
        return ""
    reasons = reasons if isinstance(reasons, dict) else {}
    parts = []
    for name in _LISTED_CLAIMS:
        value = claims.get(name)
        if value is None:
            continue
        why = reasons.get(name)
        out = f" (ruled out: {why})" if why in ("misread", "superseded") else ""
        parts.append(f"{name} {value}{out}")
    return " · ".join(parts)


#: Characters of one `list_sources` page, under `MAX_RESULT_CHARS` so the run's own
#: clip never cuts a page: a cut list ended mid-citation with "[... truncated]", and
#: on 2026-11-11 a row's 39 citations ran to 16,762 characters. 28 suspect re-reads
#: in ten nights said they could not find the citation behind the figure, and left it.
PAGE_CHARS: int = 7000


def _json_dict(raw: Any) -> dict[str, Any]:
    import json

    try:
        got = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _citation_lines(src: Any) -> list[str]:
    """One citation as the whole list shows it: what it claims, and its excerpt."""
    excerpt = (src.excerpt or "").strip().replace("\n", " ")
    lines = [
        f"- [{src.id}] {src.source_type or 'unknown'} {src.published_at or 'undated'}  {src.url}"
    ]
    claimed = _claims_line(src)
    if claimed:
        lines.append(f"    claims: {claimed}")
    if excerpt:
        lines.append(f'    "{excerpt[:300]}"')
    return lines


def _field_lines(src: Any, field: str, held: Any) -> list[str]:
    """One citation's claim about `field`: value, standing, and the sentence behind it."""
    from tracker.upsert import _same, claim_value

    value = _json_dict(src.claims).get(field)
    why = _json_dict(src.unconfirmed_reasons).get(field)
    quote = (_json_dict(src.quotes).get(field) or "").strip().replace("\n", " ")
    if why in ("misread", "superseded"):
        standing = f"ruled out: {why}"
    elif why:
        standing = f"unconfirmed: {why}"
    else:
        standing = "quoted"
    if held is not None and _same(value, claim_value(held)):
        standing += " · THE VALUE THE ROW HOLDS"
    lines = [
        f"- [{src.id}] {src.source_type or 'unknown'} {src.published_at or 'undated'}  {src.url}",
        f"    {field} {value} ({standing})",
    ]
    if quote:
        lines.append(f'    "{quote[:400]}"')
    return lines


def _list_sources(
    session: Any, project_id: int, *, field: str | None = None, offset: int = 0
) -> str:
    """A row's citations, one page at a time; with `field`, only those that claim it.

    Paged rather than clipped: every page ends on a whole citation and says where the
    next one starts, so a long list is never cut silently mid-row.
    """
    from tracker.models import Project

    project = session.get(Project, project_id)
    if project is None:
        return f"no project #{project_id}"
    sources = list(project.sources or ())
    held = None
    if field:
        if field not in _LISTED_CLAIMS:
            return f"unknown field {field!r}; one of {', '.join(_LISTED_CLAIMS)}"
        sources = [s for s in sources if _json_dict(s.claims).get(field) is not None]
        held = getattr(project, field, None)
    total = len(sources)
    offset = max(0, int(offset or 0))
    if field:
        head = f"{total} citation(s) on #{project_id} claim {field}; the row holds {held}"
    else:
        head = f"{total} citation(s) on #{project_id}"
    if offset and offset >= total:
        return f"{head}. Nothing from offset {offset}: the last is at {max(total - 1, 0)}."
    lines = [head + (f", from offset {offset}:" if offset else ":")]
    used = len(lines[0])
    index = offset
    while index < total:
        block = (
            _field_lines(sources[index], field, held) if field else _citation_lines(sources[index])
        )
        size = sum(len(line) + 1 for line in block)
        if index > offset and used + size > PAGE_CHARS:
            break
        lines.extend(block)
        used += size
        index += 1
    if index < total:
        lines.append(
            f"[citations {offset + 1}-{index} of {total} shown; call list_sources with "
            f"offset={index}" + (f" and field={field}" if field else "") + " for the rest]"
        )
    return "\n".join(lines)


def _article_view(text: str) -> str:
    """An article as the model is shown it: its head and its tail, within budget.

    Every tool result is clipped to `MAX_RESULT_CHARS` from the front, which for an
    article kept the lead and the navigation and dropped the close — and the close
    is where a news piece puts its timeline and its objections, the facts these runs
    are usually looking for. Extraction has always read articles through
    `crawl.truncate`, which keeps both ends; the agent now reads them the same way.
    What it was shown is also what its quote is checked against (`_articles_read`),
    so the two cannot disagree.
    """
    from tracker.ingest.crawl import truncate

    return truncate(text, MAX_RESULT_CHARS)


def _read_article(url: str, *, cache_dir: Any = None) -> str:
    """Cached text for a url, fetching and caching on a miss.

    Lazy rather than pre-warmed. The cache holds 498 of 2,103 cited urls, and a
    pass to fill the rest would be ~1,600 speculative requests at hosts that have
    already answered this database with 634 403s. Fetching only what a run asks
    for spends a request per article actually wanted, and every one makes the next
    run cheaper. Measured success on a 150-url tranche: 145.
    """
    import asyncio
    from pathlib import Path

    from tracker.config import cache_dir as config_cache_dir
    from tracker.config import get_settings
    from tracker.ingest.fetch import HttpxFetcher, cache_path, fetch_with_retry

    root = Path(cache_dir) if cache_dir else config_cache_dir("articles")
    path = cache_path(url, root)
    if path.is_file():
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            pass

    async def go() -> Any:
        fetcher = HttpxFetcher(get_settings())
        return await fetch_with_retry(fetcher, url)

    try:
        result = asyncio.run(go())
    except Exception as exc:
        return f"could not fetch {url}: {exc}"
    if not result.ok or not (result.markdown or "").strip():
        return f"could not fetch {url}: {result.error or 'no text'}"

    try:
        root.mkdir(parents=True, exist_ok=True)
        path.write_text(result.markdown, encoding="utf-8")
    except OSError:
        pass  # readable now is what matters; the cache is an optimisation
    return result.markdown


def _show_project(session: Any, project_id: int) -> str:
    from tracker.models import Project

    project = session.get(Project, project_id)
    if project is None:
        return f"no project #{project_id}"
    show = lambda v: "unknown" if v is None else str(v)  # noqa: E731
    lines = [
        f"#{project.id} {project.name} — {project.company}",
        f"  location: {project.city or project.county or '?'}, {project.state}"
        f"  county={show(project.county)}  coords={show(project.lat)},{show(project.lon)}",
        f"  phase: {show(project.phase)}   confidence: {show(project.confidence)}",
        f"  mw_planned: {show(project.mw_planned)}   mw_built: {show(project.mw_built)}",
        f"  investment_usd: {show(project.investment_usd)}",
        f"  first_announced: {show(project.first_announced)}"
        f"   expected_online: {show(project.expected_online)}",
        f"  customer: {show(project.customer)}   blocker: {show(project.blocker)}",
    ]
    blocks = list(getattr(project, "blocks", ()) or ())
    if blocks:
        lines.append(f"  tranches ({len(blocks)}):")
        for b in blocks[:25]:
            # `unconfirmed_fields` is the comma-separated list the 待确认 tier is
            # recorded in; there is no `mw_confirmed` attribute to ask.
            unconfirmed = {f.strip() for f in (b.unconfirmed_fields or "").split(",") if f.strip()}
            lines.append(
                f"    {b.label} — {show(b.mw)} MW  {b.status}"
                f"{'  [mw 待确认 — no quote states it]' if 'mw' in unconfirmed else ''}"
            )
    events = sorted(
        {(e.event_type, str(e.event_date)) for e in getattr(project, "events", ()) or ()}
    )
    if events:
        lines.append("  milestones: " + ", ".join(f"{t}={d}" for t, d in events))
    if project.notes:
        lines.append(f"  notes: {project.notes[:1200]}")
    return "\n".join(lines)


def _check_suspicion(session: Any, project_id: int) -> str:
    """The suspicion score's view of one row, as compact JSON for the model."""
    import json as _json

    from tracker import labels, suspect

    db_path = labels.db_path_of(session)
    if db_path is None:
        return "no suspicion score here (the database is in memory)"
    try:
        view = suspect.check_row(session, db_path, project_id)
    except Exception as exc:  # a pointer tool must not end the agent's turn
        return f"suspicion check failed: {exc}"
    if not view["fields"]:
        return f"no project #{project_id}"
    return _clip(_json.dumps(view, ensure_ascii=False, default=str))


def _find_projects(session: Any, query: str, limit: int = 10) -> str:
    from sqlalchemy import or_, select

    from tracker.models import Project

    like = f"%{query.strip()}%"
    rows = session.scalars(
        select(Project)
        .where(
            or_(
                Project.name.ilike(like),
                Project.company.ilike(like),
                Project.city.ilike(like),
                Project.county.ilike(like),
                Project.state.ilike(like),
            )
        )
        .limit(max(1, min(limit, 25)))
    ).all()
    if not rows:
        return f"no project matches {query!r}"
    return "\n".join(
        f"#{p.id} {p.name} — {p.company} — "
        f"{p.city or p.county or '?'}, {p.state} — {p.phase} — "
        f"{p.mw_planned if p.mw_planned is not None else '?'} MW planned"
        for p in rows
    )


#: How a search begins that the night's cap refused, or that the provider put off through
#: every wait. `gapfill.fill` looks for it: a run whose searches were refused never
#: looked, so its "nothing found" must not retire a field as unpublished.
SEARCH_REFUSED: Final = "search refused:"


def _search_web(query: str, limit: int = 5) -> str:
    from tracker.ingest.search import (
        QuotaExhausted,
        RateLimited,
        SearchError,
        build_provider,
        cached,
    )

    try:
        # Behind the result cache: the same row's questions come back night after
        # night, and so do the searches they prompt. See `search.CachedProvider`.
        provider = cached(build_provider())
    except Exception as exc:
        return f"web search unavailable: {exc}"
    if provider is None:
        return "web search unavailable: no search provider is configured"
    try:
        hits = provider.search(query, limit=max(1, min(limit, 10)))
    except (QuotaExhausted, RateLimited) as exc:
        return f"{SEARCH_REFUSED} {exc}"
    except SearchError as exc:
        return f"search failed: {exc}"
    except Exception as exc:
        return f"search failed: {exc}"
    hits = list(hits or ())
    if not hits:
        return f"no results for {query!r}"
    return "\n".join(
        f"- {getattr(h, 'title', '') or '(untitled)'}\n  {getattr(h, 'url', '')}\n"
        f"  {(getattr(h, 'snippet', '') or '').strip()[:300]}"
        for h in hits
    )


__all__ = [
    "MAX_RESULT_CHARS",
    "MAX_STEPS",
    "MAX_TOKENS",
    "MAX_TOKENS_ESCALATED",
    "SEARCH_REFUSED",
    "TOOL_LIMITS",
    "WRAP_UP_TURNS",
    "AgentResult",
    "Step",
    "Tool",
    "evidence_toolkit",
    "run",
    "verbatim",
]
