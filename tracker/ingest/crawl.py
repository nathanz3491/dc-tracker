"""News-article ingest: fetch, extract with an LLM, gate on evidence, upsert.

The prompt asks the model for a verbatim quote behind every non-null value.
:func:`evidence_gate` then **discards any value whose quote is missing or is not
actually present in the fetched text**. That distinction is the whole design:
a prompt instruction is a request, and models under-comply with requests; the
gate is a mechanism, and the model cannot win by guessing because guesses are
thrown away regardless of what it claims.

Structure is two phases per run:

1. all fetching, concurrently, in one `asyncio.run`;
2. extraction and upsert, serially and synchronously.

Fetching is what benefits from concurrency. LLM calls are the *cost* bottleneck,
so serializing them keeps spend accounting, rate-limit handling and progress
reporting trivial, and keeps the SQLAlchemy session single-threaded.
"""

from __future__ import annotations

import datetime as dt
import difflib
import json
import logging
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tracker.config import Settings, get_settings
from tracker.dedup import looks_like_county
from tracker.ingest import dateline
from tracker.ingest.fetch import (
    DeepSeekFetcher,
    Fetcher,
    FetchResult,
    cache_path,
    date_from_url,
    fetch_all,
)
from tracker.ingest.records import (
    BlockRecord,
    EventRecord,
    IngestRecord,
    IngestReport,
    PartyRecord,
    RiskRecord,
    SourceRecord,
)
from tracker.invariants import HeldBroken
from tracker.llm import (
    Extractor,
    LLMError,
    LLMJsonError,
    LLMReply,
    began_json,
    parse_json_object,
    spend_about,
    without_thinking,
)
from tracker.models import DateProbe, IngestUrl, Project, utcnow
from tracker.normalize import (
    NormalizationError,
    ParsedDate,
    canonical_url,
    is_blank,
    looks_english,
    norm_country,
    norm_date_detail,
    norm_excerpt,
    norm_money_detail,
    norm_mw_detail,
    norm_phase,
    norm_risk_category,
    norm_risk_severity,
    norm_state,
    norm_text,
    period_named_in_quote,
    precision_in_quote,
    soft,
)
from tracker.parallel import map_ordered
from tracker.prompts import Prompt, load_prompt
from tracker.spend import CEILING_REACHED, ceiling_reached
from tracker.upsert import mark_leads_read, upsert_record
from tracker.vocab import (
    BASIS_FIELDS,
    BOUND_MARKERS,
    CLAIM_AXIS_DEFAULTS,
    CLAIM_BOUNDS,
    CLAIM_MODALITIES,
    CLAIM_SCOPES,
    DEFAULT_RISK_SEVERITY,
    EVENT_TYPES,
    PART_FIELDS,
    PARTY_ROLES,
    PENDING_URL_STATUS,
    TRACKED_FIELDS,
    basis_from_quote,
    part_from_quote,
    risk_precedence,
)

if TYPE_CHECKING:
    from tracker.ingest.edgar import FilingDates
    from tracker.ingest.pagescore import Decision, Gate

log = logging.getLogger(__name__)

#: Hard ceiling on projects taken from one article. An article listing twenty
#: sites in passing is a roundup, not twenty citable projects.
MAX_PROJECTS_PER_ARTICLE = 5

#: Hard ceiling on obstacles taken from one article for one project. There are ten
#: categories and a single article realistically reports two or three; a list longer
#: than this means the model is enumerating speculation rather than reporting.
MAX_RISKS_PER_PROJECT = 6

#: Dollars per megawatt above which an investment figure is not about this site.
#:
#: The failure this catches is specific and common: an article about one campus
#: quotes the *programme* it belongs to. "OpenAI's $500 billion Stargate" appears
#: in a piece about a single 1,167 MW location, the gate verifies the number
#: really is in the text — it is — and the site is recorded at $165 billion.
#: Nothing about the evidence is wrong. The number is simply not this project's.
#:
#: The threshold is read off the live distribution rather than assumed, and it
#: lands in a genuine gap rather than cutting through a cluster. Across 41
#: projects citing both figures: median $6.2M/MW, upper quartile $11.1M/MW, the
#: bulk of the range topping out at $23.3M/MW — then nothing until $83.3M, $141.4M
#: and $190.9M, all three of which are programme totals or scale errors.
#:
#: Deliberately generous. A campus that buys its own accelerators legitimately
#: costs far more per megawatt than one leasing shell space, and this must not
#: fire on those.
MAX_USD_PER_MW = 50_000_000

#: Field the ratio check demotes, and a stable substring identifying its
#: disclosure in a project's notes.
#:
#: The note is the only durable record of *why* a value is 待确认. Both causes
#: land at the same tier — nothing quotable backs it — but they call for opposite
#: work: an unquoted figure needs a second source, whereas a programme total
#: needs correcting, because the sentence behind it is real and simply about
#: something larger. The console reads this marker to tell them apart, so the
#: wording around it may change and these words may not.
SCALE_NOTE_FIELD = "investment_usd"
SCALE_NOTE_MARKER = "plausibility ceiling"

#: Marker inserted where the middle of an over-long article was dropped.
TRUNCATION_MARKER = "\n\n[... middle of article omitted for length ...]\n\n"

#: Subdomains a company publishes its own announcements under. Only consulted
#: when the *parent* domain is already known to belong to an operator — see
#: `classify_source_type`.
_NEWSROOM_SUBDOMAINS: Final[frozenset[str]] = frozenset(
    {"news", "about", "blog", "ir", "investor", "newsroom", "press"}
)

#: Domain patterns to source_type. Ordered: first match wins.
_SOURCE_TYPE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(^|\.)sec\.gov$"), "company_filing"),
    (re.compile(r"(^|\.)(gov|mil)$"), "government_doc"),
    (re.compile(r"\.state\.[a-z]{2}\.us$"), "government_doc"),
    (
        re.compile(
            r"(^|\.)(datacenterdynamics|datacenterfrontier|datacenterknowledge|utilitydive"
            r"|rtoinsider|latitudemedia|heatmap|semianalysis|theregister)\.com$"
        ),
        "trade_press",
    ),
)


class CrawlError(RuntimeError):
    """The run cannot proceed."""


@dataclass(frozen=True)
class ExtractionContext:
    """What the extractor was shown, kept for a write-time identity decision.

    **Why this exists.** Extraction reads one article and knows nothing about the
    database; `upsert_record` then decides insert-versus-update from a `dedup_key`
    string. So when the write path is about to create a row that resembles one we
    already hold, the only party that has read the evidence is long gone — and the
    gate that adjudicates it used to go and fetch the article again over HTTP, on a
    corpus where that answers 403 often enough to matter.

    Extraction and adjudication are deliberately different steps on different model
    tiers, so what travels between them is *information*, not a conversation. Three
    fields are enough for that, and all three are free:

    * `markdown` is a reference to the string `FetchResult` already holds, not a
      copy. `parallel.map_ordered` keeps every outcome of a run alive at once, so a
      copy here would be a second article per URL — tens of MB on a large re-crawl.
    * `body()` re-derives the truncated text lazily, because an arbitration is rare
      and `truncate` is pure.
    * `url` is what proves this context belongs to the record being judged. One
      arbiter closure serves a whole run, and judging article B's record against
      article A's text would be invisible from the outside.

    Deliberately absent: the model's own reply. The identity question is answered
    from the article and the normalized payload — the raw JSON adds up to five
    projects of noise about capacity and dates, and echoing it would drag a
    `<think>` block along with it.
    """

    url: str
    markdown: str
    max_input_chars: int

    def body(self) -> str:
        """The article as the extractor saw it — the same truncation, recomputed."""
        return truncate(self.markdown, self.max_input_chars)


@dataclass
class ExtractionOutcome:
    """What one URL produced, for both the report and the ingest_url row."""

    url: str
    status: str
    records: list[IngestRecord] = field(default_factory=list)
    error: str | None = None
    http_status: int | None = None
    via: str = "httpx"
    attempts: int = 1
    content_sha1: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    #: Carried through from the fetch so `record_url` can persist it. None for a
    #: cache hit, which serves text with the metadata already stripped out.
    published_at: dt.datetime | None = None
    #: Set only on a successful extraction, for a write-time arbiter that would
    #: otherwise re-fetch this article to answer a question about it. None on every
    #: refusal and every failure: there is nothing to hand on.
    context: ExtractionContext | None = None
    #: The page matched the last good read, under the prompt that read it, so it was
    #: not put to the model; see `run(skip_unchanged=)`. Recorded with that read's status
    #: so the bookkeeping moves and the URL goes to the back of the refresh line.
    unchanged: bool = False
    #: The stamp of the prompt that read the page, set by `extract_one` and for an
    #: unchanged page; None when nothing read it. Becomes `ingest_url.read_by`.
    prompt: str | None = None
    #: Projects the reading named that `build_records` dropped for want of a company,
    #: a state or a place. Counted into `IngestReport.incomplete`.
    incomplete: int = 0
    #: What the page score decided about the page, when it was asked (`pagescore.Gate`).
    decision: Decision | None = None


def classify_source_type(url: str, *, operator_hosts: frozenset[str] | None = None) -> str:
    """Guess how authoritative a URL is.

    Never returns `company_filing`/`government_doc` on a guess about a general
    domain, because those weights are what let a project reach confidence 2.

    `operator_hosts` carries the data center operators' own domains, taken from the
    newsroom entries in `seed/feeds.toml`. Without it the subdomain rules below
    recognise `news.microsoft.com` and `about.fb.com` but not
    `www.stackinfra.com/news/…`, so a first-party press release — the single most
    authoritative source there is for capacity, investment and timeline — was
    scored `general_media`, weight 1. That is the opposite of what it deserves.
    """
    host = url.split("//", 1)[-1].split("/", 1)[0].split("@")[-1].split(":")[0].lower()
    bare = host.removeprefix("www.")
    if operator_hosts and bare in operator_hosts:
        return "company_filing"
    # A company's own newsroom lives on a subdomain of its own site, so the
    # subdomain is only evidence of authorship together with a domain we already
    # know belongs to an operator. On its own it is not evidence of anything:
    # `^(news|about|...)\.` used to match here unconditionally, which typed
    # `news.17173.com` — a Chinese gaming portal — and `news.futunn.com` — a
    # brokerage — as `company_filing`, weight 3, the heaviest in the system. On
    # Fairwater (#1) the gaming site was the *only* company_filing on the row: it
    # decided the stored $3.3B investment and supplied the "strongest source"
    # line in the confidence rationale.
    if operator_hosts and "." in bare:
        parent = bare.split(".", 1)[1]
        if parent in operator_hosts and bare.split(".", 1)[0] in _NEWSROOM_SUBDOMAINS:
            return "company_filing"
    for pattern, source_type in _SOURCE_TYPE_RULES:
        if pattern.search(host):
            return source_type
    return "general_media"


@lru_cache(maxsize=1)
def operator_hosts() -> frozenset[str]:
    """Domains belonging to data center operators, from the newsroom sitemaps.

    Cached: it reads and parses `seed/feeds.toml`, and it is consulted once per
    extracted article. An empty set is returned if the config cannot be read —
    misclassifying a source is far better than failing an ingest run over it.
    """
    try:
        from tracker.ingest.discover import newsroom_companies

        return frozenset(newsroom_companies())
    except Exception as exc:
        log.warning("could not read operator newsrooms: %s", exc)
        return frozenset()


def truncate(text: str, limit: int) -> str:
    """Trim to a character budget, keeping the head and the tail.

    Head-biased with a middle drop: a news lead carries the who/where/how-much,
    the close often carries timelines and objections, and the middle is where
    boilerplate and related-links live.
    """
    if len(text) <= limit:
        return text
    head = int(limit * 0.7)
    tail = limit - head - len(TRUNCATION_MARKER)
    if tail <= 0:
        return text[:limit]
    return text[:head] + TRUNCATION_MARKER + text[-tail:]


#: A line has to be at least this long to be counted as prose rather than as a
#: navigation label. `INSIGHTS`, `< Back`, `Terms & Conditions` and
#: `© 2026 — Copyright` are what a teaser card is made of; a sentence somebody
#: wrote is longer. Measured in *characters* rather than words on purpose — a
#: word count scores every Chinese-language article at zero, and refusing a real
#: 4,392-character article as `thin_content` would record a false reason.
_PROSE_LINE_CHARS: Final = 60

#: Below this much prose, a page is navigation furniture and is refused before it
#: costs an LLM call.
#:
#: **Why a floor is needed.** A fetch that returns 200 and 600 characters of
#: chrome is not an article, but nothing checked, so the model was handed a
#: teaser card, invented a plausible project from the title, and then *every*
#: quote failed — `company / city / county / state / phase` refused together.
#: `build_records` then restored the identity fields from the ungated values and
#: wrote a row anyway, with zero confirmed fields.
#:
#: **Why 200, and why on prose rather than on raw length.** Measured over the 544
#: cached articles that could be matched to a URL:
#:
#: * Raw length cannot draw the line. A real Meta 8-K excerpt is 590 characters
#:   and an Applied Digital teaser card is 598 — 8 apart, with the *shorter* one
#:   genuine.
#: * Prose separates them cleanly. The same 8-K scores 553; all 15 cached Applied
#:   Digital campus-update cards score 74, being one site-wide banner line
#:   ("Applied Digital has signed a 210 MW lease at Delta Forge 2… Read More >>")
#:   — which is exactly the sentence the model was inventing projects out of.
#: * It cannot fire on the main corpus: 246 trade-press articles, the thinnest
#:   3,025, which is 15x this floor.
#: * It cannot fire on real filings either, which was the stated risk: of 115
#:   cached SEC filings only one falls below — a bare quarterly revenue table
#:   with no sentence in it. The shortest genuine one clears the floor 2.8x over.
#:
#: 20 of the 544 are refused, and every one was read: 17 nav-only operator pages,
#: an 8-character stub, that revenue table, and one Chinese wire newsflash. The
#: margin above is thinner than the margin below — the next genuine page up
#: scores 269 — so raising this without repeating the measurement is not safe.
#:
#: **The one known asymmetry.** A character floor is stricter for Chinese, where
#: the same meaning fits in roughly a third of the characters, and the three
#: Chinese-language reposts in the corpus score 180, 269 and 282 against an
#: English median in the thousands. Accepted rather than corrected: the measure
#: was chosen over a word count precisely so those pages score honestly instead
#: of zero, and a Chinese repost is a source this pipeline can barely use anyway
#: — `looks_english` refuses its summary fields and its phase wording, and no
#: quantity pattern matches its numerals. A per-script floor would be the fix if
#: that ever stops being true.
#:
#: That judgement — barely usable, so harmless — did not survive the data. Such a
#: page is now refused before the call anyway, by `looks_english` (see
#: `extract_one`), because what the gate lets through is the identity: of 70 stored
#: citations from Chinese-language pages, 68 carried a "confirmed" city — "孟菲斯"
#: for Memphis, "Salien" for Saline — and seven rows rested on nothing else, every
#: one a garbled duplicate of a campus already held under its English name.
#: A refusal is recorded as `thin_content`, which is visible in
#: `tracker queue --failed` and retried by `--retry-failed`, so a page a site
#: later serves in full is recoverable rather than lost.
MIN_PROSE_CHARS: Final = 200


def prose_length(text: str) -> int:
    """Characters of `text` that sit in lines long enough to be sentences."""
    return sum(
        len(stripped)
        for line in text.splitlines()
        if len(stripped := line.strip()) >= _PROSE_LINE_CHARS
    )


def _normalize_for_match(text: str) -> str:
    """Fold whitespace, unicode and quote style, for substring comparison."""
    folded = unicodedata.normalize("NFKC", text)
    folded = (
        folded.replace("“", '"')
        .replace("”", '"')
        .replace("‘", "'")
        .replace("’", "'")
        .replace("–", "-")
        .replace("—", "-")
    )
    return re.sub(r"\s+", " ", folded).strip().lower()


def _contains_word(haystack: str, needle: str) -> bool:
    """`needle` in `haystack` as a whole run of words, not as a fragment of one.

    A bare substring test confirmed `company="Meta"` from "the metaverse campus in
    Abilene" and from "a metal plant in Texas" — a company the article never named,
    on a column that is `FILL_ONLY` (so nothing downstream ever corrects it) and
    that decides the row's `dedup_key`. Both sides arrive already folded by
    `_normalize_for_match`; an empty needle matches nothing, so a missing value
    cannot confirm itself.
    """
    if not needle:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None


def _normalize_with_offsets(text: str) -> tuple[str, list[int]]:
    """Normalize, and keep an index back to the original for every character.

    Needed because a recovered quote must be shown in the article's own words —
    capitalisation and all — and the match is found in the normalized form. NFKC
    can change a character's width, so this folds one character at a time and
    keeps only the first source index for each result character; that is enough
    to bound a span, which is all the caller needs.
    """
    out: list[str] = []
    index: list[int] = []
    pending_space = False
    for position, char in enumerate(text):
        folded = unicodedata.normalize("NFKC", char)
        folded = (
            folded.replace("“", '"')
            .replace("”", '"')
            .replace("‘", "'")
            .replace("’", "'")
            .replace("–", "-")
            .replace("—", "-")
        ).lower()
        if folded.isspace() or not folded:
            pending_space = bool(out)
            continue
        if pending_space:
            out.append(" ")
            index.append(position)
            pending_space = False
        for character in folded:
            out.append(character)
            index.append(position)
    return "".join(out), index


#: A recovered run must be at least this many characters, and at least this much
#: of the quote the model offered.
#:
#: **Why recovery exists at all.** Measured over 131 real evidence quotes from 8
#: cached articles, 33 failed exact containment — and the dominant reason was not
#: fabrication. The model resolves references while quoting: the article says
#: "The campus is a single building comprising two data halls that serve as a
#: 16.5 MW data center" and the model writes "The *Austin* campus is a single
#: building…", substituting the name for the pronoun. Helpful for a reader,
#: fatal for a substring test, and it was costing real capacity figures.
#:
#: **Why it is still safe.** The run itself must be verbatim, the *article's* text
#: is what gets stored rather than the model's edit, and `_stated_in` then runs
#: against that stored text — so a value still has to be evidenced by words
#: somebody actually published. Tuned against a negative control: every quote was
#: also tested against an unrelated article, and at these thresholds not one
#: crossed. 27 of the 33 came back; acceptance went from 75% to 95%.
MIN_RUN_CHARS: Final = 40
MIN_RUN_FRACTION: Final = 0.5

#: An exact copy is accepted at any length from here up — a table line, a dateline,
#: a company's legal name. The run floors above were written for *edited* quotes
#: and were being applied to exact ones too, so every caller that went straight to
#: `_verbatim_run` (milestones, parties, the agent, the obstacle re-check) refused
#: "Denver, CO - November 28, 2018" and "Broderick Acquisition Company, LLC" while
#: the field gate, which tests containment first, accepted the same strings. In a
#: replay of 40 articles, 46 of 461 quotes were exact and shorter than 40
#: characters. Below five characters a match is a bare token — "2022", "$5M" — and
#: says nothing about where in the article it sat.
MIN_EXACT_CHARS: Final = 5

#: An edited quote is also accepted when the article's own words cover this much of
#: it, counted over every matching piece rather than the single longest one. One
#: changed word in the middle of a sentence split it into two halves that each
#: missed `MIN_RUN_FRACTION` ("Core Scientific is a leader in digital
#: infrastructure…", 106 of 226 characters), and a short table line could never
#: reach `MIN_RUN_CHARS` at all ("Dalton, GA ~175 MW Est. completion early 2027",
#: 35 of 45). The pieces must lie in order inside one window the length of the
#: quote, so scattered common words cannot add up. Twenty characters, not fifteen:
#: at fifteen, "expansion in VA" matched generic text in an unrelated article.
#: Measured against unrelated articles on about 2,500 edited quotes (see
#: `docs/design-decisions.md`); the cases are pinned in `tests/test_quote_repair.py`.
MIN_COVERAGE: Final = 0.85
MIN_COVERED_CHARS: Final = 20

#: Matching pieces shorter than this do not count toward coverage: two or one
#: characters in common is what any two English sentences have.
_MIN_PIECE: Final = 3


#: How much of a rejected quote to put in the log. Long enough to recognise the
#: sentence and judge the refusal, short enough that a wall of them stays readable.
_LOGGED_QUOTE_CHARS: Final = 160


def _for_log(quote: str) -> str:
    """A quote flattened to one readable line for a warning."""
    flat = re.sub(r"\s+", " ", quote).strip()
    if len(flat) <= _LOGGED_QUOTE_CHARS:
        return flat
    return flat[: _LOGGED_QUOTE_CHARS - 1] + "…"


class _Run(NamedTuple):
    """What the article really contains of an offered quote.

    `text` is the recovery — the article's own words — and is None when the
    longest run cleared neither floor, which is what a fabricated quote looks
    like. `chars` and `of` survive that refusal deliberately: the rejection log
    has to say *how close* the quote came, and recomputing the match to find out
    would pay for the expensive part twice on the path that is already failing.
    """

    text: str | None
    chars: int
    of: int

    def shortfall(self) -> str:
        """The refusal in the form the log wants: `best run 31 of 88 chars, 35%`."""
        share = self.chars / self.of if self.of else 0.0
        return f"best run {self.chars} of {self.of} chars, {share:.0%}"


def _verbatim_run(quote: str, article: str) -> _Run:
    """The article's own words for what of `quote` it really contains.

    Three ways in, strictest first: the quote is an exact copy
    (`MIN_EXACT_CHARS`); one unbroken stretch of it is (`MIN_RUN_CHARS`,
    `MIN_RUN_FRACTION`); or its matching pieces together cover nearly all of it
    (`MIN_COVERAGE`). Whichever admits it, what comes back is the article's own
    sentence around the match, never the model's text.
    """
    normalized_quote = _normalize_for_match(quote)
    if not normalized_quote:
        return _Run(None, 0, 0)
    length = len(normalized_quote)
    haystack, offsets = _normalize_with_offsets(article)

    exact = haystack.find(normalized_quote)
    if exact != -1:
        run = _Run(None, length, length)
        if length < MIN_EXACT_CHARS:
            return run
        return _sentence_of(article, offsets, exact, exact + length, run)

    match = difflib.SequenceMatcher(
        None, normalized_quote, haystack, autojunk=False
    ).find_longest_match(0, length, 0, len(haystack))
    run = _Run(None, match.size, length)
    if match.size >= MIN_RUN_CHARS and match.size / length >= MIN_RUN_FRACTION:
        return _sentence_of(article, offsets, match.b, match.b + match.size, run)

    span = _covered_span(normalized_quote, haystack, match)
    if span is None:
        return run
    covered = _sentence_of(article, offsets, span[0], span[1], run)
    # Coverage is counted in characters, and a number is a few of them: "broke
    # ground on the site in 2024" covers 97% of an article sentence that says 2023.
    # A milestone is not re-checked against its sentence the way a field value is,
    # so an edit that changed a figure would be credited with the article's other
    # one. Every number the model wrote has to be in the sentence it gets.
    if not _numbers_in(quote) <= _numbers_in(covered.text or ""):
        return run
    return covered


def still_states(article: str) -> Callable[[str], bool]:
    """Whether `article` still contains a sentence stored from an earlier reading.

    How `tracker losses` tells a value an article withdrew from one a re-read merely
    left out. A stored quote is the article's own words — the gate
    keeps the recovery, never the model's text — so containment is the usual answer,
    and the gate's own match covers whitespace or punctuation the page has since
    re-rendered.
    """
    haystack = _normalize_for_match(article)

    def holds(quote: str) -> bool:
        normalized = _normalize_for_match(quote)
        if not normalized:
            return False
        return normalized in haystack or _verbatim_run(quote, article).text is not None

    return holds


def _numbers_in(text: str) -> set[str]:
    """The figures in `text`, thousands separators dropped: "1,200" is "1200"."""
    return {token.replace(",", "") for token in re.findall(r"\d+(?:[.,]\d+)*", text)}


