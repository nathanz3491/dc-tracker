"""Settling a contradiction by letting a model read the sources and rule on them.

The agent-backed replacement for `logic.decide` and `dupresolve.resolve_one`, and
it exists because both of those were capped by their own shape rather than by the
model's judgement. Measured on the live database, twice:

* `logic.decide` returns "nothing to choose between" **before calling the model**
  whenever `ACTIONS[code]` has no action, which is true of 16 of the 22 codes in
  circulation — 432 of 526 findings, 334 of them about tranches. Of the 94 it *was*
  shown, it acted on 52 and declined 10. The model was never the cautious party.
* `dupresolve.merge_blocked` refuses a pair whose only evidence is a
  cross-granularity key match, regardless of what the model concluded. It ruled 45
  pairs "same" at 0.80-0.85 with containment reasoning of its own — *"El Mirage is
  a city within that county"* — and every one was left unactionable.

**The repair is a claim, never a column.** This is the whole design and it is not
a preference. A project scalar is a cache of the claim set: `recompute_from_sources`
re-derives it on the next ingest, merge or `backfill derive`, and `tracker init`
runs on every deploy. Measured directly — clear `mw_built` on #14, commit, derive,
and 230.0 comes back. Every field-assigning action in `logic.py` is therefore
transient, which is why `no_inversions` sat at exactly 30 failures across a run
that resolved `built_exceeds_planned` 18 times. `audit.py` learned this and
reshaped around `conflicts.supersede`; this module starts there.

So the model is not asked "what should this field be". It is asked **which
citations are wrong about it**, which is a question about evidence it can actually
answer from the article, and the answer survives every recompute because the merge
policy then derives the field from the claims that are left.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from dataclasses import field as dc_field
from typing import Any

log = logging.getLogger(__name__)

#: Fields a model may rule a claim out of. Deliberately not every writable field:
#: `name`, `company` and the locality fields are identity, never overwritten once
#: set even by the ingest path, so superseding a claim about them changes nothing
#: and would only look like it had.
RULEABLE_FIELDS: frozenset[str] = frozenset(
    {
        "mw_planned",
        "mw_built",
        "investment_usd",
        "first_announced",
        "expected_online",
        "customer",
        "phase",
    }
)


#: Finding codes a ruling cannot answer, whatever the model concludes.
#:
#: **Stated by code because the finding does not betray itself.** Each of these
#: declares a project-level field in `fields` — `mw_built`, `mw_planned`,
#: `expected_online` — so a filter reading only the field name would pass every one
#: of them through. The contradiction is somewhere else: in a `capacity_block` row,
#: which `supersede` cannot write, and for which this project has no edit command at
#: all. `docs/workflows/logic.md` says as much in its own words, and so does the
#: overnight loop's header.
#:
#: **Adding a rule about tranches means adding its code here.** There is no way to
#: derive this set — that is the whole problem it exists for — so `tests/test_triage.py`
#: pins every member against the rules that raise them.
UNANSWERABLE_BY_RULING: frozenset[str] = frozenset(
    {
        # Six tranche rules. Each needs a block row edited, merged or cited.
        "block_past_its_own_date",
        "live_block_without_cited_capacity",
        "built_capacity_uncited_in_blocks",
        "block_label_ambiguous",
        "blocks_may_double_count",
        "no_block_for_energisation",
        # Raised precisely because *no* citation claims the field, so there is
        # nothing to rule out. `apply_rule_out` refuses it by construction — but
        # only after the articles have been read and paid for.
        "value_without_evidence",
    }
)


def can_rule_on(finding: Any) -> bool:
    """Whether ruling a claim out could make this finding stop firing.

    **This filters on the mechanism, never on the model's judgement.** The one
    repair here is `supersede` plus a re-derive, which moves a project scalar merged
    from claims and nothing else. It cannot delete a milestone, close an obstacle,
    relabel a tranche or edit a quote, so a finding whose subject is one of those
    rows has exactly one outcome available to it no matter how well the model reads.

    Two tests, and a finding must pass both: it names a field a claim can be ruled
    out of, and its code is not one the mechanism structurally cannot reach.

    **What this is worth.** ~250 of the open findings are about tranches. Every one
    was being sent to a model that read whole articles at ~45,000-260,000 tokens a
    finding and then declined, because declining was the only thing it could do. The
    saving is one-time per row and code, since a decline *is* recorded — but the
    first full pass pays all of it, and the first full pass has never finished.

    Withholding loses no outcome. What it must not do is withhold *silently*: the
    caller prints the held-back codes in one line, because a finding that simply
    vanishes reads as a finding that was fine.
    """
    if str(getattr(finding, "code", "")) in UNANSWERABLE_BY_RULING:
        return False
    return bool(RULEABLE_FIELDS.intersection(getattr(finding, "fields", ()) or ()))


def has_live_claim(project: Any, finding: Any) -> bool:
    """Whether a ruling could still take anything out of the merge for this finding.

    `can_rule_on` asks whether the *kind* of finding is one a ruling can reach; this
    asks whether *this row* still has anything to rule out. A ruling supersedes a
    claim as `misread`, so a field whose every claim is already filed that way — or
    which no citation claims at all — has no ruling left in it, and
    `apply_rule_out` refuses the answer as unusable after the model has been paid to
    give it. A free guard: the answer is decided before the call. (It was not the
    cause of the night that prompted it — those seven findings had live claims, and
    the model named citations already ruled out because `list_sources` did not say
    which were; see `agent._claims_line`.)
    """
    fields = RULEABLE_FIELDS.intersection(getattr(finding, "fields", ()) or ())
    for source in getattr(project, "sources", ()) or ():
        try:
            claims = json.loads(source.claims or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(claims, dict):
            continue
        for name in fields:
            if claims.get(name) is not None and not _already_misread(source, name):
                return True
    return False


@dataclass
class Outcome:
    """What one triage run concluded and what it changed."""

    #: "ruled" — claims superseded and the row re-derived.
    #: "left" — the model read the evidence and declined to act, with a reason.
    #: "unusable" — it answered in a shape that could not be applied.
    #: "error" — the run never reached an answer.
    verdict: str
    note: str = ""
    changes: list[str] = dc_field(default_factory=list)
    confidence: float = 0.0
    steps: list[str] = dc_field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0
    #: How a "left" run ended: `leave_alone` (the model's own answer), or `stopped`
    #: / `exhausted` (it ran out of turns without one).
    ended: str = ""

    @property
    def acted(self) -> bool:
        return self.verdict == "ruled" and bool(self.changes)


# --- the tools that end a run ----------------------------------------------


def rule_out_tool() -> Any:
    """Terminal tool: name the citations that are wrong about a field.

    One field per call by design. A model asked to fix three fields at once
    produces one confidence for three separate judgements, and the weakest of them
    then rides in on the strongest.
    """
    from tracker.agent import Tool

    return Tool(
        name="rule_out_claims",
        description=(
            "Rule one or more citations' claims about ONE field out of the merge, "
            "because you have read the article and the claim does not support the "
            "value. The field is then re-derived from whatever claims remain — you "
            "are not choosing the new value, you are removing wrong evidence. "
            "Quote the sentence that convinced you, verbatim from the article."
        ),
        parameters={
            "type": "object",
            "properties": {
                "field": {
                    "type": "string",
                    "enum": sorted(RULEABLE_FIELDS),
                    "description": "The one field these citations are wrong about.",
                },
                "source_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "Citation ids whose claim about `field` is wrong.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why, in one sentence a reader can check.",
                },
                "quote": {
                    "type": "string",
                    "description": (
                        "A whole sentence, verbatim from one of the articles you read, "
                        "that shows the claim is wrong. A fragment like '250 MW' is "
                        "stored as the sentence around it, but only a whole sentence "
                        "shows which campus the figure belongs to."
                    ),
                },
                "confidence": {
                    "type": "number",
                    "description": (
                        "How sure you are that these claims are WRONG, 0 to 1 — not how "
                        "sure you are that the row is right. If you are not sure they are "
                        "wrong, call leave_alone instead and say what you found."
                    ),
                },
            },
            "required": ["field", "source_ids", "reason", "confidence"],
        },
        terminal=True,
    )


def leave_alone_tool() -> Any:
    """Terminal tool: the evidence does not settle it, and saying so is an answer."""
    from tracker.agent import Tool

    return Tool(
        name="leave_alone",
        description=(
            "The evidence you read does not settle this. Say what you found and why "
            "it is not enough. This is a real answer and is recorded as one — it is "
            "always better than a guess."
        ),
        parameters={
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
        },
        terminal=True,
    )


# --- applying what it decided ----------------------------------------------


def _articles_read(result: Any) -> dict[str, str]:
    """url -> text, for every article the run actually read.

    The quote is checked against what the model was *shown*, not against a fresh
    fetch. Re-fetching would let a page that changed between the read and the check
    reject a quote that was honest when it was made.
    """
    out: dict[str, str] = {}
    for step in result.steps:
        if step.name == "read_article" and not step.failed:
            url = str(step.arguments.get("url") or "")
            if url:
                out[url] = step.result
    return out


def _claims_value(source: Any, field: str, stored: Any) -> bool:
    """Whether this citation's claim about `field` is the value the row holds."""
    from tracker.upsert import _same, claim_value

    try:
        claims = json.loads(source.claims or "{}")
    except (TypeError, ValueError):
        return False
    if not isinstance(claims, dict) or claims.get(field) is None:
        return False
    return _same(claims[field], claim_value(stored))


