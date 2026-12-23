"""Filling a row's empty fields by letting a model go and find the source.

The agent-backed half of `enrich`, and it exists because `fields_present` is the
sole thing holding **283 of 437 rows** at T1 — every other T2 condition passes on
all of them. Measured on the live database after a night of settlement work: the
errors are largely gone (`no_errors` failing on 1 row, down from 42) and what is
left is absence. No amount of `logic resolve` or `duplicates resolve` moves those
283, because there is nothing wrong with them; there is something missing.

**Why an agent rather than more of `enrich`'s existing harvest.** `enrich` searches
from a fixed table — `_FIELD_QUERIES` maps `mw_planned` to the literal phrases
"megawatts capacity" and "MW data center campus", anchored on the company and
locality. That is the same fixed-menu shape that capped `logic.decide` at 94 of
526 findings: it can only ask what somebody wrote down in advance. A model looking
at the actual row can see that a campus with a named anchor tenant and no
investment figure should be searched for the tenant's own announcement, and that a
county-level row wants the county board's agenda rather than trade press.

**The fact is stored as a CITATION, never as a column.** This is the same lesson
`triage` is built on, arrived at from the other direction: a project scalar is a
cache of the claim set, so assigning it is undone by the next `backfill derive`.
So the terminal tool does not set a field — it reports *a sentence in a document
at a URL*, and `upsert_record` attaches that as a source whose `claims` carry the
value and whose `quotes` carry the sentence. The merge policy then derives the
field, the evidence gate marks it `reported` rather than `inferred`, and `capex`
will count it. A value the model could not quote is refused outright: this path
must not become `infer` with a search engine bolted on.

`existing_only=True` and `route_to` are both passed, so a run can only ever add
citations to the row it was asked about. An enrich pass that quietly created
projects would be an ingest with no worklist — the trap `upsert_record`'s own
docstring describes.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from dataclasses import field as dc_field
from typing import Any

log = logging.getLogger(__name__)

#: Fields this path may fill. The identity fields are absent deliberately: they are
#: never overwritten once set, so a citation claiming them changes nothing and
#: would only look like it had. `blocker` is absent because it is derived from the
#: risk rows rather than merged from claims. Also what `enrich`'s harvest pursues
#: (`enrich.pursuable`), which is why a field the agent alone may not fill is in
#: :data:`AGENT_WITHHELD` rather than missing from here.
FILLABLE_FIELDS: frozenset[str] = frozenset(
    {
        "mw_planned",
        "mw_built",
        "investment_usd",
        "first_announced",
        "expected_online",
        "customer",
        "phase",
        "county",
    }
)

#: Fields the agent looks for and may never set. `investment_usd` since 2026-11-11:
#: against the verified answers every investment figure this path had set was wrong
#: — 0 of 5 — each a real figure that was not the campus's data-center investment
#: ("estimated to exceed $25 billion", "a pricetag between $70 billion to $90
#: billion" across all phases, a company's pledge to a state over twenty years),
#: where the article reader's were 18 of 25 right.
#:
#: From 2026-11-11 to 2026-12-18 it was not even asked, and that cost more than the
#: mistakes: only this path records "looked, nothing published" (`tracker.attempts`),
#: so investment could never be searched out, and on 2026-12-17 928 of the 1,116 rows
#: held below T2 by an empty field were missing it. The T2 pass also kept choosing
#: rows whose only gap it could not ask (60 of 75 picks asked nothing on 12-17).
#:
#: So it is asked again, and what it finds is kept as evidence on the citation and
#: never set: it goes on 待确认, `agent_only` or what its own sentence says it is instead (a
#: purchase price, a loan), and `upsert.WITHHELD` keeps this path's investment claims out
#: of the merge. Two looks that set nothing make the field searched out, which the
#: console shows as "No investment stated", or as a found figure nobody has confirmed.
AGENT_WITHHELD: frozenset[str] = frozenset({"investment_usd"})

#: A quote shorter than this is not evidence. "250 MW" appears in every article
#: about a 250 MW site and ties the figure to nothing; the gate downstream would
#: refuse it anyway, and refusing here saves the write.
MIN_QUOTE_CHARS: int = 40


@dataclass
class Filled:
    """What one gap-filling run found and what was stored."""

    #: "filled" — at least one citation was attached and the row re-derived.
    #: "kept" — all it found was a figure it may not set (:data:`AGENT_WITHHELD`), left as
    #: evidence (:func:`_standing`): an answer that changed no value.
    #: "nothing" — the model looked and reported that it found nothing.
    #: "unusable" — it reported facts and none could be used.
    #: "error" — the run never reached an answer.
    verdict: str
    note: str = ""
    stored: list[str] = dc_field(default_factory=list)
    #: The figures it may not set, each with what became of it.
    kept: list[str] = dc_field(default_factory=list)
    refused: list[str] = dc_field(default_factory=list)
    steps: list[str] = dc_field(default_factory=list)
    #: Fields this run looked for and did not fill, a figure it may not set among them.
    #: `tracker.attempts` records it so the next run does not pay to ask the same
    #: unanswerable question again.
    missed: tuple[str, ...] = ()
    #: Fields it says it found and could not show: every fact it gave for them failed the
    #: gate. Neither filled nor missed — a bad quote is no evidence that nobody published
    #: the figure — so they are asked about again, another night.
    unproven: tuple[str, ...] = ()
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0

    @property
    def acted(self) -> bool:
        return self.verdict == "filled" and bool(self.stored)


def record_facts_tool(gaps: list[str]) -> Any:
    """Terminal tool: report facts found, each with the sentence that states it.

    `gaps` narrows the enum to the fields this row is actually missing, so the
    model cannot spend a run filling something already known — and so the schema
    itself tells it what the job is.
    """
    from tracker.agent import Tool

    return Tool(
        name="record_facts",
        description=(
            "Report one or more facts you found, each with the URL of the document "
            "and the sentence in it that states the fact. Each becomes a citation on "
            "this project; the database derives the field from it. You are not "
            "setting a value — you are supplying evidence. A fact you cannot quote "
            "will be refused, so do not report one."
        ),
        parameters={
            "type": "object",
            "properties": {
                "facts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "field": {
                                "type": "string",
                                "enum": sorted(gaps),
                                "description": "Which missing field this fact fills.",
                            },
                            "value": {
                                "description": (
                                    "The value. A number for megawatts (MW) and for "
                                    "investment (whole US dollars, so $1.2 billion is "
                                    "1200000000). An ISO date (YYYY-MM-DD) for a date; "
                                    "use the first of the month or year when only that "
                                    "is stated. A string for customer, county, phase."
                                )
                            },
                            "url": {
                                "type": "string",
                                "description": "The document you read the sentence in.",
                            },
                            "quote": {
                                "type": "string",
                                "description": (
                                    "The whole sentence, copied exactly from that "
                                    "document, that states this value for THIS campus. "
                                    f"At least {MIN_QUOTE_CHARS} characters."
                                ),
                            },
                        },
                        "required": ["field", "value", "url", "quote"],
                    },
                },
                "reason": {"type": "string", "description": "One sentence on what you found."},
            },
            "required": ["facts"],
        },
        terminal=True,
    )


def nothing_found_tool() -> Any:
    """Terminal tool: the fields are missing because nobody has published them.

    A real and common answer. Absence is the correct value for a great many of
    these — a site nobody has sized has no megawatt figure, and inventing one is
    the failure this whole database is built to avoid.
    """
    from tracker.agent import Tool

    return Tool(
        name="nothing_found",
        description=(
            "You searched and read, and the missing fields are missing because no "
            "source states them for this campus. Say what you looked at. This is a "
            "correct answer and is recorded as one."
        ),
        parameters={
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
        },
        terminal=True,
    )


SYSTEM = """You find missing facts about US data centre projects, and you cite them.