def _covered_span(
    normalized_quote: str, haystack: str, anchor: difflib.Match
) -> tuple[int, int] | None:
    """Where in `haystack` the pieces of an edited quote lie, if they cover enough.

    The window is the quote's own length around its longest matching stretch, with
    a little slack for a word the model added or dropped, so the pieces have to sit
    where the sentence is rather than anywhere in the article.
    """
    length = len(normalized_quote)
    if length < MIN_COVERED_CHARS or anchor.size < _MIN_PIECE:
        return None
    slack = max(20, length // 5)
    low = max(0, anchor.b - anchor.a - slack)
    high = min(len(haystack), anchor.b + (length - anchor.a) + slack)
    pieces = [
        piece
        for piece in difflib.SequenceMatcher(
            None, normalized_quote, haystack[low:high], autojunk=False
        ).get_matching_blocks()
        if piece.size >= _MIN_PIECE
    ]
    if not pieces or sum(p.size for p in pieces) / length < MIN_COVERAGE:
        return None
    return low + pieces[0].b, low + pieces[-1].b + pieces[-1].size


#: A match that fills this much of its own line is that line — a table row, a
#: dateline, a caption — and is returned as it stands. Widening to sentence edges is
#: for prose; a row has no full stop, so widening ran on into the next rows.
_WHOLE_LINE: Final = 0.8


def _sentence_of(article: str, offsets: list[int], start: int, end: int, run: _Run) -> _Run:
    """`run` carrying the article's own sentence (or line) around a normalized span."""
    start, end = offsets[start], offsets[end - 1] + 1
    line_start = article.rfind("\n", 0, start) + 1
    line_end = article.find("\n", end)
    line_end = len(article) if line_end == -1 else line_end
    line = article[line_start:line_end].strip()
    # Only when the whole quote lies on that line: hard-wrapped prose puts the first
    # part of a two-sentence quote on one line, and stopping there drops the figure.
    if line and (end - start) / len(line) >= _WHOLE_LINE and end - start >= 0.9 * run.of:
        return run._replace(text=re.sub(r"\s+", " ", line))
    start, end = _widen_to_sentence(article, start, end)
    # Collapse the wrapping. Filings and PDF-derived text carry hard newlines
    # mid-sentence, and a quote rendered with them looks broken in the drawer.
    return run._replace(text=re.sub(r"\s+", " ", article[start:end]).strip())


#: How far either side of a matched run to look for a sentence boundary. Enough
#: to pick up a clause the model dropped, short enough that a quote stays a quote.
_WIDEN_BY: Final = 160

#: A full stop that really ends a sentence, tolerating any wrapping after it.
_SENTENCE_END: Final = re.compile(r"[.!?](?=\s)")


def _widen_to_sentence(article: str, start: int, end: int) -> tuple[int, int]:
    """Grow a span outward to sentence edges, staying inside the article.

    Without this a run can stop mid-number. Observed: "…the offering was $" —
    the model wrote "$1,300.0 million", the article breaks the line inside the
    figure, and the longest common run ends at the dollar sign. The quote is then
    real but no longer evidences the value it was cited for, so `_stated_in`
    drops it anyway and the recovery bought nothing.

    Safe because everything added is the article's own text; widening cannot
    introduce a word nobody published.

    **It stops at the sentence the span is in.** A span that already ends a sentence
    is left there, and neither edge crosses a paragraph break. Both used to happen:
    a quote copied whole, full stop included, came back with the *next* sentence
    appended, and a heading with no full stop ran on into the paragraph below it.
    The obstacle and milestone checks read this sentence for what it says, so a
    neighbour's words were evidence the quote never gave — "Residents plan to sue"
    after a sentence about a rezoning vote made that sentence an objection.
    """
    # `[.!?]` followed by *any* whitespace, not ". " — fetched articles are hard
    # wrapped, so most sentences end at ".\n" and a literal ". " misses them.
    before = article[max(0, start - _WIDEN_BY) : start]
    ends = list(_SENTENCE_END.finditer(before))
    edge = max(ends[-1].end() if ends else -1, before.rfind("\n\n") + 2 if "\n\n" in before else -1)
    if edge != -1:
        start -= len(before) - edge

    if not _ends_sentence(article, end):
        after = article[end : end + _WIDEN_BY]
        found = _SENTENCE_END.search(after)
        paragraph = after.find("\n\n")
        if found and (paragraph == -1 or found.start() < paragraph):
            end += found.start() + 1  # keep the full stop, drop the whitespace
        elif paragraph != -1:
            end += paragraph
    return start, end


#: Closing quotation marks and brackets that may follow a sentence's full stop.
_CLOSERS: Final = "\"'”’)]"


def _ends_sentence(article: str, end: int) -> bool:
    """Whether `article[:end]` stops exactly at the end of a sentence."""
    head = article[max(0, end - 8) : end].rstrip(_CLOSERS)
    return bool(head) and head[-1] in ".!?" and (end == len(article) or article[end].isspace())


#: Article wording that evidences each phase.
#:
#: `phase` is the one tracked field that is a *judgement* rather than a value
#: copied out of the text: an article says "broke ground", never
#: `phase: construction`. Asking for a quote containing the literal word
#: discarded 60 of 90 correct classifications, and because `phase` is NOT NULL
#: every one of them silently became the `announced` default — so the stored
#: phase distribution was an artefact of the gate, not of the projects.
#:
#: Consulted only from `_stated_in`, and therefore only reachable because `phase` is
#: *not* in `_SUMMARY_FIELDS`. While it was, any quote the model labelled `phase`
#: skipped this table entirely — see that set's docstring.
#:
#: **A missing word moves a row backwards.** Every night re-reads articles a
#: superseded prompt read, and a re-read replaces the citation's claims: a sentence
#: this table cannot read turns a confirmed phase into a 待确认 one, and since quoted
#: claims outrank unquoted ones an older quoted phase takes the row back. On the
#: 2026-10-21 copy of production, 73 of 312 confirmed `operational` claims and 44
#: of 729 `construction` ones would have been refused by a fresh read — "has been
#: operating since April 2023", "is now online", "announced the completion of
#: COL4", "has broken ground", "breaks ground on third building", "is currently
#: building". Those wordings are entries now; all are past or present tense, so a
#: forecast ("is expected to be online") still reads nothing.
_PHASE_EVIDENCE: dict[str, tuple[str, ...]] = {
    "announced": ("announce", "plans to", "proposed", "propose", "unveil", "will build"),
    "permitting": ("permit", "zoning", "rezon", "entitlement", "application", "approval"),
    "construction": (
        "under construction",
        "construction",
        "broke ground",
        "break ground",
        "breaking ground",
        "breaks ground",
        "broken ground",
        "groundbreaking",
        "being built",
        "underway",
        # Spaced: matched as text, "this building is full" holds "is building".
        " is building",
        " are building",
        "currently building",
        "building out",
        "site work",
        "work began",
        "work has begun",
        "began work",
        "started work",
    ),
    "operational": (
        "operational",
        "came online",
        "comes online",
        "went live",
        "is live",
        "now live",
        "is online",
        "are online",
        "now online",
        "online since",
        "energiz",
        "in service",
        "opened",
        "now serving",
        "been serving",
        "in operation",
        "operating since",
        "has been operating",
        "now operates",
        "now operating",
        "operating data cent",
        "currently houses",
        # Not "been commissioned": "has not yet been commissioned" holds it.
        "has been commissioned",
        # Completion only of the building. "completion of" alone read "an estimated
        # completion of Mar 2027" and "a customary completion guarantee" as done;
        # "were completed" read a county's "approval steps were completed", and
        # "construction is complete" is nearly always "once construction is complete".
        "completed construction",
        "construction was completed",
        "construction has been completed",
        "phase was completed",
        "announced the completion of",
    ),
    "paused": ("paused", "on hold", "halted", "suspend", "shelved"),
    "cancelled": ("cancel", "scrapped", "abandon", "withdrew", "withdrawn", "terminated"),
    # An authority said no: "supervisors on Wednesday rejected plans", "the board
    # denied preliminary plans for 5 data center sites".
    "denied": (
        "denied",
        "denies",
        "denial",
        "rejected",
        "rejects",
        "voted down",
        "voted against",
        "voted to deny",
        "turned down",
        "vetoed",
    ),
}

#: The phases a sentence about growing something that already exists cannot put a
#: site at. "Cyxtera announced 1.6-megawatt and 2-megawatt capacity expansions in its
#: existing Silicon Valley (SFO1) and Chicago facilities" names the verb `announced`
#: — and says, in the same breath, that the facilities exist. Read as the campus's
#: phase, it outranked a directory's "Operating" once quoted claims came first, and
#: Cyxtera's SFO4 (#49) went from operational to announced, then to construction on
#: a 2021 tranche (2026-10-20). An expansion is announced; the site it expands is not.
_EARLY_PHASES: Final = frozenset({"announced", "permitting"})

#: Growing something: the first half of the test.
_EXPANSION_WORDING: Final = re.compile(
    r"\b(?:expan(?:d|ds|ded|ding|sion|sions)|extension|additional|upgrad(?:e|es|ed|ing))\b"
)

#: That the *site* already exists: the second half. Both must be in the sentence —
#: "proposed next to an existing substation" names nothing being grown, and stays
#: `announced`. And "existing" only counts within a few words of a facility: on the
#: 2026-10-21 copy of production, "upgrade existing transmission infrastructure" was
#: the one sentence of five that a bare "existing" refused wrongly — the grid exists,
#: the campus is announced.
_EXISTING_WORDING: Final = re.compile(
    r"\bexisting(?:\W+\w+){0,6}?\W+(?:data\W?cent(?:er|re)s?|campus(?:es)?|facilit(?:y|ies)"
    r"|sites?|buildings?|operations|footprint|presence)\b"
    r"|\b(?:operational|in operation|currently operat\w*|already operat\w*)\b"
)


def _grows_an_existing_site(low: str) -> bool:
    """Whether a lower-cased sentence is about expanding something already built."""
    return bool(_EXPANSION_WORDING.search(low) and _EXISTING_WORDING.search(low))


#: Construction that has not started: "construction of the first phase to commence in
#: late 2026", "before construction can begin", "will begin construction". The bare
#: word `construction` in `_PHASE_EVIDENCE` read every one of these as a campus being
#: built. Past and present tense ("construction began", "is under construction") are
#: untouched.
_FUTURE: Final = (
    r"(?:will|would|could|may|is to|are to|plans? to|planning to|expects? to|aims? to|"
    r"(?:is |are |was |were )?(?:expected|scheduled|slated|planned|set|due|anticipated) to)"
)
_CONSTRUCTION_TO_COME: Final = re.compile(
    rf"\b{_FUTURE} (?:begin|start|commence)\s+construction\b"
    rf"|\bconstruction\b[^.;]{{0,60}}?\b{_FUTURE} (?:begin|start|commence)\b"
    r"|\bbefore construction (?:can|could|may|will) (?:begin|start)\b"
    r"|\bcalls? for (?:the )?construction\b[^.;]{0,60}?\bto (?:begin|start|commence)\b"
)

#: Construction that has happened, which outweighs any future clause beside it:
#: "has broken ground on two of the three facilities, with construction of the third
#: due to commence".
_CONSTRUCTION_UNDER_WAY: Final = re.compile(
    r"\b(?:broke|broken|breaks) ground\b|\bunder construction\b|\bunderway\b|"
    r"\b(?:began|begun|started) (?:construction|work|building)\b|"
    r"\bconstruction (?:began|has begun|started|is (?:under ?way|ongoing|progressing))\b"
)

#: A power plant, a pipeline or the grid: what is under construction when a sentence
#: names one of these and no data center. "Tallgrass is developing an associated
#: natural gas power hub, which Laramie County said was already under construction"
#: put Google's Cheyenne campus at construction; its own stage was land-use approval.
_PLANT_WORDING: Final = re.compile(
    r"\b(?:power (?:plant|station|hub|project|facility)|generating (?:station|plant|facility)|"
    r"gas[- ]fired|natural[- ]gas (?:plant|facility|power|generation|hub)|gas turbines?|"
    r"turbines|substation|transmission line|pipeline|microgrid|generation facility|"
    r"solar (?:farm|project)|battery storage)\b"
)
_CAMPUS_WORDING: Final = re.compile(
    r"\b(?:data[- ]?cent(?:er|re)s?|campus|hyperscale|ai factory|computing|servers?|"
    r"capacity|it load|buildings?|facilit(?:y|ies))\b"
)

#: The plant supplies the campus rather than being what is built: "powered by a
#: 400MW Oncor substation", "running temporary gas turbines".
_SUPPLYING: Final = re.compile(
    r"\b(?:powered by|supplied by|served by|fed by|supported by|running|runs on|"
    r"delivering|adjacent|next to|near|beside|co-?located)\b"
)


#: An authority saying no, and the developer saying it has given up. A stop whose
#: sentence has the first and not the second is a refusal, not a cancellation
#: (`denied`, migration 0055).
_REFUSAL_WORDING: Final = re.compile(
    r"\b(?:denied|denies|denial|rejected|rejects|voted (?:down|against|to deny|to reject)|"
    r"turned down|vetoed)\b"
)
_GAVE_UP_WORDING: Final = re.compile(
    r"\b(?:cancel\w*|scrapped|abandon\w*|withdr[ae]w\w*|terminated|pulled out|dropped (?:its|the) plans?)\b"
)


def stop_is_a_refusal(low: str) -> bool:
    """Whether a lower-cased stop sentence says an authority refused the campus.

    "Pinal County supervisors on Wednesday rejected plans to build La Osa" is not the
    developer cancelling; "the county denied the rezoning and the developer withdrew"
    is, and stays `cancelled`.
    """
    return bool(_REFUSAL_WORDING.search(low) and not _GAVE_UP_WORDING.search(low))


def construction_not_of_the_campus(low: str) -> bool:
    """Whether a lower-cased sentence's construction is not this campus being built.

    Either it has not started (`_CONSTRUCTION_TO_COME`), or what is being built is a
    power plant, a pipeline or the grid and the sentence names no data center
    (`_PLANT_WORDING` without `_CAMPUS_WORDING`). Measured on the 2026-11-11 answer
    key: two verified permitting campuses read as under construction this way.
    """
    if _CONSTRUCTION_UNDER_WAY.search(low) and not _PLANT_WORDING.search(low):
        return False
    if _CONSTRUCTION_TO_COME.search(low) and not _CONSTRUCTION_UNDER_WAY.search(low):
        return True
    return bool(
        _PLANT_WORDING.search(low)
        and not _CAMPUS_WORDING.search(low)
        and not _SUPPLYING.search(low)
    )


#: Article wording that evidences each risk category.
#:
#: Same mechanism and same reason as `_PHASE_EVIDENCE` above. A risk category is a
#: *classification*, not a value copied out of the text: an article says "the county
#: board rejected the rezoning", never `category: community_opposition`. Requiring
#: the category name to appear verbatim would discard every correct classification,
#: which is exactly what happened to the old free-text `blocker` field — a
#: paraphrase can never be a verbatim substring, so the stricter gate was taking its
#: coverage to zero.
#:
#: What is gated is the pairing: the quote must be real (verified against the
#: fetched article) AND must contain wording for the category claimed. A model that
#: labels an unrelated sentence `water` gets nothing through.
#:
#: **Each entry is words in their dictionary form**, matched by
#: `_risk_quote_supports` against every inflection of each word (`_word_forms`). An
#: entry of several words needs all of them within a few words of each other, in
#: either order; `a|b` is either word in that place. Until 2026-10-19 these were raw
#: substrings, and a substring knows nothing about English. "approval" never matched
#: "approved", so "The water-rights change application has only been filed, not
#: approved" was refused as a permitting obstacle; "power constraint" never matched
#: "the binding constraint is firm power on a schedule the grid alone could not
#: meet". That night the nightly check confirmed 2 of 26 obstacles, and 131 of the
#: 159 obstacles it had ever left undecided had been decided by the model and then
#: refused here. A substring also matched inside other words — "sue" in "issue",
#: "epa" in "ratepayers", "lease" in "released", "loan" in "Sloan" — and 19 of the
#: 701 confirmed obstacles on that night's copy of production had passed only so.
#:
#: The grid entries are the widest, and the reason is measured: three in four grid
#: obstacles on 2026-10-19 were 待确认, because a grid "under strain", "constrained",
#: or with "a seven-year wait" for power matched none of the fixed phrases.
#:
#: **The lists are the plain words the press uses, not the trade's.** On 2026-10-20,
#: with inflections fixed, the nightly check still confirmed 5 of 40: in 31 the model
#: had found the sentence and this table refused it. Asked again, 27 offered a
#: sentence, and 20 of those stated the obstacle in words no entry held — "grid
#: connection delays" where the table knew "interconnect", "the administrative pause"
#: where it knew "moratorium", the "Planning Board", the "County Commissioners", a
#: "Notice of Violation", an "annexation agreement", "ERCOT", "peak winter demand",
#: "companies to occupy the buildings", a "single counterparty", "opponents" and a
#: "ballot", "a lack of gas pipeline". Those words are entries now, as pairs where one
#: word alone would read too much ("pipeline" is also a sales pipeline, "pause" also a
#: financing pause). The other seven do not say the obstacle at all — "Discussions
#: could change or end", "because of the Dominion situation", "needs both" — and are
#: still refused.
_RISK_EVIDENCE: dict[str, tuple[str, ...]] = {
    "grid_capacity": (
        "grid capacity",
        "grid|power|electricity|energy|capacity "
        "constraint|constrain|strain|shortage|shortfall|scarce|lack",
        "insufficient power|capacity",
        "not enough power|capacity",
        "grid|utility|power|electricity|energy|interconnect|connection "
        "queue|wait|backlog|delay|timeline",
        "power|electricity available|availability|unavailable",
        "queue position",
        "load growth",
        "cannot supply",
        "curtail",
        "outage",
        "interconnect",
        "grid connect|hookup",
        "powered capacity|land|site|shell|space",
        "peak demand|load",
        "large load",
        "load request",
        # The grid operators by name: a sentence about their process is about the grid.
        "ercot|pjm|miso|caiso|nyiso",
    ),
    "transmission": (
        "transmission",
        "substation",
        "power line",
        "kilovolt",
        "kv line",
        "upgrade the grid",
        "interconnect",
        "energize|energise",
        "grid connect|hookup",
        # Fuel for on-site power is delivered too; a pipeline alone is also a sales one.
        "gas pipeline",
    ),
    "permitting": (
        "permit",
        "zoning",
        "rezone",
        "entitlement",
        "approve",
        # Denied or rejected only when what was refused is something that needs
        # approval: a judge denying a motion, or a tenant rejecting a lease, is not.
        "deny|reject application|request|permit|rezone|zoning|variance|proposal|plan|"
        "project|exemption|development|campus|facility|center|site|appeal",
        "variance",
        "moratorium",
        # A pause only with what is paused. Not "development": "halted development,
        # citing a customer request" and "...citing capital constraints" are an offtake
        # and a financing obstacle, and passed as permitting with it.
        "pause|freeze|halt|hold|ban administrative|permit|application|zoning|rezone",
        "special use",
        "land use",
        "planning commission|board|department|staff|director",
        "board of supervisors",
        "county|city|town|township|parish|village commission|commissioner|board|supervisor",
        "army corps",
        "council|councilman|councilwoman|councilmember|councilmen|councilwomen",
        "annex",
        "violate",
        "stop work",
        "compliance",
        "positive declaration",
        # Review, not impact: "opponents cite concerns over environmental impacts" is
        # opposition, and was read as a permitting step.
        "environmental review|assessment",
        "regulatory commission|approval|review|filing|proceeding|condition",
        # Three words: "utility work or commissioning" is not a regulator.
        "public utility|utilities|service commission",
        "ferc",
    ),
    "environmental": (
        "environmental",
        "air quality",
        "air permit",
        "clean air",
        "emission",
        "wetland",
        "endangered",
        "impact statement",
        "epa",
        "pollute|pollutant",
        "runoff",
        "erosion",
        "sediment",
        "silt",
        "mud",
        "dust",
        # The environmental law groups by name, which a sentence often gives instead.
        "earthjustice",
        "selc",
        "sierra club",
    ),
    "equipment_supply": (
        "transformer",
        "switchgear",
        "chiller",
        "cooling equipment",
        "turbine",
        "generator",
        "lead time",
        "supply chain",
        "shortage",
        "backlog",
        "delivery",
        "equipment scarce|scarcity|shortage|delay",
    ),
    "chip_supply": (
        "chip|chipmaker|microchip",
        "gpu",
        "accelerator",
        "semiconductor",
        "nvidia",
        "allocation",
        "silicon",
    ),
    "financing": (
        "finance",
        "fund|fundraise",
        "capital",
        "equity",
        "investor",
        "lender",
        "debt",
        "loan",
        "bankrupt|bankruptcy",
        "cost overrun",
        "budget",
    ),
    "offtake": (
        "tenant",
        "customer",
        "buyer",
        "lease",
        "offtake",
        "pre-lease",
        "prelease",
        "commitment",
        "speculative",
        # With what is occupied: "certificates of occupancy" are a permit, and the
        # students "who occupy the adjacent campus" are neighbours.
        "occupy|occupant building|space|facility|hall|suite",
        "counterparty",
        "contract|agreement end|expire|terminate|cancel|exit",
    ),
    "community_opposition": (
        "oppose",
        "opponent",
        "ballot",
        "resident",
        "neighbor|neighbour|neighborhood|neighbourhood",
        "lawsuit",
        "sue",
        "litigate",
        "legal action|challenge",
        "referendum",
        "petition",
        "protest",
        "noise",
        "backlash",
        "object",
    ),
    "water": (
        "water|groundwater|wastewater|stormwater|freshwater|waterway|watershed",
        "aquifer",
        "gallon",
        "drought",
        "discharge",
        "evaporate|evaporative",
    ),
    # `unclassified` is deliberately absent: it exists for a human assertion via
    # `ingest manual` and for the 0004 backfill. The extractor must classify, or the
    # row cannot be aggregated and the table has no purpose.
}

#: Endings English builds on a word the obstacle vocabulary names: the inflections
#: ("approved", "approving") and the nouns, adjectives and adverbs on the same stem
#: ("approval", "opposition", "rejection", "curtailment", "residential", "noisy",
#: "financially"). Generated rather than reduced: every spelling a table word
#: accepts is listed by `_word_forms`, so a word in the article either is one of
#: them or is not — nothing is trimmed until two unrelated words meet. "lease"
#: never reaches "least", and "oppose" never reaches "opposite".
_WORD_ENDINGS: Final = (
    "s", "es", "ed", "ing", "ings",
    "al", "als", "ial", "ials", "ly", "ially",
    "ion", "ions", "ition", "itions", "ation", "ations",
    "ment", "ments",
    "er", "ers", "or", "ors",
    "y",
)  # fmt: skip

#: Small words a phrase may be written with and an article may put between its
#: words — "upgrade the grid", "strain on our grid", "the state's grid" — counted
#: as nothing.
_FILLER: Final = frozenset(
    {
        "a", "an", "the", "of", "to", "for", "in", "on", "at", "by", "with", "and", "or",
        "is", "are", "was", "were", "be", "been", "this", "that", "from", "as",
        "its", "it", "their", "our", "his", "her", "s",
    }
)  # fmt: skip

#: How many other words may sit between the words of an entry. Two lets "the binding
#: constraint is firm power" state a power constraint and "a further strain on the
#: electrical grid" state grid strain; words further apart than that are two thoughts.
_PHRASE_GAP: Final = 2


@lru_cache(maxsize=1024)
def _word_forms(word: str) -> frozenset[str]:
    """Every spelling `word` may take in an article, for the evidence tables.

    A final silent e is dropped before an ending ("approve" -> "approval"), a final
    consonant after one vowel may double ("permit" -> "permitted"), a final y after
    a consonant becomes i or ie ("deny" -> "denies", "denied", "denial"), and any of
    them may carry "un" ("unpermitted", "unfunded").
    """
    forms = {word, word + "s", word + "d"}
    if len(word) > 2 and word.endswith("y") and word[-2] not in "aeiou":
        root = word[:-1]
        forms |= {root + "ies", root + "ied", word + "ing", root + "ial", root + "ials"}
    else:
        root = word[:-1] if word.endswith("e") and len(word) > 2 else word
        roots = {root}
        if re.search(r"(?:^|[^aeiou])[aeiou][bdgklmnprt]$", root):
            roots.add(root + root[-1])
        forms |= {stem + ending for stem in roots for ending in _WORD_ENDINGS}
    return frozenset(forms | {"un" + form for form in forms})


@lru_cache(maxsize=32)
def _risk_terms(category: str) -> tuple[tuple[frozenset[str], ...], ...]:
    """`_RISK_EVIDENCE[category]`: per entry, per place, every spelling that fills it."""
    return tuple(
        tuple(
            frozenset().union(*(_word_forms(word) for word in place.split("|")))
            for place in re.findall(r"[a-z0-9|]+", entry)
            if place not in _FILLER
        )
        for entry in _RISK_EVIDENCE.get(category, ())
    )


def _words(text: str) -> list[str]:
    """The words of `text` that carry meaning, lower-cased, in order."""
    return [w for w in re.findall(r"[a-z0-9]+", _normalize_for_match(text)) if w not in _FILLER]


def _states_term(words: list[str], term: tuple[frozenset[str], ...]) -> bool:
    """Whether `words` fill every place of `term`, close together, in any order."""
    if len(term) == 1:
        return any(word in term[0] for word in words)
    hits = sorted(
        (at, place) for place, forms in enumerate(term) for at, w in enumerate(words) if w in forms
    )
    reach = len(term) + _PHRASE_GAP
    for index, (at, _) in enumerate(hits):
        if len({place for later, place in hits[index:] if later < at + reach}) == len(term):
            return True
    return False


#: Quantity expressions to hunt for inside a verified quote, per field.
#:
#: Each allows a hyphen between the amount and its unit — "a 300-megawatt campus",
#: "a $2-billion project" — which is how news prose writes a figure that qualifies a
#: noun. Without it the gate refused the very sentence that stated the value.
_MW_EXPR = re.compile(r"[\d][\d.,]*(?:-|\s*)(?:mw|gw|megawatt|gigawatt)s?\b", re.I)
_MONEY_EXPR = re.compile(
    r"(?:us)?\$\s?[\d][\d.,]*(?:-(?=[a-z])|\s*)(?:billion|million|bn|b|m)?\b|"
    r"[\d][\d.,]*(?:-|\s*)(?:billion|million)\s*dollars?\b",
    re.I,
)


def _date_expr(year: str) -> re.Pattern[str]:
    """The date wordings `_stated_in` reads, for years matching `year`."""
    return re.compile(
        rf"\b(?:q[1-4]\s*(?:of\s*)?{year}|"
        r"(?:early|mid|late|end of|beginning of|start of|first half of|second half of|"
        rf"spring|summer|fall|autumn|winter)\s+{year}|"
        rf"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{{1,2}},?\s+{year}|"
        rf"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+{year}|"
        rf"{year}-\d{{2}}-\d{{2}}|"
        rf"{year})\b",
        re.I,
    )


#: Every year a tracked date can be: 1980 to 2049. This read only 2020-2049, so
#: "since breaking ground in 2017" or "completed in Q4 2019" could never evidence
#: a date and every older campus's dates stayed 待确认 however plainly stated.
_DATE_EXPR = _date_expr(r"(?:19[89]\d|20[0-4]\d)")

#: Recent years only, for `edgar`'s paragraph scoring, where a recent date is what
#: marks a paragraph as news and a filing's older history is noise.
_RECENT_DATE_EXPR = _date_expr(r"20[2-4]\d")

#: The labels a directory or tracker page prints before a date of its OWN — when it
#: listed, last updated or last checked a site — which says nothing about when the
#: project was announced.
#:
#: Written from what those pages print, read off a copy of production on
#: 2026-10-19: "Canceled · first reported Oct 7, 2026" and "Proposed · first reported
#: Sep 17, 2026" (a tracker that also says "Nothing dated on this site yet beyond its
#: listing"), "Removed from the tracker in September 2026", "read back against the
#: document on Sep 10, 2026", "Hyperscaler · Updated Aug 2026", "Data updated Oct
#: 2026", "Last updated: September 2026", "As of: Mar 18, 2026", "(accessed October
#: 19, 2026)", "in a source dated June 19, 2026". That night 17 new rows took such a
#: date as `first_announced` — 8 of them cancelled or paused, so a dead project read
#: as newly announced — and 9 "announced" milestones were a tracker's listing line.
#:
#: Matched only where the label sits directly before the date. "was first reported
#: on" is a newspaper saying when a project became public, which is what
#: `first_announced` means, so the passive form is not a label; neither is a
#: publication byline ("Published: Jun. 5, 2024"), a dated "Announced" line, nor a
#: contract "dated as of July 23" — "as of" is a label only with its colon.
#:
#: A tracker's "first reported" is the date of the earliest source it holds, which
#: for a project it met in news of the cancellation is the cancellation. On an old
#: site it may well be near the announcement — so the value is kept as 待确认 with
#: this reason, not discarded.
_LISTING_LABEL: Final = re.compile(
    r"(?:(?<!\bwas )(?<!\bwere )(?<!\bbeen )(?<!\bis )\bfirst (?:reported|listed|seen|tracked)"
    r"|\bdate (?:added|listed)|\blisting date|\blisted|\badded"
    r"|\b(?:tracked|tracking) since|\bin (?:the|our) tracker since"
    r"|\bremoved from (?:the|our) (?:tracker|map|list)"
    r"|\b(?:last |data |page )?updated|\bas of\s*:|\baccessed|\bretrieved|\bsource dated"
    r"|\bread back against the document)"
    r"\s*[:·|\-–—]?\s*(?:on|in|since)?\s*$",
    re.IGNORECASE,
)


def _listing_dated(text: str, at: int) -> bool:
    """Whether the date that starts at `text[at]` is a directory's own (`_LISTING_LABEL`)."""
    return bool(_LISTING_LABEL.search(text[max(0, at - 64) : at]))


def _only_listing_dates(quote: str) -> bool:
    """Whether every date `quote` gives is a directory's own, and it gives at least one.

    For a milestone, whose date the gate does not otherwise read: a sentence whose
    only dates are a tracker's listing and update dates cannot date anything that
    happened to the project.
    """
    dates = [m.start() for m in _DATE_EXPR.finditer(quote)]
    return bool(dates) and all(_listing_dated(quote, at) for at in dates)


#: Fields whose value is a *paraphrase* of the article rather than a copy of it.
#:
#: A summary is written as "grid interconnection delays" where the article says
#: "the project awaits two 345-kilovolt upgrades" — correct, and sharing no
#: substring with its own evidence. For these, the model's label plus a quote
#: verified to be real is the strongest check available; demanding the value
#: appear verbatim would discard every honest summary.
#:
#: Two fields have left this set, both for the same reason: a wording table is a
#: strictly stronger form of the same carve-out, because it asks the quote to be real
#: *and* to contain wording for the label it is filed under, so an unrelated real
#: sentence under a plausible label is no longer enough. Trusting the label alone is
#: the weakest link here.
#:
#: * `blocker`, because it is no longer a value the model returns: obstacles come
#:   back in `risks[]`, are checked against `_RISK_EVIDENCE`, and the column is
#:   derived from the stored rows.
#: * `phase`, which had `_PHASE_EVIDENCE` all along and never needed the carve-out.
#:   While the carve-out sat in front of it the table never ran on any quote the
#:   model happened to label `phase`, so `phase="operational"` beside a genuine
#:   "announced plans to build" sentence was stored as a confirmed fact. `phase` is
#:   also where that is least recoverable: `upsert._resolve_ladder` merges by taking
#:   the furthest-along value, so one overclaim outranks every later correction.
#:
#: `notes` is what genuinely needs it, and it is the whole set: a note falls through
#: to the verbatim-substring branch of `_stated_in`, which no paraphrase can pass.
_SUMMARY_FIELDS = frozenset({"notes"})


def _stated_in(field: str, value: Any, quote: str) -> bool:
    """Does `quote` actually assert `value` for `field`?

    Comparison is on *normalized* values, not on strings, so "200 megawatt"
    evidences ``mw_planned=200.0`` and "1.2GW" evidences ``1200.0``. That is the
    whole point: the model's own words for a number never match our storage form.
    """
    if field == "phase":
        # The one field whose evidence is *wording* rather than a value, and so the
        # one field a translated repost can still reach. Every `_PHASE_EVIDENCE`
        # token is ASCII, which refuses a wholly Chinese sentence for free — but one
        # English lifecycle word left standing inside a Chinese paragraph would be
        # enough, and value matching is what protects every other field ("230兆瓦"
        # matches no MW pattern). The check used to guard only the quote the model
        # *labelled*, in `evidence_gate`; here it guards whichever quote is tested.
        if not looks_english(quote):
            return False
        low = quote.lower()
        if str(value) in _EARLY_PHASES and _grows_an_existing_site(low):
            return False
        if str(value) == "construction" and construction_not_of_the_campus(low):
            return False
        return any(token in low for token in _PHASE_EVIDENCE.get(str(value), ()))

    # `mw` and `energized_on` are the capacity-block field names. Listed here
    # rather than translated at the call site because dispatch is on the name and a
    # block's `mw` really is a capacity quantity — sending it through the string
    # branch silently refuses every well-quoted figure a filing states.
    if field in {"mw_planned", "mw_built", "mw"}:
        return _matches_quantity(value, quote, _MW_EXPR, norm_mw_detail, field)
    if field == "investment_usd":
        return _matches_quantity(value, quote, _MONEY_EXPR, norm_money_detail, field)
    if field in {"first_announced", "expected_online", "energized_on"}:
        return _matches_quantity(
            value, quote, _DATE_EXPR, norm_date_detail, field, skip=_skipped_dates(field)
        )

    # Everything else is a string we copied out of the article, so it has to be
    # in the quote verbatim — as words, not as a fragment of one. See
    # `_contains_word`: "Meta" is not stated by "the metaverse campus".
    if isinstance(value, str) and value.strip():
        return _contains_word(_normalize_for_match(quote), _normalize_for_match(value))
    return False


def _skipped_dates(field: str) -> Callable[[str, int], bool] | None:
    """Which dates in a sentence cannot state `field`: a directory's own, for an announcement.

    Only `first_announced`. A tracker's "first reported Oct 7, 2026" is the date of
    the earliest source it holds, not the day the project was made public; for the
    other date fields "updated" and "added" are ordinary prose ("the schedule was
    updated in March 2026"), so the same labels would refuse true sentences there.
    """
    return _listing_dated if field == "first_announced" else None


def _matches_quantity(
    value: Any,
    quote: str,
    expr: re.Pattern[str],
    parser,
    field: str,
    *,
    skip: Callable[[str, int], bool] | None = None,
) -> bool:
    """True when any quantity in `quote` normalizes to `value`.

    `skip(quote, start)` rules a match out by where it sits — see `_skipped_dates`.
    """
    for match in expr.finditer(quote):
        if skip is not None and skip(quote, match.start()):
            continue
        try:
            parsed = parser(match.group(0), field=field)
        except NormalizationError:
            continue
        if parsed.value is None:
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if abs(float(parsed.value) - float(value)) < 0.01:
                return True
        elif parsed.value == value:
            return True
    return False


#: Wording that licenses each non-default `bound` — `vocab.BOUND_MARKERS`, not a
#: copy of it. It moved there when the console and the CLI needed to *display* a
#: bound derived from a stored quote: two readers of one rule, and this codebase's
#: recurring defect is the same rule written down twice.
#:
#: **Still not positional here**, which is a known limitation recorded in
#: HANDOFF.md: this asks only whether a hedge appears somewhere in the sentence, so
#: Hyperion's "more than $50 billion ... up from the roughly $27 billion plan" can
#: license `approximate` off the other number's hedge. Making it positional needs
#: the figure, and `axis_gate` is deliberately never given one — see its docstring.
#: `vocab.bound_from_quote` is positional and is what the display path uses.
_BOUND_MARKERS: Final[dict[str, tuple[str, ...]]] = BOUND_MARKERS

#: Wording that licenses each non-default `modality`, same rule.
#:
#: `planned` is the default and needs no marker, because it is what an
#: unqualified statement about a future data center means. The two that matter
#: are the ends: `achieved` must not be assertable without evidence of having
#: happened, and `speculated` is what keeps "some reports have surfaced that an
#: interim milestone of 1.5 GW is being targeted" from standing beside an SEC
#: filing at equal weight.
_MODALITY_MARKERS: Final[dict[str, tuple[str, ...]]] = {
    "achieved": (
        "came online",
        "went live",
        "has begun",
        "began ",
        "broke ground",
        "completed",
        "opened",
        "is now",
        "has been",
        "energized",
        "energised",
        "delivered",
        "started",
    ),
    "contracted": (
        "signed",
        "has agreed",
        "agreement",
        "filed an application",
        "contract",
        "committed",
        "approved",
        "secured",
        "entered into",
    ),
    "targeted": ("targeted", "target", "aims to", "hopes to", "goal of", "by the end of"),
    "speculated": (
        "reports have",
        "reportedly",
        "could ",
        "may ",
        "might ",
        "potential",
        "expected to grow",
        "possible",
        "rumou",
        "unconfirmed",
    ),
}

#: Words too generic to tie a sentence to one campus. An article about a programme
#: says "the campus" and "the site" as readily as an article about a campus does, so
#: accepting them would put `this_site` straight back to being unrefusable.
_GENERIC_SITE_WORDS: Final[frozenset[str]] = frozenset(
    {
        "campus",
        "center",
        "centre",
        "data",
        "datacenter",
        "facility",
        "park",
        "project",
        "site",
        "the",
    }
)


def site_names(payload: dict[str, Any]) -> frozenset[str]:
    """Normalised strings a quote can use to name this campus.

    The project's own name, city and county, minus the words every data centre
    article contains. Used by :func:`axis_gate` to decide whether a sentence
    claiming `this_site` actually says which site — the check that value never had.

    A name is kept whole *and* split into its distinctive words, because a quote
    routinely says "the Fairwater campus" rather than the stored "Fairwater Data
    Center". Words under four characters are dropped: "VA2" is a real name but a
    three-letter token matches far too much prose.
    """
    out: set[str] = set()
    for raw in (payload.get("name"), payload.get("city"), payload.get("county")):
        text = _normalize_for_match(str(raw or ""))
        if not text:
            continue
        out.add(text)
        for word in text.split():
            if len(word) >= 4 and word not in _GENERIC_SITE_WORDS:
                out.add(word)
    return frozenset(w for w in out if len(w) >= 4)


#: Wording that licenses a scope other than `this_site` or a resolvable block.
_SCOPE_MARKERS: Final[dict[str, tuple[str, ...]]] = {
    "programme": ("programme", "program", "across all", "in total", "nationwide", "overall"),
    "region": ("to the region", "regional", "local economy", "statewide", "in the state", "county"),
    "portfolio": ("portfolio", "its data centers", "all of its", "company-wide", "fleet"),
}

#: Wording that licenses each non-default `basis` — which KIND of megawatt a
#: capacity figure is. Same rule as `_BOUND_MARKERS`: the sentence has to say it.
#:
#: **Why this is a marker check and not a question for the model.** `scope` was
#: the model's to label and it failed its own pre-registered kill criterion —
#: 96.9% `this_site`, and `programme` and `region` never produced once across the
#: corpus. `docs/plan-claim-envelope.md` concludes that the distinction "needs a
#: different mechanism than asking the model for a label". So this axis never
#: asks. It reads the sentence already stored beside the figure and looks for the
#: words a publisher uses when they mean one quantity rather than another.
#:
#: `unspecified` therefore has no markers and needs none: it is what a figure gets
#: when the article wrote "a 200 MW campus", which is most of them. That is the
#: measurement this axis exists to make rather than a gap in it.
_BASIS_MARKERS: Final[dict[str, tuple[str, ...]]] = {
    "it_load": (
        "it load",
        "it capacity",
        "critical load",
        "critical it",
        "critical power",
        "compute load",
        # Added 2026-12-23, from the sentences that give both figures: "1.8 gigawatts of
        # utility capacity and over 1.2 GW of compute capacity", "1.5 gigawatts of gross
        # power, or about 1.0 GW of leasable capacity".
        "it power",
        "critical capacity",
        "compute capacity",
        "computing capacity",
        "compute power",
        "of compute",
        "of ai compute",
        "leasable capacity",
        "leasable power",
    ),
    "facility": (
        "gross",
        "utility power",
        "total power",
        "facility load",
        "connected load",
        "grid connection",
        "interconnection capacity",
        "behind the meter",
        "utility capacity",
        "utility load",
        "electrical capacity",
        "electric capacity",
        "electrical power",
        "grid capacity",
        "power demand",
        "peak demand",
        "maximum load",
        "contracted load",
        "site demand",
        # Added 2026-12-24, from 39 sentences that give a bigger figure beside the load.
        "total load",
        "total utility",
        "utility-delivered",
        "electrical demand",
        "electricity demand",
        "facility demand",
        "facility power",
        "grid draw",
    ),
    "nameplate": (
        "nameplate",
        "generating capacity",
        "generation capacity",
        "power plant",
        "turbines",
    ),
}


def capacity_basis(quote: str | None, value: Any) -> str:
    """What a capacity's sentence says it is: `it_load`, `facility`, `nameplate`, or neither."""
    return basis_from_quote(quote, value, _BASIS_MARKERS)


#: The most a site's power can exceed its computing load and still be the same plan told
#: twice. Cooling and losses take 20 to 60% on top; twice the load is already two plans.
_MOST_OVERHEAD: Final = 2.2

#: Words that make the figure after them more on top, not the same site's power: "while an
#: additional 800 MW utility load study is underway".
_ON_TOP: Final = re.compile(r"\b(?:additional|another|extra|further)\s+$", re.I)


def facility_figure(quote: str | None, value: Any) -> float | None:
    """The site's power, where a sentence gives it beside the computing load `value`.

    "Designed for 430 MW of total utility power across two facilities, enabling up to
    300 MW of critical IT load": the reader files 300, and planned megawatts mean the
    facility's power (decided 2026-10-31), which is in the same sentence. None unless
    `value` is the IT load and a bigger figure is named as the facility's.
    """
    if not quote or not isinstance(value, (int, float)):
        return None
    if capacity_basis(quote, value) != "it_load":
        return None
    found = []
    for match in _MW_EXPR.finditer(quote):
        try:
            power = norm_mw_detail(match.group(0), field="mw_planned").value
        except NormalizationError:
            continue
        if power is None or not value * 1.02 < power <= value * _MOST_OVERHEAD:
            continue
        if _ON_TOP.search(quote[: match.start()]):
            continue
        if capacity_basis(quote, power) == "facility":
            found.append(float(power))
    return max(found, default=None)


def axis_gate(
    entry: dict[str, Any],
    quote: str,
    *,
    block_labels: frozenset[str] = frozenset(),
    site_names: frozenset[str] = frozenset(),
    field: str | None = None,
    value: Any = None,
) -> dict[str, Any]:
    """Keep the claim-envelope axes the quote actually licenses.

    The counterpart of `evidence_gate`, and the same argument: a prompt
    instruction is a request, a gate is a mechanism. `evidence_gate` asks whether
    the article states the *value*; this asks whether it states the *qualifier*.

    Every axis degrades to its neutral value rather than being dropped, and the
    underlying figure is never touched — this pass cannot reduce coverage. A model
    that labels everything `at_least` to sound careful therefore gains nothing,
    which is the property that stops the axis drifting into decoration.

    `as_of` is checked for parseability and for the one contradiction a date can
    have with a modality: something `achieved` cannot be dated in the future. It
    is deliberately not checked against the article's own publication date, which
    would refuse every correct backward reference — and not against the sentence
    either, which was measured and would have refused 8 of the 9 terminal-phase
    dates in the snapshot. See `docs/known-limitations.md` #23.

    `basis` is the one axis **nothing asks the model for**. It is read out of the
    quote alone, because that is the correction `scope` earned: a label the model
    volunteers drifts to whatever is cheapest to say, and 96.9% `this_site` with
    zero `programme` is what that looks like. `field` is what restricts it to the
    two capacity columns — a basis on a date is noise, and reporting one would
    make the coverage figure meaningless.

    `value` is the figure being qualified, and it is what makes `basis`
    **positional**. This function was deliberately never handed one, on the
    reasoning that it should stay a pure function of the entry and the quote — and
    it still is, because the figure is one more argument rather than a lookup. What
    the old shape could not do is tell which of two basis phrases in one sentence
    belongs to which of two figures, so *"the 260 MW gross figure corresponds to
    roughly 200 MW of IT load"* mislabelled one of them whichever way it read. Each
    figure now takes the phrase nearest to itself. Without a value the axis
    degrades to `unspecified` rather than guessing.
    """
    low = _normalize_for_match(quote or "")
    out: dict[str, Any] = {}

    scope = str(entry.get("scope") or "").strip()
    if scope.startswith("block:"):
        label = scope[len("block:") :].strip().lower()
        # Referential integrity, not judgement: we cannot tell whether the model
        # picked the *right* tranche, but we can refuse one that does not exist.
        scope = scope if label and label in block_labels else CLAIM_AXIS_DEFAULTS["scope"]
    elif scope in _SCOPE_MARKERS:
        if not any(marker in low for marker in _SCOPE_MARKERS[scope]):
            scope = CLAIM_AXIS_DEFAULTS["scope"]
    elif scope == "this_site":
        # **`this_site` has to be earned like every other value.**
        #
        # It used to fall through every branch above and be written verbatim,
        # because there is no marker wording that says "this is about this site" —
        # absence of a programme marker is not evidence of site scope. So it was
        # the one value the gate could not refuse, and therefore the model's
        # cheapest safe answer: measured at 96.9% of populated claims when the axis
        # was first assessed, and 96.96% two months later. `docs/data-quality.md`
        # failed the axis on exactly that number and built nothing on it, and the
        # prompt's promise that "each is checked against the quote" was false for
        # precisely the value that dominates.
        #
        # Two checks, both referential rather than judgement, in the spirit of the
        # `block:` branch above:
        named_block = next((label for label in block_labels if label and label in low), "")
        if named_block:
            # The sentence names a tranche this record described, so it is a figure
            # about that tranche whatever the model said. This is the campus-versus
            # -building discrimination the whole axis exists for — project #14's
            # source 2790 claims `mw_planned = 19.2` labelled `this_site`, and it is
            # Building K's figure.
            scope = f"block:{named_block}"
        elif not (site_names and any(name in low for name in site_names)):
            # The sentence does not name this site either. `unnamed` is then the
            # documented honest answer — "the article states the figure and does not
            # say what it is a figure of" — and it costs no coverage: `unnamed` is a
            # last resort in the merge, not an exclusion. Generic wording is
            # deliberately not accepted here, because "the campus" is exactly what
            # an article about a programme says too.
            scope = CLAIM_AXIS_DEFAULTS["scope"]
    elif scope not in CLAIM_SCOPES:
        scope = CLAIM_AXIS_DEFAULTS["scope"]
    if scope in ("this_site", "unnamed", "building"):
        # `building` is read out of the sentence, never taken from the model — the
        # lesson `basis` and `this_site` both taught. A campus capacity or
        # investment whose sentence gives it to one building or phase ("the 36MW
        # Hillsboro 3 data center", "initially offering 75MW") is that part's, and
        # the merge then lets it fill the campus column only when nothing describes
        # the whole site. Anything the reading does not license falls back to the
        # neutral default, including a `building` the model volunteered.
        if field in PART_FIELDS and part_from_quote(quote, value, site_names):
            scope = "building"
        elif scope == "building":
            scope = CLAIM_AXIS_DEFAULTS["scope"]
    out["scope"] = scope

    bound = str(entry.get("bound") or "").strip()
    if bound not in CLAIM_BOUNDS or (
        bound in _BOUND_MARKERS and not any(m in low for m in _BOUND_MARKERS[bound])
    ):
        bound = CLAIM_AXIS_DEFAULTS["bound"]
    out["bound"] = bound

    as_of = str(entry.get("as_of") or "").strip() or None
    if as_of:
        try:
            as_of = dt.date.fromisoformat(as_of).isoformat()
        except ValueError:
            as_of = None

    modality = str(entry.get("modality") or "").strip()

    # The hard invariant runs *before* the marker check, and the order matters.
    # A thing that has happened cannot be dated later than today, and the date is
    # itself the evidence for that — no wording in the sentence is needed to know
    # it. Demoting to `targeted` here rather than letting the marker check drop it
    # to the generic default keeps the more informative answer: this is exactly
    # Hyperion's live defect, where "an interim milestone of 1.5 GW is being
    # targeted by the end of 2027" was stored as `announced`, dated 2027-12-31,
    # and counted as *reached* on the track strip.
    if modality == "achieved" and as_of and dt.date.fromisoformat(as_of) > dt.date.today():
        modality = "targeted"
    elif modality not in CLAIM_MODALITIES or (
        modality in _MODALITY_MARKERS and not any(m in low for m in _MODALITY_MARKERS[modality])
    ):
        modality = CLAIM_AXIS_DEFAULTS["modality"]

    out["modality"] = modality
    if as_of:
        out["as_of"] = as_of

    # `basis` — which kind of megawatt, read from the sentence and never asked for.
    #
    # Positional: each figure takes the basis phrase nearest to itself, so a
    # sentence contrasting two of them gives each number its own. The presence
    # test this replaced was the `bound` positional bug in a new place, and it got
    # one of the two figures wrong every time.
    if field in BASIS_FIELDS:
        out["basis"] = basis_from_quote(quote, value, _BASIS_MARKERS)

    return out


#: Date fields a coarser sentence may confirm at its own precision.
_DATE_FIELDS: Final = frozenset({"first_announced", "expected_online", "energized_on"})

#: How long each stated precision spans, in months, from the date it parses to.
_PRECISION_MONTHS: Final = {"month": 1, "quarter": 3, "half": 6, "year": 12}


def _coarser_date(
    field: str, value: Any, sentences: list[str], *, listings: bool = False
) -> tuple[ParsedDate, str] | None:
    """A date a sentence states less precisely than `value`, and that contains it.

    "Project announced in 2021" states the year 2021, which contains 2021-06-01 but
    does not state it. The caller keeps the year rather than refusing the field,
    because the year is exactly what the article published. A directory's own date
    is no more an announcement at a month's precision than at a day's, so it is
    passed over here as in `_stated_in`, unless `listings` asks for it.
    """
    if field not in _DATE_FIELDS or not isinstance(value, dt.date):
        return None
    skip = None if listings else _skipped_dates(field)
    for sentence in sentences:
        for match in _DATE_EXPR.finditer(sentence):
            if skip is not None and skip(sentence, match.start()):
                continue
            try:
                parsed = norm_date_detail(match.group(0), field=field)
            except NormalizationError:
                continue
            months = _PRECISION_MONTHS.get(parsed.precision or "")
            if parsed.value is None or months is None:
                continue
            start = parsed.value
            index = start.year * 12 + start.month - 1 + months
            end = dt.date(index // 12, index % 12 + 1, 1)
            if start <= value < end:
                return parsed, sentence
    return None


def _listing_only(field: str, value: Any, quote: str) -> bool:
    """Whether `quote` would state `value` for `field` if a directory's own dates counted.

    Asked once the value is refused, so a date the sentence states some other way has
    already been looked for: true here means its only statement of the date is a
    listing, update or check date (`_LISTING_LABEL`).
    """
    if _skipped_dates(field) is None:
        return False
    return _matches_quantity(value, quote, _DATE_EXPR, norm_date_detail, field) or (
        _coarser_date(field, value, [quote], listings=True) is not None
    )


def evidence_gate(
    values: dict[str, Any],
    evidence: list[dict[str, Any]],
    article_text: str,
    precisions: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, str], dict[str, str]]:
    """Keep only values the article is verified to actually state.

    Returns ``(kept, quotes_by_field, dropped)``, where `dropped` maps each
    refused field to *why*, from `vocab.UNCONFIRMED_REASONS`. A date a sentence
    states only coarsely is kept at the sentence's precision (`_coarser_date`), and
    that precision is written into `precisions` when the caller passes one.

    The reason is not decoration. "Nobody quoted this" and "the quote is real and
    does not say that" land in the same 待确认 bucket and ask for opposite work —
    the first wants another source, the second wants a correction — and anything
    reading the flag back cannot tell them apart without it. `capex` is the case
    that matters: it excludes unconfirmed investment figures from the sums, and
    the figure it means to exclude is the programme-wide total the `$/MW` ceiling
    demoted, not the campus figure nobody happened to quote.

    Every quote is first checked to be a real substring of the fetched text. That
    is the anti-fabrication guarantee: a model that *paraphrases* the article into
    a quote which sounds right but was never written gets nothing through.

    A value then survives if any verified quote asserts it — **whichever field the
    model filed that quote under**. The label is the model's bookkeeping, and
    models are unreliable bookkeepers: T5@Augusta supplied "…a 140-acre, 200
    megawatt campus in Georgia", tagged it for another field, and lost a correct
    `mw_planned=200`. Across the first 90 projects that bookkeeping requirement
    discarded 89 correctly-evidenced values.

    Matching the *value* rather than trusting the label is also a stronger check
    than the one it replaces: a labelled quote never had to contain the number it
    was cited for, so an unrelated real sentence used to be enough.
    """
    haystack = _normalize_for_match(article_text)
    quotes: dict[str, str] = {}
    verified: list[str] = []
    #: Fields the model offered a quote for that turned out not to be in the
    #: article. Kept so a refusal can say "the quote was fabricated" rather than
    #: the much weaker "nothing quoted this".
    unverified: set[str] = set()
    for entry in evidence:
        if not isinstance(entry, dict):
            continue
        name = entry.get("field")
        quote = entry.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            continue
        if _normalize_for_match(quote) in haystack:
            settled = quote.strip()
        else:
            # Not verbatim — but the usual reason is the model resolving a
            # reference at the edge of a sentence it otherwise copied exactly.
            # Take the part it really did copy, in the article's own words.
            recovered = _verbatim_run(quote, article_text)
            if recovered.text is None:
                # Name what was refused, not just which field lost. Without the
                # quote and the shortfall this warning cannot be acted on — and
                # answering "are we losing data?" needed an instrumented replay
                # that this line makes unnecessary next time.
                log.warning(
                    "evidence quote for %r is not in the article (%s); offered: %r",
                    name,
                    recovered.shortfall(),
                    _for_log(quote),
                )
                if isinstance(name, str):
                    unverified.add(name)
                continue
            log.debug(
                "evidence quote for %r was edited by the model; keeping the %d "
                "characters it actually copied",
                name,
                len(recovered.text),
            )
            settled = recovered.text
        verified.append(settled)
        if isinstance(name, str):
            quotes.setdefault(name, settled)

    kept: dict[str, Any] = {}
    dropped: dict[str, str] = {}
    for name, value in values.items():
        if value is None:
            continue
        # `country` is structural, not a claim: it is how we know the project is
        # in scope at all, and every source here is US news.
        if name == "country":
            kept[name] = value
            continue
        # A paraphrase cannot be matched against its own source text, so for `notes`
        # the model's label over a verified quote is what we have.
        #
        # The language check closes the one hole that carve-out opens: every other
        # field is protected from a foreign-language source by value matching —
        # "230兆瓦" matches no MW pattern — and a summary field skips value matching
        # entirely. `phase` used to be here and is now checked against
        # `_PHASE_EVIDENCE` in `_stated_in`, which carries the same check.
        if name in _SUMMARY_FIELDS and name in quotes and looks_english(quotes[name]):
            kept[name] = value
            continue
        support = next((q for q in verified if _stated_in(name, value, q)), None)
        if support is not None:
            kept[name] = value
            # Prefer the quote that actually states the value over the one the
            # model *labelled* for this field above. Same reasoning as the gate
            # itself: models are unreliable bookkeepers, and a labelled quote was
            # never required to contain the number it was filed under. That was
            # tolerable while these quotes only fed `_excerpt`, which blends three
            # of them for display. It is not tolerable now that `source.quotes`
            # persists the pairing and the UI shows one sentence beneath one
            # value — a mislabelled quote would state something the row does not.
            if name not in quotes or not _stated_in(name, value, quotes[name]):
                quotes[name] = support
        elif (coarse := _coarser_date(name, value, verified)) is not None:
            # The sentence states the date less precisely than the model wrote it:
            # "announced in 2021" against 2021-06-01. The month was never published,
            # so what is kept is what was — the year — with its precision recorded
            # for the caller rather than the model's day.
            stated, sentence = coarse
            kept[name] = stated.value
            quotes[name] = sentence
            if precisions is not None and stated.precision:
                precisions[name] = stated.precision
        else:
            # Which of the refusals this was, in the order that makes the strongest
            # true statement. A sentence stating the date only as a directory's own
            # is the most specific: the date is real and is not this one's. A
            # verified quote filed under this name means the article does have a
            # sentence about it and the sentence does not state this value; a failed
            # quote means the model wrote one nobody published; neither means simply
            # that nothing backed it.
            if any(_listing_only(name, value, q) for q in verified):
                dropped[name] = "listing_date"
            elif name in quotes:
                dropped[name] = "quote_off_target"
            elif name in unverified:
                dropped[name] = "quote_unverified"
            else:
                dropped[name] = "no_quote"
    return kept, quotes, dropped


def _coerce(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str], dict[str, str]]:
    """Type-coerce one extracted project. Returns (values, disclosure notes).

    Every field goes through `normalize`, which is the direct mitigation for the
    PRD's top risk: the LLM returning "1000 MW" as a string or a date as prose.
    """
    notes: list[str] = []

    def numeric(key: str, parser) -> Any:
        value = raw.get(key)
        if is_blank(value):
            return None
        try:
            parsed = parser(value, field=key)
        except NormalizationError as exc:
            log.warning("dropping %s: %s", key, exc)
            return None
        if parsed.note:
            notes.append(parsed.note)
        return parsed.value

    values: dict[str, Any] = {
        "name": norm_text(raw.get("name")),
        "company": norm_text(raw.get("company")),
        "customer": norm_text(raw.get("customer")),
        "city": norm_text(raw.get("city")),
        "county": norm_text(raw.get("county")),
        "state": soft(norm_state, raw.get("state")),
        "country": soft(norm_country, raw.get("country")) or "US",
        "mw_planned": numeric("mw_planned", norm_mw_detail),
        "mw_built": numeric("mw_built", norm_mw_detail),
        "phase": soft(norm_phase, raw.get("phase")),
        # `blocker` is deliberately absent: it is no longer a claim an article makes
        # but a value derived from the `risk` rows. See `_risks` below and
        # `upsert._derive_blocker`.
        "notes": norm_text(raw.get("notes")),
    }

    money = numeric("investment_usd", norm_money_detail)
    values["investment_usd"] = None if money is None else int(money)

    # `parse_date` has always reported how precisely the source stated a date,
    # and its own docstring says why it matters: "Q3 2025" and "2025-07-01" are
    # stored identically and mean very different things. Nothing outside
    # `normalize` had ever read it -- the precision went into a prose note and the
    # row rendered a day-precision date the article never gave.
    precisions: dict[str, str] = {}
    for key in ("first_announced", "expected_online"):
        value = raw.get(key)
        if is_blank(value):
            values[key] = None
            continue
        try:
            parsed = norm_date_detail(value, field=key)
        except NormalizationError as exc:
            log.warning("dropping %s: %s", key, exc)
            values[key] = None
            continue
        if parsed.note:
            notes.append(parsed.note)
        values[key] = parsed.value
        if parsed.precision:
            precisions[key] = parsed.precision

    return values, notes, precisions