def _already_misread(source: Any, field: str) -> bool:
    """Is this citation's claim about `field` already filed as a misread?

    Mirrors `conflicts.supersede`'s own idempotency test — the same reason, not
    merely the same effect — so the two cannot drift into disagreeing about what a
    second ruling would change.
    """
    from tracker.conflicts import MISREAD

    try:
        reasons = json.loads(source.unconfirmed_reasons or "{}")
    except (TypeError, ValueError):
        return False
    return isinstance(reasons, dict) and reasons.get(field) == MISREAD


def apply_rule_out(
    session: Any,
    project: Any,
    answer: dict[str, Any],
    *,
    articles: dict[str, str],
    min_confidence: float = 0.0,
    require_quote: bool = True,
) -> tuple[bool, str, str]:
    """Supersede the named claims and re-derive. Returns (acted, sentence, refusal).

    The field is emptied before the recompute rather than assigned after it, which
    is `audit._rule_against`'s trick and worth restating: `upsert.resolve` returns
    the existing value when no claim participates, so a field whose every claim has
    been ruled out stays empty — durably, and without this function ever choosing a
    number.
    """
    from tracker.audit import fmt_value
    from tracker.conflicts import MISREAD, supersede
    from tracker.upsert import recompute_from_sources

    name = str(answer.get("field") or "").strip()
    if name not in RULEABLE_FIELDS:
        return False, "", f"{name!r} is not a field a claim may be ruled out of"

    try:
        confidence = float(answer.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    if confidence < min_confidence:
        return False, "", f"confidence {confidence:.2f} is below {min_confidence:.2f}"

    wanted = {int(i) for i in (answer.get("source_ids") or []) if str(i).strip().isdigit()}
    if not wanted:
        return False, "", "no citation ids given"
    rows = [s for s in project.sources if s.id in wanted]
    if not rows:
        return False, "", f"none of {sorted(wanted)} is a citation on this row"

    # A claim can only be ruled out of the merge if it is in the merge. Silently
    # superseding a field the source never claimed reports a repair that changed
    # nothing, which is the failure this whole module exists to stop.
    claiming = []
    for source in rows:
        try:
            claims = json.loads(source.claims or "{}")
        except (TypeError, ValueError):
            claims = {}
        if isinstance(claims, dict) and claims.get(name) is not None:
            claiming.append(source)
    if not claiming:
        return False, "", f"none of those citations claims {name}"

    # The second half of the same rule, and it was missing. `supersede` is
    # idempotent against its own reason, so ruling `misread` on a claim already
    # filed as `misread` marks nothing and changes no value — but the code still
    # returned `acted=True` and wrote a sentence saying it had repaired something.
    # A run re-offered the same finding every night (see `audit.fmt_value` for why
    # it was re-offered) and every night reported a fresh repair, so the notes grew
    # a line for work nobody did.
    #
    # Tested against *this* reason and not against `_decided_against`, for the same
    # reason `supersede` is: a claim filed `superseded` is still out of the merge,
    # but relabelling it `misread` tells a reader something true that the row did
    # not say before — right-then-restated against never-about-this-row. That is a
    # real change, so it is not refused here.
    if all(_already_misread(source, name) for source in claiming):
        return False, "", f"every citation claiming {name} is already ruled out as misread"

    # **A ruling must reach the value the row holds.** The model's note on #72 read
    # "nothing on the page supports a 6750 MW built figure, so that value must be
    # removed" — and it named the citation stating 18 MW. The right figure was
    # superseded, the wrong one stayed, the sentence recorded `6750 -> 6750`, and
    # `settled_codes` read that as a repair that still held, so the finding was
    # never offered again: 6,750 MW on an 11 MW campus, a quarter of every built
    # megawatt in the database. 28 recorded rulings on the snapshot changed nothing.
    # Ruling out a figure the row does not hold cannot settle a contradiction about
    # the figure it does, so it is refused before anything is written.
    stored = getattr(project, name, None)
    if stored is not None and not any(_claims_value(source, name, stored) for source in claiming):
        return (
            False,
            "",
            f"none of those citations states the value the row holds ({fmt_value(stored)}) — "
            "ruling them out would change nothing; rule out the citation that states it",
        )

    if require_quote:
        from tracker.agent import verbatim

        quote = str(answer.get("quote") or "")
        accepted = ""
        for source in claiming:
            text = articles.get(source.url, "") or (source.excerpt or "")
            accepted, _refusal = verbatim(quote, text)
            if accepted:
                break
        if not accepted:
            # Try every article the run read, not only the ruled-against ones: the
            # sentence that disproves source A is very often published by B.
            for text in articles.values():
                accepted, _refusal = verbatim(quote, text)
                if accepted:
                    break
        if not accepted:
            return False, "", "the quote is not in any article this run read"

    from tracker.upsert import DEFAULT_PHASE

    was = getattr(project, name, None)
    # `misread`, not `superseded`, because that is the question this module's prompt
    # actually puts to the model: "which citations are WRONG about it" — a scope or
    # unit error, a figure about another building. `superseded` means the opposite
    # about time ("right in 2024, restated since"), and filing a misread under it is
    # what made these rulings look like they bound forever on a mutable question.
    # Both leave the merge and both survive a re-crawl; only a reader can tell them
    # apart, and now can.
    marked = sum(1 for source in claiming if supersede(source, name, by="agent", reason=MISREAD))
    if not marked:
        # `supersede` refused every one: an agent cannot strike a verified value.
        return False, "", f"a verified answer says {name} {fmt_value(was)} is right"
    # Blanked before the recompute, not assigned after: `upsert.resolve` returns
    # the existing value when no claim participates, so a field whose every claim
    # is ruled out stays empty without this code choosing a value.
    #
    # `phase` is the exception and it cost three of five rounds on the first
    # overnight run. It is the one NOT NULL column here, so `= None` and a flush
    # raised IntegrityError before the recompute could refill it — and because the
    # exception escaped mid-batch, the whole logic phase of rounds 1, 2 and 3 died
    # after the first `phase` ruling. `DEFAULT_PHASE` is what `recompute_from_
    # sources` itself falls back to two lines from the end, so this is the same
    # answer arrived at without going through an illegal state.
    setattr(project, name, DEFAULT_PHASE if name == "phase" else None)
    session.flush()
    recompute_from_sources(session, project)
    now = getattr(project, name, None)
    # `fmt_value`, not an f-string on the raw object, and the difference is the
    # whole reason this path never reduced the backlog. `settled_codes` parses this
    # sentence back a day later to decide the finding was answered; it recognises
    # `empty` and reads a literal `None` as a value that was reverted. So every
    # ruling that emptied a field — the headline case this module was built for —
    # was re-offered, and re-paid for, on every run. Declines were recorded
    # correctly, which is what made it look like caution rather than a parser.
    sentence = (
        f"{name} {fmt_value(was)} -> {fmt_value(now)} "
        f"({marked} claim(s) superseded on citation(s) {sorted(s.id for s in claiming)})"
    )
    return True, sentence, ""


# --- the run ----------------------------------------------------------------

SYSTEM = """You settle contradictions in a database of US data centre projects.

Every stored value must trace to a sentence somebody published. Your job is not to
decide what a figure should be — it is to find out which citations are WRONG about
it, and rule those claims out. The database then re-derives the field from the
claims that survive.

How to work:
1. `show_project` to see the row, then `list_sources` for its citations. Give it the
   `field` in question to list only the citations that claim that field, each with
   the sentence it was quoted from and which of them states the value the row holds.
   A long list comes in pages; read the next with the `offset` its last line gives.
2. `read_article` the ones that matter. The stored excerpt is a fragment; the
   article is where the answer is. Read more than one.
3. `search_web` only if the stored sources genuinely cannot settle it, then
   `read_article` a result so you can quote it.
4. Then call `rule_out_claims` or `leave_alone`.

Rule out the citations whose claim IS the value the row holds. If the row says
6750 and you believe 6750 is wrong, name the citation that states 6750 — ruling out
a citation that states some other figure changes nothing, and is refused.
`list_sources` shows what each citation claims; a claim marked "ruled out" is
already out of the merge, and naming it again changes nothing and is refused.

The commonest real cause of these contradictions is SCOPE: a figure that describes
one building, or a whole programme, stored as if it described this campus. A
"total" in an article about a campus expansion is often the campus, not the
expansion. Watch for it.

Quote a WHOLE SENTENCE, copied exactly. A paraphrase is rejected, and a fragment
tells nobody which campus it is about. If you cannot quote it, you cannot rule on it — call
`leave_alone` and say what you found. Declining is a respected answer; guessing is
not."""


def triage(
    session: Any,
    project: Any,
    *,
    question: str,
    extractor: Any,
    min_confidence: float = 0.0,
    require_quote: bool = True,
    allow_search: bool = True,
    max_steps: int | None = None,
    on_step: Any = None,
) -> Outcome:
    """Let a model read the sources and rule on one contradiction.

    `question` is the finding in the reader's terms — the caller owns it, because
    `logic` and `audit` describe their findings differently and neither should have
    to phrase things the other's way. `investigate` and `conclude` in a row, which
    is what `triage_findings` runs for many findings with the runs overlapping.
    """
    result = investigate(
        task_for(project, question),
        extractor=extractor,
        db=session,
        allow_search=allow_search,
        max_steps=max_steps,
        on_step=on_step,
    )
    return conclude(
        session, project, result, min_confidence=min_confidence, require_quote=require_quote
    )


def task_for(project: Any, question: str) -> str:
    """The agent's task: the row named, then the finding in the reader's terms."""
    return f"Project #{project.id}: {project.name} — {project.company}\n\n{question}"


def investigate(
    task: str,
    *,
    extractor: Any,
    db: Any,
    allow_search: bool = True,
    max_steps: int | None = None,
    on_step: Any = None,
) -> Any:
    """The agent run: reading, searching, and the tool call that ends it. Writes nothing.

    `db` is the session the evidence tools read through — the caller's own when one
    finding is asked at a time, a session of the run's own when several are (see
    `tracker.judged`). Every tool here only reads.
    """
    from tracker import agent

    tools = agent.evidence_toolkit(db, allow_search=allow_search)
    tools += [rule_out_tool(), leave_alone_tool()]
    kwargs: dict[str, Any] = {}
    if max_steps is not None:
        kwargs["max_steps"] = max_steps
    return agent.run(
        task, tools=tools, extractor=extractor, system=SYSTEM, on_step=on_step, **kwargs
    )


def conclude(
    session: Any,
    project: Any,
    result: Any,
    *,
    min_confidence: float = 0.0,
    require_quote: bool = True,
) -> Outcome:
    """Turn an agent run into an Outcome, applying a ruling that passes the rails."""
    out = Outcome(
        verdict="error",
        note=result.note,
        steps=result.tool_names,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        cache_hit_tokens=result.cache_hit_tokens,
        cache_miss_tokens=result.cache_miss_tokens,
    )
    if not result.answered:
        # "stopped" and "exhausted" are not errors in the provider sense, and the
        # note is the model's own account of why — worth keeping verbatim.
        out.verdict = "left" if result.outcome in {"stopped", "exhausted"} else "error"
        out.ended = result.outcome
        return out

    answer = result.answer or {}
    if result.tool_name == "leave_alone":
        out.verdict = "left"
        out.ended = "leave_alone"
        out.note = str(answer.get("reason") or "").strip()
        return out

    try:
        out.confidence = float(answer.get("confidence") or 0)
    except (TypeError, ValueError):
        out.confidence = 0.0

    acted, sentence, refusal = apply_rule_out(
        session,
        project,
        answer,
        articles=_articles_read(result),
        min_confidence=min_confidence,
        require_quote=require_quote,
    )
    if not acted:
        out.verdict = "unusable"
        out.note = refusal
        return out

    out.verdict = "ruled"
    out.changes = [sentence]
    out.note = str(answer.get("reason") or "").strip()
    return out


def finding_question(finding: Any) -> str:
    """A `logic` finding in the reader's terms, as the agent is asked it.

    `remedy` is included because it is where the codebase records what a reader
    should look at, and withholding it makes the model rediscover what a rule
    already knows. `subjects` names what the finding is *about* — the prompt was
    measurably blind without it. (The attribute is plural, and this line once read
    it in the singular: `getattr` with a default swallowed the miss and the `About:`
    line was never emitted, so a model handed a quote about something else declined,
    correctly, and looked stubborn.)
    """
    subjects = ", ".join(finding.subjects or ())
    return "\n".join(
        part
        for part in (
            f"Finding `{finding.code}`: {finding.summary}",
            f"About: {subjects}" if subjects else "",
            f"Where to look: {finding.remedy}" if finding.remedy else "",
            f"Fields involved: {', '.join(finding.fields)}" if finding.fields else "",
        )
        if part
    )


def finding_subject(finding: Any) -> str:
    """A `logic` finding's key in `model_decline` — the same spelling as an audit finding's."""
    from tracker.audit import decline_subject

    return decline_subject(finding)


def finding_evidence(finding: Any, project: Any) -> str:
    """Fingerprint of a finding as the agent is shown it: the question and the row.

    A suspicion-score re-read (`suspect.suspects`) is the exception: its wording
    carries the night's rank and probability, and the question it asks is about one
    value, so it is keyed on that value and the citations claiming it
    (`declines.value_evidence`) — or a value left alone came back every night.
    """
    from tracker import declines
    from tracker.suspect import CODE_PREFIX

    code = str(getattr(finding, "code", ""))
    if code.startswith(CODE_PREFIX) and finding.fields:
        return declines.value_evidence(project, finding.fields[0])
    return declines.fingerprint(
        finding.code,
        finding.summary,
        sorted(finding.fields or ()),
        sorted(finding.subjects or ()),
        declines.citations(project),
    )


@dataclass
class Triaged:
    """One finding's run, for the report: which row, and what came of it."""

    finding: Any
    project_id: int
    name: str
    outcome: Outcome


def triage_findings(
    session: Any,
    findings: list[Any],
    *,
    extractor: Any,
    min_confidence: float = 0.75,
    limit: int | None = None,
    again: bool = False,
    workers: int = 1,
    on_each: Any = None,
    on_start: Any = None,
) -> Any:
    """Put each finding to the agent through `judged.run`. Returns its `Run` of `Triaged`.

    Held back first, before `limit`: a finding put to the agent on the same evidence
    — the question and the row's citations — within the cooldown. Each finding's
    ruling is committed as it lands; one that raises is rolled back and the rest go
    on. The agent's evidence tools read the database, so with several workers each
    run reads through a session of its own (`judged`, `reads_db`).

    **Where each outcome is kept — a decision in the row, an inability in declines.**

    * **ruled** — written into the row's notes (`logic.record_decision`), where a
      reader sees it and `audit.settled_codes` reads it as answered while the edit
      holds. A ruling that left the value as it was is also held back on this
      evidence ("ruling changed nothing"): it answered nothing, and the next round
      would pay to hear it again.
    * **left alone** — the agent's `leave_alone`: "the evidence you read does not
      settle this". That is an inability to decide, not a judgement that the value
      stands, and it is now kept as one: in `model_decline`, against the evidence,
      so it is asked again when a citation changes or a month passes. It used to be
      written into the row's notes, which `settled_codes` reads as settled — so a
      finding the agent could not settle in October stayed hidden after the
      article that settles it arrived. (Notes already written stay as they are.) A
      duplicate pair the same tool leaves alone has always been held this way.
    * **ran out of steps** — the run stopped or exhausted its turns without an
      answer; held the same way, for the same reason. It too used to be written
      into the notes as "left alone".
    * **unusable** — a ruling the rails refused: held until the evidence changes.
    * **error** — the run never reached an answer: asked once more after the rest of
      the round (`judged.run(retry_errors=True)`), then held for the night only.
    """
    from tracker import declines, judged
    from tracker.audit import left_as_it_was
    from tracker.logic import record_decision
    from tracker.models import Project

    def prepare(finding: Any) -> Any:
        project = session.get(Project, finding.project_id)
        if project is None:
            return judged.Done(result=None)
        return (project.id, project.name, task_for(project, finding_question(finding)))

    def ask(prepared: Any, db: Any) -> Any:
        return investigate(prepared[2], extractor=extractor, db=db)

    def settle(finding: Any, prepared: Any, result: Any) -> Any:
        project = session.get(Project, finding.project_id)
        outcome = conclude(session, project, result, min_confidence=min_confidence)
        got = Triaged(finding, prepared[0], prepared[1], outcome)
        if outcome.verdict == "ruled":
            record_decision(
                project,
                finding.code,
                "; ".join(outcome.changes),
                by=f"agent ({outcome.confidence:.2f})",
                detail=outcome.note,
            )
            if all(left_as_it_was(change) for change in outcome.changes):
                return judged.Done(
                    got, decline="ruling changed nothing", reason="; ".join(outcome.changes)
                )
            return judged.Done(got, forget=True)
        # Nothing a reader should see was decided; whatever the run wrote goes.
        session.rollback()
        if outcome.verdict == "left":
            how = "left alone" if outcome.ended == "leave_alone" else "ran out of steps"
            return judged.Done(got, decline=how, reason=outcome.note)
        if outcome.verdict == "unusable":
            return judged.Done(got, decline="unusable", reason=outcome.note)
        return judged.Done(got, decline=declines.ERROR, reason=outcome.note)

    def failed(finding: Any, error: BaseException) -> Triaged:
        project = session.get(Project, finding.project_id)
        name = project.name if project is not None else ""
        return Triaged(finding, finding.project_id, name, Outcome(verdict="error", note=str(error)))

    return judged.run(
        session,
        findings,
        kind="logic",
        subject=finding_subject,
        fingerprint=lambda f: _evidence_of(session, f),
        projects=lambda f: [f.project_id],
        prepare=prepare,
        ask=ask,
        apply=settle,
        failed=failed,
        limit=limit,
        again=again,
        workers=workers,
        by="agent",
        reads_db=True,
        on_each=on_each,
        on_start=on_start,
        label="logic",
        fields=lambda f: [(f.project_id, name) for name in f.fields],
        # A provider error ("overloaded", HTTP 429) cost 17 suspect re-reads in ten
        # nights; one more try after the rest of the round usually lands.
        retry_errors=True,
    )


def _evidence_of(session: Any, finding: Any) -> str:
    from tracker.models import Project

    row = session.get(Project, finding.project_id)
    return finding_evidence(finding, row) if row is not None else ""


# --- the same question, asked about a pair of rows --------------------------

#: The judgement, framed as a search for contradictions rather than for resemblance.
#: Shared verbatim by both pair judges and by the ingest-time arbiter, which is why it
#: is a constant and not three paragraphs that drift.
#:
#: **Why this framing.** OpenSanctions Pairs (arXiv 2603.11051) measured entity
#: matching by prompt shape over 755,540 labelled pairs: asking a model to look for
#: CONTRADICTORY evidence and to answer positive only when it found none took an open
#: 14B model from a 91.3% rule baseline to 98.2% F1. Asking "are these the same"
#: invites a similarity judgement, and two data centre rows in one town always
#: resemble each other.
#:
#: **Why it is worth changing here specifically.** Measured on production
#: (`scripts/eval_pairs.py`, recorded in `docs/duplicate-shapes.md`): of the 38 pairs
#: a judge has ruled `different`, 24 have no rail in
#: `dupresolve.evidence_blocks_merge` that refuses them. On nearly two thirds of that
#: population the rails contribute nothing and the judgement is the whole decision, so
#: the wording of the question is not a detail.
#:
#: Deliberately tool-agnostic: the three sites end in `rule_same`, `same_site` and a
#: JSON `"same"` respectively, so this names neither.
CONTRADICTIONS = """HOW TO DECIDE: look for what makes these two DIFFERENT, not for what makes them
look alike. Two data centre rows in one town always look alike — same industry, same
vocabulary, often the same metro in the name. Resemblance is not evidence.

Work through what would rule a match OUT:
  * the stored coordinates are far apart — the distance is given to you, and a large
    one is decisive on its own;
  * the articles name two different street addresses, parcels, substations or
    serving utilities;
  * one article describes both as separate developments, or lists them side by side;
  * the operator, the named customer AND the tranche names all differ — any one of
    those alone is weak, because one campus has several parties attached;
  * the names differ only by a trailing number. `Polaris Forge 1` and `Polaris
    Forge 2` are two campuses, not one stored twice.

And what would tie them together. Only these count:
  * a street address, parcel or substation in common;
  * a "formerly known as", "also known as", or a rename;
  * the same tranche or building name;
  * one row's company named in the other's article as the builder, landlord or
    tenant of the same site.

A campus can sit outside the town it is named for, and often does — a site called
after the nearest city may be filed under the next county along. So a town and a
county that do not contain each other is NOT by itself a contradiction; look for a
street address or a substation before concluding anything from place names.

Then answer. Same site: only when you searched for contradictions, found none, and
can quote one tie from the list above. Different sites: when you can quote or were
given one contradiction. Anything else: say you cannot settle it, which is a real
answer and is recorded as one."""


PAIR_SYSTEM_BASE = """You decide whether two rows in a data centre database are the same site.

One real campus often has a builder, a landlord and an occupier, and each name
makes its own row — those are three legitimate rows, not duplicates. Two rows are
the same site only when they describe the same physical place.

How to work:
1. `show_project` both rows, and `list_sources` on each.
2. `read_article` the citations that would settle it. Names differ constantly;
   what does not differ is the address, the substation, the tranche names and the
   building count.
3. `find_projects` if you suspect a third row is the same place.
4. `search_web` only if the stored sources cannot settle it.
5. Then `rule_same`, `rule_different`, or `leave_alone`.

The commonest real case is GRANULARITY: one row filed under a city and the other
under the county containing it. That is the same site reported at two precisions —
but only if the city really is in that county. Check it; do not assume it from the
names sounding related.

`rule_same` DELETES a row. There is no undo and no re-crawl recovers it. Quote a
whole sentence that ties the two to one place. If you cannot, use `leave_alone`:
a pair left open costs a report line, and a wrong merge costs two rows."""

#: What the judges actually run. Split from the text above so `scripts/eval_pairs.py`
#: can put the two side by side on the same pairs without keeping a stale copy of the
#: old wording — a measured prompt change needs its own baseline, and a baseline that
#: is a duplicate string goes out of date the first time somebody edits one of them.
PAIR_SYSTEM = PAIR_SYSTEM_BASE + "\n\n" + CONTRADICTIONS


def pair_verdict_tools() -> list[Any]:
    """The three ways a pair judgement can end."""
    from tracker.agent import Tool

    confidence = {"type": "number", "description": "0 to 1."}
    #: Optional on purpose. The rails decide what may happen, not this field, so a
    #: model that omits it is not refused — it simply leaves no account of what it
    #: ruled out, which is what a reader of `duplicates parked` most wants six months
    #: later and never had.
    contradictions = {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            "What you checked for and what you found, one short phrase each — either a "
            "contradiction ('two addresses: 100 Innovation Dr vs 4500 Beaumont Rd') or "
            "the check coming back clean ('checked substations — none named')."
        ),
    }
    return [
        Tool(
            name="rule_same",
            description=(
                "These two rows are one site. The lower-quality row is folded into the "
                "other and DELETED; every figure is recomputed from the combined "
                "citations. Irreversible."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                    "quote": {
                        "type": "string",
                        "description": (
                            "A whole sentence, verbatim from an article you read, tying "
                            "these two to one place."
                        ),
                    },
                    "confidence": confidence,
                    "contradictions": contradictions,
                },
                "required": ["reason", "confidence"],
            },
            terminal=True,
        ),
        Tool(
            name="rule_different",
            description=(
                "These are different sites. The pair is parked, which stops `capex` "
                "holding one of the rows out of the published totals. Reversible with "
                "`duplicates unpark`."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                    "confidence": confidence,
                    "contradictions": contradictions,
                },
                "required": ["reason", "confidence"],
            },
            terminal=True,
        ),
        leave_alone_tool(),
    ]