The row you are given has empty fields. Your job is to find a published document
that states one of them for THIS campus, and report the sentence.

How to work:
1. `show_project` to see what is known and what is empty.
2. `list_sources` — often the answer is already in an article the database holds
   and simply was not extracted. Check before you search.
3. `search_web` for what is still missing. Search for what would actually carry
   it: an operator's own newsroom for a capacity figure, a county planning agenda
   for a permit, a tenant's announcement for a lease, an SEC filing for money.
4. `read_article` a result before you quote it. Never quote a search snippet.
5. `record_facts`, or `nothing_found`.

THE THREE WAYS THIS GOES WRONG, in order of how often:

*Wrong campus.* Operators run many sites and reuse names. A figure for "the
Ashburn campus" is not a figure for this building. Check the city, the county and
the operator against the row before you believe a number.

*Wrong scope.* A "total" in an article about one expansion is usually the whole
campus, and a programme-wide investment figure is not this site's. If the sentence
does not make the scope explicit for this campus, do not report it.

*No quote.* If you cannot copy a sentence that states the value, you have not
found the fact — you have found something that implies it. Report
`nothing_found`. Absence is the right answer far more often than a guess is, and
a guess here is indistinguishable from a fact somebody published."""


def _articles_read(result: Any) -> dict[str, str]:
    """url -> text for every article the run read, for checking its quotes."""
    out: dict[str, str] = {}
    for step in result.steps:
        if step.name == "read_article" and not step.failed:
            url = str(step.arguments.get("url") or "")
            if url:
                out[url] = step.result
    return out


def _coerce(field_name: str, raw: Any) -> Any:
    """The model's value in the column's own type, or None if it cannot be.

    Refusing is the right answer for a malformed value: it arrives as a citation
    and a citation carrying `"about 250"` in a float column would fail at the
    write or, worse, coerce to something nobody said.
    """
    if raw is None:
        return None
    if field_name in {"mw_planned", "mw_built"}:
        try:
            value = float(str(raw).replace(",", "").strip())
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None
    if field_name == "investment_usd":
        try:
            value = int(float(str(raw).replace(",", "").replace("$", "").strip()))
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None
    if field_name in {"first_announced", "expected_online"}:
        try:
            return dt.date.fromisoformat(str(raw).strip()[:10])
        except ValueError:
            return None
    if field_name == "phase":
        # `phase` is the one value the merge reads as a ladder, and it compares by
        # exact membership (`upsert._resolve_ladder`: `c.value in rank`, `c.value in
        # terminal`). Every other path normalises before storing — `crawl`,
        # `manual`, `pjm` — so a model writing "Cancelled" or "Operational" arrived
        # here as a string outside `vocab.PHASES` and was silently ignored: the row
        # kept its old phase while `source.claims` and `source.fields` both said
        # otherwise. `phase` is a `CLAIM_OWNED_FIELD`, so nothing downstream
        # complains. A phase the vocabulary does not have is refused rather than
        # stored, which is what `manual` does.
        from tracker.normalize import NormalizationError, norm_phase
        from tracker.vocab import PHASES

        try:
            value = norm_phase(str(raw))
        except NormalizationError:
            return None
        return value if value in PHASES else None
    text = str(raw).strip()
    return text or None


def _fact_axes(
    facts: dict[str, tuple[Any, str]], site_names: frozenset[str] = frozenset()
) -> dict[str, dict[str, Any]]:
    """The claim envelope for the facts one citation carries: `basis`, `scope`,
    `bound`, `modality` and `date_precision`.

    `bound` and `modality` were read and dropped until 2026-11-11, so whether the
    agent's figure was a plan, a contract or someone's guess ("expected to see a
    pricetag between…") was the one thing nobody could tell afterwards — the
    article reader has always kept them.

    A thin adapter onto the same gate the crawl path uses, rather than a second
    reading of the same wording: `axis_gate` owns which phrases license which
    basis, and which make a figure one building's rather than the campus's, and two
    copies of those tables would be free to disagree.

    Only non-default answers are stored, matching `crawl._claim_axes`. Writing
    `unspecified` or `unnamed` would attach an envelope to nearly every claim and
    inflate the coverage measurement that decides whether these axes are worth
    keeping.
    """
    from tracker.ingest.crawl import axis_gate
    from tracker.normalize import precision_in_quote
    from tracker.vocab import BASIS_FIELDS, CLAIM_AXIS_DEFAULTS, PART_FIELDS

    out: dict[str, dict[str, Any]] = {}
    for name, (value, quote) in facts.items():
        if name in ("first_announced", "expected_online"):
            # The crawl path's reading of how precisely the sentence gave the date.
            # Without it "in 2027" stored as 2027-01-01 counted as a promised day,
            # and the overdue check fired the morning the year began.
            stated = precision_in_quote(value, quote)
            if stated:
                out[name] = {"date_precision": stated}
            continue
        if name not in BASIS_FIELDS and name not in PART_FIELDS:
            continue
        axes = axis_gate({}, quote, site_names=site_names, field=name, value=value)
        kept = {
            axis: axes[axis]
            for axis in ("basis", "scope", "bound", "modality")
            if axis in axes and axes[axis] != CLAIM_AXIS_DEFAULTS[axis]
        }
        if kept:
            out[name] = kept
    return out


def _names_of(project: Any) -> frozenset[str]:
    """What a quote can call this row, for telling one of its buildings from it."""
    from tracker.ingest.crawl import site_names

    return site_names({"name": project.name, "city": project.city, "county": project.county})


@dataclass
class Applied:
    """What became of the facts one run reported. The lists are lines for the report."""

    stored: list[str] = dc_field(default_factory=list)
    kept: list[str] = dc_field(default_factory=list)
    refused: list[str] = dc_field(default_factory=list)
    #: The fields with a fact that passed the evidence gate, set or not.
    found: set[str] = dc_field(default_factory=set)
    #: The fields whose every fact failed it.
    unproven: set[str] = dc_field(default_factory=set)


def _standing(project: Any, url: str, name: str, value: Any, filed: str) -> str:
    """What became of a figure this path may not set, read off the article's citation.

    Usually it is there as evidence, for the reason it was `filed` under. On an article the
    row already cites, something older may stand instead (`upsert.fold_reading`): of the 34
    finds in such an article from 2026-12-18 to 12-22, 24 were of a figure ruled out or
    refused there. One was of another figure than the one ruled out, Project Jupiter's $50
    billion beside $165 billion. A citation holds one figure a field, and a ruling is never
    the one to go, so that find is only in the row's notes, and the report says so.
    """
    from tracker.agent import _json_dict
    from tracker.audit import fmt_value
    from tracker.normalize import url_identity
    from tracker.upsert import _same_claim
    from tracker.vocab import AGENT_ONLY

    cited = next(s for s in project.sources if url_identity(s.url) == url_identity(url))
    held = _json_dict(cited.claims).get(name)
    why = _json_dict(cited.unconfirmed_reasons).get(name)
    if not _same_claim(held, value):
        return (
            f"not kept: that citation already holds {fmt_value(held)} ({why or 'quoted'}), and "
            "this figure is only in the row's notes"
        )
    if why != filed:
        there = f"refused there ({why})" if why else "quoted there"
        return f"already on that citation and {there}, not set"
    if filed != AGENT_ONLY:
        return f"kept as evidence, not set, and refused by its own sentence ({filed})"
    return "kept as evidence, not set"


def apply_facts(
    session: Any,
    project: Any,
    answer: dict[str, Any],
    *,
    articles: dict[str, str],
    gaps: set[str],
) -> Applied:
    """Attach the quoted facts as citations and re-derive. Discards what it stored from
    `gaps`.

    One `SourceRecord` per URL, so an article stating three fields becomes one
    citation asserting three claims — which is what the merge and the confidence
    scorer expect, and what a per-fact citation would have quietly inflated:
    independence is counted by domain, and three rows for one article would look
    like three sources agreeing.
    """
    from tracker.agent import verbatim
    from tracker.backfill import _reading
    from tracker.ingest.crawl import _stated_in as stated_in
    from tracker.ingest.crawl import classify_source_type
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.models import utcnow
    from tracker.upsert import upsert_record
    from tracker.vocab import AGENT_ONLY

    out = Applied()
    refused = out.refused
    by_url: dict[str, dict[str, tuple[Any, str]]] = {}

    for raw in answer.get("facts") or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("field") or "").strip()
        url = str(raw.get("url") or "").strip()
        quote = str(raw.get("quote") or "").strip()
        label = f"{name} from {url or '(no url)'}"

        if name not in FILLABLE_FIELDS:
            refused.append(f"{label}: not a field this path may fill")
            continue
        if name not in gaps:
            # Not a gap any more — another fact in this same run may have filled
            # it, or a concurrent write did. Silently overwriting is how a row
            # acquires a value nobody asked for.
            refused.append(f"{label}: already known, so not a gap")
            continue
        out.unproven.add(name)  # until one of its facts is on a citation, below
        value = _coerce(name, raw.get("value"))
        if value is None:
            refused.append(f"{label}: {raw.get('value')!r} is not a usable {name}")
            continue
        if len(quote) < MIN_QUOTE_CHARS:
            refused.append(f"{label}: quote is {len(quote)} chars, under {MIN_QUOTE_CHARS}")
            continue

        article = articles.get(url)
        if article is None:
            refused.append(f"{label}: that url was never read in this run")
            continue
        accepted, why = verbatim(quote, article)
        if not accepted:
            refused.append(f"{label}: {why}")
            continue
        # Being in the article is not the same as stating the value, and this path
        # checked only the first. `crawl.evidence_gate` runs `_stated_in` on top of
        # the verbatim run — the sentence has to *assert* the figure — and without
        # it an agent could cite a real sentence from a real article and attach a
        # number the sentence never mentions. That number then lands in `claims`
        # with no `unconfirmed` marker, so `upsert.derive_fields` counts it as
        # quote-backed: it raises the row's confidence, counts toward "9 of 12",
        # and takes the field off the worklist (`enrich.pursuable`), so the correct
        # value has to be found again at full price or never is.
        if not stated_in(name, value, accepted):
            refused.append(f"{label}: the quote does not state {value!r}")
            continue

        by_url.setdefault(url, {})[name] = (value, accepted)

    for url, facts in by_url.items():
        # Why each figure it may not set is 待确认: what its own sentence says it is, the
        # price of the land or a loan, or only that nobody else vouches for it.
        filed = {
            name: _reading(name, facts[name][1], facts[name][0]) or AGENT_ONLY
            for name in sorted(AGENT_WITHHELD & facts.keys())
        }
        # With its figure, because the citation may already hold another (`_standing`),
        # and then this note is where it is, until the page is read again.
        found = [
            f"{name} = {facts[name][0]} (which it may not set)" if name in filed else name
            for name in sorted(facts)
        ]
        record = IngestRecord(
            project={
                "company": project.company,
                "state": project.state,
                "city": project.city,
                "county": project.county,
                "name": project.name,
                **{name: value for name, (value, _quote) in facts.items()},
            },
            sources=[
                SourceRecord(
                    url=url,
                    source_type=classify_source_type(url),
                    fetched_at=utcnow(),
                    excerpt=next(iter(facts.values()))[1][:500],
                    claims={name: value for name, (value, _q) in facts.items()},
                    quotes={name: quote for name, (_v, quote) in facts.items()},
                    # Evidence on whoever's citation it lands: folded into one the
                    # article reader wrote, a claim is out of the merge for being
                    # unconfirmed, never for who found it (`upsert.WITHHELD`).
                    unconfirmed=frozenset(filed),
                    unconfirmed_reasons=tuple(filed.items()),
                    # Which kind of megawatt, and whether the figure is one
                    # building's, on the same terms as the crawl path.
                    #
                    # This path builds its own citation rather than going through
                    # the article reader, so without this the agent could fill a
                    # capacity that carried no basis while `sync` filling the same
                    # column carried one — the same field behaving differently
                    # depending on which command wrote it. It costs nothing: the
                    # quote is already verified verbatim above and the figure is
                    # in hand, which is everything the axis reads.
                    claim_meta=_fact_axes(facts, _names_of(project)),
                    extractor="gapfill-agent-v1",
                )
            ],
            notes=[f"agent found {', '.join(found)} at {url}"],
        )
        # `existing_only` and `route_to` together: this may only ever add citations
        # to the row it was asked about, never create one. `reading` because the
        # agent reports only the gaps it came for: on a URL the row already cites,
        # replacing the citation, as a re-read of the whole article does, would
        # erase every other claim it made. Folded, the first reading stands.
        result = upsert_record(
            session,
            record,
            existing_only=True,
            route_to=project.id,
            reading={(project.id, s.url) for s in project.sources},
        )
        # `action`, not `status` — a refusal comes back as `UpsertResult(project_id=0,
        # action="refused")`, and checking the wrong attribute would report every
        # refusal as a success.
        if result.action == "refused" or result.project_id != project.id:
            refused.append(f"{url}: upsert refused it ({result.action})")
            continue
        for name in sorted(facts):
            out.found.add(name)
            value = facts[name][0]
            line = f"{name} = {value} ({url})"
            if name in filed:
                # Never the row's value: still a gap, and the attempt is recorded as
                # one that set nothing.
                out.kept.append(f"{_standing(project, url, name, value, filed[name])}: {line}")
                continue
            out.stored.append(line)
            gaps.discard(name)

    out.unproven -= out.found
    return out


def fill(
    session: Any,
    project: Any,
    *,
    extractor: Any,
    gaps: list[str] | None = None,
    allow_search: bool = True,
    on_step: Any = None,
) -> Filled:
    """Let a model find and cite what this row is missing.

    `gaps` defaults to every `FILLABLE_FIELDS` column that is empty on the row.
    Passing it narrows the run — `enrich` knows which fields it cares about.
    `question`, `investigate` and `conclude` in a row, which is what `fill_rows`
    runs for many rows with the runs overlapping.
    """
    asked = question(project, gaps)
    if isinstance(asked, Filled):
        return asked
    result = investigate(
        asked, extractor=extractor, db=session, allow_search=allow_search, on_step=on_step
    )
    return conclude(session, project, asked, result)


@dataclass(frozen=True)
class Question:
    """One row's question as plain values: which fields, and the agent's task."""

    project_id: int
    wanted: tuple[str, ...]
    task: str


def question(project: Any, gaps: list[str] | None = None) -> Question | Filled:
    """The question for one row, or the `Filled` that needs no question."""
    # `gaps is not None`, not `if gaps`: an empty list is a caller saying "this row
    # needs nothing", and falling through to auto-detection there spends a call it
    # was explicitly told not to.
    if gaps is not None:
        wanted = set(gaps)
    else:
        wanted = {f for f in FILLABLE_FIELDS if getattr(project, f, None) is None}
    wanted &= FILLABLE_FIELDS
    if not wanted:
        return Filled(verdict="nothing", note="no fillable field is empty on this row")

    where = ", ".join(p for p in (project.city, project.county, project.state) if p)
    task = (
        f"Project #{project.id}: {project.name} — {project.company}\n"
        f"Location: {where}\n"
        f"Phase: {project.phase}\n\n"
        f"These fields are empty and need a cited source: {', '.join(sorted(wanted))}.\n"
        "Find what you can. Reporting nothing for a field nobody has published is "
        "correct; reporting a figure you cannot quote is not."
    )
    return Question(project.id, tuple(sorted(wanted)), task)


def investigate(
    asked: Question, *, extractor: Any, db: Any, allow_search: bool = True, on_step: Any = None
) -> Any:
    """The agent run for one row. Writes nothing; `db` is what its evidence tools read."""
    from tracker import agent

    tools = agent.evidence_toolkit(db, allow_search=allow_search)
    tools += [record_facts_tool(list(asked.wanted)), nothing_found_tool()]
    return agent.run(asked.task, tools=tools, extractor=extractor, system=SYSTEM, on_step=on_step)


def conclude(session: Any, project: Any, asked: Question, result: Any) -> Filled:
    """Store what the run found, under the evidence gate. Main thread."""
    from tracker import agent

    wanted = set(asked.wanted)
    out = Filled(
        verdict="error",
        note=result.note,
        steps=result.tool_names,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        cache_hit_tokens=result.cache_hit_tokens,
        cache_miss_tokens=result.cache_miss_tokens,
    )
    # A run whose searches were refused, by the night's cap or by a rate limit no wait
    # outlasted, never looked: its "nothing" is an error, and records no attempt
    # (`tracker enrich` rolls an error back).
    refused_search = any(
        step.name == "search_web" and str(step.result).startswith(agent.SEARCH_REFUSED)
        for step in result.steps
    )
    if refused_search and result.tool_name != "record_facts":
        out.verdict, out.missed = "error", ()
        out.note = "its web searches were refused; nothing was looked for"
        return out
    if not result.answered:
        out.verdict = "nothing" if result.outcome in {"stopped", "exhausted"} else "error"
        # An error is not evidence that nobody published the field, so only a run
        # that actually reached an answer reports what it missed. Recording a
        # provider timeout as "looked and found nothing" would retire a field on
        # the strength of a network failure.
        out.missed = tuple(sorted(wanted)) if out.verdict == "nothing" else ()
        return out

    answer = result.answer or {}
    if result.tool_name == "nothing_found":
        out.verdict = "nothing"
        out.note = str(answer.get("reason") or "").strip()
        out.missed = tuple(sorted(wanted))
        return out

    got = apply_facts(session, project, answer, articles=_articles_read(result), gaps=wanted)
    out.stored, out.kept, out.refused = got.stored, got.kept, got.refused
    out.unproven = tuple(sorted(got.unproven))
    # `apply_facts` discarded every field it stored, so what is left in `wanted` was
    # asked for and not filled; less the fields whose facts failed the gate, those are
    # the looks that came to nothing.
    missed = wanted - got.unproven
    out.note = str(answer.get("reason") or "").strip()
    if got.stored:
        out.verdict = "filled"
    elif got.kept:
        out.verdict = "kept"
        if refused_search:
            # The figure it found is a look. What its refused searches were for is not.
            missed &= got.found
    elif got.refused:
        out.verdict = "unusable"
    else:
        out.verdict, out.note = "nothing", out.note or "reported no facts"
    out.missed = tuple(sorted(missed))
    return out


#: What one row of the agent pass typically costs. Used only to decide whether the
#: NEXT row fits in what is left of a token budget, before any run has measured a
#: real figure. See `README.md` for where the number comes from.
TYPICAL_ROW_TOKENS = 77_000


@dataclass
class Row:
    """One row of the agent pass, for the report."""

    project_id: int
    name: str
    #: The fields it was asked about; empty when it was asked nothing.
    asked: tuple[str, ...] = ()
    filled: Filled | None = None
    #: Fields filled on the row now — what reached it, not what was "stored".
    landed: tuple[str, ...] = ()
    #: Fields found again but struck by an earlier ruling, so not stored.
    unlanded: tuple[str, ...] = ()
    error: str = ""


def fill_rows(
    session: Any,
    project_ids: list[int],
    *,
    extractor: Any,
    only_fields: tuple[str, ...] | None = None,
    token_budget: int = 0,
    max_attempts: int = 2,
    t2_only: bool = False,
    workers: int = 1,
    on_each: Any = None,
) -> Any:
    """The agent pass over many rows, through `judged.run`. Returns its `Run` of `Row`.

    Which fields each row is asked about: empty, wanted (`only_fields`, and with
    `t2_only` only the gaps that hold it below T2), and not already asked about to
    exhaustion (`tracker.attempts`). A row with nothing left to ask costs nothing.

    Each row is committed as it is concluded — the facts it stored, and the attempt
    note for the fields it looked for and did not find, which is the whole saving
    and must not be rolled back. A run that errored or answered unusably is rolled
    back: it says something about the call, not about whether anybody published the
    figure. One that errored is not held back for the night the way the other passes'
    failures are — `model_decline` has no kind for this pass, and adding one is a
    migration — so the next round asks it again.

    **An answer that could not be used is not asked for again the same night.** Nor is a
    field whose every fact failed the quote check in an answer that was otherwise good.
    The night's next pass met the same pages: of 22 such repeats from 2026-12-18 to 12-22,
    14 failed the same way, 4 came back with nothing, 1 ended in an error, 1 found a figure it
    may not set, and 2 filled the field. It counts toward no cap (`attempts.note_unusable`), so
    it is asked the next night.

    **A run whose only find is a figure it may not set is an answer** (verdict "kept").
    From 2026-12-18 to 12-22 it counted as unusable, so its evidence and its look were
    rolled back with it and the row came back at full price: 72 of 618 answered runs,
    one row eight times, and 14 rows below T2 for nothing else.

    **When the night's cap refused a run's searches**, a run that stored nothing records
    only the figure it found, if it found one. A run that did store a field counts its
    other fields as looked for all the same: which of them the refused searches were for,
    nothing says.

    `token_budget` stops the pass between rows, never mid-row: aborting a run in
    flight would spend the tokens and store nothing. With several workers a wave
    starts only as many rows as the budget still has room for, at what a row has
    cost so far. The pass stops the same way once no web search can be sent any more
    (`search.out_of_searches`): a run whose searches are refused never looked, so
    `conclude` throws its answer away, and its cost with it.
    """
    from tracker import attempts as attempts_mod
    from tracker import judged
    from tracker.ingest.search import out_of_searches
    from tracker.models import Project

    spent = {"tokens": 0, "called": 0}

    def askable(project: Any) -> list[str]:
        empty = {f for f in FILLABLE_FIELDS if getattr(project, f, None) is None}
        if only_fields is not None:
            empty &= set(only_fields)
        if t2_only:
            from tracker.ingest.enrich import t2_gaps

            empty &= t2_gaps(project)
        return sorted(empty - attempts_mod.resting(project, max_attempts=max_attempts))

    def prepare(project_id: int) -> Any:
        project = session.get(Project, project_id)
        if project is None:
            return judged.Done(result=None)
        wanted = askable(project)
        if not wanted:
            return judged.Done(Row(project.id, project.name))
        asked = question(project, wanted)
        return asked if isinstance(asked, Question) else judged.Done(Row(project.id, project.name))

    def ask(asked: Question, db: Any) -> Any:
        return investigate(asked, extractor=extractor, db=db)

    def settle(project_id: int, asked: Question, result: Any) -> Any:
        project = session.get(Project, project_id)
        out = conclude(session, project, asked, result)
        spent["tokens"] += out.prompt_tokens + out.completion_tokens
        spent["called"] += 1
        # A fact can be "stored" and still not reach the row: attached to a citation
        # whose claim about that field an earlier ruling struck, it stays struck.
        # COL4 re-found the same ruled-out $150M on two nights running and reported
        # it as gained both times. What counts is whether the field is filled now.
        landed = tuple(f for f in asked.wanted if getattr(project, f, None) is not None)
        settled = {*landed, *out.missed, *out.unproven}
        unlanded = tuple(f for f in asked.wanted if out.verdict == "filled" and f not in settled)
        row = Row(project.id, project.name, asked.wanted, out, landed, unlanded)
        # Only a run that reached an answer is evidence about the field. A fact that
        # did not land is an answer that changed nothing, and is recorded the same
        # way, so the next night does not pay to re-find it.
        if out.verdict in {"filled", "kept", "nothing"}:
            if out.missed or unlanded:
                attempts_mod.record(project, [*out.missed, *unlanded])
            attempts_mod.note_unusable(project, out.unproven)
        else:
            session.rollback()
            if out.verdict == "unusable":
                # Everything the run was asked, not only what it misquoted: the rest it
                # looked for too, and the answer came to nothing for all of it.
                attempts_mod.note_unusable(project, asked.wanted)
        return judged.Done(row)

    def failed(project_id: int, error: BaseException) -> Row:
        project = session.get(Project, project_id)
        return Row(project_id, project.name if project is not None else "", error=str(error))

    def room() -> int | None:
        if out_of_searches():
            return 0
        if not token_budget:
            return None
        # `expected` is what a row has actually cost this run; the constant only
        # stands in until a row has been measured.
        expected = spent["tokens"] // spent["called"] if spent["called"] else TYPICAL_ROW_TOKENS
        return max(0, (token_budget - spent["tokens"]) // max(1, expected))

    return judged.run(
        session,
        project_ids,
        kind=None,
        subject=str,
        fingerprint=str,
        projects=lambda project_id: [project_id],
        prepare=prepare,
        ask=ask,
        apply=settle,
        failed=failed,
        workers=workers,
        reads_db=True,
        stage="agent",
        room=room,
        on_each=on_each,
        label="gapfill",
    )


__all__ = [
    "AGENT_WITHHELD",
    "FILLABLE_FIELDS",
    "MIN_QUOTE_CHARS",
    "SYSTEM",
    "TYPICAL_ROW_TOKENS",
    "Applied",
    "Filled",
    "Question",
    "Row",
    "apply_facts",
    "conclude",
    "fill",
    "fill_rows",
    "investigate",
    "nothing_found_tool",
    "question",
    "record_facts_tool",
]