def _implausible_investment(claims: dict[str, Any]) -> str | None:
    """A disclosure note when the money and the megawatts cannot both be this site.

    Returns the note, or None when the pair is plausible or one of them is absent.

    This is the one check here that the evidence gate cannot make. The gate asks
    "did the article say this number", and for a programme total quoted in a piece
    about one campus the answer is yes. Only the *ratio* to the capacity on the
    same row reveals that the number belongs to something larger.
    """
    money = claims.get("investment_usd")
    mw = claims.get("mw_planned")
    if not isinstance(money, (int, float)) or not isinstance(mw, (int, float)):
        return None
    if isinstance(money, bool) or isinstance(mw, bool) or mw <= 0 or money <= 0:
        return None
    per_mw = money / mw
    if per_mw <= MAX_USD_PER_MW:
        return None
    return (
        f"{SCALE_NOTE_FIELD} of ${int(money):,} against {mw:g} MW is ${per_mw / 1e6:,.0f}M per MW, "
        f"above the ${MAX_USD_PER_MW / 1e6:,.0f}M {SCALE_NOTE_MARKER} — usually a programme-wide "
        "total quoted in an article about one site. Kept as 待确认 rather than stored as fact."
    )


#: A dollar figure, as the sentence writes it: "$8.3 billion", "$8.1 B", "$573 million".
_MONEY = r"\$\s?\d[\d.,]*\s*(?:billion|million|bn|mn|b|m)?\b"