def _checked(answer: dict[str, Any]) -> list[str]:
    """The `contradictions` a judge reported, cleaned. Absent is not an error.

    Optional by design: the rails decide what may happen to a pair, so a model that
    omits the field is not refused. What it loses is the account of what it ruled
    out, and nothing else.
    """
    raw = answer.get("contradictions") or []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [" ".join(str(item).split())[:120] for item in raw if str(item).strip()][:6]


def pair_subject(a_id: int, b_id: int) -> str:
    """A pair's key in `model_decline`: the two ids, lower first."""
    low, high = sorted((a_id, b_id))
    return f"{low}-{high}"


def pair_evidence(a: Any, b: Any, pair: Any) -> str:
    """Fingerprint of everything a pair was put to the judge with.

    Both rows' identity and every citation's claims, plus why the pair was raised —
    the same things the task text and the evidence tools show. A new citation on
    either row, a re-extraction, a ruling on one of its claims or a change in the
    signals that paired them is new evidence, and the pair is asked again.
    """
    from tracker import declines

    return declines.fingerprint(
        sorted(pair.kinds),
        sorted(pair.shared_blocks or ()),
        [(p.id, p.name, p.company, p.city, p.county, p.state) for p in (a, b)],
        declines.citations(a),
        declines.citations(b),
    )