#: A dollar figure written without the sign: "63.5 million dollars", "USD 11bn", "17
#: billion USD". Every rule below reads only "$" figures, so until 2026-11-24 "acquired
#: the building ... for 63.5 million dollars" passed all of them. `_dollar_signs`
#: rewrites these to the "$" form before any rule reads the sentence.
_WORD_FIGURE = re.compile(
    r"(?<![$\w.,])(\d[\d,]*(?:\.\d+)?)(?:\s*(billion|million|bn|mn))?\s+(?:u\.?s\.?\s+)?dollars\b"
    r"|\busd\s*(\d[\d,]*(?:\.\d+)?)(?:\s*(billion|million|bn|mn|b|m)\b)?"
    r"|(?<![$\w.,])(\d[\d,]*(?:\.\d+)?)\s*(billion|million|bn|mn)\s+usd\b"
)


def _dollar_signs(text: str) -> str:
    """`text` with each dollar figure written in words given its "$" (`_WORD_FIGURE`)."""

    def signed(match: re.Match[str]) -> str:
        number = match.group(1) or match.group(3) or match.group(5)
        unit = match.group(2) or match.group(4) or match.group(6)
        return f"${number} {unit}" if unit else f"${number}"

    return _WORD_FIGURE.sub(signed, text)


#: Wording that makes the money directly beside it an extrapolation or a projection —
#: somebody's arithmetic, not a figure a builder, a buyer or a filing committed to.
#: Positional: the hedge must sit within the clause before the figure. "Potential"
#: alone anywhere in the sentence is not enough; "a $2B campus that could bring 500
#: jobs" is a committed figure with a speculative clause beside it.
#:
#: Deliberately not "could reach" or "could top": that is how a reporter phrases an
#: ordinary planned budget ("total investment could reach $900 million"), and on the
#: 10-21 copy marking Fermi's own "costs could top $60 billion" handed the field to
#: a $300 billion programme total that includes its power plants.
#:
#: The clause may run long — "we project it to host an estimated 546k H100-equivalents
#: of AI compute, supported by 214 MW of IT power at a capital cost of $8.1 B" puts 120
#: characters between the two — and `money_kind` checks the figure it reaches is the
#: one claimed, so a long reach cannot attach the hedge to another number.
#:
#: Somebody else's arithmetic counts the same, and so does a figure the sentence only
#: assumes: on 2026-11-11, 5 of the 13 wrong investment figures in the answer key were
#: one of "Epoch AI estimates ...", "a commissioned EY model uses $69.2 billion",
#: "Industrial Info estimates ...", "local media has reported ... could reach $20
#: billion", "Assuming an $11B investment, ...". The developer's own "estimated cost"
#: and a filing's "estimated construction value" are the figures this field wants,
#: so "estimate" alone is never enough — the estimator must be somebody else.
_SPECULATIVE_MONEY = re.compile(
    r"\b(?:extrapolat\w*|potentially|we (?:estimate|project)|"
    r"analysts? (?:estimate|project|expect|say|believe)\w*|"
    r"epoch ai|industrial info\w*|"
    r"(?:\w+ )?model (?:uses|estimates?|puts|projects?|assumes?)|"
    r"(?:local )?(?:media|news outlets?) (?:has |have )?(?:reported|suggest\w*)|"
    r"(?:research|consulting|consultancy|analytics) firm|"
    r"economic impact (?:study|analysis|report)|"
    r"rumou?r\w*|assuming|"
    # Epoch AI's directory pages, which never name Epoch: "It hosts an estimated 243k
    # H100-equivalents of AI compute ... at a capital cost of $9.0 B" is its model's
    # estimate (QTS Richmond, 2026-11-13).
    r"h100[- ]equivalents?)\b[^.;$]{0,160}?" + _MONEY
)

#: "about", "roughly", "more than": the words a reporter puts between a verb and its
#: dollar figure.
_ABOUT = (
    r"(?:about |approximately |roughly |nearly |almost |around |some |more than |over |up to )?"
)

#: What somebody paid for land, a building or a company. "Acquired ... for $X",
#: "paid $X", "a $X acquisition". "For a $10 billion data center project" is not
#: matched: the article between them is what separates a price from a project.
#:
#: Every tense, and the noun. On 2026-11-24 eight campuses' stored investment was a
#: price only the past tense had been matched for: "has agreed to acquire ... for
#: $58.1m", "agreed to purchase four data centers ... for $670 million", "is buying a
#: 40-acre ... campus for $81.5 million", "completed the acquisition of two industrial
#: properties ... for $60 million", "set to pay $90 million for", "this $670M
#: transaction". Building, developing or expanding between the purchase and the figure
#: makes the figure the project's cost ("plans to acquire land and build a data center
#: for $500 million"), so none may stand there (`_NO_BUILDING`). The verb, not the
#: noun: "acquired the building ... for 63.5 million dollars" is a purchase. A
#: company's "Inc." does not end the sentence, and a press release's two names with
#: their tickers can put 150 characters between the purchase and its price.
_NO_BUILDING = (
    r"(?:\b(?:inc|corp|co|ltd|llc|lp|plc)\.|"
    r"(?!\b(?:build|builds|built|building (?:a|an|the|new|out|its|their)|"
    r"construct(?:s|ed|ing|ion)?|develop(?:s|ed|ing)?|expand(?:s|ed|ing)?|expansion)\b)"
    r"[^.;$]){0,160}?"
)
#: How a price follows its purchase: "for $X", "for a total transaction value of
#: approximately $X", 'for "approximately $X"', "in a deal valued at about $X".
_FOR_PRICE = (
    r"\b(?:for|in an? (?:deal|transaction) (?:valued at|worth))\s+"
    r"(?:a (?:total )?(?:transaction |purchase |deal )?(?:value|price|consideration) of\s+)?"
    r"[\"“]?"
)
_PURCHASE_MONEY = re.compile(
    r"\b(?:acquire[ds]?|acquiring|bought|buys?|buying|purchase[ds]?|purchasing|"
    r"sold|sells?|selling)\b"
    + _NO_BUILDING
    + _FOR_PRICE
    + _ABOUT
    + _MONEY
    + r"|\b(?:acquisition|sale) of\b"
    + _NO_BUILDING
    + _FOR_PRICE
    + _ABOUT
    + _MONEY
    + r"|\b(?:paid|pays?|paying|purchase price of|sale price of|plunked down|shelled out|"
    r"forked (?:out|over))\s+"
    + _ABOUT
    + _MONEY
    # An offer names what it is for: "offered $90M for the 108-acre Hawthorne Race
    # Course". Not "offered $120 million in tax incentives for the project".
    + r"|\b(?:offered|offers?|bid|bids)\s+"
    + _ABOUT
    + _MONEY
    + r"(?:\s+in cash)?\s+for\b"
    + r"|"
    + _MONEY
    + r"(?:\s+[\w-]+){0,2}?\s+(?:acquisition|purchase|buyout|sale|transaction)\b"
)

#: A loan or a financing round: the borrowed share of a cost, not the cost. Bonds are
#: deliberately not here — a county's industrial revenue bonds are usually issued for
#: the project's whole capital cost, as the vehicle for its tax abatement.
#:
#: "Financing to $X" is a running total: "this brings the total Red Oak campus
#: financing to $2.65 billion" was DataBank Red Oak's stored investment on 2026-11-12.
#: Money still to be raised is borrowed too: "plans to raise $3.5 billion ... including
#: leveraged loans and high-yield bonds" was TeraWulf Horse Cave's on 2026-11-24.
_FINANCING_MONEY = re.compile(
    _MONEY
    + r"(?:\s+(?:in|of))?(?:\s+[\w-]+){0,2}?\s+(?:financing|loans?|credit facility|debt)\b"
    + r"|\b(?:loans?|financing|credit facility) (?:of|worth|totaling|totalling|to)\s+"
    + _ABOUT
    + _MONEY
    + r"|\b(?:secured|raised|raises|raise|raising|obtained)\s+"
    + _ABOUT
    + _MONEY
)

#: Money around the site rather than spent building it. "Revenue bonds" are excluded
#: for the reason bonds are excluded from `_FINANCING_MONEY`.
_OTHER_MONEY = re.compile(
    _MONEY + r"(?:\s+(?:in|of))?(?:\s+[\w-]+){0,2}?\s+(?:tax (?:breaks?|abatements?|incentives?|"
    r"exemptions?|credits?|savings)|incentives|(?:tax )?revenues?(?! bonds?)|"
    r"economic (?:impact|output|activity|benefits?))\b"
    r"|\b(?:tax (?:breaks?|abatements?|incentives?|exemptions?|credits?)|incentive package|"
    r"economic (?:impact|output|activity)|(?:tax )?revenues?) "
    r"(?:of|worth|valued at|totaling|totalling)\s+" + _ABOUT + _MONEY
)

#: The value of a contract to provide a service — compute, cloud, hosting, a lease —
#: which is what a buyer will pay over years, not what building the site costs.
#: Two orders: "$9.7 billion AI cloud agreement" and "a cloud contract worth $9.7
#: billion". An investment, development or financing agreement is money for the
#: site, and is never matched: the service word must name the contract.
_SERVICE = (
    r"(?:cloud|compute|computing|gpu|hosting|colocation|lease|leasing|services?|capacity|offtake)"
)
_CONTRACT_MONEY = re.compile(
    _MONEY
    + r"(?:\s+[\w-]+){0,3}?\s+(?:ai\s+)?"
    + _SERVICE
    + r"\s+(?:agreement|contract|deal)s?\b"
    + r"|\b"
    + _SERVICE
    + r"\s+(?:agreement|contract|deal)s?\s+(?:worth|valued at|of)\s+"
    + r"(?:about |approximately |roughly |up to |nearly |more than )?"
    + _MONEY
)