def pair_triage(
    session: Any,
    pair: Any,
    *,
    extractor: Any,
    allow_merge: bool = False,
    min_confidence: float = 0.85,
    require_quote: bool = True,
    allow_search: bool = True,
    folded: dict[int, int] | None = None,
    system: str = "",
    on_step: Any = None,
) -> Any:
    """Let a model read both rows' sources and rule on the pair.

    Returns `dupresolve.Decision`, so every caller and printer that already knows
    that shape keeps working.

    **What this drops from `merge_blocked`, and why.** The categorical refusal of a
    cross-granularity pair exists because "no string comparison can tell whether
    'Racine County' and 'Mount Pleasant' are one project. A model is not a string
    comparison, but it is not a person with a map either." That was true of a model
    shown two rows and nothing else. This one can read the articles and search, so
    it *can* be a person with a map — and 28 of 47 live groups are exactly this
    shape, with the model already reasoning containment unprompted.

    **What it keeps — and it is not this function's to decide.** Every other rail
    is a fact about the pair rather than about the judge, so it lives in
    `dupresolve.evidence_blocks_merge` and both judges call it: geography outranks
    the model, `Polaris Forge 1` and `Polaris Forge 2` are two campuses that share
    every other signal, a market-sequence tranche carries no merge authority, and a
    shared name word is a word. This function used to restate two of those by hand
    and silently lacked the other two — its own docstring promised the
    market-sequence refusal and the code never checked it. A confidence floor stays
    because a merge is irreversible, and the *park* has the same floor the one-call
    path has always had: an answer under `dupresolve.MIN_CONFIDENCE` is a shrug,
    and a shrug must not release a row from the capex hold.
    """
    from tracker import declines

    folded = folded if folded is not None else {}
    asked = pair_prepare(session, pair, folded)
    if not isinstance(asked, PairQuestion):
        return asked
    result = pair_investigate(
        asked,
        extractor=extractor,
        db=session,
        allow_search=allow_search,
        system=system,
        on_step=on_step,
    )
    got, held, why = pair_conclude(
        session,
        asked,
        result,
        allow_merge=allow_merge,
        min_confidence=min_confidence,
        require_quote=require_quote,
        folded=folded,
    )
    if held:
        declines.record(session, "pair", asked.subject, asked.shown, outcome=held, reason=why)
    return got