_MONEY_PARTS = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s*(billion|million|bn|mn|b|m)?\b")
_MONEY_SCALE = {"billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6, "m": 1e6}


def _dollars(fragment: str) -> float | None:
    """The amount of the last dollar figure in `fragment`, or None."""
    found = list(_MONEY_PARTS.finditer(fragment))
    if not found:
        return None
    number, unit = found[-1].groups()
    try:
        amount = float(number.replace(",", ""))
    except ValueError:
        return None
    return amount * _MONEY_SCALE.get(unit or "", 1.0)


def money_kind(quote: str | None, value: Any = None) -> str | None:
    """Why a quoted investment figure is not this site's capital spending, or None.

    `speculative` for an extrapolation, a projection or somebody else's estimate,
    `contract_value` for what a customer contract is worth, `purchase_price` for what
    was paid for land, a building or a company, `financing` for a loan or a financing
    round, `not_spending` for a tax incentive, revenue or economic impact
    (`vocab.UNCONFIRMED_REASONS`). The first two were stored as campus investment on
    2026-10-21: Riot Corsicana's "extrapolated total capital expenditure ...
    potentially ranging from $8.3 billion" replaced a quoted $333M, and IREN
    Childress took "IREN's $9.7 billion AI cloud agreement with Microsoft". On
    2026-11-11, 19 stored figures were land and building purchases and 7 were
    financing. Every one is left out of the campus's investment
    (`vocab.MONEY_REFUSALS`), kept and shown as evidence.

    Read from the verified sentence alone, the way the scope gate reads one building's
    figure, so it costs nothing and re-runs over stored claims (`backfill scope`).

    With `value`, the hedged or contracted figure must be the one claimed (within 5%):
    "$400M+ minimum committed, potentially closer to $1B" claims the committed $400M,
    which the hedge on the $1B does not touch.
    """
    if not quote:
        return None
    text = _dollar_signs(" ".join(str(quote).lower().split()))
    try:
        claimed = float(value) if value is not None and not isinstance(value, bool) else None
    except (TypeError, ValueError):
        claimed = None

    def about_the_claim(match: re.Match[str]) -> bool:
        if claimed is None or claimed <= 0:
            return True
        amount = _dollars(match.group(0))
        return amount is not None and abs(amount - claimed) <= 0.05 * claimed

    for kind, pattern in (
        ("contract_value", _CONTRACT_MONEY),
        ("purchase_price", _PURCHASE_MONEY),
        ("not_spending", _OTHER_MONEY),
        ("financing", _FINANCING_MONEY),
        ("speculative", _SPECULATIVE_MONEY),
    ):
        if any(about_the_claim(m) for m in pattern.finditer(text)):
            return kind
    return None


#: A megawatt figure as the sentence writes it: "1.4 GW", "800 megawatt", "192MW".
_MW_FIGURE = re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*-?\s*(gw|mw|gigawatts?|megawatts?)\b")

#: A figure for more than one campus. "Two" only with "campuses": "the two sites"
#: is how a corridor or a split campus is described too. "Two data centers" is not
#: here at all: beside the four stored figures it stood next to on 2026-11-24 it meant
#: one site's buildings, or a list of other campuses, never a sum.
_MANY_SITES = re.compile(
    r"\b(?:multiple|several|both|three|four|five|six|\d+) "
    r"(?:new |separate |data[- ]cent(?:er|re) )*(?:campuses|sites|locations)\b"
    r"|\btwo (?:new |separate |data[- ]cent(?:er|re) )*campuses\b"
    r"|\b\w+ county investment\b"
)

#: A company's operations in a place are everything it runs there: "its Southaven
#: operations could amount to an over $45 billion investment" became MACROHARDRR's
#: investment on 2026-11-13, one building of xAI's Southaven site with its power plant.
#: For money only, and with a place or kind named: "expanding the facility's
#: operations ... could draw 260 megawatts" is one campus's demand.
_OPERATIONS = re.compile(r"\b(?:its|their|the company's|\w+'s) (?:[a-z]+ ){1,2}operations\b")

#: The object is an energy project with a data center in it, whatever else the
#: clause says: "a $22.3 billion energy infrastructure campus", "a natural
#: gas-powered energy and data center campus".
_ENERGY_OBJECT = re.compile(
    r"\b(?:energy|power) infrastructure\b|\b(?:energy|power) (?:and|&) (?:data[- ]cent|ai\b)"
    r"|\bdata[- ]cent(?:er|re) (?:and|&) (?:power|energy) campus\b"
    r"|\b(?:clean|nuclear) energy campus\b"
)

#: The utility's side of the bill: generation, storage or grid built *for* the data
#: center. "AES will acquire or build new generation, storage and grid infrastructure
#: for a 390-MW data center ... at an estimated project cost of about $737 million"
#: became Google Monrovia's investment on 2026-11-11. Only with "for", "to serve" or
#: "serving" after it: a campus budget that merely includes grid upgrades says
#: "including" or "with".
_INFRASTRUCTURE_FOR_IT = re.compile(
    r"\b(?:generation|grid|transmission|storage|electric(?:al)?|utility)\b[\w ,&-]{0,40}?"
    r"\binfrastructure (?:for|to serve|serving) (?:a|an|the)\b"
)

#: For megawatts only the last of those: a sentence about a data center's demand says
#: "with direct access to energy infrastructure" as often as not.
_MW_ENERGY_OBJECT = re.compile(r"\b(?:clean|nuclear) energy campus\b")

#: A power plant in the clause. For money it counts only when the clause does not
#: make the plant the supplier or the neighbour (`_SUPPLIER`): "powered by the
#: Freestone Energy Center", "the data center proposed at the Cayuga Power Plant".
_PLANT = re.compile(
    r"\b(?:power plants?|power stations?|generating stations?|gas turbines|power generation|"
    r"generation capacity|generating capacity)\b"
)
_SUPPLIER = re.compile(
    r"\b(?:powered by|supplied by|served by|fed by|adjacent|next to|near|beside|colocated|"
    r"co-located|former|draw\w*|consum\w*|use|uses|using|demand\w*|enough)\b"
)

#: A megawatt figure whose own noun is a plant: "an 800 megawatt power plant",
#: "2.16 GW of natural-gas generation". A data center's demand is described beside a
#: plant constantly ("1.8 gigawatts, nearly the generation capacity of the Hoover
#: Dam"), so for megawatts only the figure's own noun decides.
_MW_IS_PLANT = re.compile(
    r"^(?:\s+(?:of|in|from))?(?:\s+(?:new|natural|natural-gas|gas|gas-fired|nuclear|on-site|onsite|"
    r"combined-cycle|solar|wind|operational|behind-the-meter|installed|an|a|the))*\s+"
    r"(?:power plant|power station|generating station|generation|generating capacity|turbines?|"
    # Fuel cells with up to three words of maker and fuel between: "2.45 GW of
    # installed Bloom fuel cell capacity" set Project Jupiter's plan on 2026-11-13.
    # Only here: "draws 2.45 gigawatts from a private microgrid" is the campus's demand.
    r"microgrid|(?:[a-z][\w-]*\s+){0,3}fuel[- ]cells?)\b"
)

#: A later expansion's ceiling, not the plan: "a clear expansion path to 8GW+", "a
#: 1,000-megawatt base case with potential expansion to 1,500 megawatts". Matched only
#: directly before the figure. "Designed to scale to 1 gigawatt" is how a plan is
#: often stated, so bare "scale to" is not here — only scaling that is a possibility:
#: "100-200 MW of power at launch, with potential scaling to 4 GW" set Roswell's plan
#: to 4,000 MW on 2026-11-11.
_EXPANSION_CEILING = re.compile(
    r"\b(?:expansion path|potential expansion|potential to (?:expand|scale|grow)|expandable|"
    r"potential(?:ly)? scaling|could (?:expand|grow|scale)|possible expansion|"
    r"option to expand|future expansion|further expansion|eventual expansion|"
    r"room to (?:expand|grow))\s+to\s+(?:about |approximately |roughly |more than |over |up to )?$"
)

#: The figure belongs to one named campus: "a 192MW campus in Culpeper". A list of
#: campuses with their own figures is not a figure for the list.
_OWN_OBJECT = re.compile(
    r"^\s+(?!of\b)(?:[\w-]+\s+)?(?:campus|data cent(?:er|re)|facility)\b(?!s)"
    r"(?!\s+(?:and|&)\s+(?:power|energy))"
)

_CLAUSE_END = re.compile(r";|\.(?=\s|$)")
_CLAUSE_REACH = 160


def _clause_figures(text: str, field: str) -> list[tuple[float, str, str]]:
    """(amount, words before, words after) for each figure of `field` in `text`.

    Before and after stop at the clause's end and at the neighbouring figures of the
    same kind, so "$2 billion in the campus, part of $80 billion across multiple
    sites" gives the multiple sites to the $80 billion only.
    """
    out = []
    if field == "investment_usd":
        found = [(m, _dollars(m.group(0))) for m in re.finditer(_MONEY, text)]
    else:
        found = []
        for m in _MW_FIGURE.finditer(text):
            number = float(m.group(1).replace(",", ""))
            found.append((m, number * 1000 if m.group(2).startswith("g") else number))
    for i, (m, amount) in enumerate(found):
        if amount is None:
            continue
        floor = found[i - 1][0].end() if i else 0
        ceiling = found[i + 1][0].start() if i + 1 < len(found) else len(text)
        before = text[max(floor, m.start() - _CLAUSE_REACH) : m.start()]
        after = text[m.end() : min(ceiling, m.end() + _CLAUSE_REACH)]
        out.append((amount, _CLAUSE_END.split(before)[-1], _CLAUSE_END.split(after)[0]))
    return out


def wider_kind(quote: str | None, value: Any, field: str) -> str | None:
    """`covers_more` when the claimed figure is for more than this campus, or None.

    Stage 3 of the investment-accuracy work. On 2026-11-11 three of the six wrong
    investment figures left in the answer key were real figures for a bigger object:
    "a $22.3 billion energy infrastructure campus" (Project Star), a $10 billion plan
    to turn a generating station into "a natural gas-powered energy and data center
    campus" (Homer City), and two campuses summed into "Madison County investment".
    The reader's own scope label had said "this site" for all of them.

    A later expansion's ceiling counts too ("a clear expansion path to 8GW+",
    "potential expansion to 1,500 megawatts"): it is a figure for more than the
    campus being planned.

    Read from the verified sentence like `money_kind`, for `investment_usd` and
    `mw_planned`, and only for the figure claimed (within 5%). Kept narrow on
    purpose: drafts that read "over the next ten years", "across all phases" or
    "combined investment" as wider refused a campus's own total every time, and
    megawatts sit beside a power plant in most sentences about a data center's demand.
    """
    if not quote or value is None or isinstance(value, bool):
        return None
    try:
        claimed = float(value)
    except (TypeError, ValueError):
        return None
    if claimed <= 0:
        return None
    text = " ".join(str(quote).lower().split())
    if field == "investment_usd":
        text = _dollar_signs(text)
    figures = [
        (before, after)
        for amount, before, after in _clause_figures(text, field)
        if abs(amount - claimed) <= 0.05 * claimed
    ]
    # A later expansion's ceiling is never the plan, whatever noun follows it.
    if figures and all(_EXPANSION_CEILING.search(before) for before, _ in figures):
        return "covers_more"
    # A sentence that gives the figure to one campus of its own anywhere — "a 10 GW
    # data center campus powered by 10 GW of new generation" — is that campus's.
    if any(_OWN_OBJECT.match(after) for _, after in figures):
        return None
    for before, after in figures:
        clause = f"{before} {after}"
        if _MANY_SITES.search(clause):
            return "covers_more"
        if field == "investment_usd":
            if (
                _ENERGY_OBJECT.search(clause)
                or _INFRASTRUCTURE_FOR_IT.search(clause)
                or _OPERATIONS.search(clause)
                or (_PLANT.search(clause) and not _SUPPLIER.search(clause))
            ):
                return "covers_more"
        elif _MW_IS_PLANT.match(after) or _MW_ENERGY_OBJECT.search(clause):
            return "covers_more"
    return None


#: Words that make the figure after them an approximation: "computing capacity of
#: nearly 1 gigawatt". Only for a round figure (`_significant_digits` ≤ 2):
#: "approximately $1.234 billion" is a sum of seven building filings, as precise as
#: the article could make it. Bounds are not here. "Up to" is how plans are stated
#: ("planned capacity of up to 525 megawatts"), and a floor is as often the better
#: figure as the worse: on the 2026-11-13 copy, demoting "more than" handed Rowan
#: Temple's "more than $3 billion in planned investment" to an older "$700 million
#: data center" as readily as it lifted Cologix's $1 billion over "exceeding $274
#: million".
_ROUGHLY = re.compile(
    r"(?:\b(?:nearly|almost|about|around|roughly|approximately|approx\.?|some|close to|"
    r"just (?:under|over|shy of))\s+|~\s*)$"
)


def _significant_digits(amount: float) -> int:
    """How many digits a figure was stated with: 1,200 → 2, 1.234 billion → 4."""
    digits = f"{amount:.6g}".split("e")[0].replace(".", "").replace("-", "")
    return len(digits.strip("0")) or 1


@lru_cache(maxsize=65536)
def stated_roughly(quote: str | None, value: Any, field: str) -> bool:
    """Whether the sentence gives the claimed figure only roughly.

    "Four data centers with computing capacity of nearly 1 gigawatt" claims 1,000 MW
    for Vantage Lighthouse; five other articles say 1,300. All weigh the same, so the
    article read last decided, and on 2026-11-11 that was the approximation
    (`upsert.rank_claims` now ranks an exact figure ahead of a rough one of the same
    weight, unless another sentence states the rough one exactly). Only for the
    figure claimed (within 5%), like `wider_kind`, and only for investment and
    megawatts; a date's coarseness is its `date_precision`.
    """
    if not quote or value is None or isinstance(value, bool):
        return False
    try:
        claimed = float(value)
    except (TypeError, ValueError):
        return False
    if claimed <= 0:
        return False
    text = " ".join(str(quote).lower().split())
    if field == "investment_usd":
        text = _dollar_signs(text)
    figures = [
        (amount, before)
        for amount, before, _ in _clause_figures(text, field)
        if abs(amount - claimed) <= 0.05 * claimed
    ]
    return bool(figures) and all(
        _ROUGHLY.search(before) and _significant_digits(amount) <= 2 for amount, before in figures
    )


#: A figure in a range a hedge may put before it: "to more than $50 billion".
_HEDGE = (
    r"(?:(?:more than|over|about|around|roughly|approximately|nearly|almost|some|"
    r"an estimated|a total of|as much as|up to|at least|just over|just under)\s+)?"
)

#: A verb that moves a figure, ending in "to" right before the claimed figure:
#: "raised the investment to more than $50 billion", "increasing its investment
#: from $12 billion to $18 billion", "is being expanded to 450 megawatts".
_MOVED_TO = re.compile(
    r"\b(?:rais(?:ed|es|ing)|increas(?:ed|es|ing)|boost(?:ed|s|ing)|expand(?:ed|s|ing)|"
    r"upsiz(?:ed|es|ing)|lift(?:ed|s|ing)|bump(?:ed|s|ing)|upp(?:ed|ing)|"
    r"revis(?:ed|es|ing)|updat(?:ed|es|ing)|scal(?:ed|es|ing) (?:up|back|down)|cut(?:s|ting)?|"
    r"reduc(?:ed|es|ing)|trimm(?:ed|ing)|lower(?:ed|s|ing)|downsiz(?:ed|es|ing)|shr[ua]nk|"
    r"doubl(?:ed|es|ing)|tripl(?:ed|es|ing)|gr(?:ew|own|owing|ows)|jump(?:ed|s)|"
    r"climb(?:ed|s)|ris(?:en|es)|rose|slash(?:ed|es)|pared|hik(?:ed|es))\b"
    r"[^;]{0,90}?\bto\s+" + _HEDGE + r"$"
)

#: "from $12 billion to $18 billion": an earlier figure, then the claimed one.
_FROM_TO = re.compile(r"\bfrom\s+[^;]{0,40}?\d[^;]{0,30}?\bto\s+" + _HEDGE + r"$")

#: "now" shortly before the figure: "Meta now plans 2 GW", "is now valued at $15
#: billion". Not "until now", "by now", "for now", "from now", "as of now".
_NOW = re.compile(r"(?<!until )(?<!by )(?<!for )(?<!from )(?<!of )\bnow\b[^;]{0,40}$")

#: After the figure, a comparison with the one it replaced: "$18 billion, up from $12
#: billion", "1 GW, an increase from 600 MW", "$4.5 billion, compared with an earlier
#: $3 billion".
_CHANGED_FROM = re.compile(
    r"^\W{0,3}(?:(?:\w+\s+){0,2}?(?:up|down) from\b|"
    r"(?:from|over|versus|vs\.?|compared (?:with|to)) (?:a |an |the |its )?"
    r"(?:previous|prior|earlier|original|initial|previously)\b|"
    r"(?:an? )?(?:increase|decrease|jump|rise|drop|reduction|cut) (?:from|over|of)\b)"
)

#: Words that make what follows a possibility rather than what happened: "could grow
#: to 10 GW", "a potential expansion to 1,500 megawatts", "designed to scale to".
#: Those are ceilings (`_EXPANSION_CEILING`), not changes.
_NOT_YET = re.compile(
    r"\b(?:could|might|may|would|potential(?:ly)?|possible|possibly|option to|ability to|"
    r"room to|designed to|able to|if|expandable|eventually|ultimately|someday)\b"
)

#: A date moved: "delayed to 2028", "pushed back to the second half of 2027",
#: "now expected to open in 2029", "postponed until 2028".
_DATE_MOVED = re.compile(
    r"\b(?:delay(?:ed|s|ing)?|push(?:ed|es|ing)(?: (?:back|out))?|mov(?:ed|es|ing) "
    r"(?:up|back|forward|out)|slipp?(?:ed|s|ing)?|postpon(?:ed|es|ing)|resched\w*|"
    r"revis(?:ed|es|ing)|deferr?(?:ed|s|ing)?|accelerat\w*|brought forward|"
    r"now (?:expected|slated|scheduled|set|planned|targeted|anticipated|projected|due))\b"
    r"[^;]{0,80}$"
)

#: "a year later than planned", "rather than 2027", "instead of late 2026".
_DATE_CHANGED_FROM = re.compile(
    r"^[^;]{0,40}?\b(?:(?:a|one|two|\w+) (?:years?|months?|quarters?) "
    r"(?:later|earlier|behind|ahead of)|rather than|instead of|(?:up|down|back) from)\b"
)

#: "moved from late 2027 to mid-2028".
_DATE_FROM_TO = re.compile(
    r"\bfrom\s+(?:[\w-]+\s+){0,3}[\w-]*20\d\d\s+to\s+(?:[\w-]+\s+){0,3}(?:\w+-)?$"
)

_YEAR = re.compile(r"\b(20\d\d)\b")


def _clause_before(text: str, start: int) -> str:
    """The clause the figure at `start` sits in, up to the figure: earlier figures
    included, unlike `_clause_figures`, because "from $12 billion to" is the point."""
    return _CLAUSE_END.split(text[max(0, start - _CLAUSE_REACH) : start])[-1]


def _past_year(before: str, year: int | None) -> bool:
    """Whether the clause dates the change before the report: "In September 2025,
    Microsoft revealed it was increasing its investment to $7.3 billion", read in a
    2026 article, is that article retelling an old change, not reporting one."""
    if year is None:
        return False
    return any(int(y) < year for y in _YEAR.findall(before))


#: The whole campus finished, not its first building online: "the entire campus is
#: currently scheduled for completion by June 2036", "full build-out by 2032", "the
#: last of the four buildings by the end of 2027". Not "fully operational", which is
#: how a one-building project states its opening.
_BUILD_OUT = re.compile(
    r"\b(?:(?:entire|whole|full|final) (?:campus|project|site|facility|development|build[- ]?out|"
    r"buildout)|"
    r"fully (?:built[- ]out|built|developed)|full (?:build[- ]?out|buildout)|"
    r"(?:build[- ]?out|buildout) (?:is |will be )?(?:complete|finished)|"
    r"all (?:\w+ )?(?:phases|buildings)|final phase|last (?:of the \w+ (?:\w+ )?)?(?:phase|building)s?|"
    # "...the first in 2026 and the last by the end of 2027"; not "the last quarter".
    r"the last (?:one )?(?:by|in|to)\b)"
)
#: How far before its year a build-out phrase may stand.
_BUILD_OUT_REACH = 90


#: The first part of a campus, named between a build-out and its year.
_FIRST_PART = re.compile(
    r"\b(?:initial|first|opening|phase (?:1|one|i)\b|first phase|first building)"
)


@lru_cache(maxsize=65536)
def online_kind(quote: str | None, value: Any) -> str | None:
    """`build_out` when the sentence dates the whole campus's completion, or None.

    `expected_online` is when a campus first comes online. "The entire campus is
    currently scheduled for completion by June 2036" is when its last building does,
    and became Homer City's online date on 2026-11-13. Read like `wider_kind`: only
    for the year claimed, and only when every mention of that year is a completion
    of the whole — "the first building in 2027 and the entire facility by 2028"
    gives 2027 to the first building and refuses only 2028.
    """
    if not quote or value is None:
        return None
    year = str(value)[:4]
    if not year.isdigit():
        return None
    text = " ".join(str(quote).lower().split())
    mentions = [m.start() for m in re.finditer(rf"\b{year}\b", text)]

    def finished(at: int) -> bool:
        # The words since the year before this one: "full buildout ... around 2038, with
        # the first building targeted for 2028" gives the build-out to 2038 alone.
        before = re.split(r"\b20\d\d\b", _clause_before(text, at))[-1]
        found = list(_BUILD_OUT.finditer(before))
        if not found or len(before) - found[-1].end() > _BUILD_OUT_REACH:
            return False
        # "1 GW at full buildout, with initial energization targeted for June 2028": the
        # build-out sizes the campus, and the year is the first phase's.
        return not _FIRST_PART.search(before[found[-1].end() :])

    if mentions and all(finished(at) for at in mentions):
        return "build_out"
    return None


@lru_cache(maxsize=65536)
def reports_change(quote: str | None, value: Any, field: str, year: int | None = None) -> bool:
    """Whether the sentence reports that the claimed figure replaced another.

    The one kind of later evidence that should reopen a decision. Measured on
    2026-11-13: a ruling's figure printed again after the ruling was an echo in
    nearly every case read — Hyperion's 2024 "$10 billion" in a November 2026 article,
    "announced plans in spring 2024 to build a $3.3 billion data center" — so neither
    a timer nor a repeat is a reason to let a decision go. A sentence saying the
    figure *moved* — "increasing its investment from $12 billion to $18 billion",
    "raised the investment to more than $50 billion", "delayed to 2028" — is.

    For `investment_usd` and `mw_planned` (the claimed figure, within 5%, must be
    where the change lands) and `expected_online` (the claimed year). `year` is the
    report's own year: a clause dated before it ("In September 2025, …") retells an
    old change. A possibility — "could grow to", "potential expansion to" — is a
    ceiling and never a change.
    """
    if not quote or value is None or isinstance(value, bool):
        return False
    text = " ".join(str(quote).lower().split())
    if field == "expected_online":
        target = str(value)[:4]
        if not target.isdigit():
            return False
        for m in re.finditer(rf"\b{target}\b", text):
            before = _clause_before(text, m.start())
            after = _CLAUSE_END.split(text[m.end() : m.end() + _CLAUSE_REACH])[0]
            if _NOT_YET.search(before[-60:]):
                continue
            # "from 2027 to 2028" names the old year itself; any other earlier year
            # in the clause dates a retelling.
            if _DATE_FROM_TO.search(before):
                return True
            if _past_year(before, year):
                continue
            if _DATE_MOVED.search(before) or _DATE_CHANGED_FROM.search(after):
                return True
        return False
    if field not in ("investment_usd", "mw_planned"):
        return False
    try:
        claimed = float(value)
    except (TypeError, ValueError):
        return False
    if claimed <= 0:
        return False
    if field == "investment_usd":
        found = [(m, _dollars(m.group(0))) for m in re.finditer(_MONEY, text)]
    else:
        found = [
            (m, float(m.group(1).replace(",", "")) * (1000 if m.group(2).startswith("g") else 1))
            for m in _MW_FIGURE.finditer(text)
        ]
    for m, amount in found:
        if amount is None or abs(amount - claimed) > 0.05 * claimed:
            continue
        before = _clause_before(text, m.start())
        after = _CLAUSE_END.split(text[m.end() : m.end() + _CLAUSE_REACH])[0]
        moved = _MOVED_TO.search(before) or _FROM_TO.search(before) or _NOW.search(before)
        cue = moved.start() if moved else None
        if moved is None and _CHANGED_FROM.search(after):
            cue = len(before)
        if cue is None:
            continue
        # A possibility or a dated retelling before the cue makes it no change.
        if _NOT_YET.search(before[max(0, cue - 60) : cue + 30]) or _past_year(before[:cue], year):
            continue
        return True
    return False


def _events(raw: dict[str, Any], article_text: str, url: str) -> list[EventRecord]:
    """Milestones from one extracted project, each verified against the article.

    The last extracted structure to get a gate. The prompt has said "Only
    milestones whose date you can quote" since v1 — a request with no mechanism,
    which is exactly the distinction this module's docstring draws — and the
    events fed the track strip on the model's say-so. Observed live on Fairwater
    (#1): a `groundbreaking` dated 2026-06-23 whose own description reads "Open
    house event held to announce opening", counted as breaking ground two years
    after the site actually did.

    Same discipline as `_risks`, and the same non-requirement: the *description*
    stays the model's own words (demanding it be verbatim is what took the old
    `blocker` to zero coverage). What must be real is the quote beside it — a
    failed or missing one demotes the event to 待确认 rather than deleting it,
    because a milestone an article stated vaguely is still worth showing, just
    never worth showing as verified.
    """
    events: list[EventRecord] = []
    for entry in raw.get("events") or []:
        if not isinstance(entry, dict):
            continue
        event_type = str(entry.get("event_type") or "").strip().lower().replace(" ", "_")
        if event_type not in EVENT_TYPES:
            continue
        try:
            when = norm_date_detail(entry.get("event_date"), field="event_date").value
        except NormalizationError:
            continue
        description = norm_text(entry.get("description"))
        if when is None or not description:
            continue

        offered = norm_text(entry.get("quote"))
        unconfirmed: str | None = None
        quote: str | None = None
        if not offered:
            unconfirmed = "no_quote"
        else:
            recovered = _verbatim_run(offered, article_text)
            if recovered.text is None:
                # A sentence nobody published cannot vouch for a date. The event
                # survives; the fabrication does not.
                unconfirmed = "quote_unverified"
            elif not _event_quote_supports(event_type, recovered.text):
                # Real sentence, wrong tense. "Peak construction workforce expected
                # to reach 5,000" is a forecast, and filed as `equipment_install`
                # with a date that has since passed it made a campus with nothing
                # installed report its construction track complete.
                log.warning(
                    "event quote for %s describes a plan rather than an event; keeping it as 待确认",
                    event_type,
                )
                unconfirmed = "forecast"
            elif event_type == "announced" and _only_listing_dates(recovered.text):
                # A directory's listing line — "Proposed · first reported Sep 17,
                # 2026" — dates the listing, not the announcement. Nine announcements
                # on 2026-10-19 were dated this way, some on projects already dead.
                log.warning(
                    "event quote for announced gives only a directory's listing date; "
                    "keeping it as 待确认: %r",
                    _for_log(recovered.text),
                )
                unconfirmed = "listing_date"
            else:
                quote = recovered.text[:500]
        # The model's own description can say it plainly when the quote does not:
        # "Switch Round Rock expected to begin operations" over "Estimates … to begin
        # operations range from late 2024 into 2025". Checked whatever the quote said,
        # because a forecast with a clean sentence is still a forecast.
        if unconfirmed != "forecast" and description_is_forecast(event_type, description):
            unconfirmed, quote = "forecast", None

        events.append(
            EventRecord(when, event_type, description, url, quote=quote, unconfirmed=unconfirmed)
        )
    return events


def _risk_quote_supports(category: str, quote: str) -> bool:
    """Does this sentence contain wording for the category it is filed under?

    Word by word, in any inflection of a `_RISK_EVIDENCE` entry: "approved" is
    permitting wording because "approve" is, and "issue" is not litigation wording
    although it ends in "sue". Pass the sentence (`_risk_sentence`), not the clause
    the model copied out of it.
    """
    words = _words(quote)
    return any(_states_term(words, term) for term in _risk_terms(category))


def _risk_sentence(quote: str, article: str) -> str:
    """The article's own sentence around a quote it contains: what the category check reads.

    A model quotes the clause that names the obstacle and leaves the rest behind —
    "has only been filed, not approved" out of a sentence that begins "The
    water-rights change application". Judging the clause alone refused correct
    obstacles whose subject sat a few words earlier; judging the sentence is still
    judging only words the article published, in the sentence the quote is from
    (`_verbatim_run`, which stops at that sentence's edges). A quote too short to
    place (`MIN_EXACT_CHARS`) is judged as it stands.
    """
    return _verbatim_run(quote, article).text or quote


#: Wording that makes a sentence a PLAN rather than a record of something done.
#:
#: A milestone is something that happened. `tracks.standing` now refuses to count
#: an event dated in the future, which catches the honest case — but not a
#: forward-looking sentence given a date already past. Hyperion (#10) recorded
#: "Peak construction workforce expected to reach 5,000" as `equipment_install`
#: on 2026-06-01, and because that date had come, the construction track read
#: `equipment_install, complete` on a campus with nothing installed.
#:
#: The list is the one `prompts/_industry.txt` §6 enumerates, so the prompt that
#: refuses to emit these and the gate that refuses to trust them cite one source.
_PLANNED_WORDING: Final[tuple[str, ...]] = (
    "expected to",
    "is expected",
    "are expected",
    "expects to",
    "scheduled to",
    "scheduled for",
    "is scheduled",
    "targeted for",
    "targeting",
    "will begin",
    "will start",
    "will be",
    "plans to",
    "planned for",
    "aims to",
    "set to",
    "due to begin",
    "once operational",
    "when complete",
    "upon completion",
    "would be",
    "could be",
    # Found missing on Switch's The Rock (#44): "Estimates for Switch in Round Rock
    # … to begin operations range from late 2024 into 2025", filed as `energized`.
    "estimates for",
    "estimated to",
    "expected online",
    "expected operational",
    "anticipated to",
    "projected to",
    "slated to",
    "slated for",
    "could start",
    "could begin",
)

#: Milestones that are something done in the world — a building energised, ground
#: broken, a permit granted — so a forecast of one is not one. `announced`,
#: `expanded` and `permit_filed` are statements of intent by nature ("unveiled
#: plans"), and `delayed` is derived, so none of them is checked.
COMPLETION_EVENTS: Final[frozenset[str]] = frozenset(
    {
        "land_acquired",
        "permit_approved",
        "interconnection_agreement",
        "site_work",
        "groundbreaking",
        "equipment_install",
        "energized",
        "first_customer",
    }
)

#: Forward-looking wording in the model's own one-line description of a milestone.
_FORECAST_DESCRIPTION: Final = re.compile(
    r"\b(expect(?:s|ed)?|estimat(?:e|es|ed)|anticipat(?:e|es|ed)|projected|scheduled|"
    r"slated|target(?:s|ed)?|set to|due to|plan(?:s|ned)? (?:to|for)|will|could|would)\b",
    re.IGNORECASE,
)

#: Wording that says it happened, which outranks forecast wording beside it:
#: "Construction began on Phase I, two buildings with 200MW planned for 2026".
_HAPPENED: Final = re.compile(
    r"\b(began|begun|broke|broken|opened|completed|finished|energi[sz]ed|went live|"
    r"came online|started|delivered|commissioned|signed|acquired|closed|approved|"
    r"granted|installed|topped out|already)\b",
    re.IGNORECASE,
)

#: "expected to be approved", "set to begin": an infinitive is the thing expected,
#: so its verb is not evidence the milestone happened.
_INFINITIVE: Final = re.compile(r"\bto (?:be |have )?\w+", re.IGNORECASE)


def description_is_forecast(event_type: str, description: str | None) -> bool:
    """Whether a milestone's own description says it has not happened yet.

    Only for `COMPLETION_EVENTS`. Forward-looking wording counts unless the
    description also says the thing happened, outside an infinitive: "Project
    expected to be operational" is a forecast; "Construction began on Phase I, with
    200 MW planned" is not. Pure, so `backfill events` applies exactly the rule a
    fresh ingest does.
    """
    if event_type not in COMPLETION_EVENTS or not description:
        return False
    if not _FORECAST_DESCRIPTION.search(description):
        return False
    return not _HAPPENED.search(_INFINITIVE.sub(" ", description))


def _event_quote_supports(event_type: str, quote: str) -> bool:
    """Does this quote record something that HAPPENED, not something planned?

    Deliberately narrower than `_risk_quote_supports`: that one asks whether the
    sentence is about the right *category*, this asks whether it is about the past
    at all. Checking for milestone-specific vocabulary as well was tempting and
    wrong — articles describe a groundbreaking in a hundred ways, and a keyword
    list would reject good citations to catch a failure mode that is really about
    tense.

    A failing quote demotes the event to 待确认 rather than deleting it, the same
    as an unverifiable one: an article that mentions a milestone in a forward-looking
    sentence may still be reporting a real milestone somewhere else, and deletion
    is the one repair this codebase has learned is not durable.

    **Only for `COMPLETION_EVENTS`**, as that set says and as
    `description_is_forecast` always did. An announcement is a statement of intent,
    so its own sentence says "will build" or "plans to" — that is what announcing
    is. This ran on every type, and announcements were the commonest casualty: 25
    of the 29 non-completion milestones it demoted on 2026-10-19, and 46 in the
    database that night (31 announced, 7 expanded, 6 permit_filed, 2 delayed),
    each recorded as a plan and dropped from the project's track.
    """
    if event_type not in COMPLETION_EVENTS:
        return True
    normalized = _normalize_for_match(quote)
    return not any(token in normalized for token in _PLANNED_WORDING)


#: A block may name at most this many tranches. Beyond it the model is dividing a
#: campus rather than reporting what an article distinguished. Same log-and-truncate
#: as `MAX_PROJECTS_PER_ARTICLE`.
MAX_BLOCKS_PER_PROJECT: Final = 8


def _sentence_around(quote: str, article: str) -> str:
    """The article's own sentence containing `quote`, or the quote if not found.

    A model quotes a fragment — "up to 48 megawatts of IT capacity" — from a
    sentence that named the block earlier: "Iron Mountain is building AZP-2 in
    Phoenix, a three-story facility spanning 530,000 square feet and up to 48
    megawatts of IT capacity." Testing the fragment for the block's name would
    reject a perfectly good citation, so the check is applied to the sentence the
    article actually wrote. Reuses `_widen_to_sentence`, and everything it adds is
    the article's own text.
    """
    haystack, offsets = _normalize_with_offsets(article)
    needle = _normalize_for_match(quote)
    if not needle:
        return quote
    at = haystack.find(needle)
    if at == -1:
        return quote
    start = offsets[at]
    end = offsets[min(at + len(needle), len(offsets)) - 1] + 1

    # Full sentence bounds, not `_widen_to_sentence`. That helper deliberately
    # leaves a span alone when it finds no boundary, which is right when it is
    # recovering an edited quote and wrong here: the commonest case is a quote from
    # the *first* sentence of an article, where there is no preceding boundary to
    # find and the block's name sits at the very start.
    boundaries = [m.end() for m in _SENTENCE_END.finditer(article, 0, start)]
    if boundaries:
        start = boundaries[-1]
    else:
        paragraph = article.rfind(chr(10) * 2, 0, start)
        start = paragraph + 2 if paragraph != -1 else 0

    closing = _SENTENCE_END.search(article, end)
    end = closing.start() + 1 if closing else len(article)
    return article[start:end].strip()


def _quote_names_the_block(label: str, parent: str | None, quote: str) -> bool:
    """Does this verified quote actually mention the block it is cited for?

    **The most important check in the block path**, and it exists because
    `evidence_gate` deliberately does the opposite. That function ignores the
    model's field labels and lets any verified quote support any value — earned
    behaviour that recovered 89 correctly-evidenced values across 64 projects.

    At block granularity the same tolerance *is* the project-39 bug: it would let
    an SEC filing's sentence about "AZP-3 Phase 3" evidence AZP-2's capacity. Block
    megawatts get summed, so a quote about the wrong tranche does not merely
    mislabel a value — it changes a total.

    A quote passes when it satisfies **any one segment** of the label or its parent:
    the segment's head must appear, and if that segment carries an ordinal then some
    form of the ordinal must appear too. Requiring the ordinal is what separates
    AZP-2 from AZP-3, which share a stem; allowing any *form* of it is what admits
    "The first phase 8 megawatts of customer capacity" for a block labelled
    "Phase 1", the commonest phrasing in the corpus.
    """
    from tracker import blocks as blocks_mod

    words = set(re.findall(r"[a-z0-9]+", _normalize_for_match(quote)))
    requirements = blocks_mod.segment_requirements(label, parent)
    if not requirements:
        return False
    return any(
        head in words and (not ordinals or bool(ordinals & words))
        for head, ordinals in requirements
    )


def _blocks(
    raw: dict[str, Any], article_text: str, url: str
) -> tuple[list[BlockRecord], list[str]]:
    """Capacity blocks from one extracted project. Returns ``(kept, disclosures)``.

    Structured like `_risks`, and gated twice for the same reason.

    **Each block's evidence pool is sealed.** `evidence_gate` is called once per
    block over that block's own evidence list only, so inside a block a quote may
    support any of its fields — keeping the recovery behaviour that matters — while
    across blocks nothing crosses. That containment is the whole point: project 39
    is one row holding AZP-2's capacity beside AZP-3's money and date.
    """
    from tracker.vocab import BLOCK_STATUSES, DEFAULT_BLOCK_STATUS

    entries = raw.get("blocks")
    if not isinstance(entries, list) or not entries:
        return [], []

    kept: list[BlockRecord] = []
    notes: list[str] = []
    seen: set[str] = set()

    for entry in entries[:MAX_BLOCKS_PER_PROJECT]:
        if not isinstance(entry, dict):
            continue
        label = norm_text(entry.get("label"))
        if not label:
            continue

        parent = norm_text(entry.get("parent"))
        # Dedup in Python, not on the UNIQUE: two same-key blocks in one payload
        # would abort the whole article, which `_upsert_events` records as a real
        # failure mode.
        from tracker import blocks as blocks_mod

        key = blocks_mod.block_key(label, parent).value
        if key in seen:
            log.debug("%s: two blocks resolve to %r; keeping the first", url, key)
            continue
        seen.add(key)

        status = norm_text(entry.get("status")) or DEFAULT_BLOCK_STATUS
        if status not in BLOCK_STATUSES:
            log.warning("%s: block %r has unusable status %r; defaulting", url, label, status)
            status = DEFAULT_BLOCK_STATUS

        values: dict[str, Any] = {}
        for name, parse in (
            ("mw", lambda v: soft(norm_mw_detail, v, field="mw_planned")),
            ("investment_usd", lambda v: soft(norm_money_detail, v, field="investment_usd")),
            ("expected_online", lambda v: soft(norm_date_detail, v, field="expected_online")),
            ("energized_on", lambda v: soft(norm_date_detail, v, field="expected_online")),
        ):
            detail = parse(entry.get(name)) if entry.get(name) is not None else None
            if detail is not None and detail.value is not None:
                values[name] = detail.value
        customer = norm_text(entry.get("customer"))
        if customer:
            values["customer"] = customer

        # Sealed: this block's evidence and nothing else.
        pool = entry.get("evidence")
        confirmed, quotes, dropped = evidence_gate(
            values, pool if isinstance(pool, list) else [], article_text
        )

        # Second gate: a verified quote must name this block. A real sentence about
        # a different tranche is exactly what must not get through.
        for name in list(confirmed):
            quote = quotes.get(name)
            in_context = _sentence_around(quote, article_text) if quote else ""
            if quote and not _quote_names_the_block(label, parent, in_context):
                log.debug(
                    "%s: quote for block %r field %r does not name the block; "
                    "keeping the value as 待确认",
                    url,
                    label,
                    name,
                )
                confirmed.pop(name, None)
                quotes.pop(name, None)
                # The quote is the article's own; it just belongs to a different
                # tranche. Same reason a mislabelled field quote gets.
                dropped[name] = "quote_off_target"

        unconfirmed = {name for name in values if name not in confirmed}
        kept.append(
            BlockRecord(
                label=label,
                parent=parent,
                mw=values.get("mw"),
                status=status,
                customer=values.get("customer"),
                expected_online=values.get("expected_online"),
                energized_on=values.get("energized_on"),
                investment_usd=values.get("investment_usd"),
                # Only for fields the gate actually confirmed. `quotes` also holds
                # the model's own labels for values that were dropped — pairing one
                # with a 待确认 value would dress it as a quoted fact, which is the
                # single thing the tier exists to prevent. Same filter the source
                # path applies to `SourceRecord.quotes`.
                quotes={k: q for k, q in quotes.items() if k in confirmed},
                unconfirmed=frozenset(unconfirmed),
            )
        )

    if len(entries) > MAX_BLOCKS_PER_PROJECT:
        notes.append(
            f"{len(entries) - MAX_BLOCKS_PER_PROJECT} further block(s) named by this "
            "article were not recorded"
        )
    notes.extend(vague_block_note(kept))
    return kept, notes


def vague_block_note(kept: list[BlockRecord]) -> list[str]:
    """The 待确认 disclosure for a set of blocks. Empty when they are all cited.

    Split out because the backfill routes a portfolio article's blocks across
    several project rows *after* `_blocks` has run, and the note has to describe
    the blocks that row actually kept. It did not: the first tranche told STACK's
    Chicago row that "Portland Expansion" was unconfirmed, about a block that had
    already been sent to the Portland row.
    """
    vague = sorted(
        {b.label for b in kept for name in b.unconfirmed if name in {"mw", "investment_usd"}}
    )
    if not vague:
        return []
    return [
        "block figures kept as 待确认 because no quote in the article names that "
        f"block: {', '.join(vague)}"
    ]


#: Hard ceiling on parties taken from one article for one project. A campus has a
#: developer, an owner, an operator, a tenant, a utility and a builder; a list
#: longer than that is the model enumerating every company the article mentions.
MAX_PARTIES_PER_PROJECT = 8

#: Wording that licenses each `role`, on exactly the terms `_BOUND_MARKERS` sets:
#: the sentence has to say it, or the role is not evidenced.
#:
#: **Why a role needs a marker at all.** `docs/plan-claim-envelope.md` records the
#: axis that rotted and why: `severity` sat at `watch` on every risk in the
#: database because no article ever states a severity, so nothing could ever check
#: it; and `scope` failed its own kill criterion at 96.9% `this_site` because
#: `this_site` was the one value the gate could not refuse. An unverifiable label
#: does not stay neutral, it drifts to whatever is cheapest for the model to say.
#: A role IS checkable — an article that means "Oracle leases it" says leases —
#: so the check is the thing that keeps this axis from becoming decoration.
#:
#: A party whose role no marker licenses is kept and marked 待确认, never dropped
#: and never silently re-roled: the company really is named in the article, which
#: is itself the fact that raises a duplicate, and only the *role* is unevidenced.
_ROLE_MARKERS: Final[dict[str, tuple[str, ...]]] = {
    "developer": (
        "develop",
        "developer",
        "will build",
        "is building",
        "building a",
        "construction of",
        "broke ground",
        "breaking ground",
    ),
    "owner": (
        "owns",
        "owner",
        "owned by",
        "acquired",
        "purchased",
        "bought",
        "landowner",
        "joint venture",
    ),
    "operator": (
        "will operate",
        "operated by",
        "operator",
        "operating",
        "will run",
        "runs the",
        "manages",
    ),
    "customer": (
        "lease",
        "leased to",
        "leases",
        "tenant",
        "will serve",
        "customer",
        "client",
        "occupied by",
        "offtake",
        "capacity to",
        "contracted with",
        "for use by",
    ),
    "utility": (
        "utility",
        "electric",
        "power provider",
        "will supply",
        "supply power",
        "interconnection",
        "substation",
        "grid",
    ),
    "contractor": (
        "contractor",
        "construction firm",
        "engineering firm",
        "was awarded",
        "has been awarded",
        "general contractor",
        "epc",
    ),
}


def _parties(raw: dict[str, Any], article_text: str, company: str | None) -> list[PartyRecord]:
    """The companies one article named on one site, and what each does there.

    The axis `project.company` was collapsing. The prompt's own definition of that
    column is "who builds AND operates the site", so two roles arrive in one
    string, `customer` carries a third, and the utility and the landowner have
    nowhere to go — which is why Richland Parish is in the live database twice, as
    Meta and as Entergy Louisiana, and Abilene four times.

    Three checks, in the order they can refuse something:

    * **The name must be in the article.** This is the only thing here that drops
      a party outright, and it is the anti-fabrication guarantee `evidence_gate`
      makes about values: unlike a risk's `summary`, which is allowed to be the
      model's paraphrase because the *quote* beside it carries the evidence, a
      party's name IS the claim. A company nobody published has nothing left worth
      keeping.
    * **The quote must be real, and must name the party.** A verified sentence
      that does not contain the company is a real sentence filed against the wrong
      party — `quote_off_target`, the same reason code the field gate uses for
      exactly this shape.
    * **The role must be licensed by wording that attaches to that party.** Not
      merely present in the sentence — see `_role_is_licensed`, which is why this
      function runs in two passes. Failing it keeps the party and marks it 待确认;
      see `_ROLE_MARKERS` for why an unchecked role would rot rather than stay
      neutral.

    Nothing here is allowed to write `project.company`, so a wrong role cannot
    move a `dedup_key`. See `tracker/parties.py`.
    """
    haystack = _normalize_for_match(article_text)
    stated = _normalize_for_match(company or "")

    # --- pass 1: which companies are really in play ------------------------
    #
    # Collected before any role is judged, because the role check needs to know
    # *which other parties* the sentence could be talking about instead. Judging
    # each entry as it arrives cannot do that — the rivals may not have been read
    # yet.
    candidates: list[tuple[str, str, dict[str, Any]]] = []
    seen: set[tuple[str, str]] = set()
    for entry in raw.get("parties") or []:
        if not isinstance(entry, dict):
            continue
        name = norm_text(entry.get("name"))
        role = str(entry.get("role") or "").strip().lower().replace(" ", "_")
        if not name or role not in PARTY_ROLES:
            continue
        low_name = _normalize_for_match(name)
        # The company the extraction already resolved is exempt from the
        # in-article check, because `evidence_gate` has already ruled on it: it is
        # either quote-backed or already 待确认 in `claims`, and re-refusing it
        # here would delete the one party every article has.
        if low_name != stated and not _contains_word(haystack, low_name):
            log.debug("party %r is not named in the article; dropped", _for_log(name))
            continue
        slot = (low_name, role)
        if slot in seen:
            continue
        seen.add(slot)
        candidates.append((name, role, entry))
        if len(candidates) >= MAX_PARTIES_PER_PROJECT:
            break

    everyone = {_normalize_for_match(name) for name, _role, _entry in candidates}

    # --- pass 2: what each one's evidence actually supports ----------------
    kept: list[PartyRecord] = []
    for name, role, entry in candidates:
        low_name = _normalize_for_match(name)
        offered = norm_text(entry.get("quote"))
        unconfirmed: str | None = None
        quote: str | None = None
        if not offered:
            unconfirmed = "no_quote"
        else:
            recovered = _verbatim_run(offered, article_text)
            if recovered.text is None:
                unconfirmed = "quote_unverified"
            else:
                # The sentence is real. Two things it still has to do, and both
                # land on `quote_off_target` — a real sentence filed against the
                # wrong thing, which is what that reason code means everywhere
                # else in this module. The quote is kept either way: a reader
                # settling the row needs to see what was offered.
                said = _normalize_for_match(recovered.text)
                quote = recovered.text
                if not _role_is_licensed(said, low_name, role, everyone - {low_name}):
                    unconfirmed = "quote_off_target"

        kept.append(PartyRecord(name=name, role=role, quote=quote, unconfirmed=unconfirmed))

    return kept


def _role_is_licensed(said: str, low_name: str, role: str, rivals: set[str]) -> bool:
    """Does this sentence say that THIS company plays this role?

    **Positional, and the presence test it replaces was measurably wrong.** Asking
    only whether a role word appears in the sentence accepts every reading of a
    sentence that names two companies and two roles. Measured on the obvious case:

        "Crusoe is building the campus that Oracle will lease in Abilene, Texas."

    licensed *Crusoe as customer* and *Oracle as developer* as readily as the two
    correct answers, because both names and both role words are present. That is
    the same defect `bound` had before `vocab.bound_from_quote` became positional,
    in a new place.

    So the rule is comparative: some occurrence of the role's wording must sit
    **strictly nearer this company's name than to any other party's**. Ties fail,
    which is the conservative direction — an unlicensed role keeps the party and
    marks it 待确认, and an unconfirmed party cannot decide an attribution.

    With only one company in play there is nothing to confuse it with, so presence
    is enough and the sentence is taken at its word. That is the ordinary case and
    it must not be made harder: most articles name one operator.
    """
    from tracker.vocab import _find_all, _span_gap

    hits = [
        (start, start + len(marker))
        for marker in _ROLE_MARKERS[role]
        for start in _find_all(said, marker)
    ]
    mine = [(start, start + len(low_name)) for start in _find_all(said, low_name)]
    if not hits or not mine:
        return False

    # A rival mention that overlaps one of ours is the same mention — "Oracle"
    # inside "Oracle Cloud" — and must not compete with itself.
    rival = [
        span
        for other in rivals
        for start in _find_all(said, other)
        for span in ((start, start + len(other)),)
        if not any(span[0] < m[1] and m[0] < span[1] for m in mine)
    ]
    if not rival:
        return True

    for hit in hits:
        if min(_span_gap(hit, m) for m in mine) < min(_span_gap(hit, r) for r in rival):
            return True
    return False


def _risks(raw: dict[str, Any], article_text: str, url: str) -> tuple[list[RiskRecord], list[str]]:
    """Obstacles from one extracted project. Returns ``(kept, disclosure notes)``.

    Two checks, and both are needed:

    * The quote must really appear in the fetched article. Same anti-fabrication
      guarantee as `evidence_gate` — a paraphrase dressed as a quote gets nothing
      through.
    * The quote must contain wording for the *claimed category*. Without this the
      model could attach any real sentence to any category, and the aggregation this
      table exists for would be built on labels nobody checked.

    What is deliberately NOT required is that `summary` be quotable. It is one
    sentence of the model's own words, and demanding it be a verbatim substring is
    precisely what took the old `blocker` field's coverage to zero.

    **Failing either check no longer deletes the obstacle.** It is kept with
    `unconfirmed` set to why, and without the quote that failed — the same answer
    migration 0006 gave for a field value the gate could not verify. Deleting it
    was the last place in the ingest path that destroyed extracted information,
    and it fell hardest on the field the database is worst at: no press release
    names its own blocker, so an adversarial second source is the only thing that
    ever records one, and refusing it outright loses the obstacle rather than
    merely its citation.

    Two things still drop, because there is no 待确认 version of them: a category
    outside the vocabulary (an unaggregatable risk is a hole in the one thing this
    table is for) and a missing summary (nothing left to show).
    """
    haystack = _normalize_for_match(article_text)
    kept: list[RiskRecord] = []
    notes: list[str] = []
    seen: set[tuple[str, dt.date | None]] = set()
    unconfirmed_kept: list[str] = []

    for entry in raw.get("risks") or []:
        if not isinstance(entry, dict):
            continue

        category = soft(norm_risk_category, entry.get("category"))
        if category is None or category not in _RISK_EVIDENCE:
            # Includes `unclassified`, which is not the extractor's to assert: an
            # unclassified risk cannot be aggregated, so it would silently be a hole
            # in the one thing this table is for.
            log.warning("dropping a risk from %s: unusable category %r", url, entry.get("category"))
            continue

        summary = norm_text(entry.get("summary"))
        if not summary:
            log.warning("dropping a %s risk from %s: no summary", category, url)
            continue

        # Why the gate could not confirm this obstacle, or None when it could.
        # Set rather than `continue`d: the risk is kept either way, and the quote
        # is dropped whenever this is set — a sentence that failed its check is
        # never stored beside the thing it failed to support.
        unconfirmed: str | None = None

        quote = entry.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            unconfirmed, quote = "no_quote", None
        elif _normalize_for_match(quote) in haystack:
            # Judged, and stored, as the whole sentence it was copied from — the
            # clause alone refused obstacles whose subject sat a few words earlier.
            # See `_risk_sentence`; the recovered quote below is already one.
            quote = _risk_sentence(quote.strip(), article_text)
        else:
            # Same reference-resolution problem as `evidence_gate`, same remedy:
            # fall back to the article's own words for the stretch the model really
            # copied. The category check below then runs against *that*, which is
            # strictly harder to satisfy than checking the model's edit.
            recovered = _verbatim_run(quote, article_text)
            if recovered.text is None:
                log.warning(
                    "risk quote for %s is not in the article (%s); keeping the risk "
                    "as 待确认; offered: %r",
                    category,
                    recovered.shortfall(),
                    _for_log(quote),
                )
                unconfirmed, quote = "quote_unverified", None
            else:
                quote = recovered.text
        if quote is not None and not _risk_quote_supports(category, quote):
            # The sentence is named: without it a night's 45 refusals could be
            # counted but not read, and whether the check was right could not be
            # told from the log at all.
            log.warning(
                "risk quote for %s does not state that category; keeping the risk as "
                "待确认; sentence: %r",
                category,
                _for_log(quote),
            )
            unconfirmed, quote = "quote_off_target", None
        if unconfirmed:
            unconfirmed_kept.append(category)

        first_seen = soft(norm_date_detail, entry.get("first_seen"), field="first_seen")
        first_seen_value = first_seen.value if first_seen is not None else None

        key = (category, first_seen_value)
        if key in seen:
            # The stored UNIQUE is (project, category, first_seen), so two entries
            # agreeing on both would collide on insert. Keeping the first is the same
            # accepted cost `event` already documents.
            continue
        seen.add(key)

        delay = entry.get("delay_days")
        delay_days = int(delay) if isinstance(delay, int) and not isinstance(delay, bool) else None
        if delay_days is not None and delay_days < 0:
            delay_days = None

        kept.append(
            RiskRecord(
                category=category,
                # Unrecognized severity defaults to `watch` rather than dropping the
                # risk: the obstacle is real and evidenced, only its stated effect is
                # unclear, and understating that is the safe direction.
                severity=soft(norm_risk_severity, entry.get("severity")) or DEFAULT_RISK_SEVERITY,
                summary=summary,
                quote=norm_excerpt(quote) if quote else None,
                first_seen=first_seen_value,
                delay_days=delay_days,
                source_url=url,
                unconfirmed=unconfirmed,
            )
        )
        if len(kept) >= MAX_RISKS_PER_PROJECT:
            log.warning(
                "%s reported more than %d risks; kept the first %d",
                url,
                MAX_RISKS_PER_PROJECT,
                MAX_RISKS_PER_PROJECT,
            )
            break

    if unconfirmed_kept:
        notes.append(
            "risk(s) kept as 待确认 for "
            + ", ".join(sorted(set(unconfirmed_kept)))
            + " — reported by the source, but no verbatim quote from the article "
            "states them"
        )
    return kept, notes


def build_records(
    result: FetchResult,
    payload: dict[str, Any],
    *,
    prompt: Prompt,
    reply: LLMReply,
    max_projects: int = MAX_PROJECTS_PER_ARTICLE,
    placeless: list[str] | None = None,
) -> list[IngestRecord]:
    """Turn a validated LLM payload into IngestRecords. Pure, no I/O.

    `placeless`, when given, receives the name of each project left out for want of a
    company, a state or a place, for the run's count."""
    projects = payload.get("projects")
    if not isinstance(projects, list):
        raise LLMJsonError(f"payload has no `projects` list: {payload!r}")

    source_type = classify_source_type(result.url, operator_hosts=operator_hosts())
    records: list[IngestRecord] = []

    for raw in projects[:max_projects]:
        if not isinstance(raw, dict):
            continue
        values, coercion_notes, precisions = _coerce(raw)
        evidence = raw.get("evidence") if isinstance(raw.get("evidence"), list) else []
        kept, quotes, dropped = evidence_gate(values, evidence, result.markdown, precisions)
        # A month, quarter or half written as 1 January: "December of 2021" came
        # back as 2021-01-01, "the second quarter of 2027" as 2027-01-01 — by the
        # model, or by the gate above keeping the bare year of a quarter it does not
        # read. The verified sentence names the period, so the value takes it.
        for name in ("first_announced", "expected_online"):
            named = period_named_in_quote(kept.get(name), quotes.get(name))
            if named is not None:
                kept[name] = named.value.isoformat() if isinstance(kept[name], str) else named.value
                if precisions is not None:
                    precisions[name] = named.precision

        # "Announced today", in an article dated today: the day is the article's own, so
        # no sentence states it and the gate refused it.
        by_article = False
        if dropped.get("first_announced") in dateline.ANSWERABLE:
            backing = dateline.evidence(
                values.get("first_announced"),
                result.published_at,
                result.url,
                result.markdown,
                names=site_names(values),
                company=values.get("company"),
                quoted=quotes.get("first_announced"),
            )
            if backing is not None:
                kept["first_announced"] = values["first_announced"]
                quotes["first_announced"] = backing
                dropped.pop("first_announced")
                precisions.pop("first_announced", None)
                by_article = True

        # One sentence with both figures: the row's planned megawatts are the site's
        # power, and the model filed its computing load.
        if (power := facility_figure(quotes.get("mw_planned"), kept.get("mw_planned"))) is not None:
            kept["mw_planned"] = power

        # Identity: without a company and a locality there is nothing to dedup on,
        # so the "project" is a passing mention rather than a record.
        company = kept.get("company") or values.get("company")
        state = kept.get("state") or values.get("state")
        city = kept.get("city") or values.get("city")
        county = kept.get("county") or values.get("county")

        # A county or parish name in the `city` column is not a city.
        #
        # Identity fields skip the evidence gate on purpose (see below) — a row
        # cannot exist without them — and `city` is FILL_ONLY, so once a wrong one
        # is written no recompute, merge or re-extraction ever corrects it.
        # Hyperion (#10) has carried city="Richland Parish" since the day it was
        # created, from a source that has since been re-extracted away.
        #
        # Routing it is provably key-neutral: `dedup.locality` already reads a
        # county-suffixed `city` as county granularity, so `dedup_key` does not
        # move and no row forks. `ck_project_locality` holds because the value
        # lands in `county`.
        if city and looks_like_county(city):
            county, city = county or city, None

        if not company or not state or not (city or county):
            log.warning(
                "dropping a project from %s: needs company, state and a locality "
                "(got company=%r state=%r city=%r county=%r)",
                result.url,
                company,
                state,
                city,
                county,
            )
            if placeless is not None:
                placeless.append(str(values.get("name") or company or "?"))
            continue

        claims = dict(kept)
        claims.update({"company": company, "state": state})
        if city:
            claims["city"] = city
        if county:
            claims["county"] = county
        claims.setdefault("name", values.get("name") or f"{company} {city or county}")
        claims.pop("notes", None)

        # The PRD's 待确认 tier: a value the model extracted but no quote supports is
        # kept and flagged, not destroyed. Measured before this existed, the gate
        # was deleting 194 such values across 92 of 124 projects — nearly half of
        # everything found for `expected_online`.
        #
        # They enter `claims` like any other value so they can be resolved and
        # displayed, and `SourceRecord.unconfirmed` keeps them out of
        # `source.fields`, which is what confidence and the 9-of-12 count read.
        #
        # Each carries the gate's reason, so a reader of the flag can tell "nobody
        # quoted this" from "the quote says something else" — see `evidence_gate`.
        reasons = {
            f: why
            for f, why in dropped.items()
            if f not in claims and f != "notes" and values.get(f) is not None
        }
        for name in reasons:
            claims[name] = values[name]

        # A quoted figure can be real and still not be about this project. Demoted
        # to 待确认 rather than deleted, which is the same answer migration 0006
        # gave for values the gate could not verify: keep it, refuse to call it a
        # fact, and let a human see what the source actually said.
        #
        # `out_of_scale` overwrites any earlier reason on purpose: this figure was
        # quoted and verified and is still not credible, which is a strictly
        # stronger statement than any way of failing to be quoted.
        scale_note = _implausible_investment(claims)
        if scale_note:
            reasons["investment_usd"] = "out_of_scale"
        # Quoted, and still not money spent building this site: another kind of money
        # (`money_kind`), or a figure for more than the campus (`wider_kind`). Kept
        # and shown with the reason, and never the campus's value
        # (`vocab.READING_REFUSALS`).
        elif "investment_usd" in kept and (
            kind := money_kind(quotes.get("investment_usd"), kept["investment_usd"])
            or wider_kind(quotes.get("investment_usd"), kept["investment_usd"], "investment_usd")
        ):
            reasons["investment_usd"] = kind
        if "mw_planned" in kept and (
            kind := wider_kind(quotes.get("mw_planned"), kept["mw_planned"], "mw_planned")
        ):
            reasons["mw_planned"] = kind
        if "expected_online" in kept and (
            kind := online_kind(quotes.get("expected_online"), kept["expected_online"])
        ):
            reasons["expected_online"] = kind
        unconfirmed = set(reasons)

        risks, risk_notes = _risks(raw, result.markdown, result.url)

        # Blocks, each gated against its own sealed evidence pool. This is where a
        # campus stops being one `phase` and starts being the several states it
        # actually is.
        blocks, block_notes = _blocks(raw, result.markdown, result.url)

        meta = _claim_axes(evidence, quotes, kept, blocks, precisions)
        if by_article:
            # Said on the claim: the merge lets such a date fill a gap and never argue
            # (`upsert._only_where_undated`).
            meta["first_announced"] = {"dated_by": "article"}

        # A source that reported an obstacle supports `blocker`, even though the
        # column is derived rather than claimed. Recording it keeps the "every
        # non-null tracked field appears in some source's `fields`" invariant true
        # without the merge path ever reading the value: `upsert` skips `blocker` in
        # the recompute loop and derives it from the `risk` rows instead.
        #
        # Confirmed risks outrank unconfirmed ones (`risk_precedence`), and if the
        # winner is still unconfirmed the derived `blocker` inherits that: an
        # obstacle the gate refused must not arrive in `source.fields` reading as
        # cited, which is exactly what the 待确认 tier exists to prevent.
        if risks:
            worst = max(risks, key=risk_precedence)
            claims["blocker"] = worst.summary
            if worst.unconfirmed:
                reasons["blocker"] = worst.unconfirmed
                unconfirmed.add("blocker")

        # Report only what was genuinely discarded. `dropped` is the gate's raw
        # verdict, but identity fields (name, company, city, county, state) are
        # then restored from the ungated values because a project row cannot exist
        # without them and the article self-evidently concerns it — and `notes` is
        # a summary, never a citable claim, so it is recorded separately below.
        # Listing either as "dropped" told the operator something untrue, which is
        # corrosive in the one place they look to judge data quality.
        #
        # Written after the risks, not before: `blocker` only joins this set once
        # `_risks` has run, and a disclosure that omits it is the same untruth.
        notes = list(coercion_notes)
        if unconfirmed:
            notes.append(
                "unconfirmed (待确认): "
                + ", ".join(sorted(unconfirmed))
                + " — extracted but not established as this project's own figure"
            )
        if scale_note:
            notes.append(scale_note)
        if values.get("notes"):
            notes.append(f"extracted summary: {values['notes']}")
        notes.extend(risk_notes)
        notes.extend(block_notes)

        record = IngestRecord(
            project={
                "name": claims["name"],
                "company": company,
                "state": state,
                "city": city,
                "county": county,
                "country": claims.get("country", "US"),
            },
            sources=[
                SourceRecord(
                    url=result.url,
                    source_type=source_type,
                    fetched_at=result.fetched_at or utcnow(),
                    excerpt=_excerpt(quotes),
                    claims=claims,
                    unconfirmed=frozenset(unconfirmed),
                    unconfirmed_reasons=tuple(sorted(reasons.items())),
                    # Only what the gate confirmed. `quotes` can also hold the
                    # model's labels for values that were dropped, and `claims`
                    # additionally carries identity fields restored from the
                    # ungated values and the 待确认 set — none of those have a
                    # verified sentence behind them, and pairing one with a quote
                    # would dress an unconfirmed value as a quoted fact.
                    quotes={k: q for k, q in quotes.items() if k in kept},
                    # Same restriction as `quotes`, and for the same reason: an
                    # axis describes a value the article was verified to state, so
                    # attaching one to a 待确认 figure would qualify a claim
                    # nothing supports.
                    claim_meta=meta,
                    blocks=blocks,
                    # Given the resolved `company` rather than the raw reply, so
                    # the one party every article has is exempted from the
                    # in-article name check by the value the field gate already
                    # ruled on — see `_parties`.
                    parties=_parties(raw, result.markdown, claims.get("company")),
                    extractor=f"crawl:{prompt.stamp}:{reply.model}:{result.via}",
                )
            ],
            events=_events(raw, result.markdown, result.url),
            risks=risks,
            notes=notes,
        )
        records.append(record)

    if len(projects) > max_projects:
        log.warning(
            "%s described %d projects; kept the first %d (--max-projects)",
            result.url,
            len(projects),
            max_projects,
        )
    return records


def _claim_axes(
    evidence: list[dict[str, Any]],
    quotes: dict[str, str],
    kept: dict[str, Any],
    blocks: list[Any],
    precisions: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Run every field's envelope through `axis_gate`, keyed by field.

    Each axis is verified against the quote that was *stored* for the field, not
    against the model's own offered text. That matters because `_verbatim_run`
    may have repaired the quote to the article's own words — checking the model's
    version instead would let it license a hedge by writing one into a sentence
    nobody published, which is exactly the fabrication route `evidence_gate`
    closed for values.
    """
    labels = frozenset(b.label.strip().lower() for b in blocks if getattr(b, "label", None))
    # What a sentence can say to tie itself to THIS row: the campus's own name, its
    # city, its county. Taken from the record's own extracted identity, so the gate
    # needs no session and stays a pure function of what it was handed.
    names = site_names(kept)
    out: dict[str, dict[str, Any]] = {}
    for item in evidence:
        if not isinstance(item, dict):
            continue
        field = str(item.get("field") or "").strip()
        if field not in kept or field not in quotes:
            continue
        axes = axis_gate(
            item,
            quotes[field],
            block_labels=labels,
            site_names=names,
            field=field,
            value=kept.get(field),
        )
        # A default `basis` is dropped rather than stored, and the neutrality test
        # below is the reason it has to be. That test keeps `axis_census` honest —
        # an envelope carrying no information would report coverage the axes have
        # not earned — and `unspecified` is the answer for most capacity figures,
        # so storing it would attach an envelope to nearly every one of them and
        # make the measured coverage of *every* axis look near-total.
        #
        # Nothing is lost by dropping it. A quoted capacity claim with no stored
        # basis means "the sentence was read and did not say", because this path
        # and `backfill.derive_basis` both evaluate every one of them. The
        # distinction is preserved; it is just not written down.
        if axes.get("basis") == CLAIM_AXIS_DEFAULTS["basis"]:
            axes.pop("basis")
        # An entry that is neutral on every axis says nothing, and storing it
        # would inflate coverage with rows carrying no information — the exact
        # measurement `axis_census` exists to catch, so it must not be gamed here.
        if any(value != CLAIM_AXIS_DEFAULTS.get(axis) for axis, value in axes.items()):
            out[field] = axes

    # Date precision does not go through `axis_gate`, and should not: it is not a
    # label the model asserted about the article, it is what our own parser
    # observed while reading the date. There is nothing to verify against a quote
    # -- the evidence is the parse itself.
    for field, precision in (precisions or {}).items():
        if field in kept and precision and precision != "day":
            out.setdefault(field, {})["date_precision"] = precision
    # The parse only sees what the model wrote, and the prompt tells the model to
    # write a bare year as `YYYY-01-01` — so "online in 2027" parses as a day and
    # the parse records nothing. The stored quote still says what the article did.
    # Same no-verification argument as above: this reads our own stored sentence,
    # not a label the model asserted.
    for field in ("first_announced", "expected_online"):
        if field in kept and field in quotes and "date_precision" not in out.get(field, {}):
            stated = precision_in_quote(kept[field], quotes[field])
            if stated:
                out.setdefault(field, {})["date_precision"] = stated
    return out


def _fold_same_row(records: list[IngestRecord]) -> list[IngestRecord]:
    """One record per row: fold the projects an article names that share an identity.

    Two projects with the same company, locality and state have the same dedup key,
    so they land on the same row whatever else they say — and both carry this
    article's URL, so they are the one `(project, url)` citation. Written one after
    the other, the second used to replace the first's claims outright; see
    `upsert.fold_reading` for the rule that folds them instead, and why the first
    reading's value stands where the two disagree.

    Folded here, before the write, rather than only by `upsert_record(reading=...)`,
    because that is what keeps a re-read exact. Two upserts of one citation mean the
    first *replaces* what the last run's union said and the second restores it: two
    "updated" rows and a moved `updated_at` for an article that did not change. One
    upsert of the union is the same write every time. The `reading` fold remains for
    the records only the database can pair — a county record the arbiter routes onto
    the town row its sibling just made — which no key comparison could have seen.

    Order is preserved, first appearance of each key first, so the report and the log
    read in the order the article did.
    """
    from dataclasses import replace

    from tracker.dedup import dedup_key
    from tracker.upsert import fold_reading, rival_note, union_blocks, union_parties

    groups: dict[str, list[IngestRecord]] = {}
    for record in records:
        p = record.project
        key = dedup_key(p.get("company"), p.get("city"), p.get("county"), p.get("state"))
        groups.setdefault(key, []).append(record)

    out: list[IngestRecord] = []
    for members in groups.values():
        first, *rest = members
        if not rest:
            out.append(first)
            continue
        sources = list(first.sources)
        notes = list(first.notes)
        events = list(first.events)
        risks = list(first.risks)
        for other in rest:
            events += other.events
            risks += other.risks
            notes += [line for line in other.notes if line not in notes]
            for incoming in other.sources:
                index = next((i for i, s in enumerate(sources) if s.url == incoming.url), None)
                if index is None:
                    sources.append(incoming)
                    continue
                held = sources[index]
                claims = dict(held.claims)
                quotes = dict(held.quotes)
                meta = dict(held.claim_meta)
                held_reasons = dict(held.unconfirmed_reasons)
                unconfirmed = {f: held_reasons.get(f) for f in held.unconfirmed}
                extra_reasons = dict(incoming.unconfirmed_reasons)
                rivals, _taken = fold_reading(
                    claims,
                    unconfirmed,
                    quotes,
                    meta,
                    extra_claims=dict(incoming.claims),
                    extra_unconfirmed={f: extra_reasons.get(f) for f in incoming.unconfirmed},
                    extra_quotes=dict(incoming.quotes),
                    extra_meta=dict(incoming.claim_meta),
                )
                notes += [rival_note(name, kept, rival) for name, kept, rival in rivals]
                sources[index] = replace(
                    held,
                    claims=claims,
                    quotes=quotes,
                    claim_meta=meta,
                    unconfirmed=frozenset(unconfirmed),
                    unconfirmed_reasons=tuple(sorted((f, r) for f, r in unconfirmed.items() if r)),
                    excerpt=held.excerpt or incoming.excerpt,
                    blocks=union_blocks(held.blocks, incoming.blocks),
                    parties=union_parties(held.parties, incoming.parties),
                )
        caps = [m.confidence_cap for m in members if m.confidence_cap is not None]
        out.append(
            replace(
                first,
                sources=sources,
                events=events,
                risks=risks,
                notes=notes,
                confidence_cap=min(caps) if caps else None,
            )
        )
    return out


def _excerpt(quotes: dict[str, str]) -> str | None:
    """Up to three quotes, preferring the contested quantitative fields.

    `source.excerpt` is capped at 500 characters, so this picks the quotes an
    operator most needs to see when reviewing the row.
    """
    if not quotes:
        return None
    priority = ("mw_planned", "investment_usd", "phase", "expected_online", "mw_built", "customer")
    ordered = [quotes[f] for f in priority if f in quotes]
    ordered += [q for f, q in sorted(quotes.items()) if f not in priority]
    # dict.fromkeys dedupes while preserving order: one sentence often supports
    # several fields, and repeating it wastes the 500-character budget.
    return norm_excerpt(" ... ".join(list(dict.fromkeys(ordered))[:3]))


# --- Extraction -------------------------------------------------------------


def focus_note(project: str) -> str:
    """What is appended to the prompt when an article is read for one known project.

    `enrich` reads articles on behalf of one row, and a listing page it finds — a
    month's roundup, an operator's locations page — describes eight or twenty-eight
    campuses. The prompt asks for all of them up to `MAX_PROJECTS_PER_ARTICLE`, the
    model writes every one, the first five are kept and the rest are thrown away;
    the reply is what the bill is made of, so those were the dearest calls a night
    made. This asks for the one project the read is for.

    Appended to the user message rather than written into `extract-v1.txt`, the way
    the corrective retries below are: the prompt file's hash is the version stamp on
    every citation, and editing it would mark the whole corpus stale for a note that
    only one caller sends. The gate is unchanged — a value still needs a quote the
    article contains — so the note cannot put words in the article's mouth.
    """
    return (
        "\n\nThis article is being read for ONE project already in the database: "
        f"{project}. Emit at most one project object, for that project only, and ignore "
        "every other campus the article names. If the article does not describe that "
        'project, return {"projects": []}.'
    )


def extract_one(
    result: FetchResult,
    *,
    prompt: Prompt,
    extractor: Extractor,
    settings: Settings | None = None,
    published_date: str = "unknown",
    focus: str | None = None,
    gate: Gate | None = None,
) -> ExtractionOutcome:
    """Run one article through the LLM, with a single corrective retry.

    `focus` names the one project the article is being read for (see
    :func:`focus_note`). The model is then asked for that project's object alone,
    rather than for every campus the page names.

    `gate` is the page score (`tracker.ingest.pagescore`), which may set the page aside
    for free on what its text looks like.
    """
    settings = settings or get_settings()
    outcome = ExtractionOutcome(
        url=result.url,
        status="ok",
        via=result.via,
        attempts=result.attempts,
        http_status=result.status,
        content_sha1=result.sha1 if result.markdown else None,
        # Set before any early return, so a page refused as thin still records the
        # date it stated. The refusal is about prose, not about metadata.
        published_at=result.published_at,
        prompt=prompt.stamp,
    )

    # Before the call, not after: a page with nothing to quote cannot produce a
    # cited value, so paying to find that out is the one refusal that is strictly
    # cheaper than the alternative. It also prevents the phantom row, which is
    # the part that outlives the wasted call.
    prose = prose_length(result.markdown)
    if prose < MIN_PROSE_CHARS:
        outcome.status = "thin_content"
        outcome.error = (
            f"{prose} characters of prose in {len(result.markdown)} of page; "
            f"needs {MIN_PROSE_CHARS}"
        )
        log.warning(
            "not an article, refused before the LLM call: %s (%s)", result.url, outcome.error
        )
        return outcome

    # Also before the call, for the reason in the note above `MIN_PROSE_CHARS`: a
    # translated repost yields a mistransliterated identity and figures the gate
    # cannot confirm, and the English original is the source worth reading.
    # `skipped` is terminal — not retried — since the language will not change;
    # `tracker ingest crawl --url` still reads one deliberately.
    if not looks_english(result.markdown):
        outcome.status = "skipped"
        outcome.error = "not an English-language article"
        log.warning("not in English, refused before the LLM call: %s", result.url)
        return outcome

    # Last of the refusals before the call, because it is the only one that is a guess: a
    # page set aside keeps its score as its reason, can be queued again, and is not marked
    # as read -- no prompt read it, and its hash is not a read's to compare with.
    if gate is not None and (decision := gate.judge(result)) is not None:
        outcome.decision = decision
        if decision.aside:
            outcome.status = "skipped"
            outcome.error = decision.reason
            outcome.prompt = outcome.content_sha1 = None
            return outcome

    body = truncate(result.markdown, settings.max_input_chars)
    user = prompt.render_user(
        url=result.url,
        published_date=published_date,
        markdown=body,
        max_projects=MAX_PROJECTS_PER_ARTICLE,
    )
    if focus:
        user += focus_note(focus)

    last_error: str | None = None
    #: Set when a reply ran out of budget inside its own reasoning, so the retry
    #: can be a *different* request. Retrying that verbatim reproduces the ramble
    #: — measured on one Chinese-language article: two identical attempts, two
    #: identical failures, two calls paid for and nothing extracted.
    starved = False
    #: Set with `starved` when the reply had begun its JSON answer and stopped short.
    #: Same different request, but told what really happened: "spent its whole
    #: budget reasoning" would be false of a reply that was mostly answer.
    cut_off = False
    #: The same model with reasoning off, for the retry after a starved reply. More
    #: room with reasoning still on was measured to starve again as often as not —
    #: see `llm.without_thinking`. None for an extractor with no reasoning to switch
    #: off, whose retry is only told not to deliberate.
    quiet = without_thinking(extractor)
    for attempt in range(1, max(1, settings.llm_max_attempts) + 1):
        message = user
        ask = extractor
        if starved:
            message = user + (
                "\n\nYour previous reply was cut off before its JSON object was complete. "
                "Do not deliberate. Emit the complete JSON object immediately, with no "
                "prose and no code fences, and keep each quote to the one sentence it needs."
                if cut_off
                else "\n\nYour previous reply spent its whole budget reasoning and never "
                "produced an answer. Do not deliberate. Emit the JSON object immediately, "
                "with no prose and no code fences."
            )
            ask = quiet or extractor
        elif attempt > 1:
            message = (
                user + "\n\nYour previous reply was not a single valid JSON object. "
                "Return ONLY the JSON object, with no prose and no code fences."
            )
        try:
            with spend_about(url=result.url):
                reply = ask.complete(system=prompt.system, user=message)
        except LLMError as exc:
            outcome.status = "llm_error"
            outcome.error = str(exc)
            return outcome

        outcome.prompt_tokens += reply.prompt_tokens or 0
        outcome.completion_tokens += reply.completion_tokens or 0

        if reply.finish_reason == "length":
            last_error = "reply truncated at the token limit"
            starved, cut_off = True, began_json(reply.text)
            log.warning("%s: %s (attempt %d)", result.url, last_error, attempt)
            continue

        try:
            payload = parse_json_object(reply.text)
        except LLMJsonError as exc:
            last_error = str(exc)
            # `finish_reason` is not reliable here: a provider has reported "stop" on
            # a reply that plainly stops mid-sentence inside `<think>`. An unclosed
            # block is the observable fact, so trust that over the label. The same
            # goes for an answer: four replies on 2026-10-19 began `{"projects": [`
            # and did not parse with the provider reporting no truncation, and the
            # identical retry failed one article the same way twice. An answer that
            # began as JSON and did not parse is taken to be cut off.
            starved, cut_off = exc.ran_out_thinking or exc.cut_off, exc.cut_off
            log.warning("%s: %s (attempt %d)", result.url, last_error, attempt)
            continue

        placeless: list[str] = []
        try:
            outcome.records = build_records(
                result, payload, prompt=prompt, reply=reply, placeless=placeless
            )
        except LLMJsonError as exc:
            last_error = str(exc)
            continue
        outcome.incomplete = len(placeless)

        outcome.status = "ok" if outcome.records else "no_project"
        if outcome.records:
            # Only where there is something to arbitrate. `markdown` is the same
            # object the FetchResult holds, so this costs one small dataclass.
            outcome.context = ExtractionContext(
                url=result.url,
                markdown=result.markdown,
                max_input_chars=settings.max_input_chars,
            )
        return outcome

    outcome.status = "parse_error"
    outcome.error = last_error
    return outcome


# --- ingest_url bookkeeping -------------------------------------------------


#: Outcomes that are an answer rather than a failure: the page was read and a model
#: judged it. A later try that fails does not take that answer away.
SETTLED_STATUSES: Final[frozenset[str]] = frozenset({"ok", "no_project"})

#: Outcomes in which the reader looked at the page: the model read it, or the reader
#: refused it as not an article or not in English. Reading it again under the same
#: prompt gives the same answer, so these set `ingest_url.read_by`. A fetch or model
#: failure does not: nothing read the page.
READ_STATUSES: Final[frozenset[str]] = frozenset({"ok", "no_project", "thin_content", "skipped"})

#: A quoted slice of the model's reply, which varies between tries of one failure.
_REPLY_SLICE: Final = re.compile(r"reply began.*", re.IGNORECASE | re.DOTALL)
_DIGITS: Final = re.compile(r"\d+")


def failure_reason(status: str | None, http_status: int | None, error: str | None) -> str:
    """What "failed the same way" means for the retry streak.

    The status, the HTTP status and the error text — with its digits and any quoted
    slice of the model's reply set aside, because those vary between tries of the
    very same failure: a thin page reports how many characters it had, a parse error
    quotes whatever the reply began with. The HTTP status stays whole, so a 403 and
    a 404 remain two different failures however their messages are worded.
    """
    text = _REPLY_SLICE.sub("", (error or "").lower())
    text = " ".join(_DIGITS.sub("#", text).split())[:120]
    return f"{status or ''}|{http_status if http_status is not None else ''}|{text}"


def _origin(origins: dict[str, str] | None, url: str) -> str | None:
    """How `url` was found, under any spelling of it, from `run(origins=...)`."""
    if not origins:
        return None
    if url in origins:
        return origins[url]
    from tracker.normalize import url_identity

    wanted = url_identity(url)
    return next((label for u, label in origins.items() if url_identity(u) == wanted), None)


#: What the label of a page a search found begins with. Its date may be Google's rather
#: than the page's, and the label is what says so.
_FOUND_BY_SEARCH: Final = ("watch:", "enrich:search")


def _asked_its_date(session: Session, outcome: ExtractionOutcome) -> bool:
    """Whether the page itself has been asked when it was published, and did not say.

    Until it has, a search's day stays off its queue row: an undated row is what the
    nightly date step asks the publisher about (`dates.undated_urls`), and a dated one it
    leaves alone for good. A read that failed says nothing, and neither does the text the
    cache or DeepSeek's fetch hands over, which never carries a date: by 2026-12-23 the
    date step had found 269 of research's finds their own, 261 of them pages last read
    from the cache, where the search agent leaves what it reads. Such a page waits for that
    step to have asked it (`date_probe`).
    """
    if outcome.status != "fetch_error" and outcome.via not in ("cache", DeepSeekFetcher.VIA):
        return True
    asked = select(DateProbe.id).where(DateProbe.url == outcome.url).limit(1)
    return session.scalar(asked) is not None


def record_url(
    session: Session,
    run_id: str,
    outcome: ExtractionOutcome,
    *,
    origin: str | None = None,
    focused: bool = False,
    found: dt.datetime | None = None,
) -> None:
    """Upsert the per-URL outcome.

    `origin` labels a URL the queue did not already hold with how it was found
    (`ingest_url.feed`: "enrich:search", "watch:#1543"). Before 2026-10-18 a URL
    enrich found carried no label at all: 178 of about 205 touched on 10-17, the
    Kuna go-live among them, so nobody could say which method found news.

    `found` is the day the search that found the URL gave it. It fills an empty date once
    the page has been asked for its own (:func:`_asked_its_date`), and only on a row a
    search found: the page's own date replaces it whenever a later read learns one, and
    nothing but that label tells the two apart.

    This table is why re-running a URL list is cheap: URLs already `ok` are
    skipped, and `--retry-failed` can target just the ones that were not.

    **`failures` is the length of the current streak** — see migration 0027. A
    failure the same as the last one extends it and anything else restarts it, and
    `discover.MAX_SAME_FAILURES` is where the automatic retries stop. A page queued again
    after a failure (`discover.requeue_lost`) has its streak extended by any failure: two
    outages word their errors differently, and it must not come back for ever.

    **A failed re-read of a URL that was read keeps what the good read recorded.**
    Its citations still stand, so it is not an unread URL: overwriting `ok` with the
    re-read's `fetch_error` is what put 35 cited URLs on a copy of production into
    the retry pool. The failure is still recorded — `error`, `last_tried_at` and the
    streak move — but the status, the HTTP status and `content_sha1` stay the last
    good read's, which is also what change detection compares a fresh read against.

    **So does a read that asked about one campus** (`focused`, :func:`focus_note`) and
    found nothing to say of it. What the page says of the others, and their citations,
    stand: marked as holding no campus, it was paid for again on their next turn. Nor is
    such a read the others' reading under this prompt (`read_by`).
    """
    from tracker.ingest.discover import RETRYABLE_STATUSES

    row = session.scalar(select(IngestUrl).where(IngestUrl.url == outcome.url))
    now = utcnow()
    if row is None:
        row = IngestUrl(url=outcome.url, run_id=run_id, first_seen_at=now, attempts=0, failures=0)
        session.add(row)
    if origin and not row.feed:
        row.feed = origin
    failed = outcome.status in RETRYABLE_STATUSES
    error = (outcome.error or None) and outcome.error[:1000]
    if not failed:
        row.failures = 0
    elif row.status in SETTLED_STATUSES or row.status == PENDING_URL_STATUS:
        row.failures = (row.failures or 0) + 1
    else:
        # Compared as stored, so a reason read back off the row matches one computed
        # from a fresh outcome: `error` is kept to its first 1,000 characters.
        same = failure_reason(row.status, row.http_status, row.error) == failure_reason(
            outcome.status, outcome.http_status, error
        )
        row.failures = (row.failures or 0) + 1 if same else 1
    row.run_id = run_id
    row.attempts = (row.attempts or 0) + outcome.attempts
    row.error = error
    row.last_tried_at = now
    for_one = focused and row.status == "ok"
    if outcome.prompt and outcome.status in READ_STATUSES and not for_one:
        row.read_by = outcome.prompt
    if (failed and row.status in SETTLED_STATUSES) or (for_one and outcome.status == "no_project"):
        session.flush()
        return
    row.status = outcome.status
    row.http_status = outcome.http_status
    row.via = outcome.via
    row.content_sha1 = outcome.content_sha1
    # Filled, never overwritten, and never cleared. `upsert` applies the same rule
    # one table over, for the same reason: the date a publisher put on an article
    # does not change, so a later reading of it has nothing to add. The guard on
    # None is what makes a cache hit harmless — cached bodies are text with the
    # metadata already stripped, so they always report None, and without this a
    # re-extraction run would erase every date the original fetch found.
    # Except where a search found the page: the date there may be the result's estimate
    # ("3 days ago"), and the page's own is better. For a filing, whose page states
    # none, the page's own is the date SEC filed it, which `run` puts on the result.
    by_search = (row.feed or "").startswith(_FOUND_BY_SEARCH)
    if outcome.published_at is not None:
        if row.published_at is None or by_search:
            row.published_at = outcome.published_at
    elif found and by_search and row.published_at is None and _asked_its_date(session, outcome):
        row.published_at = found
    session.flush()


def published_dates(session: Session, urls: list[str]) -> dict[str, str]:
    """url -> the date its publisher published it, as `YYYY-MM-DD`.

    Feeds the prompt's `ARTICLE_DATE`, which RULE 5 resolves relative timing
    against — "construction starts next year" is only a date if you know when
    "next" was written. With the date unknown the rule correctly forces every such
    phrase to null, so an absent `ARTICLE_DATE` does not fabricate anything; it
    quietly costs schedule fields instead.

    It had never been supplied. `extract_one`'s `published_date` parameter has
    defaulted to `"unknown"` since it was written and no caller ever passed it,
    while `discover` was recording the date on `ingest_url` the whole time — 78%
    populated when this was added.

    URLs with no recorded date are simply absent from the map, so the caller keeps
    the honest `"unknown"` rather than being handed a guess.
    """
    if not urls:
        return {}
    rows = session.execute(
        select(IngestUrl.url, IngestUrl.published_at).where(
            IngestUrl.url.in_(urls), IngestUrl.published_at.is_not(None)
        )
    )
    return {url: when.date().isoformat() for url, when in rows if when}


def _filing_dates(
    urls: list[str], resolver: FilingDates | None, settings: Settings
) -> dict[str, dt.datetime]:
    """url -> the date SEC filed it, for the SEC filings among `urls`. Never raises.

    `edgar` is imported here because it imports this module for its patterns, so the
    reverse at the top would be a cycle; by the time a run asks, both are loaded.
    """
    from tracker.ingest import edgar

    return edgar.dates_of(urls, resolver=resolver, settings=settings)


def _dated(result: FetchResult, filed: dict[str, dt.datetime]) -> FetchResult:
    """`result` carrying the date SEC gave its URL, when SEC gave one.

    `FetchResult` is frozen, so this is a copy; a page that already carried a date is
    never in `filed`, which is what makes replacing the field here safe.
    """
    from dataclasses import replace

    return replace(result, published_at=filed[result.url]) if result.url in filed else result


def already_done(session: Session, urls: list[str]) -> set[str]:
    """URLs a previous run already extracted successfully."""
    if not urls:
        return set()
    rows = session.scalars(
        select(IngestUrl).where(IngestUrl.url.in_(urls), IngestUrl.status == "ok")
    ).all()
    return {r.url for r in rows}


#: How many doublings of the refresh interval a failing URL can accumulate. Four
#: means a URL whose re-read has failed four or more times in a row waits sixteen
#: intervals — 480 days at the default 30 — which takes it out of every ordinary
#: run without ever giving up on it: a page that comes back is read again.
MAX_REFRESH_BACKOFF: Final = 4


def stale_sources(
    session: Session,
    *,
    older_than_days: int,
    limit: int | None = None,
    unreadable: Callable[[str], bool] | None = None,
) -> list[str]:
    """Source URLs of existing projects that have not been re-read recently.

    This is how a project's data gets *updated* rather than merely added: articles
    are edited, phases advance, and a campus that was "announced" last quarter is
    under construction now. Re-running a known citation through the same extract
    path refreshes every field it supports.

    **Ordered by when the URL was last tried**, longest ago first, from
    `ingest_url.last_tried_at` and falling back to the citation's own `fetched_at`
    for a URL no crawl has recorded. It used to be the oldest citation row, which
    only a *successful* write of *every* row citing the URL ever moves — so a re-read
    that failed, or that refreshed two of the six rows citing a page, left it at the
    head of the line for good. Measured on a copy of production: the fifteen URLs
    sync took every run were 11 `llm_error`, 3 `fetch_error` and 1 `ok`, tried 4 to
    24 times each, and the other 1,945 stale URLs were never reached. Every try moves
    `last_tried_at`, success or not, so the phase now rotates through them all.

    **A URL that keeps failing waits longer each time**: its interval doubles for
    each failed try in a row (`ingest_url.failures`), up to
    :data:`MAX_REFRESH_BACKOFF` doublings. A page behind a WAF the ladder cannot
    clear stops costing a try — and, for a model failure, a paid call — every run.

    Only citations an article reading produced are refreshed. Placeholders are not
    fetchable; `derived:` and `inferred:` rows were computed rather than read, and at
    the head of the old order sat the Census reference file behind 365 derived
    citations, fetched and sent through extraction on every run; and an ISO queue
    row's URL is the queue's listing page, which the article extractor can only waste
    a call on.

    **A page on a closed publisher goes last** when `unreadable` is given
    (`discover.unreadable_test`). The backoff above would retire it after a few
    runs, but each of those runs spends a slot on it, and the publishers closed on
    2026-10-02 include the most-cited one in the database.
    """
    from tracker.confidence import PLACEHOLDER_MARKER
    from tracker.ingest.discover import readable_first
    from tracker.models import Source

    rows = session.execute(
        select(
            Source.url,
            func.min(Source.fetched_at),
            IngestUrl.last_tried_at,
            IngestUrl.failures,
        )
        .outerjoin(IngestUrl, IngestUrl.url == Source.url)
        .where(Source.url.not_like(f"%{PLACEHOLDER_MARKER}%"))
        .where(Source.source_type != "iso_queue")
        .where(
            (Source.extractor.is_(None))
            | (Source.extractor.not_like("derived:%") & Source.extractor.not_like("inferred:%"))
        )
        .group_by(Source.url)
    ).all()

    now = utcnow()
    due: list[tuple[dt.datetime, str]] = []
    for url, oldest, tried, failures in rows:
        last = tried or oldest
        if last is None:
            continue
        wait = dt.timedelta(days=older_than_days) * 2 ** min(failures or 0, MAX_REFRESH_BACKOFF)
        if last < now - wait:
            due.append((last, url))
    due.sort()
    urls = readable_first([url for _, url in due], unreadable)
    return urls[:limit] if limit else urls


def stale_by_prompt(
    session: Session,
    *,
    stamp: str,
    limit: int | None = None,
    readable_in: Path | None = None,
    policy: Any = None,
    half_for_gaps: bool = False,
) -> list[str]:
    """Source URLs that were extracted by some prompt other than the current one.

    `stale_sources` asks whether the *article* might have changed. This asks
    whether *we* have — and the answer has never been checked. The gate has been
    tightened repeatedly (placeholder demotion, the prose floor, per-field
    quotes, `unconfirmed_reasons`), each improvement applies only to rows written
    after it landed, and `source.extractor` has recorded which prompt produced
    every row since `0001` without anything ever comparing it to the current one.

    Measured when this was written: 348 of 368 extracted sources sat on a
    superseded prompt, and **all 89** values stored as established with no
    sentence behind them came from two vintages that predate migration `0007` —
    the migration that added the column a quote lives in. So those rows are not
    wrong because the model was worse; they are wrong because the gate that would
    have caught them did not exist yet, and nothing re-ran it.

    **A URL the current prompt has already read is skipped** (`ingest_url.read_by`),
    because a re-read that writes no citation — the page names no single campus, is
    not an article, or names one `--existing-only` refuses — re-stamps nothing, and
    the URL used to stay at the head of the line: 45 of the nightly 60 on
    2026-10-17 had been read the night before, some 20 to 84 times.

    Distinct URLs, oldest first, so a `--limit`ed run works steadily through the
    oldest stratum instead of reshuffling between runs. Placeholders are excluded
    for the same reason `stale_sources` excludes them — they are not fetchable.
    So are `derived:` and `inferred:` rows, which no prompt produced: a Census
    lookup has no vintage to be stale against.

    Callers should pass `cache_dir`, unlike the refresh path which deliberately
    does not. Refreshing wants to know whether the article changed; this wants
    the *same* article read by a better prompt, and re-fetching would confound
    the two.

    **`readable_in` and `policy` drop what a cache-only re-read would refuse, before
    the limit.** Without them the limit took the oldest URLs and `run` refused them
    afterwards — no cached copy, a publisher `seed/sources.toml` ignores, a page not
    in English — and a refused URL is never re-stamped, so it stayed the oldest. The
    same 24 of the nightly 60 were refused every night from 2026-10-11, 40% of the
    step spent on nothing.

    **`half_for_gaps` gives every other place to an article a row short of T2 cites**
    (`gaps_first`), the oldest of those first; the rest stay oldest first. The re-read
    exists to correct what replaced prompts read, so all of it ordered by what it might
    fill would put those corrections off for good; half of it, on articles behind rows
    still missing a field a reader acts on, lets the newer prompt's wider reading fill
    them too. The nightly loop's re-read runs this way since 2026-12-20.
    """
    from tracker.confidence import PLACEHOLDER_MARKER
    from tracker.models import Source

    stmt = (
        select(Source.url, func.min(Source.fetched_at).label("oldest"))
        .outerjoin(IngestUrl, IngestUrl.url == Source.url)
        .where(Source.extractor.like("crawl:%"))
        .where(Source.extractor.not_like(f"crawl:{stamp}:%"))
        .where(Source.url.not_like(f"%{PLACEHOLDER_MARKER}%"))
        # Already read by this prompt, whether or not that read wrote a citation —
        # see migration 0038. Without it the same 45 were re-read every night.
        .where(IngestUrl.read_by.is_(None) | (IngestUrl.read_by != stamp))
        .group_by(Source.url)
        .order_by("oldest", Source.url)
    )
    if readable_in is None and policy is None and not half_for_gaps:
        if limit:
            stmt = stmt.limit(limit)
        return [row[0] for row in session.execute(stmt)]

    urls = [row[0] for row in session.execute(stmt)]
    if half_for_gaps:
        urls = gaps_first(urls, backing_gaps(session, urls))
    return _rereadable(urls, limit, readable_in, policy)


def backing_gaps(session: Session, urls: Sequence[str]) -> set[str]:
    """The URLs among `urls` that a row cites while it is short of T2 on a field a
    reader acts on (`gaps.t2_gaps`, `record.ACT_ON`)."""
    from tracker.gaps import t2_gaps
    from tracker.models import Source
    from tracker.night.record import ACT_ON

    acted_on = set(ACT_ON)
    cited: dict[str, set[int]] = {}
    wanted = list(dict.fromkeys(urls))
    for i in range(0, len(wanted), 500):
        found = session.execute(
            select(Source.url, Source.project_id).where(Source.url.in_(wanted[i : i + 500]))
        )
        for url, project_id in found:
            cited.setdefault(url, set()).add(project_id)
    ids = sorted(set().union(*cited.values())) if cited else []
    short: set[int] = set()
    for i in range(0, len(ids), 500):
        for project in session.scalars(select(Project).where(Project.id.in_(ids[i : i + 500]))):
            if t2_gaps(project) & acted_on:
                short.add(project.id)
    return {url for url, cited_by in cited.items() if cited_by & short}


def gaps_first(urls: Sequence[str], backing: set[str]) -> list[str]:
    """`urls` with every other place, from the first, given to the oldest of those in
    `backing` not yet taken, and the rest to the oldest of all: half for the rows short
    of T2, half oldest first. When either runs out the other fills the rest, so the
    list keeps every URL once and a limit cut anywhere keeps about half of each."""
    behind = iter([url for url in urls if url in backing])
    oldest = iter(urls)
    taken: set[str] = set()

    def untaken(source):
        return next((url for url in source if url not in taken), None)

    out: list[str] = []
    gap_turn = True
    while True:
        url = untaken(behind) if gap_turn else untaken(oldest)
        if url is None:
            url = untaken(oldest) if gap_turn else untaken(behind)
        if url is None:
            return out
        taken.add(url)
        out.append(url)
        gap_turn = not gap_turn


def _rereadable(
    urls: list[str], limit: int | None, readable_in: Path | None, policy: Any
) -> list[str]:
    """`urls`, in order, less what a cache-only re-read would refuse, up to `limit`."""
    if getattr(policy, "entries", ()):
        # Not `policy.partition`, which moves priority publishers to the front;
        # the caller's order stays.
        urls = [url for url in urls if not policy.ignores(url)]
    if readable_in is None:
        return urls[:limit] if limit else urls
    picked: list[str] = []
    for url in urls:
        path = cache_path(url, readable_in)
        # Read lazily and only until the limit is met: most of the backlog is
        # never opened on a given night.
        if path.is_file() and looks_english(path.read_text(encoding="utf-8")):
            picked.append(url)
            if limit and len(picked) >= limit:
                break
    return picked


#: When the evidence gate last changed what it accepts, in UTC — v3.7.5, which
#: began accepting short exact quotes, quotes with one slip, hyphenated figures,
#: years before 2020 and coarse dates.
#:
#: A gate change does not move the prompt's stamp, so `stale_by_prompt` never sees
#: it: the articles it refused are only re-judged if something re-reads them.
#: `refused_before_gate` is that something. Move this forward when a later change
#: to the gate should reach rows written before it.
GATE_REVISED_AT: Final = dt.datetime(2026, 10, 17, 6, 24)

#: Refusals a later gate may reverse. `no_quote` is not one: nothing was offered,
#: and reading the same article again offers nothing new.
_REVERSIBLE: Final = ("quote_off_target", "quote_unverified")

#: When the milestone tense check stopped reading announcements, in UTC (see
#: `_event_quote_supports`). Until then an announcement, expansion, filing or delay
#: whose sentence said "will build" was filed as a forecast and its quote thrown
#: away, so only a second reading of the article can confirm it — 46 such milestones
#: on 2026-10-19. `refused_before_gate` offers those articles once more, however
#: recently they were re-read. A constant of its own, not `GATE_REVISED_AT` moved
#: forward, which would put every refusal re-read since 10-17 back in line for one
#: rule's sake.
TENSE_CHECK_REVISED_AT: Final = dt.datetime(2026, 10, 20, 10, 0)


def refused_before_gate(
    session: Session,
    *,
    limit: int | None = None,
    readable_in: Path | None = None,
    policy: Any = None,
) -> list[str]:
    """Source URLs carrying a refusal from before `GATE_REVISED_AT`, not tried since.

    A refusal is a field value, a milestone or a party the gate marked off-target or
    unverified — or a milestone the tense check filed as a forecast although it is
    not a kind that check reads, which counts until `TENSE_CHECK_REVISED_AT`. Most
    refusals first, so a limited run reaches the articles with the most to gain;
    then oldest first. Every re-read moves `ingest_url.last_tried_at` past the
    revision, whatever it finds, so each article is taken once.

    The articles behind those milestones go before everything else. Each was read
    once already and the model quoted a sentence the gate accepted as real; only the
    misapplied check refused it, so a re-read is as near a certain gain as this
    queue holds. Ordered with the rest they were spread across a 620-article line —
    eleven nights at the nightly 60 — where first they all fit in one.
    """
    from tracker.models import Event, ProjectParty, Source

    tried = {
        url: when
        for url, when in session.execute(select(IngestUrl.url, IngestUrl.last_tried_at))
        if when is not None
    }
    counts: dict[str, int] = {}
    oldest: dict[str, dt.datetime] = {}

    def note(
        url: str, refusals: int, fetched: dt.datetime | None, revised: dt.datetime = GATE_REVISED_AT
    ) -> bool:
        """Count `refusals` against `url` unless it was tried since `revised`."""
        if refusals <= 0 or (tried.get(url) and tried[url] >= revised):
            return False
        counts[url] = counts.get(url, 0) + refusals
        if fetched is not None and (url not in oldest or fetched < oldest[url]):
            oldest[url] = fetched
        return True

    sources = session.execute(
        select(Source.id, Source.url, Source.unconfirmed_reasons, Source.fetched_at).where(
            Source.extractor.like("crawl:%")
        )
    ).all()
    by_id = {row.id: row for row in sources}
    for row in sources:
        try:
            reasons = json.loads(row.unconfirmed_reasons or "{}")
        except (TypeError, ValueError):
            reasons = {}
        if isinstance(reasons, dict):
            note(row.url, sum(why in _REVERSIBLE for why in reasons.values()), row.fetched_at)
    for model in (Event, ProjectParty):
        for (source_id,) in session.execute(
            select(model.source_id).where(model.unconfirmed == "quote_unverified")
        ):
            row = by_id.get(source_id)
            if row is not None:
                note(row.url, 1, row.fetched_at)
    # Only the tense check ever files these as forecasts — `description_is_forecast`
    # and `backfill events` read completion milestones alone — and it dropped the
    # quote when it did, so the milestone is confirmed by the re-read or not at all.
    misapplied: set[str] = set()
    for (source_id,) in session.execute(
        select(Event.source_id).where(
            Event.unconfirmed == "forecast",
            Event.event_type.not_in(sorted(COMPLETION_EVENTS)),
        )
    ):
        row = by_id.get(source_id)
        if row is not None and note(row.url, 1, row.fetched_at, TENSE_CHECK_REVISED_AT):
            misapplied.add(row.url)

    floor = dt.datetime.min
    urls = sorted(
        counts,
        key=lambda url: (url not in misapplied, -counts[url], oldest.get(url, floor), url),
    )
    return _rereadable(urls, limit, readable_in, policy)


@dataclass(frozen=True)
class LastRead:
    """A page's last good read: what it said, and what came of it."""

    sha1: str
    #: `ok`, or `no_project` for a page read and found to hold no campus.
    status: str


def unchanged_reads(
    session: Session,
    pages: Mapping[str, str],
    *,
    stamp: str,
    about: Callable[[str], bool] | None = None,
    row: int | None = None,
) -> dict[str, LastRead]:
    """url -> its last good read, where reading it again is pointless.

    `pages` is each page's text as it stands now. A cited URL qualifies when its last
    good read is on record (`ingest_url` settled as `ok`, with a `content_sha1`) and
    **every** citation that read produced still stands under this prompt: made by it, or
    by an earlier version none of whose edits since is about anything the page says
    (:func:`vintage.stands`). A page that hashes the same under the same prompt gives the
    model nothing it has not already answered, so `run(skip_unchanged=True)` does
    not send it — the refresh phase's whole question is "did the article change",
    and the hash has answered it for free since migration 0001 put it there "for
    change detection" and nothing ever compared it.

    Citations not produced by the crawl reader (a derived lookup, the agent's
    gap-fill) have no stamp to be stale against and do not count either way, but a
    URL needs at least one crawl citation: with none, nothing was read to compare.

    **A page read and found to hold no campus qualifies too**, unless `about` says its
    text names the campus this read is for. The model may have been asked about another
    campus then (`run(focus=)`), so a page that names this one is still worth asking;
    one that does not was read for nothing twice. In the week to 2026-12-22 enrich paid
    for 89 such pages a night, 15% of its reading.

    **And a page only other campuses cite is asked about this one**, `row`, when `about`
    says it names it. A read for one campus is told to ignore every other
    (:func:`focus_note`), so what such a page says of this one was never written down:
    about eight pages a night until 2026-12-24.
    """
    from tracker.ingest.vintage import stands
    from tracker.models import Source
    from tracker.quality import vintage

    if not pages:
        return {}
    good: dict[str, LastRead] = {}
    empty: dict[str, LastRead] = {}
    for url, sha, status, read_by in session.execute(
        select(IngestUrl.url, IngestUrl.content_sha1, IngestUrl.status, IngestUrl.read_by).where(
            IngestUrl.url.in_(list(pages)),
            IngestUrl.status.in_(("ok", "no_project")),
            IngestUrl.content_sha1.is_not(None),
        )
    ):
        if status == "ok":
            good[url] = LastRead(sha, status)
        elif stands(read_by, stamp, pages[url]) and not (about and about(pages[url])):
            empty[url] = LastRead(sha, status)
    versions: dict[str, set[str]] = {}
    here: set[str] = set()
    if good:
        for url, extractor, project_id in session.execute(
            select(Source.url, Source.extractor, Source.project_id).where(
                Source.url.in_(list(good)), Source.extractor.like("crawl:%")
            )
        ):
            versions.setdefault(url, set()).add(vintage(extractor))
            if project_id == row:
                here.add(url)

    def asked(url: str) -> bool:
        return row is None or about is None or url in here or not about(pages[url])

    return empty | {
        url: read
        for url, read in good.items()
        if versions.get(url)
        and all(stands(v, stamp, pages[url]) for v in versions[url])
        and asked(url)
    }


def read_urls(path: Path) -> list[str]:
    """One URL per line; `#` comments and blanks ignored.

    Each in its `normalize.canonical_url` spelling, like every other way a URL
    enters the database, so a link pasted with its tracking parameters is the same
    URL as the one the queue already holds.
    """
    urls: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not line.lower().startswith(("http://", "https://")):
            log.warning("skipping %r: not an http(s) URL", line)
            continue
        urls.append(canonical_url(line))
    return list(dict.fromkeys(urls))


# --- Run --------------------------------------------------------------------


def run(
    session: Session,
    urls: list[str],
    *,
    prompt_name: str = "extract-v1",
    fetcher: Fetcher | None = None,
    escalate: Fetcher | None = None,
    extractor: Extractor | None = None,
    settings: Settings | None = None,
    dry_run: bool = False,
    force: bool = False,
    cache_dir: Path | None = None,
    cached_only: bool = False,
    existing_only: bool = False,
    policy: Any = None,
    run_id: str | None = None,
    route: Callable[[IngestRecord], int | None] | None = None,
    arbiter: Any = None,
    skip_unchanged: bool = False,
    focus: str | None = None,
    about: Callable[[str], bool] | None = None,
    row: int | None = None,
    origins: dict[str, str] | None = None,
    dates: Mapping[str, dt.datetime] | None = None,
    filing_dates: FilingDates | None = None,
    require_figure: bool = True,
    gate: Gate | None = None,
) -> IngestReport:
    """Fetch, extract and upsert a list of article URLs.

    `gate` lets the page score set new pages aside unread (`pagescore.gate`), counted in
    `report.set_aside`. Only a caller choosing pages for itself passes one -- the queue's
    read, `sync`'s and enrich's -- never one reading a page somebody named, or reading one
    again. Its decisions are logged as the pages are written, and not on a dry run.

    `require_figure` starts no new row from an article that quotes no size, money
    figure or online date for it (`upsert.states_a_figure`), counted in
    `report.thin_new` and named in the log. A campus the database already holds is
    updated as ever; only the creation is held back, until an article sizes or dates
    the campus.

    `origins` maps a URL to how it was found, for the queue's record of a URL it did
    not hold (:func:`record_url`). `dates` maps one to the day the search that found it
    gave: the last resort, for a page that states no date of its own and that neither the
    queue nor SEC dates. It then goes where a news-watch find's date goes, to the prompt,
    the citation and, once the page itself has been asked, the queue row
    (:func:`_asked_its_date`).

    **A filing is dated by SEC, because its page cannot be.** An EDGAR document states
    no publication date, so a page of one that no date reached is dated from SEC's own
    record of when it was filed (`edgar.FilingDates`, one request per company), after
    the fetch and before anything is written. The date reaches the prompt as
    `ARTICLE_DATE`, the queue row (:func:`record_url`'s fill-never-overwrite rule) and
    the citation in the same write, so no rule weighing evidence by its date ever sees
    the filing as published the day it was read. A lookup that fails costs the date and
    nothing else. `filing_dates` stands in for the lookup, for tests.

    `focus` asks the model about one named project only — see :func:`focus_note`.
    For a caller reading on behalf of one row; a crawl reads for every row there is.
    `about` says whether a page's text names that project and `row` is its id, for
    `skip_unchanged`: a page already found to hold no campus is asked again only for one
    it names, and so is a page only other campuses cite.

    `skip_unchanged` does not put a page to the model when it hashes the same as
    the last good read and that read was this prompt's — see `unchanged_reads`. The
    URL is still recorded as tried, which is what moves it to the back of the
    refresh line, and it is counted in `report.skipped_unchanged`. The refresh phase
    asks for it; an explicit `ingest crawl --force` does not, because naming a URL
    is asking for it to be read.

    `extractor` is injectable and is resolved *before* any fetch, so a missing API
    key fails immediately rather than after paying for forty page loads — and so
    tests can supply a fake without needing a key at all.

    `cached_only` reads what is already on disk and skips the rest, counting them in
    `report.skipped_uncached`. Without it a re-extraction run quietly becomes a
    crawl: `--stale-prompt` picks URLs by prompt vintage, and three quarters of
    those have no cached text.

    `existing_only` refuses to create projects, counting them in
    `report.refused_new`. The guard a **re-read** needs: re-reading an article the
    database already cites also yields whatever else that article names, and a
    repair pass that quietly adds campuses is an ingest with no worklist and no
    review.

    `policy` is the source policy, loaded from `seed/sources.toml` when not given.
    **This is where the ignore list becomes a guarantee rather than a convention**:
    `sync`, `enrich`, `ingest crawl` and `backfill` all funnel through here, so
    filtering once covers callers nobody remembered to update, and covers queue
    rows that predate the policy. Pass an explicit `policy.EMPTY` to disable it.

    **No model call is made inside an open write transaction.** SQLite takes one
    writer, and the console's sign-in waits five seconds for it; a model call is
    tens. So each record's writes are committed before the next record is upserted
    — the identity arbiter, which runs inside `upsert_record`, used to be asked about
    an article's second project with the first project's writes still open — and a
    `dry_run` rolls each article back instead of holding one transaction from the
    first URL to the last. A dry run judges every article against the database as
    it stands, so two articles about one new campus both report an insert.

    **A dry run does not consult the arbiter.** It would pay for a verdict nothing
    is written for, and hold the dry run's own uncommitted writes while it waited;
    the report counts the insert the arbiter might have prevented instead.
    """
    import asyncio

    settings = settings or get_settings()
    if dry_run and arbiter is not None:
        log.info("dry run: the identity arbiter is not consulted, so inserts are counted as such")
        arbiter = None
    prompt = load_prompt(prompt_name)
    if extractor is None:
        from tracker.llm import default_extractor

        extractor = default_extractor(settings)

    report = IngestReport()
    run_id = run_id or utcnow().strftime("%Y%m%dT%H%M%S")
    #: url -> (dedup key, new row): articles kept as leads for a campus this run
    #: created, to be read onto it once the run's own articles are done.
    attach: dict[str, tuple[str, int]] = {}

    wanted = list(dict.fromkeys(urls))

    # Filtering, never re-ordering. Ordering here would be a second authority
    # competing with the queue's own, and `[*cached, *fetched]` below reshuffles
    # anyway — it would buy nothing but a disagreement.
    if policy is None:
        from tracker import policy as policy_mod

        policy = policy_mod.load()
    if getattr(policy, "entries", ()):
        keep, dropped = policy.partition(wanted)
        if dropped:
            report.skipped_ignored = len(dropped)
            log.info("skipping %d URL(s) on publishers seed/sources.toml ignores", len(dropped))
        wanted = keep

    if not force:
        done = already_done(session, wanted)
        if done:
            log.info("skipping %d URL(s) already extracted; --force to redo", len(done))
            report.filtered += len(done)
            wanted = [u for u in wanted if u not in done]
    report.read = len(wanted) + report.filtered
    if not wanted:
        return report

    cached, to_fetch = _split_cached(wanted, cache_dir)
    if cached_only and to_fetch:
        # The re-extraction case, and the one this flag exists for. `--stale-prompt`
        # wants the *same* article read by a better prompt, so a cache miss is a URL
        # to leave alone rather than a page to go and get: re-fetching confounds
        # "the prompt improved" with "the article changed", and doing it silently
        # turned a free re-read of 113 cached pages into 1,754 paid fetches inside
        # what the operator asked to be a cache-only run. Same discipline as
        # `backfill.run`'s `refetch=False`.
        log.info("cached-only: leaving %d URL(s) with no cached text", len(to_fetch))
        report.skipped_uncached += len(to_fetch)
        to_fetch = []
    fetched = (
        asyncio.run(fetch_all(to_fetch, fetcher=fetcher, escalate=escalate, settings=settings))
        if to_fetch
        else []
    )
    if cache_dir:
        _write_cache(fetched, cache_dir)

    # Looked up once for the whole batch rather than per URL: the loop below is
    # already paying for an LLM call each time round, and one query is easier to
    # reason about than N.
    published = published_dates(session, [r.url for r in [*cached, *fetched] if r.ok])
    # Asked of every filing page no date reached, queue row or not: a news-watch row's
    # date is an estimate that the page's own replaces (`record_url`), and a filing's
    # own is SEC's. Network, so before the loop's writes rather than inside one.
    filed = _filing_dates(
        [r.url for r in [*cached, *fetched] if r.ok and r.published_at is None],
        filing_dates,
        settings,
    )
    if filed:
        log.info("dated %d SEC filing page(s) from SEC's record of when each was filed", len(filed))
        cached = [_dated(r, filed) for r in cached]
        fetched = [_dated(r, filed) for r in fetched]
        # The date the prompt resolves "next year" against: SEC's, over a news-watch
        # row's estimate, which can be years later than a filing found by a search.
        published.update({url: when.date().isoformat() for url, when in filed.items()})
    # A page the queue does not date is dated here, for the prompt and the citation in one
    # write, as a filing is: by its own word or its address, which is all the cache and
    # DeepSeek's fetch leave of it, else by the search that found it. The citation is
    # written before the queue row, so left to the queue it stood undated, and so never
    # out of date, until the night's next `backfill dates`.
    learned = {
        r.url: day
        for r in [*cached, *fetched]
        if r.ok
        and r.url not in published
        and (day := r.published_at or date_from_url(r.url) or (dates or {}).get(r.url)) is not None
    }
    published.update({url: day.date().isoformat() for url, day in learned.items()})
    # Read here, on this thread, for the same reason as `published`: the workers
    # below must not touch the session.
    last_good = (
        unchanged_reads(
            session,
            {r.url: r.markdown for r in [*cached, *fetched] if r.ok},
            stamp=prompt.stamp,
            about=about,
            row=row,
        )
        if skip_unchanged
        else {}
    )

    def outcome_for(result: FetchResult) -> ExtractionOutcome:
        """One article's outcome, with no database in sight.

        Pulled out of the loop so it can run on a worker thread. Everything it
        touches is a plain value — a `FetchResult` in, an `ExtractionOutcome` out —
        which is the precondition `parallel.map_ordered` documents: a SQLAlchemy
        session is not thread-safe, and a lazy load from a worker is a race that
        surfaces as wrong data rather than as an error.

        A failed fetch is handled here rather than in the loop below so the loop
        keeps iterating `[*cached, *fetched]` in one pass and in its original
        order. It costs a worker slot for the microseconds it takes to build a
        dataclass and spends nothing.
        """
        if not result.ok:
            return ExtractionOutcome(
                url=result.url,
                status="fetch_error",
                error=result.error,
                http_status=result.status,
                via=result.via,
                attempts=result.attempts,
            )
        before = last_good.get(result.url)
        if before is not None and before.sha1 == result.sha1:
            return ExtractionOutcome(
                url=result.url,
                status=before.status,
                via=result.via,
                attempts=result.attempts,
                http_status=result.status,
                content_sha1=result.sha1,
                published_at=result.published_at,
                unchanged=True,
                prompt=prompt.stamp,
            )
        return extract_one(
            result,
            prompt=prompt,
            extractor=extractor,
            settings=settings,
            published_date=published.get(result.url, "unknown"),
            focus=focus,
            gate=gate,
        )

    # The model is most of this loop's elapsed time and one article's extraction
    # knows nothing about another's, so the calls overlap while the writes below
    # stay single-threaded and keep their commit-per-article checkpoint. Results
    # arrive in input order, so the run's log reads the same as it always did.
    # `llm_workers()` is 1 for a local model, which restores the serial path
    # exactly — see `Settings.ollama_concurrency`.
    #
    # **The night's money is asked about before each article** (`spend.
    # ceiling_reached`). A long read used to run to the end of its list however far
    # past the ceiling it went, because only the loop between commands looked. Once
    # it is reached, no article not yet started is read; the ones already in flight
    # are paid for and so are still written.
    to_read = [*cached, *fetched]
    over: list[str] = []

    def spent() -> bool:
        if not over:
            why = ceiling_reached(settings)
            if why:
                over.append(why)
        return bool(over)

    def note(outcome: ExtractionOutcome) -> None:
        url = outcome.url
        record_url(
            session,
            run_id,
            outcome,
            origin=_origin(origins, url),
            focused=bool(focus),
            found=dates.get(url) if dates else None,
        )

    consumed = 0
    for result, outcome in map_ordered(
        to_read,
        outcome_for,
        limit=settings.llm_workers(),
        label="extract",
        stop=spent,
    ):
        consumed += 1
        if not result.ok:
            report.fetch_error += 1
            log.warning("fetch failed: %s (%s)", result.url, result.error)
            note(outcome)
            _checkpoint(session, dry_run)
            continue

        if outcome.unchanged:
            report.skipped_unchanged += 1
            log.info("unchanged since its last read under this prompt: %s", result.url)
            note(outcome)
            _checkpoint(session, dry_run)
            continue

        if outcome.status == "parse_error":
            report.parse_error += 1
            log.warning("could not parse a reply for %s: %s", result.url, outcome.error)
        elif outcome.status == "llm_error":
            report.parse_error += 1
            log.error("LLM error for %s: %s", result.url, outcome.error)
        elif outcome.status == "thin_content":
            report.thin_content += 1
        elif outcome.decision is not None and outcome.decision.aside:
            report.set_aside += 1
        elif outcome.status == "skipped":
            report.not_english += 1
        if outcome.decision is not None and not dry_run:
            gate.note(outcome.decision)
        report.incomplete += outcome.incomplete

        # Counted for every outcome, including the failures: a reply that ran out
        # of budget mid-reasoning is the most expensive kind there is, and leaving
        # it out of the total would understate exactly the runs worth looking at.
        # `thin_content` is refused before the call and reports zero, which is what
        # makes the saving visible rather than merely claimed.
        if outcome.prompt_tokens or outcome.completion_tokens:
            report.llm_calls += 1
            report.prompt_tokens += outcome.prompt_tokens
            report.completion_tokens += outcome.completion_tokens

        # Hand the arbiter what this article said, so an identity question about
        # it is answered from the text already in hand rather than by fetching the
        # page again. Bound per URL and only when the arbiter accepts it, so a
        # hand-built arbiter — or one from a provider that cannot hold a
        # conversation — keeps working untouched.
        record_arbiter = arbiter
        if arbiter is not None and outcome.context is not None:
            bind = getattr(arbiter, "for_article", None)
            if bind is not None:
                record_arbiter = bind(outcome.context)

        #: The citations this article has written so far, so a second project it
        #: names that lands on the same row folds into the first's citation instead
        #: of replacing it. See `upsert.fold_reading`.
        reading: set[tuple[int, str]] = set()
        for record in _fold_same_row(outcome.records):
            # Asked per record, not per run: one URL list can describe several
            # campuses, and the question "which project is this?" is only
            # answerable once the article has been read. A hook rather than a
            # project id for the same reason — the caller decides per article,
            # from what that article turned out to say.
            target = route(record) if route is not None else None
            try:
                upsert = upsert_record(
                    session,
                    record,
                    existing_only=existing_only,
                    route_to=target,
                    # Only consulted when this record would create a NEW row and a
                    # near-match already exists — so on a normal crawl it costs
                    # nothing, and on the ambiguous inserts it is the one chance to
                    # not make the duplicate. See `gatekeeper`.
                    arbiter=record_arbiter,
                    reading=reading,
                    read_dates=learned | filed,
                    require_figure=require_figure,
                )
            except HeldBroken as exc:
                # A bug, not a fact: the write would publish figures that break a
                # relationship the tracker guarantees. This record only is rolled
                # back — the article's earlier records are already committed — and
                # the URL is left as read-but-not-written, so a re-read after the
                # fix writes it.
                session.rollback()
                report.held_refused += 1
                outcome.status, outcome.error = "parse_error", f"write refused: {exc}"[:500]
                log.error("refused a write from %s: %s", result.url, exc)
                continue
            # Before the next record, not after the article: the next record's
            # arbitration is a model call, and it must not run with these writes
            # still holding the lock. See the docstring.
            if not dry_run:
                session.commit()
            if upsert.action == "refused":
                # Named, not merely counted: a refused campus is a candidate to
                # add deliberately later, and a run that reported only a number
                # would leave nothing to act on.
                report.refused_new += 1
                log.info(
                    "refused a new project from %s: %s", result.url, record.project.get("name")
                )
                continue
            if upsert.action == "thin":
                # A company and a town and nothing else: a lead, not a record. Named
                # like a refusal, so the list of campuses waiting for a figure can be
                # read back from the log.
                report.thin_new += 1
                log.info(
                    "no size, money or online date, not created, from %s: %s",
                    result.url,
                    record.project.get("name"),
                )
                continue
            if upsert.action == "excluded":
                # A fab, a factory, a plant — or a row `tracker exclude` removed — that
                # the article named beside the campuses it is about. Not a candidate:
                # counted apart from `refused_new` so that number stays a worklist.
                report.not_a_data_center += 1
                log.info(
                    "not a data center, not created, from %s: %s",
                    result.url,
                    record.project.get("name"),
                )
                continue
            report.bump(upsert.action)
            if upsert.leads:
                key = session.get(Project, upsert.project_id).dedup_key
                for lead in upsert.leads:
                    if lead == result.url:
                        # This very article, read again and now sizing the campus.
                        mark_leads_read(session, key, [lead], upsert.project_id)
                    else:
                        attach.setdefault(lead, (key, upsert.project_id))
            report.events += upsert.events_written
            report.risks += upsert.risks_written
            report.conflicts += len(upsert.conflicts)
            if upsert.duplicate_of is not None:
                report.duplicates_flagged += 1

        note(outcome)
        _checkpoint(session, dry_run)

    if over:
        report.not_read_ceiling = len(to_read) - consumed
        log.warning(
            "%s (%s): %d article(s) not read; what was read is kept",
            CEILING_REACHED,
            over[0],
            report.not_read_ceiling,
        )
    if attach and not dry_run:
        _read_leads(
            session,
            attach,
            report,
            prompt_name=prompt_name,
            fetcher=fetcher,
            escalate=escalate,
            extractor=extractor,
            settings=settings,
            cache_dir=cache_dir,
            policy=policy,
            run_id=run_id,
        )
    if dry_run:
        session.rollback()
    return report


def _read_leads(
    session: Session,
    attach: dict[str, tuple[str, int]],
    report: IngestReport,
    **reading: Any,
) -> None:
    """Read the articles kept for a campus (`ProjectLead`) onto the row just made.

    Each was turned away because it gave the campus no size, money figure or
    online date (`upsert.states_a_figure`). Now that a later article has, the row
    exists under the same key, and an `existing_only` read lands every record about
    it there by its own key — the announcement date and the parties these articles
    named — while starting nothing else.
    """
    lead_report = run(session, list(attach), force=True, existing_only=True, **reading)
    for url, (key, project_id) in attach.items():
        mark_leads_read(session, key, [url], project_id)
    session.commit()
    report.leads_read += len(attach)
    report.llm_calls += lead_report.llm_calls
    report.prompt_tokens += lead_report.prompt_tokens
    report.completion_tokens += lead_report.completion_tokens
    log.info("read %d kept article(s) onto the campuses this run created", len(attach))


def _checkpoint(session: Session, dry_run: bool) -> None:
    """End each URL's transaction rather than holding one for the whole run.

    Two reasons, both learned the hard way on a 150-article run:

    * **Lock contention.** One transaction spanning 150 articles holds SQLite's
      write lock for around 25 minutes, and anything else touching the database in
      that window fails with "database is locked" -- taking the whole run with it.
    * **Durability.** A failure on article 149 previously discarded the other 148.
      Ingestion is idempotent by design, so committing as it goes means a
      re-run resumes instead of starting over.

    A dry run rolls the article back here instead. It used to hold everything so one
    rollback at the end could discard it, which is the first reason above in full: a
    dry run held the lock from its first URL to its last, across every model call in
    between. Per-record commits inside an article are `run`'s, for the arbiter.
    """
    if dry_run:
        session.rollback()
    else:
        session.commit()


def _split_cached(urls: list[str], cache_dir: Path | None) -> tuple[list[FetchResult], list[str]]:
    """Serve article text from disk when we have it.

    Iterating on the prompt is the common inner loop, and it should never re-fetch.
    """
    if not cache_dir:
        return [], urls
    cached: list[FetchResult] = []
    remaining: list[str] = []
    for url in urls:
        path = cache_path(url, cache_dir)
        if path.is_file():
            cached.append(
                FetchResult(
                    url,
                    True,
                    markdown=path.read_text(encoding="utf-8"),
                    # UTC, like every other timestamp in this schema
                    # (`models.utcnow`, `discover`, `overnight`, `webui.sessions`).
                    # `fromtimestamp` without a tz reads the host's local time, so
                    # on a host east of UTC a cached re-read stamped a citation in
                    # the future — and `upsert` only ever moves `fetched_at`
                    # forward, so that future stamp was adopted and then won every
                    # merge tiebreak while the source never looked stale. West of
                    # UTC it read hours staler than it was.
                    fetched_at=dt.datetime.fromtimestamp(path.stat().st_mtime, dt.UTC).replace(
                        tzinfo=None, microsecond=0
                    ),
                    via="cache",
                )
            )
        else:
            remaining.append(url)
    if cached:
        log.info("served %d article(s) from %s", len(cached), cache_dir)
    return cached, remaining


def _write_cache(results: list[FetchResult], cache_dir: Path) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    for result in results:
        if result.ok and result.markdown:
            cache_path(result.url, cache_dir).write_text(result.markdown, encoding="utf-8")


def count_populated(record: IngestRecord) -> int:
    """How many of the 12 tracked PRD fields this record actually carries.

    The definition of done asks for at least 9 of 12 from a known article, so it
    needs to be measurable.
    """
    claims = record.sources[0].claims if record.sources else {}
    return sum(1 for f in TRACKED_FIELDS if claims.get(f) is not None)


__all__ = [
    "MAX_PROJECTS_PER_ARTICLE",
    "MAX_USD_PER_MW",
    "SCALE_NOTE_FIELD",
    "SCALE_NOTE_MARKER",
    "TRUNCATION_MARKER",
    "CrawlError",
    "ExtractionOutcome",
    "build_records",
    "classify_source_type",
    "count_populated",
    "evidence_gate",
    "extract_one",
    "read_urls",
    "record_url",
    "run",
    "stale_sources",
    "truncate",
]