@dataclass
class PairQuestion:
    """One pair's question as plain values, built from the two rows as they are now."""

    pair: Any
    a_id: int
    b_id: int
    task: str
    #: The pair's key in `model_decline` and the fingerprint of what the judge is
    #: shown, taken before the run — a merge changes both rows, and a decline must
    #: describe the question that was asked.
    subject: str = ""
    shown: str = ""


def _surviving_rows(session: Any, pair: Any, folded: dict[int, int]) -> tuple[Any, Any]:
    """The pair's two rows after earlier merges in this run, or None where one is gone."""
    from tracker.dupresolve import _surviving
    from tracker.models import Project

    a_id, b_id = _surviving(pair.a_id, folded), _surviving(pair.b_id, folded)
    if a_id == b_id:
        return None, None
    return session.get(Project, a_id), session.get(Project, b_id)


def pair_prepare(session: Any, pair: Any, folded: dict[int, int]) -> Any:
    """The question for one pair, or the `Decision` that needs no question.

    `folded` maps each row merged away earlier in the run to the row it went into,
    so a pair naming a row that is gone is asked about the row that holds it now —
    or answered at once when both are now one row.
    """
    from tracker.dupresolve import Decision, _surviving, pair_label

    got = Decision(a_id=pair.a_id, b_id=pair.b_id, label=pair_label(pair))
    if _surviving(pair.a_id, folded) == _surviving(pair.b_id, folded):
        got.detail = "one of the rows is gone — merged by an earlier pair in this run"
        return got
    a, b = _surviving_rows(session, pair, folded)
    if a is None or b is None:
        got.detail = "one of the rows is gone"
        return got
    task = (
        f"Are these the same site?\n\n"
        f"ROW A: #{a.id} {a.name} — {a.company} — "
        f"{a.city or a.county or '?'}, {a.state}\n"
        f"ROW B: #{b.id} {b.name} — {b.company} — "
        f"{b.city or b.county or '?'}, {b.state}\n\n"
        f"Why they were paired: {'+'.join(pair.kinds) or 'locality'}"
        + (f"\nShared tranche keys: {', '.join(pair.shared_blocks)}" if pair.shared_blocks else "")
    )
    return PairQuestion(pair, a.id, b.id, task, pair_subject(a.id, b.id), pair_evidence(a, b, pair))


def pair_investigate(
    asked: PairQuestion,
    *,
    extractor: Any,
    db: Any,
    allow_search: bool = True,
    system: str = "",
    on_step: Any = None,
) -> Any:
    """The judge's run over one pair. Writes nothing; `db` is what its tools read."""
    from tracker import agent

    tools = agent.evidence_toolkit(db, allow_search=allow_search) + pair_verdict_tools()
    return agent.run(
        asked.task, tools=tools, extractor=extractor, system=system or PAIR_SYSTEM, on_step=on_step
    )


def pair_conclude(
    session: Any,
    asked: PairQuestion,
    result: Any,
    *,
    allow_merge: bool = False,
    min_confidence: float = 0.85,
    require_quote: bool = True,
    folded: dict[int, int] | None = None,
) -> tuple[Any, str, str]:
    """Apply the judge's answer under the rails: `(decision, held back as, why)`.

    "held back as" is the outcome the pair is remembered under in `model_decline`,
    or "" when nothing is remembered: a park or a merge is a decision, and "the same
    site, but merging needs --merge" is the one undecided outcome a re-run *can*
    change — a run with `--merge` must still reach that pair. A run that never
    reached an answer is held for the night only (`declines.ERROR`).
    """
    from tracker import declines
    from tracker.dupresolve import (
        MIN_CONFIDENCE,
        Decision,
        Judgement,
        evidence_blocks_merge,
        pair_label,
        survivor,
    )
    from tracker.logic import one_line
    from tracker.models import Project

    folded = folded if folded is not None else {}
    pair = asked.pair
    got = Decision(a_id=pair.a_id, b_id=pair.b_id, label=pair_label(pair))
    a, b = session.get(Project, asked.a_id), session.get(Project, asked.b_id)
    if a is None or b is None:
        got.detail = "one of the rows is gone"
        return got, "", ""

    def declined(outcome: str, why: str) -> tuple[Any, str, str]:
        """Undecided, and asking again on the same evidence would pay for the same."""
        got.detail = why
        return got, outcome, why

    if not result.answered:
        why = result.note or f"the run ended as {result.outcome} without deciding"
        if result.outcome == "error":
            return declined(declines.ERROR, why)
        return declined(result.outcome, why)

    answer = result.answer or {}
    reason = str(answer.get("reason") or "").strip()
    checked = _checked(answer)
    try:
        confidence = float(answer.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0

    if result.tool_name == "leave_alone":
        return declined("left alone", reason or "the model would not say")

    verdict = "same" if result.tool_name == "rule_same" else "different"
    got.judgement = Judgement(verdict, confidence, reason)
    by = f"agent ({confidence:.2f})"

    if confidence < MIN_CONFIDENCE:
        # The same floor `ask_model` applies, for the same reason: a park releases a
        # row from the capex hold, and an answer the model itself rates a coin toss
        # must not be the thing that does it. Left in the report, not parked.
        got.judgement = Judgement(
            verdict, confidence, reason, outcome="declined", note="below the floor"
        )
        return declined(
            "below the floor", f"confidence {confidence:.2f} is below the {MIN_CONFIDENCE} floor"
        )

    if verdict == "different":
        from tracker import pairs as pairs_mod

        classes = "+".join(pair.kinds) or "locality"
        # What it ruled out travels with the decision. `duplicates parked` is read
        # months later by somebody deciding whether to reopen the question, and
        # "different sites" is a far weaker thing to inherit than "different sites;
        # checked substations - none named; two addresses".
        told = f"{reason} [{classes}]"
        if checked:
            told += f" ruled out: {'; '.join(checked)}"
        pairs_mod.park(session, [a.id, b.id], reason=one_line(told), by=by)
        got.action = "parked"
        got.detail = "ruled out — capex will stop holding one of these rows back"
        return got, "", ""

    if not allow_merge:
        got.detail = "the same site, but merging needs --merge"
        return got, "", ""
    if confidence < min_confidence:
        return declined(
            "below the merge bar",
            f"confidence {confidence:.2f} is below the {min_confidence:.2f} a merge needs",
        )

    # Every rail that is a fact about the pair, shared with the one-call path. The
    # one this judge is allowed past is the cross-granularity refusal, because it
    # read the articles; see `evidence_blocks_merge`.
    blocked = evidence_blocks_merge(pair, a, b, judge_read_the_sources=True)
    if blocked:
        # A rail is a fact about the two rows, so it refuses the same pair on the
        # same evidence every time — asking again only pays to hear it again.
        return declined("a rail refused the merge", blocked)
    if require_quote:
        from tracker.agent import verbatim

        articles = _articles_read(result)
        quote = str(answer.get("quote") or "")
        if not any(verbatim(quote, text)[0] for text in articles.values()):
            return declined(
                "no supporting sentence",
                "no sentence from an article this run read supports a merge",
            )

    from tracker.logic import record_decision
    from tracker.merge import merge_projects

    keep, gone = survivor(a, b)
    merged = merge_projects(session, keep.id, [gone.id], by=by)
    note = reason + (f" — checked: {'; '.join(checked)}" if checked else "")
    record_decision(keep, "duplicate", f"folded #{gone.id} into this row", by=by, detail=note)
    folded[gone.id] = keep.id
    got.action = "merged"
    got.kept_id = keep.id
    got.removed_ids = list(merged.removed)
    got.detail = (
        f"{merged.sources_moved} citation(s), {merged.events_moved} milestone(s) and "
        f"{merged.risks_moved} obstacle(s) moved onto #{keep.id}"
    )
    return got, "", ""


def resolve_pairs(
    session: Any,
    *,
    extractor: Any,
    limit: int = 20,
    allow_merge: bool = False,
    weak: bool = False,
    min_confidence: float = 0.85,
    require_quote: bool = True,
    allow_search: bool = True,
    system: str = "",
    on_step: Any = None,
    again: bool = False,
    commit_each: bool = False,
    on_held: Any = None,
    pairs: list[Any] | None = None,
    workers: int = 1,
    on_each: Any = None,
) -> list[Any]:
    """Work the suspected pairs with an agent. Returns `dupresolve.Decision` list.

    `pairs` replaces the suspected pairs with a list the caller chose — the new rows'
    likeliest twins (`capex.twin_pairs`), one per row. Those are asked whatever
    evidence raised them, since the point is one question per new row; the rails
    still decide what a verdict may do.

    Same selection and same return shape as `dupresolve.resolve`, so every printer
    and the `--json` payload keep working — only the judge changes. `folded` is
    threaded for the reason it is there: four rows for one campus produce six
    pairs, and without it the first merge makes the other five report "one of the
    rows is gone" and the operator runs the command again.

    **Pairs already put to the judge on the same evidence are held back** before
    `limit` is applied, so the limit buys fresh questions. Measured on the snapshot
    this was written against: 31 eligible pairs and a per-round limit of 25, and
    none of the undecided outcomes recorded — so each overnight round re-paid for
    nearly the whole set, ~45,000-260,000 tokens a pair. `again=True` asks them
    anyway; `on_held(n)` is told how many were held back.

    `commit_each` commits after every pair. A run is one agent call after another
    for minutes at a time, and a transaction held open across them holds SQLite's
    write lock the whole while — which is what a console sign-in, a single write of
    `last_seen_at`, then times out against.
    """
    got = settle_pairs(
        session,
        extractor=extractor,
        limit=limit,
        allow_merge=allow_merge,
        weak=weak,
        min_confidence=min_confidence,
        require_quote=require_quote,
        allow_search=allow_search,
        system=system,
        on_step=on_step,
        again=again,
        commit_each=commit_each,
        pairs=pairs,
        workers=workers,
        on_each=on_each,
    )
    if on_held is not None:
        on_held(got.held)
    return got.results


def settle_pairs(
    session: Any,
    *,
    extractor: Any,
    limit: int = 20,
    allow_merge: bool = False,
    weak: bool = False,
    min_confidence: float = 0.85,
    require_quote: bool = True,
    allow_search: bool = True,
    system: str = "",
    on_step: Any = None,
    again: bool = False,
    commit_each: bool = False,
    pairs: list[Any] | None = None,
    workers: int = 1,
    on_each: Any = None,
    on_start: Any = None,
) -> Any:
    """`resolve_pairs`, returning the `judged.Run` itself: what the command reads.

    The pairs go through `judged.run`. Each is committed as it is decided (with
    `commit_each`; a dry run is one transaction that is never committed, and asks
    one pair at a time, since a session of a run's own could not see its uncommitted
    merges). One that raises is rolled back and the rest go on. A wave never holds
    two pairs naming one row — formed after the previous wave's merges, with each
    pair's rows read through `folded`, so a pair whose row was merged away waits for
    the merge and is asked about the row that now holds it.
    """
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from tracker import judged
    from tracker.capex import suspected_duplicates
    from tracker.dupresolve import _surviving
    from tracker.models import Project

    rows = {
        p.id: p
        for p in session.scalars(
            select(Project).options(
                selectinload(Project.sources),
                selectinload(Project.blocks),
                selectinload(Project.nesting),
            )
        ).all()
    }

    if pairs is not None:
        found = list(pairs)
    else:
        found = sorted(suspected_duplicates(session), key=lambda p: (p.rank, p.a_id, p.b_id))
        if not weak:
            # A pair raised only by a shared name word cannot be merged and asking
            # costs a call to be told what the rails already know.
            found = [p for p in found if set(p.kinds) - {"name"}]

    folded: dict[int, int] = {}

    def subject(pair: Any) -> str:
        return pair_subject(_surviving(pair.a_id, folded), _surviving(pair.b_id, folded))

    def fingerprint(pair: Any) -> str:
        if folded:
            a, b = _surviving_rows(session, pair, folded)
        else:
            a, b = rows.get(pair.a_id), rows.get(pair.b_id)
        if a is None or b is None:
            return ""
        return pair_evidence(a, b, pair)

    def ask(asked: PairQuestion, db: Any) -> Any:
        return pair_investigate(
            asked,
            extractor=extractor,
            db=db,
            allow_search=allow_search,
            system=system,
            on_step=on_step,
        )

    def settle(_pair: Any, asked: PairQuestion, result: Any) -> Any:
        got, held, why = pair_conclude(
            session,
            asked,
            result,
            allow_merge=allow_merge,
            min_confidence=min_confidence,
            require_quote=require_quote,
            folded=folded,
        )
        return judged.Done(got, decline=held, reason=why)

    def failed(pair: Any, error: BaseException) -> Any:
        from tracker.dupresolve import Decision, pair_label

        got = Decision(a_id=pair.a_id, b_id=pair.b_id, label=pair_label(pair))
        got.detail = f"failed: {str(error)[:200]}"
        return got

    def prepare(pair: Any) -> Any:
        asked = pair_prepare(session, pair, folded)
        return asked if isinstance(asked, PairQuestion) else judged.Done(asked)

    return judged.run(
        session,
        found,
        kind="pair",
        subject=subject,
        fingerprint=fingerprint,
        projects=lambda pair: [_surviving(pair.a_id, folded), _surviving(pair.b_id, folded)],
        prepare=prepare,
        ask=ask,
        apply=settle,
        failed=failed,
        limit=limit,
        again=again,
        workers=workers if commit_each else 1,
        commit=commit_each,
        # Recorded either way, in the caller's transaction: a dry run never commits
        # it, and a caller committing on its own terms keeps it.
        remember=True,
        by="agent",
        reads_db=True,
        on_each=on_each,
        on_start=on_start,
        label="pairs",
    )


__all__ = [
    "CONTRADICTIONS",
    "PAIR_SYSTEM",
    "PAIR_SYSTEM_BASE",
    "RULEABLE_FIELDS",
    "SYSTEM",
    "UNANSWERABLE_BY_RULING",
    "Outcome",
    "PairQuestion",
    "Triaged",
    "apply_rule_out",
    "can_rule_on",
    "conclude",
    "finding_evidence",
    "finding_question",
    "finding_subject",
    "has_live_claim",
    "investigate",
    "leave_alone_tool",
    "pair_conclude",
    "pair_investigate",
    "pair_prepare",
    "pair_triage",
    "pair_verdict_tools",
    "resolve_pairs",
    "rule_out_tool",
    "settle_pairs",
    "task_for",
    "triage",
    "triage_findings",
]
