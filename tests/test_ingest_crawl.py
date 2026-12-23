"""Crawl ingest, entirely offline.

No network and no LLM: `FakeFetcher` and `FakeLLM` are injected through `run()`'s
own keyword parameters, so nothing is monkeypatched and no API key is needed.
A fresh clone must be able to run this.

The two assertions that matter most:

* :func:`test_extracts_at_least_nine_of_twelve_fields` — the PRD's definition of
  done, as a test rather than a hope.
* :func:`test_excerpt_is_a_real_substring_of_the_article` — proves the stored
  citation was *quoted* from the article rather than generated to look like one.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import func, select

from tracker.config import get_settings
from tracker.db import init_db, session_scope
from tracker.ingest import crawl
from tracker.ingest.fetch import FetchResult, html_to_text, should_escalate
from tracker.llm import LLMError, LLMJsonError, LLMReply, parse_json_object
from tracker.models import IngestUrl, Project, Source
from tracker.prompts import load_prompt
from tracker.vocab import TRACKED_FIELDS

FIXTURES = Path(__file__).parent / "fixtures"
URL = "https://www.datacenterdynamics.com/en/news/microsoft-fairwater-mount-pleasant/"
NOW = dt.datetime(2026, 2, 1, 12, 0, 0)


def article() -> str:
    return (FIXTURES / "article_microsoft_wi.md").read_text(encoding="utf-8")


def canned(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def fetched(url: str = URL, *, markdown: str | None = None, **kwargs) -> FetchResult:
    return FetchResult(
        url=url,
        ok=True,
        markdown=article() if markdown is None else markdown,
        status=200,
        fetched_at=NOW,
        via="httpx",
        **kwargs,
    )


class FakeFetcher:
    """Returns canned FetchResults. Records what it was asked for."""

    def __init__(self, mapping: dict[str, FetchResult]) -> None:
        self.mapping = mapping
        self.calls: list[str] = []

    async def fetch(self, url: str) -> FetchResult:
        self.calls.append(url)
        return self.mapping.get(
            url, FetchResult(url, False, error="not in fixture", fetched_at=NOW)
        )


class FakeLLM:
    """Returns canned replies in order. Records the prompts it received.

    Locked, because `crawl.run` may call this from several threads at once
    (`Settings.llm_concurrency`). Without it `pop(0)` and `seen.append` race, and
    the failure is a duplicated or dropped reply rather than an exception. The lock
    makes the fake safe; it cannot make a positional queue *deterministic* under
    concurrency, which is why the suite pins concurrency to 1 — see `conftest`.
    """

    def __init__(self, replies: list[str], *, finish_reason: str = "stop") -> None:
        self.replies = list(replies)
        self.finish_reason = finish_reason
        self.seen: list[tuple[str, str]] = []
        self._lock = threading.Lock()

    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMReply:
        with self._lock:
            self.seen.append((system, user))
            text = self.replies.pop(0) if self.replies else "{}"
        return LLMReply(text, self.finish_reason, 1200, 400, "fake-model")


class BoomLLM:
    def complete(self, **_: object) -> LLMReply:
        raise LLMError("provider exploded")


@pytest.fixture
def prompt():
    return load_prompt("extract-v1")


# --- JSON recovery ----------------------------------------------------------


def test_parses_a_fenced_reply_with_prose_around_it():
    """MiniMax ignores response_format, so replies arrive wrapped."""
    payload = parse_json_object(canned("llm_response_microsoft_wi.json"))
    assert payload["projects"][0]["name"] == "Fairwater"


@pytest.mark.parametrize(
    "text",
    [
        '{"projects": []}',
        '```json\n{"projects": []}\n```',
        'Sure!\n```JSON\n{"projects": []}\n```\nLet me know.',
        '<think>Let me consider...</think>{"projects": []}',
        '{"projects": [],}',
        "{“projects”: []}",
    ],
)
def test_json_recovery_handles_real_malformations(text):
    assert parse_json_object(text) == {"projects": []}


def test_repairs_the_missing_brace_inside_an_array():
    """A reported M2.5 failure: the `{` of an object inside an array is dropped."""
    payload = parse_json_object(canned("llm_response_malformed.json"))
    assert payload["projects"][0]["name"] == "Fairwater"


def test_unrecoverable_reply_raises():
    with pytest.raises(LLMJsonError):
        parse_json_object("I'm afraid I can't help with that.")


def test_braces_inside_quoted_strings_do_not_confuse_the_scanner():
    payload = parse_json_object('{"a": "a } brace", "b": "{ another"}')
    assert payload == {"a": "a } brace", "b": "{ another"}


# --- Source type classification ---------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.sec.gov/Archives/x", "company_filing"),
        ("https://dnr.wi.gov/permit", "government_doc"),
        ("https://www.datacenterdynamics.com/en/news/x", "trade_press"),
        ("https://www.utilitydive.com/news/x", "trade_press"),
        ("https://www.example-news.com/x", "general_media"),
        # A newsroom subdomain, with nothing saying whose newsroom it is.
        ("https://news.microsoft.com/x", "general_media"),
        ("https://ir.example.com/x", "general_media"),
    ],
)
def test_classify_source_type(url, expected):
    assert crawl.classify_source_type(url) == expected


# --- a newsroom subdomain is only evidence together with a known operator -----
#
# `^(news|about|blog|ir|investor|newsroom|press)\.` used to return
# `company_filing` — weight 3, the heaviest in the system — for any host whose
# first label matched, with no check on whose domain it was. It is not a
# structural signal: `news.microsoft.com` and `news.17173.com` are the same
# shape, and only one of them is a data center operator.


@pytest.mark.parametrize("host", ["news.17173.com", "news.futunn.com"])
def test_a_newsroom_subdomain_of_an_unknown_domain_is_not_official(host):
    """Both were live: a Chinese gaming portal and a stock brokerage, at weight 3.

    On Fairwater (#1) the gaming site was the *only* `company_filing` on the row.
    It decided the stored $3.3B investment and supplied the "strongest source is
    company_filing" line in the confidence rationale.
    """
    hosts = crawl.operator_hosts()
    assert crawl.classify_source_type(f"https://{host}/x", operator_hosts=hosts) == "general_media"


def test_a_newsroom_subdomain_of_a_known_operator_is_official():
    """The case the rule was written for, now requiring the domain to be known."""
    hosts = frozenset({"example-operator.com"})
    assert (
        crawl.classify_source_type("https://news.example-operator.com/x", operator_hosts=hosts)
        == "company_filing"
    )


def test_the_operator_domain_itself_still_counts():
    """`about.fb.com` is listed whole in `feeds.toml`, and must keep its weight."""
    hosts = crawl.operator_hosts()
    assert (
        crawl.classify_source_type("https://about.fb.com/news/x", operator_hosts=hosts)
        == "company_filing"
    )


def test_an_unknown_domain_is_never_treated_as_official():
    """Only the official weights can lift a project to confidence 2."""
    assert crawl.classify_source_type("https://random-blog.example/post") == "general_media"


# --- The evidence gate ------------------------------------------------------


def test_evidence_gate_keeps_quoted_values():
    kept, quotes, dropped = crawl.evidence_gate(
        {"mw_planned": 900.0},
        [{"field": "mw_planned", "quote": "will draw 900\nmegawatts at full buildout"}],
        article(),
    )
    assert kept == {"mw_planned": 900.0}
    assert "mw_planned" in quotes
    assert dropped == {}


def test_evidence_gate_drops_values_with_no_quote():
    kept, _, dropped = crawl.evidence_gate({"mw_planned": 900.0}, [], article())
    assert kept == {}
    assert dropped == {"mw_planned": "no_quote"}


def test_evidence_gate_drops_a_quote_that_is_not_in_the_article(caplog):
    """The load-bearing check.

    Requiring *a* quote stops the model omitting citations. Requiring the quote to
    really appear in the fetched text stops it paraphrasing the article into a
    citation that sounds right but was never written -- which is exactly how a
    fabricated number acquires a source.
    """
    kept, quotes, dropped = crawl.evidence_gate(
        {"mw_planned": 4200.0},
        [{"field": "mw_planned", "quote": "The campus will draw 4,200 megawatts, sources said."}],
        article(),
    )
    assert kept == {}
    assert quotes == {}
    assert dropped == {"mw_planned": "quote_unverified"}
    assert "not in the article" in caplog.text


# --- a directory's own date is not an announcement --------------------------------
#
# On 2026-10-19, 17 new rows took a tracker's "first reported Oct 7, 2026" as the day
# the project was announced — 8 of them already cancelled or paused, so a dead
# project read as fresh news — and 10 announcement milestones were a listing date.


@pytest.mark.parametrize(
    "line",
    [
        "Canceled · first reported Oct 7, 2026",
        "Proposed · first reported Sep 17, 2026",
        "Blocked by moratorium · first reported Sep 21, 2026",
        "First reported June 2009",
        "Hyperscaler · Updated Aug 2026",
        "Data updated Oct 2026",
        "Last updated: September 2026",
        "Source: DC Hub facilities registry · As of: Mar 18, 2026",
        "Data center projects by CoreWeave (accessed October 19, 2026).",
        "Removed from the tracker in September 2026.",
        "Source-checked, read back against the document on Sep 10, 2026.",
        "Date added: 2026-09-17",
        "Tracked since March 2025",
    ],
)
def test_a_directory_s_own_date_is_recognised(line):
    assert crawl._only_listing_dates(line)


@pytest.mark.parametrize(
    "line",
    [
        # A newspaper saying when the project became public — what the field means.
        "The project was first reported on March 3, 2025 by the Business Journal.",
        "Published: Jun. 5, 2024",
        "Sep 2022 Announced · Novva Las Vegas, Nicco Way Campus · Campus",
        "Microsoft first announced the Racine County project in March 2023.",
        # A listing date beside the real one does not hide the real one.
        "Google announced the campus in March 2023 (accessed October 19, 2026).",
        # No date at all: nothing to judge.
        "Proposed · first reported",
    ],
)
def test_a_date_that_states_something_is_not_a_listing(line):
    assert not crawl._only_listing_dates(line)


def test_a_listing_date_is_not_an_announcement_date():
    text = "Battery Brooke Parkway\n\nCanceled · first reported Oct 7, 2026\n\nThe source is on file.\n"
    kept, _, dropped = crawl.evidence_gate(
        {"first_announced": dt.date(2026, 10, 7)},
        [{"field": "first_announced", "quote": "Canceled · first reported Oct 7, 2026"}],
        text,
    )
    assert kept == {}
    assert dropped == {"first_announced": "listing_date"}


def test_a_listing_month_is_not_an_announcement_month_either():
    """The coarse-date path keeps a month a sentence states; a listing's month is
    no more the announcement than its day."""
    text = "Grande Valley Data Center\n\nProposed · first reported Oct 2026\n"
    kept, _, dropped = crawl.evidence_gate(
        {"first_announced": dt.date(2026, 10, 7)},
        [{"field": "first_announced", "quote": "Proposed · first reported Oct 2026"}],
        text,
    )
    assert kept == {}
    assert dropped == {"first_announced": "listing_date"}


def test_the_real_announcement_beside_a_listing_date_is_kept():
    text = "Microsoft first announced the Racine County project in March 2023. Data updated Oct 2026.\n"
    kept, _, dropped = crawl.evidence_gate(
        {"first_announced": dt.date(2023, 3, 1)},
        [{"field": "first_announced", "quote": text.strip()}],
        text,
    )
    assert kept == {"first_announced": dt.date(2023, 3, 1)}
    assert dropped == {}


def test_only_the_announcement_date_reads_the_labels():
    """For the other date fields "updated" is ordinary prose — a schedule is updated
    to a new date — so the label refuses nothing there."""
    text = "Schedule updated: January 2027 for the first 100 MW.\n"
    evidence = [{"field": "expected_online", "quote": text.strip()}]
    kept, _, _ = crawl.evidence_gate({"expected_online": dt.date(2027, 1, 1)}, evidence, text)
    assert kept == {"expected_online": dt.date(2027, 1, 1)}

    kept, _, dropped = crawl.evidence_gate({"first_announced": dt.date(2027, 1, 1)}, evidence, text)
    assert kept == {}
    assert dropped == {"first_announced": "listing_date"}


def test_an_announcement_milestone_dated_by_a_listing_is_kept_as_unconfirmed():
    text = "Project MidSpan Data Center\n\nProposed · first reported Sep 17, 2026\n"
    (got,) = crawl._events(
        {
            "events": [
                {
                    "event_date": "2026-09-17",
                    "event_type": "announced",
                    "description": "Project first reported in Bradley County, Tennessee.",
                    "quote": "Proposed · first reported Sep 17, 2026",
                }
            ]
        },
        text,
        URL,
    )
    assert got.unconfirmed == "listing_date"
    assert got.quote is None


def test_an_announcement_milestone_with_its_own_date_is_confirmed():
    text = "Sep 14, 2026 Google is exploring a new data center project in Lea County.\n"
    (got,) = crawl._events(
        {
            "events": [
                {
                    "event_date": "2026-09-14",
                    "event_type": "announced",
                    "description": "Google disclosed the Lea County project.",
                    "quote": "Sep 14, 2026 Google is exploring a new data center project in Lea County.",
                }
            ]
        },
        text,
        URL,
    )
    assert got.unconfirmed is None


def test_evidence_gate_tolerates_whitespace_and_quote_style():
    """A quote reflowed by the model must still match.

    The article wraps "900\\nmegawatts" across a line; the model returns it as one
    line with the spacing it feels like. Both the substring check against the
    article and the value match have to survive that.
    """
    kept, _, _ = crawl.evidence_gate(
        {"mw_planned": 900.0},
        [
            {
                "field": "mw_planned",
                "quote": "the company says will draw 900   megawatts at full buildout",
            }
        ],
        article(),
    )
    assert kept == {"mw_planned": 900.0}


def test_evidence_gate_accepts_a_value_stated_under_another_field_label():
    """The regression this whole mechanism exists to prevent.

    Live case, T5@Augusta: the model returned `mw_planned: 200`, supplied the
    verbatim sentence "...a 140-acre, 200 megawatt campus...", and filed it under
    `name`. Label-matching threw the value away. Across the first 90 projects that
    bookkeeping requirement discarded 89 correctly-evidenced values, 60 of them
    `phase` -- which, being NOT NULL, silently became the `announced` default.
    """
    quote = "T5 Data Centers plans to build a 140-acre, 200 megawatt campus in Georgia"
    kept, quotes, dropped = crawl.evidence_gate(
        {"mw_planned": 200.0},
        [{"field": "name", "quote": quote}],
        f"Some preamble. {quote}. Some trailing text.",
    )
    assert kept == {"mw_planned": 200.0}
    assert dropped == {}
    assert quotes["mw_planned"] == quote, "the supporting quote must be recorded for citation"


def test_evidence_gate_records_the_quote_that_states_the_value_not_the_label():
    """A mislabelled quote must not become the citation for a value it contradicts.

    The gate deliberately accepts a value evidenced under any label, because models
    are unreliable bookkeepers. The same unreliability means the quote a model
    *filed* under a field is not necessarily the one that proves it. That was
    harmless while these quotes only fed `_excerpt`, which blends three of them,
    but `source.quotes` now persists the pairing and the console prints one
    sentence beneath one value.

    Here the model files the investment sentence under `mw_planned`. The capacity
    is still evidenced -- by the other sentence -- so it survives, and the recorded
    quote must be the one with 900 in it.
    """
    mw_quote = "the company says will draw 900\nmegawatts at full buildout"
    money_quote = "a $3.3 billion investment"
    text = f"Preamble. {mw_quote}. Also {money_quote} was announced."

    _, quotes, dropped = crawl.evidence_gate(
        {"mw_planned": 900.0},
        [{"field": "mw_planned", "quote": money_quote}, {"field": "notes", "quote": mw_quote}],
        text,
    )
    assert dropped == {}
    assert "900" in quotes["mw_planned"]
    assert quotes["mw_planned"] != money_quote


def test_evidence_gate_keeps_a_correct_label_over_an_equivalent_alternative():
    """The upgrade only fires when the labelled quote does not state the value."""
    quote = "the company says will draw 900\nmegawatts at full buildout"
    _, quotes, _ = crawl.evidence_gate(
        {"mw_planned": 900.0},
        [{"field": "mw_planned", "quote": quote}],
        article(),
    )
    assert quotes["mw_planned"] == quote.strip()


def test_evidence_gate_matches_quantities_by_value_not_by_string():
    """Storage form never matches the article's wording, so compare normalized."""
    text = "The site is designed for 1.2GW at full buildout, backed by $3.3 billion."
    kept, _, dropped = crawl.evidence_gate(
        {"mw_planned": 1200.0, "investment_usd": 3_300_000_000},
        [{"field": "notes", "quote": text}],
        text,
    )
    assert kept == {"mw_planned": 1200.0, "investment_usd": 3_300_000_000}
    assert dropped == {}


@pytest.mark.parametrize("usd", [4_100_000_000, 8_200_000_000, 16_400_000_000, 32_300_000_000])
def test_a_quoted_one_decimal_amount_evidences_its_own_figure(usd):
    """The gate matches a quote by parsing it, and the parse truncated "$4.1 billion"
    to $4,099,999,999 — a dollar outside the gate's tolerance of the model's
    4,100,000,000, so a correctly quoted figure could not be confirmed."""
    quote = f"the company will invest ${usd / 1e9:.1f} billion in the campus"
    assert crawl._stated_in("investment_usd", usd, quote)


def test_evidence_gate_rejects_a_real_quote_citing_a_different_number():
    """Strictly stronger than the label check it replaced.

    A labelled quote never had to contain the number it was cited for, so an
    unrelated but genuine sentence used to be enough to launder an invented value.
    """
    text = "The campus will draw 200 megawatts at full buildout."
    kept, _, dropped = crawl.evidence_gate(
        {"mw_planned": 999.0},
        [{"field": "mw_planned", "quote": "The campus will draw 200 megawatts"}],
        text,
    )
    assert kept == {}
    assert dropped == {"mw_planned": "quote_off_target"}


def test_evidence_gate_reads_phase_from_article_wording():
    """`phase` is a judgement: an article says "broke ground", never "construction"."""
    text = "Crews broke ground on the 90-acre site last month."
    kept, _, _ = crawl.evidence_gate(
        {"phase": "construction"}, [{"field": "x", "quote": text}], text
    )
    assert kept == {"phase": "construction"}

    # Wording that evidences a different phase must not license this one.
    announced = "The company announced plans for a new campus."
    kept, _, dropped = crawl.evidence_gate(
        {"phase": "operational"}, [{"field": "x", "quote": announced}], announced
    )
    assert kept == {}
    assert dropped == {"phase": "no_quote"}


def test_a_labelled_quote_does_not_license_a_further_phase():
    """The hole the summary-field carve-out left, and the reason `phase` is out of it.

    The sibling test above labels its quote `"x"`, so it has always taken the
    value-matching path. Label it `"phase"` and the carve-out used to `continue`
    before `_stated_in` ran: a real sentence about an announcement confirmed
    `phase="operational"`, and the PHASE ladder's furthest-along merge then made the
    overclaim effectively permanent.
    """
    text = "Acme Corp announced plans to build a 200-megawatt campus in Mesa."
    kept, _, dropped = crawl.evidence_gate(
        {"phase": "operational"}, [{"field": "phase", "quote": text}], text
    )
    assert kept == {}
    # The model did quote a real sentence for this field; it just does not say this.
    # Same reason a mislabelled figure gets.
    assert dropped == {"phase": "quote_off_target"}


def test_evidence_gate_ignores_malformed_entries():
    kept, _, _ = crawl.evidence_gate(
        {"mw_planned": 900.0},
        ["not a dict", {"field": None, "quote": "x"}, {"field": "mw_planned"}],
        article(),
    )
    assert kept == {}


# --- Recovering a quote the model edited ------------------------------------
#
# Exact containment was throwing away real capacity and money figures. Measured
# over 131 evidence quotes from 8 cached articles: 33 failed the substring test,
# and the dominant cause was not fabrication but the model *resolving references*
# while it quotes — substituting the company name for "the company", the site
# name for "the campus". Helpful for a reader, fatal for a substring test.
#
# The fix keeps the anti-fabrication guarantee by storing the article's own
# longest verbatim run rather than the model's edit. Acceptance went 75% -> 95%
# with zero crossings against an unrelated article.


def test_a_quote_the_model_edited_keeps_the_articles_words_not_the_models():
    """The load-bearing property of the whole recovery path.

    The model resolved "the company" to "Microsoft". We accept the evidence,
    but what we store — and therefore what `_stated_in` is then tested against,
    and what a reader sees in the drawer — is the sentence as published.
    """
    kept, quotes, dropped = crawl.evidence_gate(
        {"mw_planned": 900.0},
        [
            {
                "field": "mw_planned",
                "quote": (
                    "Microsoft has begun construction on Fairwater, a data center campus "
                    "in Mount Pleasant, Wisconsin, that Microsoft says will draw 900 "
                    "megawatts at full buildout."
                ),
            }
        ],
        article(),
    )
    assert kept == {"mw_planned": 900.0}
    assert dropped == {}
    assert "the company says" in quotes["mw_planned"]
    assert "that Microsoft says" not in quotes["mw_planned"]
    # And what we stored is genuinely in the article, which is the invariant.
    assert crawl._normalize_for_match(quotes["mw_planned"]) in crawl._normalize_for_match(article())


def test_a_recovered_quote_is_stored_as_prose_not_as_the_source_wrapping():
    """Filings and PDF-derived text wrap mid-sentence.

    The offsets point back into the original, so without collapsing the run
    the drawer renders a quote broken across lines at the source's column width.
    """
    kept, quotes, _ = crawl.evidence_gate(
        {"mw_planned": 900.0},
        [
            {
                "field": "mw_planned",
                "quote": (
                    "Microsoft has begun construction on Fairwater, a data center campus "
                    "in Mount Pleasant, Wisconsin, that Microsoft says will draw 900 "
                    "megawatts at full buildout."
                ),
            }
        ],
        article(),
    )
    assert kept
    assert "\n" not in quotes["mw_planned"]


def test_widening_recovers_a_figure_the_matched_run_stopped_short_of():
    """Recovery is worthless if it drops the number it was cited for.

    Here the model's edit lands immediately before "$3.3 billion", so the
    longest common run ends at the sentence break and the recovered quote no
    longer evidences the value. Widening to the sentence edge — still the
    article's own text — is what makes the recovery actually keep the field.
    """
    quote = (
        "Microsoft first announced the Racine County project in March 2023. "
        "Microsoft has committed $3.3 billion to the site."
    )
    run = crawl._verbatim_run(quote, article())
    assert run.text is not None
    assert "$3.3 billion" in run.text

    kept, quotes, dropped = crawl.evidence_gate(
        {"investment_usd": 3_300_000_000.0},
        [{"field": "investment_usd", "quote": quote}],
        article(),
    )
    assert kept == {"investment_usd": 3_300_000_000.0}
    assert dropped == {}
    assert "The company has committed" in quotes["investment_usd"]


def test_a_fabricated_quote_is_still_rejected_however_plausible(caplog):
    """Recovery must not become a way in for invented text.

    This reads exactly like the article and is about the same project, but no
    stretch of it was ever published, so there is nothing to recover.
    """
    kept, quotes, dropped = crawl.evidence_gate(
        {"mw_planned": 4200.0},
        [
            {
                "field": "mw_planned",
                "quote": (
                    "Officials confirmed the Mount Pleasant site is now expected to "
                    "reach 4,200 megawatts once every phase is energized."
                ),
            }
        ],
        article(),
    )
    assert kept == {}
    assert quotes == {}
    assert dropped == {"mw_planned": "quote_unverified"}
    assert "not in the article" in caplog.text


def test_a_rejected_quote_is_logged_with_what_was_offered_and_how_close_it_came(caplog):
    """The warning has to be actionable on its own.

    Naming only the field says a value was lost and nothing about why, so
    deciding whether the gate is too strict needed an instrumented replay of
    the extraction path. Logging the quote and the longest run it really
    matched makes every ordinary run produce that dataset for free.
    """
    caplog.set_level("WARNING")
    crawl.evidence_gate(
        {"mw_planned": 4200.0},
        [
            {
                "field": "mw_planned",
                "quote": (
                    "Officials confirmed the Mount Pleasant site is now expected to "
                    "reach 4,200 megawatts once every phase is energized."
                ),
            }
        ],
        article(),
    )
    assert "'mw_planned'" in caplog.text
    assert "Officials confirmed the Mount Pleasant site" in caplog.text
    assert re.search(r"best run \d+ of \d+ chars, \d+%", caplog.text)


def test_a_logged_quote_is_one_line_and_bounded():
    """A wall of these is the normal case on a thin page, so each stays short."""
    sprawling = ("The campus will draw nine hundred megawatts.\n" * 20).strip()
    logged = crawl._for_log(sprawling)
    assert "\n" not in logged
    assert len(logged) <= crawl._LOGGED_QUOTE_CHARS


def test_a_real_quote_from_a_different_article_is_rejected():
    """The negative control the thresholds were tuned against.

    Every one of the 131 sampled quotes was also run against an unrelated
    article. If generic infrastructure phrasing were enough to clear the bar,
    a citation could be satisfied by a story about a different site entirely.
    """
    elsewhere = (
        "Vantage has begun construction on a data center campus in Port Washington, "
        "Ohio, that the company says will draw 1,400 megawatts at full buildout. "
        "The developer has committed $8.1 billion to the site."
    )
    assert crawl._verbatim_run(elsewhere, article()).text is None

    kept, _, dropped = crawl.evidence_gate(
        {"mw_planned": 1400.0},
        [{"field": "mw_planned", "quote": elsewhere}],
        article(),
    )
    assert kept == {}
    assert dropped == {"mw_planned": "quote_unverified"}


def test_a_genuine_fragment_cannot_carry_a_mostly_invented_quote():
    """`MIN_RUN_FRACTION`, and why a length floor alone is not enough.

    Opening with one real clause and continuing into invention is the cheapest
    way to defeat a "some of this is real" test, so most of the quote has to be
    the article, not just some qualifying stretch of it.
    """
    quote = (
        "Microsoft has begun construction on Fairwater, a data center campus, "
        "and executives told investors the site will ultimately support more than "
        "two gigawatts of critical load across six additional buildings now in "
        "design, with the first of them due to break ground before the end of the year."
    )
    assert crawl._verbatim_run(quote, article()).text is None


def test_a_short_generic_phrase_is_not_enough_however_much_of_it_matches():
    """`MIN_RUN_CHARS`, which the fraction floor does not cover.

    "broke ground on the site" is 25 characters of near-boilerplate that appears
    in every construction story ever filed, and it is 78% of this quote — so the
    fraction test waves it through. The floor is what stops it, and it matters
    because widening would then hand the model a whole sentence it never quoted:
    it guessed 2024, and the sentence it would be credited with says 2023.
    """
    assert crawl._verbatim_run("broke ground on the site in 2024", article()).text is None


def test_widening_crosses_a_sentence_that_ends_at_a_line_wrap():
    """Fetched articles are hard wrapped, so most sentences end at ".\\n".

    Looking for a literal ". " finds the minority of them. This is the same
    mid-figure truncation as above, in the form it actually arrives in.
    """
    text = (
        "Vantage first announced the Ohio project in March 2024.\n"
        "The company has committed $2.1 billion to the site.\n"
        "Local officials welcomed the plan.\n"
    )
    quote = (
        "Vantage first announced the Ohio project in March 2024. "
        "Vantage has committed $2.1 billion to the site."
    )
    run = crawl._verbatim_run(quote, text)
    assert run.text is not None
    assert "$2.1 billion" in run.text

    kept, _, dropped = crawl.evidence_gate(
        {"investment_usd": 2_100_000_000.0},
        [{"field": "investment_usd", "quote": quote}],
        text,
    )
    assert kept == {"investment_usd": 2_100_000_000.0}
    assert dropped == {}


# --- build_records ----------------------------------------------------------


def build(name: str, *, prompt, result: FetchResult | None = None):
    payload = parse_json_object(canned(name))
    return crawl.build_records(
        result or fetched(),
        payload,
        prompt=prompt,
        reply=LLMReply("", "stop", 1, 1, "fake-model"),
    )


def test_extracts_at_least_nine_of_twelve_fields(prompt):
    """The PRD definition of done, as an assertion."""
    records = build("llm_response_microsoft_wi.json", prompt=prompt)
    assert len(records) == 1
    populated = crawl.count_populated(records[0])
    claims = records[0].sources[0].claims
    present = sorted(f for f in TRACKED_FIELDS if claims.get(f) is not None)
    assert populated >= 9, f"only {populated}/12 populated: {present}"


def test_extracted_values_have_the_right_python_types(prompt):
    """The PRD's highest-severity risk, directly."""
    claims = build("llm_response_microsoft_wi.json", prompt=prompt)[0].sources[0].claims
    assert isinstance(claims["mw_planned"], float) and claims["mw_planned"] == 900.0
    assert isinstance(claims["mw_built"], float) and claims["mw_built"] == 150.0
    assert isinstance(claims["investment_usd"], int) and claims["investment_usd"] == 3_300_000_000
    assert isinstance(claims["first_announced"], dt.date)
    assert claims["phase"] == "construction"
    assert re.fullmatch(r"[A-Z]{2}", claims["state"])


def test_excerpt_is_a_real_substring_of_the_article(prompt):
    """Proves the citation is quoted, not generated."""
    excerpt = build("llm_response_microsoft_wi.json", prompt=prompt)[0].sources[0].excerpt
    assert excerpt
    haystack = re.sub(r"\s+", " ", article()).lower()
    for piece in excerpt.split(" ... "):
        cleaned = re.sub(r"\s+", " ", piece).strip().rstrip("…").lower()
        assert cleaned in haystack, f"excerpt fragment not in the article: {piece!r}"


def test_excerpt_respects_the_length_cap(prompt):
    excerpt = build("llm_response_microsoft_wi.json", prompt=prompt)[0].sources[0].excerpt
    assert len(excerpt) <= 500


def test_extractor_stamp_records_the_prompt_version(prompt):
    extractor = build("llm_response_microsoft_wi.json", prompt=prompt)[0].sources[0].extractor
    assert prompt.sha1[:8] in extractor
    assert extractor.startswith("crawl:extract-v1@")
    assert "fake-model" in extractor


def test_source_type_comes_from_the_url(prompt):
    assert build("llm_response_microsoft_wi.json", prompt=prompt)[0].sources[0].source_type == (
        "trade_press"
    )


def test_events_are_extracted_and_cite_the_article(prompt):
    events = build("llm_response_microsoft_wi.json", prompt=prompt)[0].events
    assert {e.event_type for e in events} == {"announced", "groundbreaking", "energized"}
    assert all(e.source_url == URL for e in events)


# --- the event gate ------------------------------------------------------------
#
# Events were the last extracted structure with no gate at all: the prompt said
# "Only milestones whose date you can quote" and nothing enforced it, so every
# milestone fed the track strip on the model's say-so. Observed on Fairwater
# (#1): a `groundbreaking` dated 2026-06-23 whose own description reads "Open
# house event held to announce opening". Same shape as the risk gate — the
# quote must be real, the description stays the model's words, and a failure
# demotes rather than deletes.


def _one_event(entry: dict) -> object:
    events = crawl._events({"events": [entry]}, article(), URL)
    assert len(events) == 1, "the gate demotes; it must never delete"
    return events[0]


def test_an_event_with_a_real_quote_is_confirmed():
    got = _one_event(
        {
            "event_date": "2023-06-15",
            "event_type": "groundbreaking",
            "description": "Crews broke ground.",
            "quote": "Construction crews broke ground on the site on 15 June 2023.",
        }
    )
    assert got.unconfirmed is None
    assert got.quote is not None
    assert "broke ground" in got.quote


def test_an_event_quote_nobody_published_is_stripped_and_flagged():
    """The fabrication case: the event survives, the sentence does not.

    A quote that fails verification must not be stored either — showing an
    invented sentence as though it were the article's is worse than showing
    nothing, which is exactly the rule risks follow.
    """
    got = _one_event(
        {
            "event_date": "2023-06-15",
            "event_type": "groundbreaking",
            "description": "Crews broke ground.",
            "quote": "A ceremonial shovel event was attended by the governor of Wisconsin.",
        }
    )
    assert got.unconfirmed == "quote_unverified"
    assert got.quote is None


def test_an_event_offered_without_a_quote_is_kept_as_uncited():
    """The pre-0017 shape, now declared instead of silent."""
    got = _one_event(
        {
            "event_date": "2023-06-15",
            "event_type": "groundbreaking",
            "description": "Crews broke ground.",
        }
    )
    assert got.unconfirmed == "no_quote"
    assert got.quote is None


_ANNOUNCEMENT = (
    "Microsoft announced on Tuesday that it plans to build a 900 megawatt data center "
    "campus in Mount Pleasant, where construction will begin next year.\n"
)


@pytest.mark.parametrize("event_type", ["announced", "expanded", "permit_filed", "delayed"])
def test_an_announcement_is_not_a_forecast_for_saying_what_is_planned(event_type):
    """An announcement says "plans to build" — that is what announcing is. The tense
    check ran on every type and filed 46 of these as forecasts, 31 announcements
    among them, dropping each from its project's track."""
    (got,) = crawl._events(
        {
            "events": [
                {
                    "event_date": "2023-03-14",
                    "event_type": event_type,
                    "description": "Microsoft announced the campus.",
                    "quote": "Microsoft announced on Tuesday that it plans to build a 900 "
                    "megawatt data center campus in Mount Pleasant",
                }
            ]
        },
        _ANNOUNCEMENT,
        URL,
    )
    assert got.unconfirmed is None
    assert got.quote and "plans to build" in got.quote


def test_a_completion_milestone_in_the_same_words_is_still_a_forecast():
    (got,) = crawl._events(
        {
            "events": [
                {
                    "event_date": "2023-03-14",
                    "event_type": "groundbreaking",
                    "description": "Construction of the campus.",
                    "quote": "Microsoft announced on Tuesday that it plans to build a 900 "
                    "megawatt data center campus in Mount Pleasant",
                }
            ]
        },
        _ANNOUNCEMENT,
        URL,
    )
    assert got.unconfirmed == "forecast"
    assert got.quote is None


def test_the_dropped_note_lists_only_what_was_really_dropped(prompt):
    """Identity fields are restored after the gate, so they are not "dropped".

    Observed on a live run: the note claimed `name` and `state` had been discarded
    when both were present on the row. A false statement in the one place an
    operator looks to judge data quality is worse than no statement.
    """
    record = build("llm_response_ungrounded.json", prompt=prompt)[0]
    flagged = [n for n in record.notes if "unconfirmed" in n]
    assert flagged, "something was ungrounded, so there must be a note"

    # Parse the field list rather than substring-matching the sentence: the prose
    # around it contains English words ("states", "notes") that collide with field
    # names and made this assertion fire on its own explanatory text.
    listed = re.search(r"unconfirmed \(待确认\): (.+?) —", flagged[0])
    assert listed, f"cannot parse the unconfirmed list from {flagged[0]!r}"
    reported = {f.strip() for f in listed.group(1).split(",")}

    source = record.sources[0]
    for identity in ("name", "company", "city", "state"):
        if source.claims.get(identity) is not None:
            assert identity not in reported, f"{identity} is on the row but reported unconfirmed"
    assert "notes" not in reported, "the summary is recorded separately"
    assert reported == set(source.unconfirmed), "the note and the flag must agree"


def test_ungrounded_values_are_kept_as_unconfirmed_never_as_fact(prompt):
    """The PRD's 待确认 tier: mark it, do not guess, and do not delete it either.

    Destroying these was throwing away real information to avoid the risk of
    storing a bad value — 194 of them across 92 of 124 projects. What must never
    happen is one being mistaken for a fact, so each is excluded from
    `confirmed_claims`, which is the set `source.fields`, `confidence` and the
    9-of-12 count all read.
    """
    record = build("llm_response_ungrounded.json", prompt=prompt)[0]
    source = record.sources[0]

    for field in ("mw_planned", "investment_usd", "expected_online"):
        assert field in source.claims, f"{field} must survive as a candidate"
        assert field in source.unconfirmed, f"{field} must be flagged 待确认"
        assert field not in source.confirmed_claims(), f"{field} must not count as a fact"

    assert any("unconfirmed" in n for n in record.notes), "the operator must be told"


def test_quotes_are_recorded_only_for_values_the_gate_confirmed(prompt):
    """`source.quotes` must never vouch for a 待确认 value.

    The gate collects a quote for every *labelled* evidence entry, including ones
    whose value it then discards, and `claims` additionally carries identity fields
    restored from the ungated values. Pairing either with a sentence would dress an
    unconfirmed value as a quoted fact — which is the one thing the tier exists to
    stop.
    """
    source = build("llm_response_ungrounded.json", prompt=prompt)[0].sources[0]
    assert set(source.quotes) <= set(source.confirmed_claims()), (
        "a quote was recorded for a field no verbatim sentence confirmed"
    )
    assert not (set(source.quotes) & set(source.unconfirmed))


def test_quotes_pair_each_confirmed_value_with_its_own_sentence(prompt):
    source = build("llm_response_microsoft_wi.json", prompt=prompt)[0].sources[0]
    assert source.quotes, "a grounded extraction must record its sentences"
    assert set(source.quotes) <= set(source.confirmed_claims())
    if "mw_planned" in source.quotes:
        assert "900" in source.quotes["mw_planned"]


def test_a_supported_risk_is_extracted(prompt):
    record = build("llm_response_microsoft_wi.json", prompt=prompt)[0]
    assert len(record.risks) == 1
    risk = record.risks[0]
    assert risk.category == "transmission"
    assert risk.severity == "material"
    assert risk.summary.startswith("Two 345-kilovolt upgrades")
    assert risk.first_seen == dt.date(2026, 2, 1)
    assert risk.source_url == URL


def test_a_risk_summary_may_be_a_paraphrase(prompt):
    """The point of the summary/quote split.

    "Two 345-kilovolt upgrades must finish before the campus can draw full load"
    shares almost no substring with the sentence evidencing it, and requiring that
    it did is what took the old free-text `blocker` field's coverage to zero.
    """
    risk = build("llm_response_microsoft_wi.json", prompt=prompt)[0].risks[0]
    assert crawl._normalize_for_match(risk.summary) not in crawl._normalize_for_match(article())
    assert crawl._normalize_for_match(risk.quote) in crawl._normalize_for_match(article())


def _risk(record, category):
    return next((r for r in record.risks if r.category == category), None)


def test_a_risk_without_a_quote_is_kept_as_unconfirmed_not_deleted(prompt):
    """The one place in the ingest path that still destroyed extracted information.

    Every *field* in this position is kept and flagged 待确认 (migration 0006).
    A risk was deleted, which fell hardest on the field the database is worst at:
    no press release names its own blocker, so an adversarial second source is
    the only thing that ever records one.
    """
    risk = _risk(build("llm_response_ungrounded.json", prompt=prompt)[0], "community_opposition")
    assert risk is not None
    assert risk.unconfirmed == "no_quote"
    assert risk.quote is None
    assert risk.summary


def test_a_risk_whose_quote_is_not_in_the_article_keeps_the_risk_and_drops_the_quote(prompt):
    """The anti-fabrication guarantee is unchanged; only the remedy is.

    The model wrote a sentence nobody published, so that sentence is not stored —
    but the obstacle it was reaching for is not evidence *against* an obstacle,
    and deleting it threw away the category and the severity too.
    """
    risk = _risk(build("llm_response_ungrounded.json", prompt=prompt)[0], "water")
    assert risk is not None
    assert risk.unconfirmed == "quote_unverified"
    assert risk.quote is None, "a fabricated sentence is never stored"


def test_a_risk_quote_the_model_edited_is_recovered_too():
    """Risks lose evidence to reference resolution exactly like fields do.

    They feed the blocker column and the risk aggregation, so dropping them on a
    substring mismatch costs the same kind of real information.
    """
    text = (
        "The principal obstacle is transmission: American Transmission Company must\n"
        "complete two 345-kilovolt upgrades before the campus can draw its full load.\n"
    )
    kept, _ = crawl._risks(
        {
            "risks": [
                {
                    "category": "transmission",
                    "severity": "material",
                    "summary": "Two upgrades must finish first.",
                    # "the campus" resolved to the site's name.
                    "quote": (
                        "The principal obstacle is transmission: American Transmission "
                        "Company must complete two 345-kilovolt upgrades before Fairwater "
                        "can draw its full load."
                    ),
                }
            ]
        },
        text,
        URL,
    )
    assert len(kept) == 1
    assert "before the campus can draw" in kept[0].quote
    assert crawl._normalize_for_match(kept[0].quote) in crawl._normalize_for_match(text)


def test_recovery_does_not_let_a_mislabelled_risk_through():
    """The category check runs against the recovered text, not the model's edit.

    That is strictly harder to satisfy: the model could otherwise smuggle the
    category's keyword into its own paraphrase of a real sentence and have the
    label accepted on the strength of a word the article never used.
    """
    text = "Microsoft will operate the campus itself and has not announced any tenants.\n"
    kept, notes = crawl._risks(
        {
            "risks": [
                {
                    "category": "financing",
                    "severity": "material",
                    "summary": "Funding looks shaky.",
                    "quote": (
                        "Microsoft will operate the campus itself and has not announced "
                        "any tenants, leaving the financing unresolved."
                    ),
                }
            ]
        },
        text,
        URL,
    )
    assert len(kept) == 1
    assert kept[0].unconfirmed == "quote_off_target"
    assert kept[0].quote is None, "the model's keyword must not be credited as evidence"
    assert notes


def test_a_real_quote_under_the_wrong_category_does_not_evidence_it(prompt):
    """The check that `_SUMMARY_FIELDS` could not make.

    "Microsoft will operate the campus itself" is a genuine sentence from the
    article, so trusting the model's label would let it evidence a financing
    collapse. `_RISK_EVIDENCE` requires the quote to actually concern the category
    it is filed under — and failing that now unpairs the quote from the risk
    rather than deleting both, because a mislabelled quote is a correction to
    make, not a source to go and find.
    """
    risk = _risk(build("llm_response_ungrounded.json", prompt=prompt)[0], "financing")
    assert risk is not None
    assert risk.unconfirmed == "quote_off_target"
    assert risk.quote is None


# --- the category check reads words, in the sentence they were written in ------
#
# On 2026-10-19 the nightly obstacle check confirmed 2 of 26: twenty times the model
# found the sentence and this check refused it. It compared raw substrings, so
# "approval" was not in "approved" and "power constraint" was not in "the binding
# constraint is firm power" — while "sue" was in "issue" and "epa" in "ratepayers",
# which is how unrelated sentences had passed as confirmed obstacles.


@pytest.mark.parametrize(
    ("category", "sentence"),
    [
        ("permitting", "The October application has been filed, not approved."),
        ("permitting", "The county board voted 5-0 to deny the rezoning."),
        ("permitting", "But local officials rejected that application earlier this year."),
        ("permitting", "It ran 27 unpermitted methane gas turbines."),
        (
            "grid_capacity",
            "For this campus, the binding constraint is firm power on a schedule the grid "
            "alone could not meet.",
        ),
        ("grid_capacity", "It would be a further strain on the state's electrical grid."),
        ("community_opposition", "She is part of a fast-growing group opposing the data centers."),
        ("community_opposition", "A landowners' group is suing the county."),
        ("equipment_supply", "NiSource is competing for scarce grid equipment and labor."),
        ("water", "Facilities relying on evaporative cooling are not permitted here."),
        ("environmental", "The gas plant has drawn a federal Clean Air Act suit."),
        ("financing", "Conversion may not be achieved on financially advantageous terms."),
    ],
)
def test_any_form_of_a_category_word_states_the_category(category, sentence):
    assert crawl._risk_quote_supports(category, sentence)


# On 2026-10-20 the check still confirmed 5 of 40: in 31 the model found the sentence
# and the table refused it, because the press says it in plain words the table did not
# hold. Each of these is that night's sentence, cut down.


@pytest.mark.parametrize(
    ("category", "sentence"),
    [
        (
            "transmission",
            "The partners capped Abilene because grid connection delays ran past a year.",
        ),
        (
            "grid_capacity",
            "Regulators voted to stop data centers from connecting to the electric grid.",
        ),
        (
            "grid_capacity",
            "The harder part is finding powered capacity that can be ready for service.",
        ),
        ("grid_capacity", "It bypasses traditional utility upgrade timelines."),
        ("grid_capacity", "One data center can require as much as the co-op's peak winter demand."),
        ("grid_capacity", "ERCOT provisionally classified its request for the remaining 466 MW."),
        ("transmission", "The site was delayed to 2029 due to a lack of gas pipeline."),
        (
            "permitting",
            "The developer challenged the county's application of the administrative pause.",
        ),
        ("permitting", "The Orangetown Planning Board issued a positive declaration."),
        ("permitting", "The Federal Energy Regulatory Commission was urged to require a pledge."),
        ("permitting", "The Department issued a Notice of Violation for excess dust."),
        (
            "permitting",
            "The Henderson County Commissioners passed a resolution putting projects on hold.",
        ),
        ("permitting", "Otherwise the annexation agreement will be null and void."),
        ("permitting", "The city is not in compliance with the DNR shoreline standard."),
        ("environmental", "Muddy water escaped from the construction site into five homes."),
        ("environmental", "SELC and Earthjustice are challenging xAI in a new lawsuit."),
        ("offtake", "That development is contingent on finding companies to occupy the buildings."),
        ("offtake", "A shift in contract terms from a single counterparty could affect revenue."),
        ("offtake", "If Meta left before its 20-year power contract ends, ratepayers would pay."),
        (
            "community_opposition",
            "Opponents put a measure on the local ballot to bar data centers.",
        ),
    ],
)
def test_the_plain_words_the_press_uses_state_the_category(category, sentence):
    assert crawl._risk_quote_supports(category, sentence)


@pytest.mark.parametrize(
    ("category", "sentence"),
    [
        # That night's sentences that do not say the obstacle: still refused.
        ("transmission", "In any case, Abilene needs both to turn on the GPUs."),
        ("transmission", "That's being put on hold because of the Dominion situation."),
        ("water", "It abruptly stopped construction in mid-April, ahead of the IPO."),
        # Each word the widening added, where it would have read too much alone.
        ("permitting", "Construction, utility work or commissioning is not yet complete."),
        ("permitting", "Crusoe halted development of the campus, citing a customer request."),
        ("permitting", "Opponents cite concerns over environmental impacts."),
        ("offtake", "A moratorium on zoning permits and certificates of occupancy."),
        ("offtake", "Students and faculty occupy the adjacent campus."),
        (
            "community_opposition",
            "The bill passed in June and is awaiting the governor's signature.",
        ),
        ("transmission", "The company has a development pipeline of 2 GW."),
    ],
)
def test_a_new_word_is_not_read_where_it_means_something_else(category, sentence):
    assert not crawl._risk_quote_supports(category, sentence)


@pytest.mark.parametrize(
    ("category", "sentence"),
    [
        # A table word buried inside another word. Every one of these passed before.
        ("community_opposition", "Monroeville has another issue, too: a second property."),
        ("community_opposition", "said Marcy Kauffman, president of the town council."),
        ("community_opposition", "The market is in a new phase of growth and competition."),
        ("community_opposition", "The plant sits on the opposite bank of the river."),
        ("environmental", "There are insufficient protections for the local ratepayers."),
        ("environmental", "A separate analysis was prepared for the hearing."),
        ("offtake", "Meta allowed its name to be released after the vote."),
        ("offtake", "The site covers at least 40 acres."),
        ("financing", "Microsoft told Mayor Sloan Spalding it was evaluating sites."),
        # A generic verb is not the category's wording on its own.
        ("permitting", "Today, Judge Moore denied the City's Motion for summary judgment."),
        ("financing", "Residents raised concerns about noise at the hearing."),
    ],
)
def test_a_word_that_merely_contains_a_category_word_is_not_evidence(category, sentence):
    assert not crawl._risk_quote_supports(category, sentence)


def test_the_category_check_reads_the_sentence_the_clause_was_copied_from():
    """#1483: the model copied the clause, and the word that names the obstacle sat
    in the same sentence. The sentence is what is judged, and what is stored."""
    text = (
        "Utah's tracking system lists a protest letter.\n"
        "The water-rights change application has only been filed, not approved by the "
        "state engineer.\nNo protest period has been advertised yet.\n"
    )
    kept, _ = crawl._risks(
        {
            "risks": [
                {
                    "category": "permitting",
                    "severity": "watch",
                    "summary": "The application is not yet approved.",
                    "quote": "has only been filed, not approved",
                }
            ]
        },
        text,
        URL,
    )
    assert kept[0].unconfirmed is None
    assert kept[0].quote == (
        "The water-rights change application has only been filed, not approved by the "
        "state engineer."
    )


def test_the_sentence_read_is_the_quote_s_own_not_its_neighbour_s():
    """Widening stops at the sentence the quote is in. A real sentence about
    something else stays refused even though the next one would have passed."""
    text = (
        "The developer said it remains confident in the schedule. Residents plan to sue "
        "over the noise.\n"
    )
    kept, _ = crawl._risks(
        {
            "risks": [
                {
                    "category": "community_opposition",
                    "severity": "watch",
                    "summary": "Residents object.",
                    "quote": "The developer said it remains confident in the schedule.",
                }
            ]
        },
        text,
        URL,
    )
    assert kept[0].unconfirmed == "quote_off_target"


def test_a_quote_that_ends_a_sentence_is_not_given_the_next_one():
    text = (
        "Intro here. The county approved the rezoning for the campus. Residents plan to "
        "sue over the noise. The end."
    )
    run = crawl._verbatim_run("The county approved the rezoning for the campus.", text)
    assert run.text == "The county approved the rezoning for the campus."


def test_widening_a_quote_stops_at_a_paragraph_break():
    """A directory's status line has no full stop; widening used to run on into the
    paragraph below it and find one there."""
    text = "Canceled · first reported Oct 7, 2026\n\nCapacity Not disclosed. The source is on file."
    run = crawl._verbatim_run("first reported Oct 7, 2026", text)
    assert run.text == "first reported Oct 7, 2026"


def test_unconfirmed_risks_are_disclosed(prompt):
    record = build("llm_response_ungrounded.json", prompt=prompt)[0]
    assert any("risk(s) kept as 待确认" in n for n in record.notes)


def test_an_unconfirmed_risk_does_not_launder_itself_into_the_blocker_field(prompt):
    """`blocker` is one of the twelve tracked fields.

    It is derived from the risk rows, so an obstacle the gate refused would
    otherwise arrive in `source.fields` reading as cited — counted by confidence
    and by the 9-of-12 measure. It may still *fill* the column, since a 待确认
    value is better than nothing; it may not be called confirmed.
    """
    record = build("llm_response_ungrounded.json", prompt=prompt)[0]
    source = record.sources[0]
    assert all(r.unconfirmed for r in record.risks), "fixture premise"
    assert source.claims.get("blocker")
    assert "blocker" in source.unconfirmed


def test_an_article_reporting_no_obstacle_yields_no_risk(prompt):
    """The common and correct case. Most projects have no blocker, and inventing
    one is worse than recording none — see tracker/gaps.py."""
    record = build("llm_response_two_projects.json", prompt=prompt)[0]
    assert record.risks == []


def test_a_risk_supports_the_derived_blocker_in_source_fields(prompt):
    """`blocker` is derived from `risk` rows, but it must still be traceable to a
    citation, or `test_every_field_is_cited` would have nothing to find."""
    record = build("llm_response_microsoft_wi.json", prompt=prompt)[0]
    assert record.sources[0].claims["blocker"] == record.risks[0].summary


def test_an_unknown_risk_category_is_dropped(prompt):
    """A category outside the vocabulary cannot be aggregated, and aggregation is
    the reason the table exists."""
    risks, _ = crawl._risks(
        {"risks": [{"category": "traffic", "severity": "watch", "summary": "s", "quote": "x"}]},
        article(),
        URL,
    )
    assert risks == []


def test_the_extractor_may_not_assert_unclassified(prompt):
    """`unclassified` exists for a human assertion, not for a model that could not
    decide — an unclassified row is invisible to every rollup."""
    risks, _ = crawl._risks(
        {
            "risks": [
                {
                    "category": "unclassified",
                    "severity": "watch",
                    "summary": "s",
                    "quote": "The principal obstacle is transmission",
                }
            ]
        },
        article(),
        URL,
    )
    assert risks == []


def test_an_unrecognized_severity_falls_back_to_watch(prompt):
    """Conservative direction: the obstacle is real and evidenced, only its stated
    effect is unclear, and overstating that turns a mention into a blocker."""
    risks, _ = crawl._risks(
        {
            "risks": [
                {
                    "category": "transmission",
                    "severity": "catastrophic",
                    "summary": "s",
                    "quote": "The principal obstacle is transmission: American Transmission Company must",
                }
            ]
        },
        article(),
        URL,
    )
    assert [r.severity for r in risks] == ["watch"]


def test_two_risks_of_one_category_and_date_collapse(prompt):
    """The stored UNIQUE is (project, category, first_seen), so keeping both would
    fail on insert. Same accepted cost `event` already documents."""
    entry = {
        "category": "transmission",
        "severity": "watch",
        "summary": "s",
        "quote": "The principal obstacle is transmission",
        "first_seen": "2026-02-01",
    }
    risks, _ = crawl._risks({"risks": [entry, dict(entry, summary="other")]}, article(), URL)
    assert len(risks) == 1


def test_risks_per_project_are_capped(prompt, monkeypatch):
    monkeypatch.setattr(crawl, "MAX_RISKS_PER_PROJECT", 2)
    quote = "The principal obstacle is transmission"
    entries = [
        {"category": c, "severity": "watch", "summary": "s", "quote": quote}
        for c in ("transmission", "grid_capacity", "permitting")
    ]
    # All three categories list "interconnection"/"transmission"-adjacent wording,
    # so the cap rather than the gate is what limits this.
    risks, _ = crawl._risks({"risks": entries}, article(), URL)
    assert len(risks) <= 2


def test_two_projects_in_one_article_become_two_records(prompt):
    records = build("llm_response_two_projects.json", prompt=prompt)
    assert len(records) == 2
    assert {r.project["city"] for r in records} == {"Mount Pleasant", "Madison"}
    # The same URL legitimately cites both.
    assert {r.sources[0].url for r in records} == {URL}


def test_a_project_without_identity_is_dropped(prompt):
    """A passing mention with no company or locality is not a project."""
    payload = {"projects": [{"name": "Something", "mw_planned": 100, "evidence": []}]}
    assert (
        crawl.build_records(
            fetched(), payload, prompt=prompt, reply=LLMReply("", "stop", 1, 1, "m")
        )
        == []
    )


def test_a_project_dropped_for_its_identity_is_counted_in_the_run(session, prompt):
    """Logged one by one and never counted: 73 on the night of 2026-10-19, most of
    them campuses abroad, which the morning report could not show."""
    from tracker.ingest.crawl import parse_json_object

    payload = parse_json_object(canned("llm_response_microsoft_wi.json"))
    payload["projects"].append(
        {"name": "Odense data center", "company": "Microsoft", "city": "Odense", "evidence": []}
    )
    report = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched()}),
        extractor=FakeLLM([json.dumps(payload)]),
        run_id="placeless",
    )
    assert report.written == 1 and report.incomplete == 1
    assert ("dropped: no company, state or place", 1) in report.as_rows()
    quiet = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched()}),
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="placed",
        force=True,
    )
    assert quiet.incomplete == 0
    assert not any(label.startswith("dropped") for label, _ in quiet.as_rows())


def test_too_many_projects_are_capped(prompt, caplog):
    payload = {
        "projects": [
            {
                "name": f"Site {i}",
                "company": "Microsoft",
                "city": "Mount Pleasant",
                "state": "WI",
                "evidence": [
                    {"field": "company", "quote": "Microsoft will operate the campus itself"},
                    {
                        "field": "city",
                        "quote": "a data\ncenter campus in Mount Pleasant, Wisconsin",
                    },
                    {"field": "state", "quote": "MOUNT PLEASANT, Wis."},
                ],
            }
            for i in range(12)
        ]
    }
    records = crawl.build_records(
        fetched(), payload, prompt=prompt, reply=LLMReply("", "stop", 1, 1, "m")
    )
    assert len(records) == crawl.MAX_PROJECTS_PER_ARTICLE
    assert "kept the first" in caplog.text, "silent truncation would read as full coverage"


def test_payload_without_a_projects_list_raises(prompt):
    with pytest.raises(LLMJsonError):
        crawl.build_records(
            fetched(), {"result": "ok"}, prompt=prompt, reply=LLMReply("", "stop", 1, 1, "m")
        )


# --- Input budget -----------------------------------------------------------


def test_truncate_keeps_head_and_tail():
    text = "A" * 1000 + "B" * 1000 + "C" * 1000
    out = crawl.truncate(text, 600)
    assert len(out) <= 600 + len(crawl.TRUNCATION_MARKER)
    assert out.startswith("A")
    assert out.endswith("C"), "the tail carries timelines and objections"
    assert crawl.TRUNCATION_MARKER in out


def test_truncate_leaves_short_text_alone():
    assert crawl.truncate("short", 100) == "short"


def test_oversized_article_is_truncated_before_the_llm_sees_it(prompt, session):
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    huge = fetched(markdown=article() + ("filler " * 20_000))
    crawl.extract_one(huge, prompt=prompt, extractor=llm)
    _, user = llm.seen[0]
    settings = crawl.get_settings()
    assert len(user) <= settings.max_input_chars + len(prompt.user_template) + 500
    assert crawl.TRUNCATION_MARKER in user


# --- extract_one ------------------------------------------------------------


def test_extract_one_sends_the_prompt_file_verbatim(prompt):
    """The prompt file must be what actually ships, or versioning is a fiction."""
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    crawl.extract_one(fetched(), prompt=prompt, extractor=llm)
    system, user = llm.seen[0]
    assert system == prompt.system
    assert URL in user
    assert "Return the JSON object now." in user


def test_extract_one_retries_once_then_gives_up(prompt):
    llm = FakeLLM(["not json at all", "still not json", "third"])
    outcome = crawl.extract_one(fetched(), prompt=prompt, extractor=llm)
    assert outcome.status == "parse_error"
    # llm_max_attempts defaults to 2: one attempt plus one corrective retry.
    assert len(llm.seen) == 2, "cost per URL must be bounded"
    assert "JSON" in llm.seen[1][1], "the retry must tell the model what went wrong"


def test_extract_one_recovers_on_the_retry(prompt):
    llm = FakeLLM(["garbage", canned("llm_response_microsoft_wi.json")])
    outcome = crawl.extract_one(fetched(), prompt=prompt, extractor=llm)
    assert outcome.status == "ok"
    assert len(outcome.records) == 1


def test_truncated_reply_is_retried(prompt):
    llm = FakeLLM(['{"projects": [', '{"projects": ['], finish_reason="length")
    outcome = crawl.extract_one(fetched(), prompt=prompt, extractor=llm)
    assert outcome.status == "parse_error"
    assert "truncated" in (outcome.error or "")


class BudgetLLM(FakeLLM):
    """Records the reply budget each call asked for."""

    def __init__(self, replies, **kwargs):
        super().__init__(replies, **kwargs)
        self.budgets: list[int | None] = []

    def complete(self, *, system, user, max_tokens=None):
        self.budgets.append(max_tokens)
        return super().complete(system=system, user=user, max_tokens=max_tokens)


def test_a_starved_reply_is_retried_within_the_configured_ceiling(prompt):
    """The retry after a reply that ran out of room asked for double the ceiling —
    65,536 tokens at today's 32,768 — so one article could cost ~98,000 output tokens
    and fail anyway: the 9 URLs failing "reply truncated" on a copy of production
    failed that way on every one of their 66 tries. The ceiling is documented as a
    limit; the retry now stays under it once it is that large."""
    settings = get_settings()
    llm = BudgetLLM(['{"projects": [', '{"projects": ['], finish_reason="length")
    crawl.extract_one(fetched(), prompt=prompt, extractor=llm, settings=settings)
    assert llm.budgets[0] is None, "the first call takes the provider default ceiling"
    assert llm.budgets[1] is not None
    assert llm.budgets[1] <= max(settings.max_completion_tokens, crawl.MAX_STARVED_RETRY_TOKENS)


def test_a_small_ceiling_still_gets_room_to_answer_on_the_retry(prompt):
    """The doubling was measured to rescue a reply starved at 4,096; that case keeps it."""
    settings = get_settings().model_copy(update={"max_completion_tokens": 4096})
    llm = BudgetLLM(['{"projects": [', '{"projects": ['], finish_reason="length")
    crawl.extract_one(fetched(), prompt=prompt, extractor=llm, settings=settings)
    assert llm.budgets[1] == 8192


class ThinkingLLM(BudgetLLM):
    """A provider with a reasoning dial: records the effort each call was made at."""

    def __init__(self, replies, **kwargs):
        super().__init__(replies, **kwargs)
        self.effort = "high"
        self.efforts: list[str | None] = []

    def complete(self, *, system, user, max_tokens=None):
        self.efforts.append(self.effort)
        reply = super().complete(system=system, user=user, max_tokens=max_tokens)
        # Truncated only while it reasons, as a real starved reply is.
        if self.effort is None:
            return LLMReply(reply.text, "stop", 1200, 400, "fake-model")
        return reply


def test_a_starved_reply_is_retried_with_reasoning_off_not_a_bigger_budget(prompt):
    """With reasoning on, a model told "do not deliberate" deliberates anyway: 31
    calls hit the 32,768-token ceiling in four nights, most of them twice. The retry
    is the same model with reasoning switched off, at the ordinary ceiling."""
    llm = ThinkingLLM(['{"projects": [', canned("llm_response_microsoft_wi.json")])
    llm.finish_reason = "length"
    outcome = crawl.extract_one(fetched(), prompt=prompt, extractor=llm)

    assert outcome.status == "ok"
    assert llm.efforts == ["high", None]
    assert llm.budgets == [None, None], "no bigger budget: the reasoning was the problem"
    assert llm.effort == "high", "the caller's extractor is untouched"


#: A long multi-project reply stopping short of its end, as four did on 2026-10-19
#: with the provider reporting no truncation.
_CUT_OFF = (
    '{"projects": [{"name": "Project Bauxite", "company": "Rowan Digital Infrastructure", '
    '"customer": "Amazon Web Services", "city": "Adamstown", "county": "Frederick County", '
    '"state": "MD", "country": "US", "mw_planned": null, "investment_usd": nu'
)


@pytest.mark.parametrize(
    ("reply", "cut_off"),
    [
        (_CUT_OFF, True),
        ("```json\n" + _CUT_OFF, True),
        ("<think>Two campuses here.</think>\n" + _CUT_OFF, True),
        ('[{"name": "Project Bauxite", "state": "MD"', True),
        ("I could not find a data center in this article.", False),
        ("<think>The article names two campuses and", False),
    ],
)
def test_a_reply_that_began_its_json_and_stopped_is_called_cut_off(reply, cut_off):
    with pytest.raises(LLMJsonError) as caught:
        parse_json_object(reply)
    assert caught.value.cut_off is cut_off
    assert ("cut off" in str(caught.value)) is cut_off


def test_a_cut_off_answer_is_retried_as_a_different_request(prompt):
    """The provider said "stop", so the retry was the identical request with a line
    asking for valid JSON, and it was cut off again. A reply that began as JSON and
    did not parse now takes the starved-reply retry: reasoning off, told why."""
    llm = ThinkingLLM([_CUT_OFF, canned("llm_response_microsoft_wi.json")])
    llm.finish_reason = "stop"
    outcome = crawl.extract_one(fetched(), prompt=prompt, extractor=llm)

    assert outcome.status == "ok"
    assert llm.efforts == ["high", None], "the retry is not the identical request"
    assert "cut off" in llm.seen[1][1]
    assert "reasoning" not in llm.seen[1][1].split("ARTICLE:")[-1], "and is not told a false cause"


def test_a_cut_off_answer_without_reasoning_to_switch_off_gets_more_room(prompt):
    llm = BudgetLLM([_CUT_OFF, _CUT_OFF])
    outcome = crawl.extract_one(fetched(), prompt=prompt, extractor=llm)

    assert outcome.status == "parse_error"
    assert "cut off" in (outcome.error or "")
    assert llm.budgets[0] is None and llm.budgets[1] is not None


def test_an_answer_that_is_not_json_keeps_the_ordinary_retry(prompt):
    llm = ThinkingLLM(["Sorry, I cannot help with that.", canned("llm_response_microsoft_wi.json")])
    llm.finish_reason = "stop"
    crawl.extract_one(fetched(), prompt=prompt, extractor=llm)
    assert llm.efforts == ["high", "high"]
    assert "not a single valid JSON object" in llm.seen[1][1]


def test_an_article_read_for_one_project_asks_about_that_project_only(prompt):
    """Appended to the message, never written into the prompt file: the file's hash is
    the version stamp on every citation, and editing it would mark the corpus stale."""
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    crawl.extract_one(fetched(), prompt=prompt, extractor=llm, focus="Microsoft Fairwater")
    _, user = llm.seen[0]
    assert user.endswith(crawl.focus_note("Microsoft Fairwater"))
    assert "at most one project object" in user
    assert prompt.stamp == load_prompt("extract-v1").stamp


def test_provider_error_is_reported_not_raised(prompt):
    outcome = crawl.extract_one(fetched(), prompt=prompt, extractor=BoomLLM())
    assert outcome.status == "llm_error"
    assert "exploded" in outcome.error


def test_empty_projects_list_is_no_project_not_an_error(prompt):
    llm = FakeLLM(['{"projects": []}'])
    outcome = crawl.extract_one(fetched(), prompt=prompt, extractor=llm)
    assert outcome.status == "no_project"
    assert outcome.records == []


# --- Refusing a page that is not an article ---------------------------------

#: The Applied Digital campus-update card, as fetched. 598 characters, of which
#: the only sentence is a site-wide banner about a *different* campus — which is
#: precisely the project the model invented and then could not evidence.
TEASER = """\
Applied Digital

Applied Digital has signed a 210 MW lease at Delta Forge 2... Read More >>

INSIGHTS

COMPANY

INVESTORS

Contact

Contact

< Back

Video

POLARIS FORGE 1 CAMPUS UPDATE | MAY 2026

<< Return to Insights

Awards & Recognition

Company

About Leadership Careers Contact Applied Digital CARES

Solutions

Digital Infrastructure

AI Factories

Insights

Insights

Behind The Build

Investors

Connect

Subscribe to Applied Digital Email Updates

Thank you for subscribing!

Oops! Something went wrong while submitting the form.

© 2026 — Copyright

Terms & Conditions

Privacy Policy
"""

#: A real Meta 8-K excerpt: 590 characters, eight fewer than the teaser above.
#: Raw length cannot tell these two apart, which is why the floor is on prose.
SHORT_FILING = """\
Meta — SEC 8-K filed 2026-04-29

We continue to expect to deliver operating income this year that is above 2025 operating income.

We anticipate 2026 capital expenditures, including principal payments on finance leases, to be \
in the range of $125-145 billion, increased from our prior range of $115-135 billion. This \
reflects our expectations for higher component pricing this year and, to a lesser extent, \
additional data center costs to support future year capacity.

Absent any changes to our tax landscape, we expect our tax rate for the remaining quarters of \
2026 to be between 13-16%.
"""


def test_a_teaser_card_is_refused_before_it_costs_an_llm_call(prompt, caplog):
    """The largest single share of the reported symptom, and the cheapest fix.

    Every quote failing together on one page is what a nav-only body looks like:
    the model has a title and nothing to quote, so it invents a project and the
    gate correctly refuses all of it — after the call has been paid for, and
    after `build_records` has restored the identity fields and written the row.
    """
    caplog.set_level("WARNING")
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    outcome = crawl.extract_one(fetched(markdown=TEASER), prompt=prompt, extractor=llm)
    assert outcome.status == "thin_content"
    assert outcome.records == []
    assert llm.seen == [], "the whole point is that nothing was spent"
    assert "not an article" in caplog.text


def test_a_short_but_real_filing_is_not_refused(prompt):
    """The stated risk in refusing short pages, and the reason the floor is on prose.

    This 8-K excerpt is *shorter* than the teaser card above — 590 characters
    against 598 — so any raw-length floor that catches the card also destroys
    real filings. It scores 553 characters of prose against the card's 74.
    """
    assert len(SHORT_FILING) < len(TEASER)
    assert crawl.prose_length(SHORT_FILING) > crawl.MIN_PROSE_CHARS
    assert crawl.prose_length(TEASER) < crawl.MIN_PROSE_CHARS

    llm = FakeLLM(['{"projects": []}'])
    outcome = crawl.extract_one(fetched(markdown=SHORT_FILING), prompt=prompt, extractor=llm)
    assert outcome.status == "no_project"


def test_prose_is_measured_in_characters_so_chinese_is_not_scored_at_zero():
    """Why the line test counts characters and not words.

    Chinese is not whitespace-delimited, so a words-per-line measure scores
    every Chinese-language page at zero and refuses it as `thin_content` —
    recording a reason that is simply false about a 4,392-character article.
    This is the body of a real repost that the character measure keeps.

    It is still the stricter direction for Chinese, because the same meaning
    fits in fewer characters; see `MIN_PROSE_CHARS` for what that costs.
    """
    chinese = (
        "IT之家 3 月 9 日消息，Oracle 甲骨文北京时间今日在 X 平台表示，近期媒体关于"
        "“星际之门”首个站点 —— 得克萨斯州阿比林 (Abilene) 园区的报道存在虚假与不实内容。\n"
        "Oracle 澄清称，该企业正与 Crusoe 紧密协作，以创纪录的速度建设阿比林站点，"
        "两栋建筑已全面投入运营，园区其余部分也按计划推进；Oracle 还已完成额外 4.5GW 的"
        "租赁签约，以兑现对 OpenAI 的承诺。\n"
        "此外，Oracle 持续评估全球各地站点，通过与优秀合作伙伴及客户的紧密协作，"
        "满足对 OCI 云服务日益增长的需求。\n"
    )
    assert crawl.prose_length(chinese) > crawl.MIN_PROSE_CHARS

    # A whitespace-delimited sentence is one "word" long, which is what the
    # measure this replaced would have scored the whole page at.
    unbroken = (
        "两栋建筑已全面投入运营，园区其余部分也按计划推进，公司持续评估全球各地站点，"
        "通过与优秀合作伙伴及客户的紧密协作，满足对云服务日益增长的需求。"
    )
    assert len(unbroken.split()) == 1
    assert crawl.prose_length(unbroken) == len(unbroken)


def test_a_page_not_in_english_is_refused_before_it_costs_a_call(session, prompt):
    """A translated repost is read for its identity, and its identity is the part
    that comes back wrong: 68 of 70 stored citations from Chinese pages carried a
    "confirmed" city, "孟菲斯" for Memphis among them, and seven rows rested on
    nothing else. Terminal rather than retryable, because the language will not
    change on a second fetch."""
    from tracker.ingest import discover as disc

    repost = (
        "IT之家 3 月 9 日消息，Oracle 甲骨文北京时间今日在 X 平台表示，近期媒体关于"
        "“星际之门”首个站点 —— 得克萨斯州阿比林 (Abilene) 园区的报道存在虚假与不实内容。\n"
        "Oracle 澄清称，该企业正与 Crusoe 紧密协作，以创纪录的速度建设阿比林站点，"
        "两栋建筑已全面投入运营，园区其余部分也按计划推进；Oracle 还已完成额外 4.5GW 的"
        "租赁签约，以兑现对 OpenAI 的承诺。\n"
    )
    assert crawl.prose_length(repost) > crawl.MIN_PROSE_CHARS, "not refused as thin"

    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    report = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched(markdown=repost)}),
        extractor=llm,
        run_id="zh",
    )

    assert llm.seen == [], "nothing was spent"
    assert (report.not_english, report.written) == (1, 0)
    assert ("not in English", 1) in report.as_rows()
    assert session.scalar(select(IngestUrl)).status == "skipped"
    assert disc.failed(session) == []


def test_a_refused_page_is_retryable_not_settled(session, prompt):
    """A site that serves a teaser today may serve the article tomorrow.

    `no_project` would be wrong here and would bury it: that status means a model
    read the page and found nothing, and discovery never retries it. Nothing read
    this page at all.
    """
    from tracker.ingest import discover as disc

    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    report = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched(markdown=TEASER)}),
        extractor=llm,
        run_id="thin",
    )
    assert report.thin_content == 1
    assert report.written == 0

    row = session.scalar(select(IngestUrl))
    assert row.status == "thin_content"
    assert [r.url for r in disc.failed(session)] == [URL]


def test_token_usage_is_accounted(prompt):
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    outcome = crawl.extract_one(fetched(), prompt=prompt, extractor=llm)
    assert outcome.prompt_tokens == 1200
    assert outcome.completion_tokens == 400


# --- run() end to end -------------------------------------------------------


def test_run_persists_project_source_and_events(session):
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    report = crawl.run(
        session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, run_id="t1"
    )
    assert report.inserted == 1
    project = session.scalar(select(Project))
    assert project.name == "Fairwater"
    assert project.mw_planned == 900.0
    assert project.investment_usd == 3_300_000_000
    assert project.city == "Mount Pleasant"
    assert project.county == "Racine County"
    assert report.events == 3

    source = session.scalar(select(Source))
    assert source.url == URL
    assert source.source_type == "trade_press"
    assert set(json.loads(source.claims)) == set(source.fields.split(","))


def test_existing_only_reads_the_article_and_creates_nothing(session):
    """The guard a re-read needs.

    Re-reading coverage the database already cites also yields whatever else those
    articles name — "Project Everest", a parish's generating units — and a repair
    pass that quietly adds campuses is an ingest with no worklist and no review.
    The refusal is counted, so a genuinely new campus can be added deliberately.
    """
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    report = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched()}),
        extractor=llm,
        existing_only=True,
        run_id="guard",
    )
    assert report.refused_new == 1
    assert report.written == 0
    assert session.scalar(select(Project)) is None
    # And nothing half-written: a citation for a project that does not exist would
    # be orphaned evidence.
    assert session.scalar(select(Source)) is None


def test_existing_only_still_deepens_a_project_that_exists(session):
    """Refusing to create is not refusing to work."""
    llm = FakeLLM(
        [canned("llm_response_microsoft_wi.json"), canned("llm_response_microsoft_wi.json")]
    )
    crawl.run(session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, run_id="a")
    report = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched()}),
        extractor=llm,
        existing_only=True,
        force=True,
        run_id="b",
    )
    assert report.refused_new == 0
    # `unchanged` rather than `updated`: the same article read twice recomputes the
    # same values, which is the idempotence the whole write path is built on.
    assert report.unchanged == 1
    assert session.scalar(select(Project)).name == "Fairwater"


def test_run_needs_no_api_key(session):
    """A fresh clone with no key must still run the suite."""
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    report = crawl.run(
        session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, run_id="t"
    )
    assert report.inserted == 1


def test_a_single_article_reaches_confidence_two(session):
    """One trade-press citation is solid but uncorroborated."""
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    crawl.run(session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, run_id="t")
    assert session.scalar(select(Project)).confidence == 2


def test_fetch_failure_costs_no_llm_call(session):
    """Never pay for a page we could not read."""
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    bad = FetchResult(URL, False, error="HTTP 403", status=403, fetched_at=NOW)
    report = crawl.run(session, [URL], fetcher=FakeFetcher({URL: bad}), extractor=llm, run_id="t")
    assert report.fetch_error == 1
    assert llm.seen == [], "no LLM call for a failed fetch"
    assert session.scalar(select(Project)) is None

    row = session.scalar(select(IngestUrl))
    assert row.status == "fetch_error"
    assert row.http_status == 403


def test_fetch_error_is_recorded_in_ingest_url_not_as_a_source(session):
    """The PRD asks to "mark the source fetch_error", which the schema cannot do:
    source_type has no such member and a source row requires a project_id."""
    llm = FakeLLM([])
    bad = FetchResult(URL, False, error="timeout", fetched_at=NOW)
    crawl.run(session, [URL], fetcher=FakeFetcher({URL: bad}), extractor=llm, run_id="t")
    assert session.scalar(select(Source)) is None
    assert session.scalar(select(IngestUrl)).status == "fetch_error"


# --- the bookkeeping a re-read leaves behind ---------------------------------------


def _read_ok_then(session, second: FetchResult, *, llm=None):
    """Read URL once successfully, then again with `second` as the fetch."""
    crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched()}),
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="good",
    )
    good = session.scalar(select(IngestUrl))
    before = (good.content_sha1, good.last_tried_at)
    crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: second}),
        extractor=llm or FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="again",
        force=True,
    )
    return session.scalar(select(IngestUrl)), before


def test_a_failed_re_read_does_not_demote_a_url_that_was_read(session):
    """The citation from the good read still stands, so the URL is not "unread".

    Demoting it put 35 cited URLs on a copy of production into the retry pool,
    where `sync --retry-failed` and enrich's retry harvester spent a try on each of
    them every run."""
    from tracker.ingest import discover

    row, (sha, _) = _read_ok_then(
        session, FetchResult(URL, False, error="HTTP 403", status=403, fetched_at=NOW)
    )
    assert row.status == "ok"
    assert row.content_sha1 == sha, "the last good read's hash is what change detection needs"
    assert row.error == "HTTP 403", "the failure is still on record"
    assert row.failures == 1
    assert row.run_id == "again"
    assert discover.failed(session) == []


def test_a_model_failure_on_a_re_read_does_not_demote_it_either(session):
    row, _ = _read_ok_then(session, fetched(), llm=BoomLLM())
    assert row.status == "ok"
    assert row.failures == 1


def test_a_success_ends_the_streak(session):
    row, _ = _read_ok_then(session, fetched())
    assert row.status == "ok"
    assert row.failures == 0
    assert row.error is None


def _fail_with(session, *results: FetchResult) -> IngestUrl:
    for index, result in enumerate(results):
        crawl.run(
            session,
            [URL],
            fetcher=FakeFetcher({URL: result}),
            extractor=FakeLLM([]),
            run_id=f"t{index}",
            force=True,
        )
    return session.scalar(select(IngestUrl))


def test_the_same_failure_again_is_a_streak(session):
    row = _fail_with(
        session,
        FetchResult(URL, False, error="HTTP 429", status=429, fetched_at=NOW),
        FetchResult(URL, False, error="HTTP 429", status=429, fetched_at=NOW),
    )
    assert (row.status, row.failures) == ("fetch_error", 2)


def test_a_different_failure_starts_a_new_streak(session):
    row = _fail_with(
        session,
        FetchResult(URL, False, error="HTTP 429", status=429, fetched_at=NOW),
        FetchResult(URL, False, error="HTTP 429", status=429, fetched_at=NOW),
        FetchResult(URL, False, error="HTTP 500", status=500, fetched_at=NOW),
    )
    assert row.failures == 1


def test_a_failure_whose_wording_varies_is_still_the_same_failure(session):
    """Thin-page and parse errors carry counts and a slice of the reply; those vary
    between tries of the very same failure and must not reset the streak."""
    from tracker.ingest.crawl import failure_reason

    assert failure_reason("thin_content", None, "0 characters of prose in 8 of page") == (
        failure_reason("thin_content", None, "12 characters of prose in 31 of page")
    )
    assert failure_reason(
        "parse_error", None, "model did not return a JSON object; reply began: '<think>\\nThe user'"
    ) == failure_reason(
        "parse_error", None, "model did not return a JSON object; reply began: '<think>\\nLet me'"
    )
    assert failure_reason("fetch_error", 403, "HTTP 403") != failure_reason(
        "fetch_error", 404, "HTTP 404"
    )


# --- what the refresh phase picks ------------------------------------------------
#
# Measured on a copy of production: the fifteen URLs sync's refresh took every run
# were 11 llm_error, 3 fetch_error and 1 ok, tried 4 to 24 times each — because the
# order was the oldest *citation*, which only a successful write of every row citing
# the URL ever moves. The other 1,945 stale URLs were never reached. At the head
# sat the Census reference file behind 365 derived citations, fetched and put
# through extraction on every run.

DAY = dt.timedelta(days=1)


def _cited(session, url, *, fetched_days_ago, extractor="crawl:extract-v1@x:m:httpx", **kw):
    project = session.scalar(select(Project)) or _a_project(session)
    session.add(
        Source(
            project_id=project.id,
            url=url,
            source_type=kw.pop("source_type", "trade_press"),
            fetched_at=crawl.utcnow() - fetched_days_ago * DAY,
            extractor=extractor,
        )
    )
    session.flush()


def _a_project(session) -> Project:
    project = Project(
        name="Fairwater",
        company="Microsoft",
        city="Mount Pleasant",
        state="WI",
        dedup_key="microsoft|city:mount pleasant|WI",
        phase="construction",
    )
    session.add(project)
    session.flush()
    return project


def _tried(session, url, *, days_ago, status="ok", failures=0):
    session.add(
        IngestUrl(
            url=url,
            run_id="t",
            status=status,
            attempts=1,
            failures=failures,
            last_tried_at=crawl.utcnow() - days_ago * DAY,
        )
    )
    session.flush()


def test_refresh_never_picks_reference_data(session):
    _cited(
        session,
        "https://www2.census.gov/places.txt",
        fetched_days_ago=400,
        extractor="derived:census-place-2020",
    )
    _cited(session, "https://news.test/inferred", fetched_days_ago=400, extractor="inferred:v1")
    _cited(session, "https://news.test/article", fetched_days_ago=40)
    assert crawl.stale_sources(session, older_than_days=30) == ["https://news.test/article"]


def test_refresh_goes_by_when_a_url_was_last_tried(session):
    """A URL tried last week is not "not seen lately" however old its oldest row."""
    _cited(session, "https://news.test/old-row", fetched_days_ago=300)
    _tried(session, "https://news.test/old-row", days_ago=7)
    _cited(session, "https://news.test/newer-row", fetched_days_ago=60)
    _tried(session, "https://news.test/newer-row", days_ago=60)
    assert crawl.stale_sources(session, older_than_days=30) == ["https://news.test/newer-row"]


def test_refresh_takes_the_longest_untried_first(session):
    for url, days in (("https://a.test/1", 50), ("https://a.test/2", 90), ("https://a.test/3", 70)):
        _cited(session, url, fetched_days_ago=400)
        _tried(session, url, days_ago=days)
    _cited(session, "https://a.test/never-tried", fetched_days_ago=80)
    assert crawl.stale_sources(session, older_than_days=30) == [
        "https://a.test/2",
        "https://a.test/never-tried",
        "https://a.test/3",
        "https://a.test/1",
    ]


def test_a_url_that_keeps_failing_waits_longer_each_time(session):
    """Each failed re-read in a row doubles the wait, so a 403 the ladder cannot
    clear stops costing a try every run without ever being given up on."""
    _cited(session, "https://a.test/failing", fetched_days_ago=400)
    _tried(session, "https://a.test/failing", days_ago=100, failures=2)
    assert crawl.stale_sources(session, older_than_days=30) == [], "needs 30 x 2**2 days"

    session.query(IngestUrl).update({IngestUrl.last_tried_at: crawl.utcnow() - 130 * DAY})
    session.flush()
    assert crawl.stale_sources(session, older_than_days=30) == ["https://a.test/failing"]


def test_refresh_reads_what_it_can_before_a_closed_publishers_page(session, tmp_path):
    """The backoff above would retire such a page after a few runs, but each of
    those runs spends a slot on it — and the publishers closed on 2026-10-02
    include the most-cited one in the database."""
    from tracker.ingest import discover

    config = tmp_path / "feeds.toml"
    config.write_text(
        '[[feed]]\nname = "refused"\nurl = "https://refused.test/feed/"\n'
        'closed = "2026-10-02: Cloudflare challenge on every page"\n'
        '[filter]\ntopic = ["data cent"]\nsignal = ["campus"]\n',
        encoding="utf-8",
    )
    _cited(session, "https://refused.test/longest-untried", fetched_days_ago=400)
    _cited(session, "https://a.test/readable", fetched_days_ago=90)
    unreadable = discover.unreadable_test(None, path=config)

    assert crawl.stale_sources(session, older_than_days=30, limit=1) == [
        "https://refused.test/longest-untried"
    ]
    assert crawl.stale_sources(session, older_than_days=30, limit=1, unreadable=unreadable) == [
        "https://a.test/readable"
    ]


def test_refresh_leaves_an_iso_queue_row_alone(session):
    """A queue row's URL is the ISO's listing page. Reading it through the article
    extractor buys a model call on a table of generator requests."""
    _cited(
        session,
        "https://www.pjm.com/queue#AB1-001",
        fetched_days_ago=400,
        extractor="pjm:v1:sha256=x:row=2",
        source_type="iso_queue",
    )
    assert crawl.stale_sources(session, older_than_days=30) == []


# --- a refresh that finds nothing changed ----------------------------------------
#
# The page hash has been stored on `ingest_url.content_sha1` since 0001, "for change
# detection", and nothing ever compared it: an unchanged page was re-extracted at full
# model cost every time the refresh came round to it.


def _read_twice(session, second_markdown=None, *, skip_unchanged=True, stamp_override=None):
    first_llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    crawl.run(session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=first_llm)
    session.commit()
    if stamp_override:
        for source in session.scalars(select(Source)):
            source.extractor = stamp_override
        session.commit()
    # A day back, because `utcnow` has one-second resolution and both runs fit in one.
    first = session.scalar(select(IngestUrl))
    first.last_tried_at -= DAY
    session.commit()
    before = first.last_tried_at
    second_llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    report = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched(markdown=second_markdown)}),
        extractor=second_llm,
        force=True,
        skip_unchanged=skip_unchanged,
    )
    return report, second_llm, before


def test_an_unchanged_page_on_the_current_prompt_is_not_extracted_again(session):
    report, llm, before = _read_twice(session)
    assert llm.seen == [], "paid to re-extract a page that had not changed"
    assert report.skipped_unchanged == 1
    assert report.llm_calls == 0
    row = session.scalar(select(IngestUrl))
    assert row.status == "ok"
    assert row.last_tried_at > before, "the bookkeeping must still move, or it never rotates"


def test_a_changed_page_is_extracted(session):
    report, llm, _ = _read_twice(session, article() + "\n\nUpdate: the second phase is energized.")
    assert len(llm.seen) == 1
    assert report.skipped_unchanged == 0


def test_a_page_last_read_under_another_prompt_is_extracted(session):
    report, llm, _ = _read_twice(session, stamp_override="crawl:extract-v1@0ld:fake-model:httpx")
    assert len(llm.seen) == 1, "the point of a re-read under a new prompt is the new prompt"
    assert report.skipped_unchanged == 0


def test_without_the_flag_every_read_is_extracted(session):
    """`ingest crawl --force` on a URL means read it; only the refresh opts in."""
    _report, llm, _ = _read_twice(session, skip_unchanged=False)
    assert len(llm.seen) == 1


def test_rerunning_skips_urls_already_done(session):
    fetcher = FakeFetcher({URL: fetched()})
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    crawl.run(session, [URL], fetcher=fetcher, extractor=llm, run_id="t1")

    second = crawl.run(session, [URL], fetcher=fetcher, extractor=FakeLLM([]), run_id="t2")
    assert second.filtered == 1
    assert len(fetcher.calls) == 1, "a completed URL must not be re-fetched"


def test_force_reprocesses_a_completed_url(session):
    fetcher = FakeFetcher({URL: fetched()})
    crawl.run(
        session,
        [URL],
        fetcher=fetcher,
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="t1",
    )
    report = crawl.run(
        session,
        [URL],
        fetcher=fetcher,
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="t2",
        force=True,
    )
    assert report.filtered == 0
    assert report.unchanged == 1, "the same input must produce no change"
    assert len(fetcher.calls) == 2


def test_duplicate_urls_are_fetched_once(session):
    fetcher = FakeFetcher({URL: fetched()})
    crawl.run(
        session,
        [URL, URL, URL],
        fetcher=fetcher,
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="t",
    )
    assert len(fetcher.calls) == 1


def test_dry_run_writes_nothing(session):
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    report = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched()}),
        extractor=llm,
        run_id="t",
        dry_run=True,
    )
    assert report.inserted == 1
    assert session.scalar(select(Project)) is None


def test_cache_avoids_a_second_fetch(session, tmp_path: Path):
    """Prompt iteration is the inner loop and must never re-fetch."""
    cache = tmp_path / "cache"
    fetcher = FakeFetcher({URL: fetched()})
    crawl.run(
        session,
        [URL],
        fetcher=fetcher,
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="t1",
        cache_dir=cache,
    )
    assert len(fetcher.calls) == 1

    crawl.run(
        session,
        [URL],
        fetcher=fetcher,
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="t2",
        force=True,
        cache_dir=cache,
    )
    assert len(fetcher.calls) == 1, "the second run must come from cache"


def test_cached_only_refuses_to_fetch_a_cache_miss(session, tmp_path: Path):
    """`--stale-prompt` wants the SAME article read by a better prompt.

    Without this, a re-extraction run silently becomes a crawl: the URLs are chosen
    by prompt vintage, and on the live database three quarters of them have no
    cached text — so an operator asking to re-read 113 cached pages would have paid
    for 1,754 fetches. A cache miss is a URL to leave alone, and the count is
    reported so a run that skipped most of its worklist does not read as one that
    covered it.
    """
    cache = tmp_path / "cache"
    fetcher = FakeFetcher({URL: fetched()})
    report = crawl.run(
        session,
        [URL],
        fetcher=fetcher,
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="t1",
        cache_dir=cache,
        cached_only=True,
    )

    assert fetcher.calls == [], "nothing may be fetched"
    assert report.skipped_uncached == 1
    assert report.inserted == 0


def test_cached_only_still_reads_what_is_cached(session, tmp_path: Path):
    """The other half: the flag is a fetch ban, not a no-op."""
    cache = tmp_path / "cache"
    fetcher = FakeFetcher({URL: fetched()})
    crawl.run(
        session,
        [URL],
        fetcher=fetcher,
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="t1",
        cache_dir=cache,
    )
    assert len(fetcher.calls) == 1

    report = crawl.run(
        session,
        [URL],
        fetcher=fetcher,
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="t2",
        force=True,
        cache_dir=cache,
        cached_only=True,
    )
    assert len(fetcher.calls) == 1, "still no second fetch"
    assert report.skipped_uncached == 0
    assert report.read == 1


def test_conflicting_sources_keep_both_and_flag_it(session):
    """A queue row and an article disagreeing on capacity, end to end."""
    from tracker.ingest import pjm

    pjm.run(
        session,
        Path(__file__).parent / "fixtures" / "pjm_queue_sample.csv",
        iso="pjm",
        trust_gen_mw=True,
    )
    before = session.scalar(
        select(Project).where(Project.dedup_key == "microsoft|county:racine|WI")
    )
    assert before is not None and before.mw_planned == 600.0

    # Now an article about the same company/county asserting 900 MW.
    payload = json.loads(
        canned("llm_response_microsoft_wi.json").split("```json")[1].split("```")[0]
    )
    payload["projects"][0]["city"] = None
    payload["projects"][0]["county"] = "Racine County"
    llm = FakeLLM([json.dumps(payload)])
    crawl.run(session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, run_id="t")

    project = session.scalar(
        select(Project).where(Project.dedup_key == "microsoft|county:racine|WI")
    )
    assert len(project.sources) >= 2, "both claims must survive in their own source rows"
    assert project.mw_planned == 900.0, "trade_press (2) outweighs iso_queue (1)"
    assert "conflict mw_planned" in project.notes
    assert "33% spread" in project.notes


# --- URL list parsing -------------------------------------------------------


def test_read_urls_skips_comments_blanks_and_dedupes(tmp_path: Path):
    path = tmp_path / "urls.txt"
    path.write_text(
        "# a comment\n"
        "https://a.example/1\n"
        "\n"
        "   https://b.example/2   \n"
        "https://a.example/1\n"
        "not-a-url\n",
        encoding="utf-8",
    )
    assert crawl.read_urls(path) == ["https://a.example/1", "https://b.example/2"]


def test_read_urls_drops_tracking_parameters(tmp_path: Path):
    path = tmp_path / "urls.txt"
    path.write_text(
        "https://a.example/1?utm_source=newsletter\nhttps://a.example/1\n", encoding="utf-8"
    )
    assert crawl.read_urls(path) == ["https://a.example/1"]


# --- Fetch helpers ----------------------------------------------------------


def test_html_to_text_strips_markup_and_keeps_paragraphs():
    html = """
    <html><head><style>p{color:red}</style></head><body>
    <nav>Menu</nav>
    <article><h1>Headline</h1><p>First&nbsp;paragraph.</p><p>Second &amp; last.</p></article>
    <script>track()</script><footer>Legal</footer></body></html>
    """
    text = html_to_text(html)
    assert "Headline" in text
    assert "First paragraph." in text
    assert "Second & last." in text
    assert "track()" not in text
    assert "color:red" not in text


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (FetchResult("u", False, status=403, via="httpx"), True),
        (FetchResult("u", False, status=503, via="httpx"), True),
        (FetchResult("u", True, markdown="x" * 50, via="httpx"), True),
        (FetchResult("u", True, markdown="x" * 5000, via="httpx"), False),
        (FetchResult("u", False, status=404, via="httpx"), False),
        (FetchResult("u", False, status=429, via="httpx"), False),  # a rate limit
        (FetchResult("u", False, status=403, via="crawl4ai"), True),  # on to DeepSeek
        (FetchResult("u", False, status=403, via="deepseek-fetch"), False),
    ],
)
def test_should_escalate(result, expected):
    """A browser is worth trying for a block or a JS shell, not for a 404."""
    assert should_escalate(result) is expected


# --- Publication date -------------------------------------------------------
#
# Why this matters more than it looks: `upsert` breaks a merge tie on recency,
# and with no date that falls back to `fetched_at` — crawl order. Hyperion (#10)
# holds Meta's superseded $10B because two pages from the SAME publisher tied on
# authority and the stale one was crawled eighteen hours later.


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        # JSON-LD, the most common rung: 5 of 10 live Hyperion pages.
        (
            '<script type="application/ld+json">{"datePublished":"2026-07-13T11:29:37+00:00"}</script>',
            dt.datetime(2026, 7, 13, 11, 29, 37),
        ),
        # Capitalised variant real sites emit.
        ('{"DatePublished": "2026-07-13"}', dt.datetime(2026, 7, 13)),
        (
            '<meta property="article:published_time" content="2026-07-13T11:17:24Z">',
            dt.datetime(2026, 7, 13, 11, 17, 24),
        ),
        # Attribute order reversed — real pages do both, so both are matched.
        (
            '<meta content="2026-07-13T11:17:24Z" property="article:published_time">',
            dt.datetime(2026, 7, 13, 11, 17, 24),
        ),
        ('<time datetime="2024-12-04">Dec 4</time>', dt.datetime(2024, 12, 4)),
        # Timezone folded to naive UTC, matching every other column in the schema.
        ('{"datePublished":"2026-07-14T08:26:00+08:00"}', dt.datetime(2026, 7, 14, 0, 26)),
    ],
)
def test_published_date_reads_the_page_metadata(html, expected):
    from tracker.ingest.fetch import published_date

    assert published_date(html) == expected


@pytest.mark.parametrize(
    "html",
    [
        "",
        "<html><body><p>No date anywhere in this article.</p></body></html>",
        # A copyright year is not a publication date.
        '<time datetime="1998-01-01">1998</time>',
        # Scheduled content far in the future is a placeholder, not a date.
        '{"datePublished":"2099-01-01T00:00:00Z"}',
        # Unparseable.
        '<meta property="article:published_time" content="last Tuesday">',
    ],
)
def test_published_date_returns_none_rather_than_guessing(html):
    """The house rule: a fabricated timestamp inverts the tiebreak it feeds.

    `upsert._published_at` refuses to invent one for the same reason, so this
    must too — returning *something* here would be worse than returning nothing.
    """
    from tracker.ingest.fetch import published_date

    assert published_date(html) is None


def test_the_explicit_rungs_beat_the_url():
    """A dated URL is the fallback, not the answer, when the page states one."""
    from tracker.ingest.fetch import published_date

    html = '<meta property="article:published_time" content="2026-07-13T00:00:00Z">'
    got = published_date(html, "https://x.test/2020/01/02/slug")
    assert got == dt.datetime(2026, 7, 13)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.cnbc.com/2026/07/13/meta-louisiana", dt.datetime(2026, 7, 13)),
        ("https://www.wwno.org/economy/2026-07-14/meta-is-investing", dt.datetime(2026, 7, 14)),
        ("https://x.test/news/20260713-something", dt.datetime(2026, 7, 13)),
        # Not a date: an article id, a product number, an impossible day.
        ("https://x.test/article/1234567", None),
        ("https://x.test/2026/13/01/slug", None),
        ("https://x.test/2026/02/31/slug", None),
        ("https://x.test/", None),
    ],
)
def test_date_from_url(url, expected):
    """Free, offline, deterministic — 175 citations the HTML pass cannot reach."""
    from tracker.ingest.fetch import date_from_url

    assert date_from_url(url) == expected


def test_a_cache_hit_never_clears_a_date_already_recorded(session):
    """The regression this guard exists for.

    Cached bodies are text with the metadata already stripped, so they always
    report `published_at=None`. Without the None check in `record_url`, a
    re-extraction run over the cache would erase every date the original fetch
    found — turning the fix into a silent regression on the second run.
    """
    from tracker.ingest.fetch import FetchResult as FR

    crawl.record_url(
        session,
        "run-1",
        crawl.ExtractionOutcome(
            url="https://x.test/a", status="ok", published_at=dt.datetime(2026, 7, 13)
        ),
    )
    row = session.scalar(select(IngestUrl).where(IngestUrl.url == "https://x.test/a"))
    assert row.published_at == dt.datetime(2026, 7, 13)

    # Second pass, served from cache: no metadata, so no date.
    assert FR("https://x.test/a", True, markdown="text", via="cache").published_at is None
    crawl.record_url(
        session,
        "run-2",
        crawl.ExtractionOutcome(url="https://x.test/a", status="ok", published_at=None),
    )
    row = session.scalar(select(IngestUrl).where(IngestUrl.url == "https://x.test/a"))
    assert row.published_at == dt.datetime(2026, 7, 13), "a cache hit erased the date"


def test_a_later_reading_does_not_move_the_date(session):
    """Filled, never overwritten: a publisher's date does not change."""
    for run, when in (("run-1", dt.datetime(2026, 7, 13)), ("run-2", dt.datetime(2024, 1, 1))):
        crawl.record_url(
            session,
            run,
            crawl.ExtractionOutcome(url="https://x.test/b", status="ok", published_at=when),
        )
    row = session.scalar(select(IngestUrl).where(IngestUrl.url == "https://x.test/b"))
    assert row.published_at == dt.datetime(2026, 7, 13)


# --- escalation lifecycle ----------------------------------------------------


class _Answers:
    """A fetcher that answers each call from a list, and counts the calls."""

    def __init__(self, *results: FetchResult) -> None:
        self.results = list(results)
        self.calls = 0

    async def fetch(self, url: str) -> FetchResult:
        self.calls += 1
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


async def test_a_page_that_is_gone_is_one_attempt_not_three():
    """A 404 is not retried, and was still recorded as three attempts."""
    from tracker.ingest.fetch import fetch_with_retry

    fetcher = _Answers(FetchResult(URL, False, status=404, error="HTTP 404", fetched_at=NOW))
    result = await fetch_with_retry(fetcher, URL)
    assert fetcher.calls == 1
    assert result.attempts == 1


async def test_a_retried_failure_counts_every_request():
    from tracker.ingest.fetch import fetch_with_retry

    fetcher = _Answers(FetchResult(URL, False, status=502, error="HTTP 502", fetched_at=NOW))
    result = await fetch_with_retry(fetcher, URL, attempts=3)
    assert fetcher.calls == 3
    assert result.attempts == 3


async def test_an_escalated_read_counts_the_requests_that_led_to_it():
    from tracker.ingest.fetch import fetch_all

    blocked = _Answers(FetchResult(URL, False, status=403, error="HTTP 403", fetched_at=NOW))
    rung = _Answers(fetched())
    (result,) = await fetch_all([URL], fetcher=blocked, escalate=rung)
    assert result.ok
    assert result.attempts == 2, "one refused request, one that worked"


async def test_a_rate_limit_is_left_for_a_later_night_not_climbed_or_retried():
    """The 429s on record came on a site's first request of the night, and of 116
    pages the nightly log shows climbing on one, the ladder read one: each rung was
    one more request to a site that asked for fewer. The page fails as a fetch error,
    which the automatic retries take up on a later night."""
    from tracker.ingest.fetch import fetch_all

    limited = _Answers(FetchResult(URL, False, status=429, error="HTTP 429", fetched_at=NOW))
    rung = _Answers(fetched())
    (result,) = await fetch_all([URL], fetcher=limited, escalate=rung)
    assert not result.ok and result.status == 429
    assert limited.calls == 1 and rung.calls == 0
    assert result.attempts == 1


# --- how fetches share the concurrency --------------------------------------------
#
# In real queue order 115 of the first 200 URLs are one host. The global slot was
# taken first and held while waiting on that host and through its politeness sleep,
# so the other hosts queued behind a slot that was doing nothing. A simulation of the
# queue went from 24.1 s to 20.1 s with the gates the other way round.


class _Stamping:
    """Records when each fetch started. Instant, so only the gates take time."""

    def __init__(self) -> None:
        self.started: dict[str, float] = {}

    async def fetch(self, url: str) -> FetchResult:
        self.started[url] = time.perf_counter()
        return FetchResult(url, True, markdown="text", status=200, fetched_at=NOW)


async def test_a_busy_host_does_not_hold_the_only_slot():
    from tracker.ingest.fetch import fetch_all

    settings = get_settings().model_copy(update={"fetch_concurrency": 1, "politeness_delay_s": 0.4})
    fetcher = _Stamping()
    urls = ["https://one.test/a", "https://one.test/b", "https://two.test/a"]
    t0 = time.perf_counter()
    await fetch_all(urls, fetcher=fetcher, settings=settings)
    assert fetcher.started["https://two.test/a"] - t0 < 0.2, (
        "the other host waited out one.test's politeness sleep in the only slot"
    )
    gap = fetcher.started["https://one.test/b"] - fetcher.started["https://one.test/a"]
    assert gap >= 0.35, "the politeness delay per host still holds"


async def test_the_retry_backoff_does_not_hold_a_slot(monkeypatch):
    from tracker.ingest.fetch import fetch_all

    settings = get_settings().model_copy(
        update={"fetch_concurrency": 1, "politeness_delay_s": 0.0, "retry_backoff_base_s": 0.2}
    )
    monkeypatch.setattr("tracker.ingest.fetch.get_settings", lambda: settings)

    class FlakyThenFine(_Stamping):
        async def fetch(self, url):
            if "flaky" in url and url not in self.started:
                self.started[url] = time.perf_counter()
                return FetchResult(url, False, status=502, error="HTTP 502", fetched_at=NOW)
            return await super().fetch(url)

    fetcher = FlakyThenFine()
    t0 = time.perf_counter()
    await fetch_all(
        ["https://flaky.test/a", "https://calm.test/a"], fetcher=fetcher, settings=settings
    )
    assert fetcher.started["https://calm.test/a"] - t0 < 0.15, (
        "a URL sleeping between retries kept the only slot"
    )


def _serve_through(monkeypatch, transport):
    """Make `fetch_all`'s own HttpxFetcher use `transport` as its connection pool."""
    from tracker.ingest import fetch as fetch_mod

    class Served(fetch_mod.HttpxFetcher):
        def __init__(self, settings=None):
            super().__init__(settings, transport=transport)

    monkeypatch.setattr(fetch_mod, "HttpxFetcher", Served)


async def test_one_run_shares_one_connection_pool(monkeypatch):
    """Each request opened its own client, and so its own pool and connection — a
    TLS handshake per page. The run's requests now share one pool, which the run
    closes once at the end rather than each request closing it after itself."""
    import httpx

    from tracker.ingest.fetch import fetch_all

    class Pool(httpx.MockTransport):
        def __init__(self):
            super().__init__(
                lambda request: httpx.Response(
                    200, text="<p>" + "an article sentence. " * 30 + "</p>"
                )
            )
            self.requests = 0
            self.closed = 0

        async def handle_async_request(self, request):
            self.requests += 1
            return await super().handle_async_request(request)

        async def aclose(self):
            self.closed += 1

    pool = Pool()
    _serve_through(monkeypatch, pool)
    results = await fetch_all([f"https://a.test/{i}" for i in range(4)], settings=get_settings())
    assert all(r.ok for r in results)
    assert pool.requests == 4
    assert pool.closed == 1, "a request closed the pool the rest of the run was using"


async def test_a_cookie_set_on_a_redirect_still_reaches_the_page_it_redirects_to(
    monkeypatch,
):
    """Within one request a client keeps what the redirect chain sets — a cookie
    wall's "set this, then come back" works because of it. Sharing the connection
    pool must not change that; only the pool is shared, never the cookies."""
    import httpx

    from tracker.ingest.fetch import fetch_all

    def handler(request):
        if request.url.path == "/start":
            return httpx.Response(
                302, headers={"location": "/landing", "set-cookie": "gate=ok; Path=/"}
            )
        if "gate=ok" in (request.headers.get("cookie") or ""):
            return httpx.Response(200, text="<p>" + "an article sentence. " * 30 + "</p>")
        return httpx.Response(403, text="come back through the front door")

    _serve_through(monkeypatch, httpx.MockTransport(handler))
    (result,) = await fetch_all(["https://a.test/start"], settings=get_settings())
    assert result.ok, result.error


async def test_no_cookie_is_carried_from_one_page_to_the_next(monkeypatch):
    """A fresh client per request never carried a cookie from one page to the next,
    and a shared pool must not start to: a WAF's challenge cookie or a paywall's
    meter set by one article is not ours to replay on the next."""
    import httpx

    from tracker.ingest.fetch import fetch_all

    seen: list[str | None] = []

    def handler(request):
        seen.append(request.headers.get("cookie"))
        return httpx.Response(
            200,
            headers={"set-cookie": "session=abc; Path=/"},
            text="<p>" + "an article sentence. " * 30 + "</p>",
        )

    _serve_through(monkeypatch, httpx.MockTransport(handler))
    await fetch_all(["https://a.test/1", "https://a.test/2"], settings=get_settings())
    assert seen == [None, None]


def test_the_article_fetcher_reports_an_unparseable_url_rather_than_raising():
    """`httpx.InvalidURL` is not a `RequestError`, so it used to escape the fetcher
    and take every other URL in the batch with it."""
    import asyncio

    from tracker.ingest.fetch import HttpxFetcher

    result = asyncio.run(HttpxFetcher(get_settings()).fetch("http://[::1/article"))
    assert not result.ok
    assert "invalid" in (result.error or "").lower()


@pytest.mark.parametrize(
    ("content_type", "body", "kind"),
    [
        ("application/pdf", b"%PDF-1.6\n%\xe2\xe3\xcf\xd3\n68 0 obj", "a PDF"),
        ("application/octet-stream", b"%PDF-1.7\nstream", "a PDF"),
        ("image/jpeg", b"\xff\xd8\xff\xe0", "a file (image/jpeg)"),
    ],
)
def test_a_file_is_a_failed_fetch_and_never_text_for_the_model(content_type, body, kind):
    """The plain client decoded a PDF's compressed streams as text: 107,617 characters
    for one, which the prose check took for 51,678 of English. None of 384 PDFs read
    since August produced a citation, and 352 were model calls on that."""
    import asyncio

    import httpx

    from tracker.ingest.fetch import HttpxFetcher, fetch_with_retry

    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        return httpx.Response(200, content=body, headers={"content-type": content_type})

    fetcher = HttpxFetcher(get_settings(), transport=httpx.MockTransport(handler))
    result = asyncio.run(fetch_with_retry(fetcher, "https://county.test/report"))
    assert not result.ok and result.status == 200 and result.markdown == ""
    assert result.error.startswith(f"{kind}, not a web page")
    assert len(calls) == 1 and result.attempts == 1, "not retried"
    assert should_escalate(result) is False, "and no rung is asked to read it either"


def test_a_page_is_still_a_page():
    from tracker.ingest.fetch import file_type

    assert file_type("text/html; charset=utf-8", b"<!doctype") is None
    assert file_type(None, b"<html>") is None
    assert file_type("application/xhtml+xml", b"<?xml") is None


async def test_a_fetcher_that_raises_costs_only_its_own_url():
    from tracker.ingest.fetch import fetch_all

    class HalfBroken:
        async def fetch(self, url):
            if "bad" in url:
                raise RuntimeError("a rung with a bug in it")
            return FetchResult(url, True, markdown="fine", status=200, fetched_at=NOW)

    results = await fetch_all(["https://a.test/good", "https://a.test/bad"], fetcher=HalfBroken())
    assert [(r.url, r.ok) for r in results] == [
        ("https://a.test/good", True),
        ("https://a.test/bad", False),
    ]
    assert "RuntimeError" in (results[1].error or "")


class _RecordingBrowser:
    """Stands in for Crawl4AIFetcher, and insists on the same contract.

    Refusing to fetch before `__aenter__` is the point: that is exactly what the
    real one does, and what nothing was doing for it.
    """

    def __init__(self):
        self.entered = 0
        self.exited = 0
        self.fetched: list[str] = []
        self._open = False

    async def __aenter__(self):
        self.entered += 1
        self._open = True
        return self

    async def __aexit__(self, *exc):
        self.exited += 1
        self._open = False

    async def fetch(self, url):
        if not self._open:
            raise RuntimeError("Crawl4AIFetcher must be used as an async context manager")
        self.fetched.append(url)
        return FetchResult(url, True, markdown="x" * 5000, via="crawl4ai", fetched_at=NOW)


class _Blocked:
    """Plain HTTP that gets a 403, which is what triggers escalation."""

    async def fetch(self, url):
        return FetchResult(url, False, status=403, via="httpx", fetched_at=NOW)


class _Fine:
    async def fetch(self, url):
        return FetchResult(url, True, markdown="y" * 5000, via="httpx", fetched_at=NOW)


async def test_the_browser_fetcher_is_started_before_it_is_used():
    """`--browser` never worked: nobody entered the context manager.

    The CLI built a `Crawl4AIFetcher` and handed it down; `crawl.run` owns the
    `asyncio.run`, so no synchronous caller could enter it, and the first page
    that needed escalating died with "must be used as an async context manager".
    `fetch_all` is the only place inside the loop, so it is the place that does it.
    """
    from tracker.ingest.fetch import fetch_all

    browser = _RecordingBrowser()
    results = await fetch_all(["https://blocked.test/a"], fetcher=_Blocked(), escalate=browser)
    assert browser.entered == 1
    assert browser.fetched == ["https://blocked.test/a"]
    assert results[0].via == "crawl4ai"


async def test_the_browser_is_shut_down_afterwards():
    """Chromium does not exit on its own and outlives the command that spawned it."""
    from tracker.ingest.fetch import fetch_all

    browser = _RecordingBrowser()
    await fetch_all(["https://blocked.test/a"], fetcher=_Blocked(), escalate=browser)
    assert browser.exited == 1


async def test_the_browser_starts_once_for_many_pages():
    from tracker.ingest.fetch import fetch_all

    browser = _RecordingBrowser()
    urls = [f"https://blocked.test/{i}" for i in range(5)]
    await fetch_all(urls, fetcher=_Blocked(), escalate=browser)
    assert browser.entered == 1, "one browser per run, not one per page"
    assert len(browser.fetched) == 5


async def test_the_browser_never_starts_when_nothing_needs_it():
    """Launching Chromium costs seconds and a process; most runs never escalate."""
    from tracker.ingest.fetch import fetch_all

    browser = _RecordingBrowser()
    await fetch_all(["https://fine.test/a"], fetcher=_Fine(), escalate=browser)
    assert browser.entered == 0
    assert browser.exited == 0


async def test_a_browser_that_will_not_start_degrades_loudly(caplog):
    """A missing Chromium must not take the whole run down with it.

    The plain-HTTP result still stands, the failure is logged once rather than
    per URL, and `tracker queue --failed` will show what could not be read.
    """
    from tracker.ingest.fetch import fetch_all

    class _Broken(_RecordingBrowser):
        async def __aenter__(self):
            raise RuntimeError("chromium is not installed")

    urls = [f"https://blocked.test/{i}" for i in range(3)]
    with caplog.at_level("ERROR"):
        results = await fetch_all(urls, fetcher=_Blocked(), escalate=_Broken())
    assert [r.status for r in results] == [403, 403, 403]
    # The message names which rung failed, now that escalation is a ladder and
    # "the browser" is no longer the only thing it could have been.
    assert sum("could not start the" in r.message for r in caplog.records) == 1
    assert any("_Broken" in r.message for r in caplog.records)


def test_a_foreign_language_quote_cannot_evidence_a_phase():
    """The one hole the summary-field carve-out opened.

    Quantities and dates are protected from a translated repost for free: "230兆瓦"
    matches no MW pattern. `phase` was not, because it was a `_SUMMARY_FIELD` and the
    gate trusted the model's *label* over a verified quote — measured against a real
    Chinese repost, `phase=construction` sailed through while every number on the
    same article was correctly dropped.

    `phase` is checked against `_PHASE_EVIDENCE` now, whose tokens are all ASCII, so
    this sentence fails the wording check on its own. The language check still earns
    its place on the *mixed* case, which the test below pins.
    """
    chinese = (
        "Stack Infrastructure正计划在美国俄勒冈州希尔斯伯勒市开发230兆瓦"
        "数据中心园区，投资12亿美元，预计2027年投入运营。"
    )
    values = {
        "mw_planned": 230.0,
        "investment_usd": 1_200_000_000,
        "phase": "construction",
        "city": "Hillsboro",
    }
    kept, _, dropped = crawl.evidence_gate(
        values, [{"field": f, "quote": chinese} for f in values], chinese
    )
    assert kept == {}, "nothing may be evidenced by a translated repost"
    assert set(dropped) == set(values)


def test_an_english_quote_still_evidences_a_phase():
    """The language check must not break the ordinary path."""
    english = "Crews broke ground on the Hillsboro campus in March."
    kept, _, _ = crawl.evidence_gate(
        {"phase": "construction"}, [{"field": "phase", "quote": english}], english
    )
    assert kept == {"phase": "construction"}


def test_a_mixed_language_quote_cannot_evidence_a_phase():
    """Why the language check survived `phase` leaving `_SUMMARY_FIELDS`.

    `_PHASE_EVIDENCE`'s tokens are all ASCII, so a wholly Chinese sentence fails the
    wording check for free — but a translated repost that leaves one English
    lifecycle word standing would pass on that word alone.
    """
    mixed = "Stack Infrastructure的希尔斯伯勒园区已进入construction阶段，预计2027年投运。"
    kept, _, dropped = crawl.evidence_gate(
        {"phase": "construction"}, [{"field": "phase", "quote": mixed}], mixed
    )
    assert kept == {}
    assert dropped == {"phase": "quote_off_target"}


def test_a_first_party_release_outranks_trade_press():
    """The bug the newsroom path would have hit on day one.

    The subdomain rules recognise `news.microsoft.com` and `about.fb.com`, but
    STACK publishes at `www.stackinfra.com/news/...`. Without the operator
    registry that falls through to `general_media`, weight 1 — scoring a
    first-party announcement below the trade-press rewrite of it.
    """
    url = "https://www.stackinfra.com/news/new-hillsboro-campus/"
    assert crawl.classify_source_type(url) == "general_media"
    assert (
        crawl.classify_source_type(url, operator_hosts=frozenset({"stackinfra.com"}))
        == "company_filing"
    )


def test_the_operator_registry_does_not_override_a_known_outlet():
    """A trade-press domain must keep its own classification."""
    assert (
        crawl.classify_source_type(
            "https://www.datacenterfrontier.com/article/1",
            operator_hosts=frozenset({"stackinfra.com"}),
        )
        == "trade_press"
    )


def test_an_unreadable_feed_config_does_not_stop_ingest(monkeypatch):
    """Misclassifying a source beats failing the run over a config problem."""
    crawl.operator_hosts.cache_clear()
    monkeypatch.setattr(
        "tracker.ingest.discover.newsroom_companies",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bad toml")),
    )
    assert crawl.operator_hosts() == frozenset()
    crawl.operator_hosts.cache_clear()


# --- Money that is real but not this project's -------------------------------


def test_a_programme_total_quoted_for_one_site_is_demoted_not_stored():
    """The gate cannot catch this and the ratio can.

    An article about one 1,167 MW campus quotes the programme it belongs to. The
    number really is in the text, so the evidence gate passes it; only its ratio
    to the capacity on the same row shows it belongs to something larger.
    """
    note = crawl._implausible_investment({"investment_usd": 165_000_000_000, "mw_planned": 1167})
    assert note is not None
    assert "programme-wide" in note
    assert "待确认" in note


@pytest.mark.parametrize(
    ("usd", "mw"),
    [
        (25_000_000_000, 1200),  # Stargate Abilene, real
        (4_700_000_000, 350),  # Fairwater, real
        (25_000_000_000, 1400),  # Lighthouse, real
        (173_000_000, 700),  # AMD, real and cheap per MW
    ],
)
def test_real_figures_are_left_alone(usd: int, mw: float):
    """A GPU-heavy campus legitimately costs far more per MW than a shell.

    The ceiling sits in a measured gap — the live distribution runs to $23M/MW and
    then jumps to $83M — so it must not clip the top of the real range.
    """
    assert crawl._implausible_investment({"investment_usd": usd, "mw_planned": mw}) is None


@pytest.mark.parametrize(
    "claims",
    [
        {},
        {"investment_usd": 5_000_000_000},
        {"mw_planned": 300},
        {"investment_usd": 5_000_000_000, "mw_planned": 0},
        {"investment_usd": True, "mw_planned": 300},
    ],
)
def test_the_check_needs_both_numbers_to_say_anything(claims: dict):
    assert crawl._implausible_investment(claims) is None


# --- capacity blocks --------------------------------------------------------
#
# The containment property is the whole point. `evidence_gate` deliberately lets
# any verified quote support any value, which recovered 89 correctly-evidenced
# values across 64 projects. At block granularity that same tolerance is the
# project-39 bug: an SEC filing's sentence about "AZP-3 Phase 3" must not be
# allowed to evidence AZP-2's capacity, because block megawatts get summed.

BLOCK_ARTICLE = (
    "Iron Mountain is building AZP-2 in Phoenix, a three-story facility spanning\n"
    "530,000 square feet and up to 48 megawatts of IT capacity at full buildout.\n"
    "Separately the company reported that AZP-3 Phase 3 will add 8 megawatts,\n"
    "fully pre-leased, in the third quarter of 2026.\n"
)


def test_a_block_is_extracted_with_its_own_quote():
    kept, _ = crawl._blocks(
        {
            "blocks": [
                {
                    "label": "AZP-2",
                    "mw": 48,
                    "status": "under_construction",
                    "evidence": [{"field": "mw", "quote": "up to 48 megawatts of IT capacity"}],
                }
            ]
        },
        BLOCK_ARTICLE,
        URL,
    )
    assert len(kept) == 1
    assert kept[0].mw == 48.0
    assert "mw" in kept[0].quotes
    assert "mw" not in kept[0].unconfirmed


def test_a_quote_about_another_tranche_cannot_evidence_this_one():
    """Project 39, as a test.

    The sentence is real, it is in the article, and it is about a different
    facility. `evidence_gate` alone would accept it — this is the check that does
    not, and the value survives as 待确认 rather than as a quoted fact.
    """
    kept, notes = crawl._blocks(
        {
            "blocks": [
                {
                    "label": "AZP-2",
                    "mw": 8,
                    "status": "planned",
                    # Verbatim from the article, and about AZP-3.
                    "evidence": [{"field": "mw", "quote": "AZP-3 Phase 3 will add 8 megawatts"}],
                }
            ]
        },
        BLOCK_ARTICLE,
        URL,
    )
    assert len(kept) == 1, "the block is kept; only its evidence is refused"
    assert "mw" in kept[0].unconfirmed, "a quote naming another tranche must not confirm this one"
    assert "mw" not in kept[0].quotes
    assert notes, "the operator is told the figure is unquoted"


def test_evidence_pools_are_sealed_between_blocks():
    """Two blocks, and neither may reach into the other's evidence.

    Without this the 8 MW quote confirms AZP-2 and the 48 MW quote confirms AZP-3,
    and both blocks end up with a real citation for the wrong number.
    """
    kept, _ = crawl._blocks(
        {
            "blocks": [
                {
                    "label": "AZP-2",
                    "mw": 48,
                    "evidence": [{"field": "mw", "quote": "up to 48 megawatts of IT capacity"}],
                },
                {
                    "label": "AZP-3 Phase 3",
                    "mw": 8,
                    "evidence": [{"field": "mw", "quote": "AZP-3 Phase 3 will add 8 megawatts"}],
                },
            ]
        },
        BLOCK_ARTICLE,
        URL,
    )
    by_label = {b.label: b for b in kept}
    assert by_label["AZP-2"].mw == 48.0
    assert by_label["AZP-3 Phase 3"].mw == 8.0
    assert "mw" in by_label["AZP-3 Phase 3"].quotes


def test_an_ordinal_and_a_type_word_are_enough_to_name_a_block():
    """ "The first phase 8 megawatts" has to evidence a block labelled "Phase 1".

    This is the second acceptance arm, and without it the commonest phrasing in
    the corpus cannot cite the block it describes.
    """
    article = "The first phase 8 megawatts of customer capacity is targeted for Q3 2026.\n"
    kept, _ = crawl._blocks(
        {
            "blocks": [
                {
                    "label": "Phase 1",
                    "mw": 8,
                    "evidence": [{"field": "mw", "quote": "The first phase 8 megawatts"}],
                }
            ]
        },
        article,
        URL,
    )
    assert kept[0].mw == 8.0
    assert "mw" in kept[0].quotes, "an ordinal plus a type word names the block"


def test_a_fabricated_block_quote_is_still_refused():
    """The anti-fabrication guarantee is unchanged at block granularity."""
    kept, _ = crawl._blocks(
        {
            "blocks": [
                {
                    "label": "AZP-2",
                    "mw": 900,
                    "evidence": [{"field": "mw", "quote": "AZP-2 will reach 900 megawatts"}],
                }
            ]
        },
        BLOCK_ARTICLE,
        URL,
    )
    assert "mw" in kept[0].unconfirmed
    assert kept[0].quotes == {}


def test_no_blocks_key_is_the_common_and_correct_answer():
    """A campus an article treats as one thing is one thing."""
    assert crawl._blocks({}, BLOCK_ARTICLE, URL) == ([], [])
    assert crawl._blocks({"blocks": []}, BLOCK_ARTICLE, URL) == ([], [])
    assert crawl._blocks({"blocks": "nonsense"}, BLOCK_ARTICLE, URL) == ([], [])


def test_two_labels_resolving_to_one_block_keep_the_first():
    """The UNIQUE would abort the whole article; dedup in Python instead."""
    kept, _ = crawl._blocks(
        {"blocks": [{"label": "Phase 1", "mw": 10}, {"label": "phase one", "mw": 20}]},
        BLOCK_ARTICLE,
        URL,
    )
    assert len(kept) == 1


def test_an_unusable_status_falls_back_rather_than_failing():
    kept, _ = crawl._blocks({"blocks": [{"label": "AZP-2", "status": "vibes"}]}, BLOCK_ARTICLE, URL)
    assert kept[0].status == "planned"


def test_a_runaway_block_list_is_truncated_and_disclosed():
    entries = [{"label": f"Phase {n}"} for n in range(1, 13)]
    kept, notes = crawl._blocks({"blocks": entries}, BLOCK_ARTICLE, URL)
    assert len(kept) == crawl.MAX_BLOCKS_PER_PROJECT
    assert any("further block" in n for n in notes)


def test_a_real_quote_that_does_not_state_the_value_keeps_no_quote():
    """The gate verified the sentence; it does not evidence *this* number.

    `evidence_gate` records a quote for every labelled evidence entry, including
    ones whose value it then discards. Pairing one with a 待确认 figure would dress
    an unconfirmed value as a quoted fact — the one thing the tier exists to stop —
    so the block keeps the same filter `SourceRecord.quotes` applies.
    """
    kept, _ = crawl._blocks(
        {
            "blocks": [
                {
                    "label": "AZP-2",
                    "mw": 999,
                    # Verbatim, and about AZP-2 — but it says 48, not 999.
                    "evidence": [{"field": "mw", "quote": "up to 48 megawatts of IT capacity"}],
                }
            ]
        },
        BLOCK_ARTICLE,
        URL,
    )
    assert kept[0].mw == 999.0, "the value survives as a candidate"
    assert "mw" in kept[0].unconfirmed
    assert kept[0].quotes == {}, "no quote may vouch for a figure it does not state"


# --- ARTICLE_DATE -----------------------------------------------------------
#
# RULE 5 resolves relative timing ("construction starts next year") against
# ARTICLE_DATE, and with the date unknown it correctly forces every such phrase
# to null. So an absent date fabricates nothing — it quietly costs schedule
# fields instead, which is the harder failure to notice.


def test_the_article_date_reaches_the_prompt(session):
    """It never had. `extract_one`'s parameter defaulted to "unknown" and no
    caller ever passed it, while `discover` had been recording the date on
    `ingest_url` the whole time.
    """
    session.add(
        IngestUrl(
            url=URL, run_id="t", status="discovered", published_at=dt.datetime(2026, 1, 15, 9, 30)
        )
    )
    session.flush()

    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    crawl.run(session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, run_id="t1")

    _, user = llm.seen[0]
    assert "ARTICLE_DATE: 2026-01-15" in user


def test_a_url_with_no_recorded_date_says_unknown_rather_than_guessing(session):
    """A hand-supplied URL has no publication date anywhere.

    "unknown" is the honest answer and the prompt already knows what to do with
    it; inventing one — today's date, say — would turn every "next year" in the
    article into a fabricated schedule.
    """
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    crawl.run(session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, run_id="t1")

    _, user = llm.seen[0]
    assert "ARTICLE_DATE: unknown" in user


# --- a filing is dated by SEC, because its page cannot be ---------------------
#
# A filing is an inline-XBRL document with no `datePublished`, `<meta>` or `<time>`,
# so the fetcher dates none of them: 172 of the 173 citations of sec.gov were
# undated on 2026-10-26, and an undated citation is ranked as if published the day
# it was read. SEC's submissions record says when each was filed.

FILING_URL = "https://www.sec.gov/Archives/edgar/data/1326801/000162828026050705/meta-20260630.htm"
FILED = dt.datetime(2026, 7, 30)


class FakeSEC:
    """SEC's submissions record for Meta, counting what is asked of it."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.urls: list[str] = []

    def get(self, url: str, **_params):
        import httpx

        self.urls.append(url)
        if self.status != 200:
            return httpx.Response(self.status)
        recent = {"accessionNumber": ["0001628280-26-050705"], "filingDate": ["2026-07-30"]}
        return httpx.Response(200, json={"filings": {"recent": recent, "files": []}})

    def close(self) -> None:
        pass


def read_filing(session, sec, *, page=None, **kwargs):
    """Crawl the filing's page with SEC's record standing in, and return the prompt."""
    from tracker.ingest.edgar import FilingDates

    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    report = crawl.run(
        session,
        [FILING_URL],
        fetcher=FakeFetcher({FILING_URL: page or fetched(FILING_URL)}),
        extractor=llm,
        run_id="t1",
        filing_dates=FilingDates(client=sec),
        **kwargs,
    )
    return report, llm.seen[0][1]


def queue_row(session) -> IngestUrl:
    return session.scalar(select(IngestUrl).where(IngestUrl.url == FILING_URL))


def test_a_filing_is_dated_by_sec_in_the_prompt_the_queue_and_the_citation(session):
    """All three in the one read. The citation is written *before* the queue row, so
    leaving it to the queue meant a filing was undated for every rule that weighs
    evidence by its date until the next `backfill dates`."""
    sec = FakeSEC()
    report, user = read_filing(session, sec)

    assert report.inserted == 1
    assert "ARTICLE_DATE: 2026-07-30" in user
    assert queue_row(session).published_at == FILED
    assert session.scalar(select(Source.published_at)) == FILED
    assert len(sec.urls) == 1


def test_a_filing_served_from_the_cache_is_dated_too(session, tmp_path):
    """`ingest edgar` hands the crawl a section of the filing it cached, and a cached
    body has had its metadata stripped, so this is the ordinary way a filing arrives."""
    from tracker.ingest.fetch import cache_path

    cache_path(FILING_URL, tmp_path).write_text(article(), encoding="utf-8")
    sec = FakeSEC()
    from tracker.ingest.edgar import FilingDates

    report = crawl.run(
        session,
        [FILING_URL],
        fetcher=FakeFetcher({}),
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        cache_dir=tmp_path,
        run_id="t1",
        filing_dates=FilingDates(client=sec),
    )
    assert report.inserted == 1
    assert queue_row(session).published_at == FILED
    assert session.scalar(select(Source.published_at)) == FILED


def test_a_page_that_states_its_own_date_is_not_asked_about(session):
    """Filled, never overwritten: SEC is asked only where nothing dated the page."""
    sec = FakeSEC()
    page = fetched(FILING_URL, published_at=dt.datetime(2026, 7, 13))
    _, user = read_filing(session, sec, page=page)

    assert sec.urls == []
    assert "ARTICLE_DATE: 2026-07-13" in user
    assert queue_row(session).published_at == dt.datetime(2026, 7, 13)


def test_a_page_that_is_not_a_filing_is_not_asked_about(session):
    from tracker.ingest.edgar import FilingDates

    sec = FakeSEC()
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched()}),
        extractor=llm,
        run_id="t1",
        filing_dates=FilingDates(client=sec),
    )
    assert sec.urls == []
    assert "ARTICLE_DATE: unknown" in llm.seen[0][1]


def test_a_lookup_that_fails_costs_the_date_and_nothing_else(session):
    """A date is metadata about a page that was read: SEC being down must not turn a
    read into a failure, or leave the filing unread."""
    sec = FakeSEC(status=503)
    report, user = read_filing(session, sec)

    assert report.inserted == 1 and report.fetch_error == 0
    assert "ARTICLE_DATE: unknown" in user
    assert queue_row(session).status == "ok"
    assert queue_row(session).published_at is None
    assert session.scalar(select(Source.published_at)) is None


def test_a_news_watch_estimate_gives_way_to_the_date_sec_gives(session):
    """A search found this filing on 2026-10-12 and the watch dated it by that; the
    estimate can be years later than the filing, and is no better a date for the
    prompt or the citation than it is for the queue."""
    session.add(
        IngestUrl(
            url=FILING_URL,
            run_id="w",
            status="discovered",
            feed="watch:#1",
            published_at=dt.datetime(2026, 10, 12),
        )
    )
    session.flush()
    _, user = read_filing(session, FakeSEC())

    assert "ARTICLE_DATE: 2026-07-30" in user
    assert queue_row(session).published_at == FILED
    assert session.scalar(select(Source.published_at)) == FILED


@pytest.mark.parametrize(
    ("label", "kept"),
    [("enrich:search", dt.datetime(2026, 7, 13)), ("feeds", None)],
    ids=["found by a search", "known already"],
)
def test_a_searchs_day_is_kept_only_where_the_pages_own_can_replace_it(session, label, kept):
    """The label is all that tells Google's date from the page's, so a page the queue knew
    from elsewhere keeps its empty date for the page to fill."""
    from tracker.ingest.crawl import ExtractionOutcome, record_url

    found = dt.datetime(2026, 7, 13)
    session.add(IngestUrl(url=URL, run_id="q", status="discovered", feed=label))
    session.flush()

    def dated() -> dt.datetime | None:
        return session.scalar(select(IngestUrl.published_at).where(IngestUrl.url == URL))

    record_url(session, "a", ExtractionOutcome(URL, "ok"), found=found)
    assert dated() == kept
    own = dt.datetime(2026, 7, 20)
    record_url(session, "b", ExtractionOutcome(URL, "ok", published_at=own), found=found)
    assert dated() == own, "the page's own date, though it is the later one"
    record_url(session, "c", ExtractionOutcome(URL, "ok"), found=found)
    assert dated() == own


@pytest.mark.parametrize(
    ("status", "via"),
    [("fetch_error", "httpx"), ("ok", "cache"), ("ok", "deepseek-fetch")],
    ids=["a failed read", "from the cache", "from DeepSeek's fetch"],
)
def test_a_searchs_day_waits_until_the_page_has_been_asked_for_its_own(session, status, via):
    """None of these says when the page was published, and the nightly date step asks only
    about an undated row: a day from Google here would have kept it from ever asking."""
    from tracker.ingest.crawl import ExtractionOutcome, record_url
    from tracker.models import DateProbe

    found = dt.datetime(2026, 7, 13)
    session.add(IngestUrl(url=URL, run_id="q", status="discovered", feed="enrich:search"))
    session.flush()
    read = ExtractionOutcome(URL, status, via=via)
    dated = select(IngestUrl.published_at).where(IngestUrl.url == URL)

    record_url(session, "a", read, found=found)
    assert session.scalar(dated) is None
    session.add(DateProbe(url=URL, asked_at=NOW, outcome="none"))
    record_url(session, "b", read, found=found)
    assert session.scalar(dated) == found, "the page was asked, and states none"


def test_a_date_the_queue_already_holds_is_not_overwritten_by_sec(session):
    """`record_url` fills and never overwrites, for a filing as for any page."""
    session.add(
        IngestUrl(
            url=FILING_URL,
            run_id="q",
            status="discovered",
            feed="feeds",
            published_at=dt.datetime(2026, 8, 1),
        )
    )
    session.flush()
    read_filing(session, FakeSEC())

    assert queue_row(session).published_at == dt.datetime(2026, 8, 1)


# --- the escalation ladder --------------------------------------------------


class _ThinButOk:
    """200 with almost no text: a JavaScript shell.

    This is what curl_cffi returns for the Meta/Blue Owl press release — it gets
    past the WAF and receives 106 characters, because the page assembles itself
    in the browser. It must not end the ladder.
    """

    VIA = "curl_cffi"

    def __init__(self):
        self.fetched: list[str] = []

    async def fetch(self, url):
        self.fetched.append(url)
        return FetchResult(url, True, markdown="tiny", status=200, via=self.VIA, fetched_at=NOW)


class _CurlCffiOk:
    VIA = "curl_cffi"

    def __init__(self):
        self.fetched: list[str] = []

    async def fetch(self, url):
        self.fetched.append(url)
        return FetchResult(url, True, markdown="z" * 5000, status=200, via=self.VIA, fetched_at=NOW)


@pytest.mark.asyncio
async def test_the_cheap_rung_is_tried_first_and_the_browser_never_starts():
    """Chromium costs seconds; a request costs milliseconds. If the cheap rung
    succeeds, the expensive one must not even be entered."""
    from tracker.ingest.fetch import fetch_all

    cheap, browser = _CurlCffiOk(), _RecordingBrowser()
    results = await fetch_all(
        ["https://blocked.test/a"], fetcher=_Blocked(), escalate=[cheap, browser]
    )
    assert cheap.fetched == ["https://blocked.test/a"]
    assert browser.entered == 0, "the browser must not start when curl_cffi sufficed"
    assert results[0].via == "curl_cffi"


@pytest.mark.asyncio
async def test_a_thin_page_climbs_from_curl_cffi_to_the_browser():
    """The Blue Owl case: 403 from httpx, 200-but-106-characters from curl_cffi,
    real text only from the browser. Both rungs are needed."""
    from tracker.ingest.fetch import fetch_all

    cheap, browser = _ThinButOk(), _RecordingBrowser()
    results = await fetch_all(
        ["https://blocked.test/shell"], fetcher=_Blocked(), escalate=[cheap, browser]
    )
    assert cheap.fetched == ["https://blocked.test/shell"]
    assert browser.entered == 1, "an ok-but-thin body must keep climbing"
    assert results[0].via == "crawl4ai"


@pytest.mark.asyncio
async def test_a_single_escalation_fetcher_is_still_accepted():
    """Backward compatibility: every existing caller passes one fetcher."""
    from tracker.ingest.fetch import fetch_all

    browser = _RecordingBrowser()
    results = await fetch_all(["https://blocked.test/a"], fetcher=_Blocked(), escalate=browser)
    assert results[0].via == "crawl4ai"
    assert browser.entered == 1


class _ThinBrowser(_RecordingBrowser):
    """Enters like a browser but comes back with a shell, so the ladder climbs on."""

    async def fetch(self, url):
        await super().fetch(url)
        return FetchResult(url, True, markdown="tiny", via="curl_cffi", fetched_at=NOW)


@pytest.mark.asyncio
async def test_every_entered_rung_is_closed():
    """Chromium does not exit on its own, and a leaked one outlives the command.

    Both rungs are entered here — the first returns a shell — so both must be
    torn down, not just whichever one answered last.
    """
    from tracker.ingest.fetch import fetch_all

    first, second = _ThinBrowser(), _RecordingBrowser()
    await fetch_all(["https://blocked.test/a"], fetcher=_Blocked(), escalate=[first, second])
    assert first.entered == 1 and second.entered == 1
    assert first.exited == 1
    assert second.exited == 1


@pytest.mark.asyncio
async def test_a_rung_that_is_never_needed_is_never_entered():
    """The corollary: no Chromium process for a run that did not need one."""
    from tracker.ingest.fetch import fetch_all

    first, second = _RecordingBrowser(), _RecordingBrowser()
    await fetch_all(["https://blocked.test/a"], fetcher=_Blocked(), escalate=[first, second])
    assert first.entered == 1
    assert second.entered == 0 and second.exited == 0


class _OurClient(_CurlCffiOk):
    """A stronger client of our own, as the browser-like one and the browser are."""

    reads_refused = False


@pytest.mark.asyncio
async def test_a_refused_page_passes_over_our_other_clients_to_the_last_rung():
    """Of 6,032 pages answered 403 in seven weeks, our two stronger clients read 39 and
    DeepSeek's fetch 1,872."""
    from tracker.ingest.fetch import fetch_all

    ours, paid = [_OurClient(), _OurClient()], _CurlCffiOk()
    (result,) = await fetch_all([URL], fetcher=_Blocked(), escalate=[*ours, paid])
    assert [rung.fetched for rung in ours] == [[], []] and paid.fetched == [URL]
    assert result.ok and result.attempts == 2, "one request of ours, and the last rung's"


@pytest.mark.asyncio
async def test_a_refused_page_with_no_reader_left_stays_refused():
    from tracker.ingest.fetch import fetch_all

    ours = _OurClient()
    (result,) = await fetch_all([URL], fetcher=_Blocked(), escalate=[ours])
    assert ours.fetched == []
    assert (result.status, result.attempts) == (403, 1), "the site is asked once"


@pytest.mark.parametrize(
    "answer",
    [
        FetchResult(URL, False, status=503, error="HTTP 503", fetched_at=NOW),
        FetchResult(URL, True, status=200, markdown="a shell", fetched_at=NOW),
    ],
    ids=["unavailable", "a shell"],
)
@pytest.mark.asyncio
async def test_every_other_page_still_climbs_through_our_clients_first(answer):
    from tracker.ingest.fetch import fetch_all

    ours, paid = _OurClient(), _CurlCffiOk()
    (result,) = await fetch_all([URL], fetcher=_Answers(answer), escalate=[ours, paid])
    assert ours.fetched == [URL] and paid.fetched == [], "the first that reads it ends the climb"
    assert result.ok


def test_the_ladder_puts_the_cheap_rung_below_the_browser():
    from tracker.ingest.fetch import CurlCffiFetcher, escalation_ladder

    rungs = escalation_ladder(browser=False)
    if CurlCffiFetcher.available():
        assert [type(r).__name__ for r in rungs] == ["CurlCffiFetcher"]
        with_browser = [type(r).__name__ for r in escalation_ladder(browser=True)]
        assert with_browser == ["CurlCffiFetcher", "Crawl4AIFetcher"], "cheapest first"
    else:  # pragma: no cover - depends on the optional extra
        assert rungs == []


def test_should_escalate_stops_at_the_top_rung():
    """DeepSeek's Fetch tool is the top rung since 2026-10-19; a browser result
    climbs to it, and its own result has nowhere left to go."""
    from tracker.ingest.fetch import should_escalate

    assert should_escalate(FetchResult("u", False, status=403, via="httpx")) is True
    assert should_escalate(FetchResult("u", False, status=403, via="curl_cffi")) is True
    assert should_escalate(FetchResult("u", False, status=403, via="crawl4ai")) is True
    assert should_escalate(FetchResult("u", False, status=403, via="deepseek-fetch")) is False
    assert should_escalate(FetchResult("u", True, markdown="x" * 5000, via="curl_cffi")) is False


def test_a_forward_looking_event_quote_is_not_treated_as_a_milestone():
    """Real sentence, wrong tense — the failure the date filter cannot catch.

    "Peak construction workforce expected to reach 5,000" was filed as
    `equipment_install` on 2026-06-01. That date has since passed, so
    `tracks.standing`'s date filter lets it through, and Hyperion's construction
    track read `equipment_install, complete` with nothing installed.
    """
    from tracker.ingest.crawl import _event_quote_supports

    assert not _event_quote_supports(
        "equipment_install", "Peak construction workforce expected to reach 5,000."
    )
    assert not _event_quote_supports("energized", "Partial energisation is expected in 2027.")
    assert not _event_quote_supports(
        "energized", "Once operational, this data center will support 1,000 jobs."
    )
    # And the sentences that DO record something, which a keyword list for
    # milestone vocabulary would have rejected.
    assert _event_quote_supports("groundbreaking", "Meta broke ground in December 2024.")
    assert _event_quote_supports("site_work", "Site work began at Hyperion in December 2024.")
    assert _event_quote_supports(
        "permit_approved", "The LPSC approved construction of three turbines on August 20."
    )


def test_a_county_name_never_lands_in_the_city_column(session, prompt):
    """`city` is FILL_ONLY and skips the evidence gate, so a wrong one is forever.

    Hyperion has carried city="Richland Parish" since the day it was created,
    from a source that has since been re-extracted away. Routing it is provably
    key-neutral — `dedup.locality` already reads a county-suffixed city as county
    granularity — so no row forks.
    """
    from tracker.dedup import dedup_key, locality

    assert locality("Richland Parish", None).kind == "county"
    assert dedup_key("Meta", "Richland Parish", None, "LA") == dedup_key(
        "Meta", None, "Richland Parish", "LA"
    )


# --- the source policy ------------------------------------------------------


def _ignore_everything(monkeypatch, domain="datacenterdynamics.com"):
    from tracker import policy

    monkeypatch.setattr(
        policy, "load", lambda *a, **k: policy.Policy((policy.Entry(domain, policy.IGNORE),))
    )


def test_an_ignored_publisher_is_never_fetched(session, monkeypatch):
    """The guarantee, at the one chokepoint every path funnels through.

    A fetcher that raises if it is called at all — so this fails loudly if the
    filter is ever moved somewhere a caller can bypass.
    """
    _ignore_everything(monkeypatch)

    class Exploding:
        async def fetch(self, url, **_):
            raise AssertionError(f"fetched an ignored publisher: {url}")

    report = crawl.run(session, [URL], fetcher=Exploding(), extractor=FakeLLM([]), run_id="ignored")
    assert report.skipped_ignored == 1
    assert report.read == 0
    assert session.scalar(select(Project)) is None


def test_ignoring_a_publisher_moves_no_stored_value(session, monkeypatch):
    """The invariant the whole feature rests on.

    A policy decides what gets READ. It must not reach back and change what a
    citation already stored is worth — so the whole row, its sources and its
    confidence are snapshotted and compared, not one field.
    """
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    crawl.run(session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, run_id="a")

    def snapshot():
        project = session.scalar(select(Project))
        return (
            {c.name: getattr(project, c.name) for c in Project.__table__.columns},
            sorted(
                (s.url, s.source_type, s.fields, s.claims, s.quotes)
                for s in session.scalars(select(Source)).all()
            ),
        )

    before = snapshot()
    _ignore_everything(monkeypatch)

    # A run that now skips everything, plus the full re-derivation.
    from tracker.upsert import recompute_from_sources

    crawl.run(session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, run_id="b")
    recompute_from_sources(session, session.scalar(select(Project)))
    session.flush()

    assert snapshot() == before


def test_an_empty_policy_changes_nothing(session):
    """Every existing install starts here, and must behave exactly as before."""
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")])
    report = crawl.run(
        session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, run_id="t"
    )
    assert report.skipped_ignored == 0
    assert report.inserted == 1


# --- concurrent extraction, serial writes -----------------------------------


class ConcurrentLLM:
    """Answers by URL rather than by position, and records how many calls overlap.

    Keyed on the URL because a positional queue cannot say which article a reply
    belongs to once several are in flight — that is the property `conftest`'s
    `TRACKER_LLM_CONCURRENCY=1` protects the rest of this file from needing.
    """

    def __init__(self, by_url: dict[str, str], *, hold: float = 0.05) -> None:
        self.by_url = by_url
        self.hold = hold
        self._lock = threading.Lock()
        self.in_flight = 0
        self.peak = 0
        self.threads: set[str] = set()

    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMReply:
        with self._lock:
            self.in_flight += 1
            self.peak = max(self.peak, self.in_flight)
            self.threads.add(threading.current_thread().name)
        try:
            time.sleep(self.hold)
            for url, reply in self.by_url.items():
                if url in user:
                    return LLMReply(reply, "stop", 1200, 400, "fake-model")
            return LLMReply("{}", "stop", 10, 10, "fake-model")
        finally:
            with self._lock:
                self.in_flight -= 1


def test_extraction_overlaps_while_writes_stay_on_one_thread(session, monkeypatch):
    """The whole point of `llm_concurrency`, and the invariant that makes it safe.

    A SQLAlchemy session is not thread-safe, so the concurrency has to stop at the
    extraction boundary. `record_url` is the write every article reaches whatever
    its outcome, so pinning *its* thread pins the boundary: if a future refactor
    moves any part of the write path into the pool, this fails.
    """
    monkeypatch.setenv("TRACKER_LLM_CONCURRENCY", "3")
    get_settings.cache_clear()

    urls = [f"https://example.test/news/{n}" for n in range(3)]
    fetcher = FakeFetcher({url: fetched(url=url) for url in urls})
    llm = ConcurrentLLM({})

    writers: list[str] = []
    real_record_url = crawl.record_url

    def spy_record_url(session_, run_id, outcome, **kwargs):
        writers.append(threading.current_thread().name)
        return real_record_url(session_, run_id, outcome, **kwargs)

    monkeypatch.setattr(crawl, "record_url", spy_record_url)

    crawl.run(session, urls, fetcher=fetcher, extractor=llm, run_id="t")

    assert llm.peak > 1, f"extractions did not overlap (peak {llm.peak})"
    assert len(writers) == 3, "every article must still reach the write path"
    assert set(writers) == {threading.current_thread().name}, (
        f"a write ran off the main thread: {set(writers)}"
    )


def test_concurrent_extraction_writes_the_same_rows_as_serial(tmp_path, monkeypatch):
    """Equivalence, which is the only thing that makes the speedup free.

    The same input through the same code at concurrency 1 and at 3, into two fresh
    databases; the stored rows must match. `upsert` recomputes every field from the
    full claim set and is order-independent by construction — this asserts that the
    property still holds through the pool rather than trusting that it does.
    """
    urls = [f"https://example.test/story/{n}" for n in range(3)]
    reply = canned("llm_response_microsoft_wi.json")

    def snapshot(workers: str, name: str) -> list[tuple]:
        monkeypatch.setenv("TRACKER_LLM_CONCURRENCY", workers)
        get_settings.cache_clear()
        engine, _ = init_db(tmp_path / name)
        with session_scope(engine) as s:
            crawl.run(
                s,
                urls,
                fetcher=FakeFetcher({url: fetched(url=url) for url in urls}),
                extractor=ConcurrentLLM({urls[0]: reply}),
                run_id="t",
            )
            return [
                (p.name, p.company, p.city, p.state, p.mw_planned, p.investment_usd, p.confidence)
                for p in s.scalars(select(Project).order_by(Project.id))
            ]

    serial = snapshot("1", "serial.db")
    assert serial, "the fixture reply must actually produce a row"
    assert serial == snapshot("3", "concurrent.db")


# --- routing an article to the campus it is actually about -----------------------


def test_route_sends_a_town_article_to_the_row_stored_under_its_county(session):
    """The live failure this exists to stop.

    #1301 was stored as Mason County, WV. An article naming Point Pleasant went
    through the ordinary write path, produced a different dedup key, and became
    #1352 — one campus, two rows, and a duplicate pair for somebody to settle.
    With a router the article lands where it belongs and no second row appears.
    """
    seed = Project(
        name="Monarch Compute Campus",
        company="Nscale",
        county="Mason",
        state="WV",
        dedup_key="nscale|county:mason|WV",
        phase="announced",
        confidence=1,
    )
    session.add(seed)
    session.flush()
    before = session.scalar(select(func.count()).select_from(Project))

    url = "https://example.test/point-pleasant"
    reply = json.dumps(
        {
            "projects": [
                {
                    "name": "Monarch Compute Campus",
                    "company": "Nscale",
                    "city": "Point Pleasant",
                    "state": "WV",
                    "phase": "construction",
                    "evidence": [
                        {
                            "field": "phase",
                            "quote": "Site preparation work began north of Point Pleasant in April.",
                        }
                    ],
                }
            ]
        }
    )
    markdown = (
        "Site preparation work began north of Point Pleasant in April. " * 12
    ) + "Nscale is building the Monarch Compute Campus in Mason County, West Virginia."

    crawl.run(
        session,
        [url],
        fetcher=FakeFetcher({url: fetched(url=url, markdown=markdown)}),
        extractor=FakeLLM([reply]),
        run_id="t",
        route=lambda record: seed.id,
    )

    assert session.scalar(select(func.count()).select_from(Project)) == before, (
        "the routed article must not create a second row for one campus"
    )
    assert session.scalar(
        select(func.count()).select_from(Source).where(Source.project_id == seed.id)
    ), "and its citation must land on the row it was routed to"


def test_without_a_router_the_same_article_still_splits(session):
    """The control. Nothing about the default path changed — batch crawls have
    nobody asking about a particular campus, so the dedup key still decides and
    the split is still detected and disclosed rather than silently resolved.
    """
    seed = Project(
        name="Monarch Compute Campus",
        company="Nscale",
        county="Mason",
        state="WV",
        dedup_key="nscale|county:mason|WV",
        phase="announced",
        confidence=1,
    )
    session.add(seed)
    session.flush()
    before = session.scalar(select(func.count()).select_from(Project))

    url = "https://example.test/point-pleasant-2"
    reply = json.dumps(
        {
            "projects": [
                {
                    "name": "Monarch Compute Campus",
                    "company": "Nscale",
                    "city": "Point Pleasant",
                    "state": "WV",
                    "phase": "construction",
                    "evidence": [
                        {
                            "field": "phase",
                            "quote": "Site preparation work began north of Point Pleasant in April.",
                        }
                    ],
                }
            ]
        }
    )
    markdown = (
        "Site preparation work began north of Point Pleasant in April. " * 12
    ) + "Nscale is building the Monarch Compute Campus in Mason County, West Virginia."

    crawl.run(
        session,
        [url],
        fetcher=FakeFetcher({url: fetched(url=url, markdown=markdown)}),
        extractor=FakeLLM([reply]),
        run_id="t",
        # The article quotes only a phase; the split, not the figure rule, is tested.
        require_figure=False,
    )
    assert session.scalar(select(func.count()).select_from(Project)) == before + 1


# --- the identity gate, end to end ------------------------------------------
#
# Nothing covered `--verify-identity` through `crawl.run` before, because
# `FakeLLM` only speaks `complete` and the arbiter needs `converse`. `VerdictLLM`
# below closes that, which is what lets these three tests exist at all.


class VerdictLLM(FakeLLM):
    """A `FakeLLM` that can also answer the identity question.

    Extraction and adjudication are different steps on different tiers in
    production; here one fake wears both hats so a single `crawl.run` exercises
    the whole path.
    """

    def __init__(
        self,
        replies: list[str],
        *,
        tool: str = "same_site",
        confidence: float = 0.95,
        quote: str = "",
    ) -> None:
        super().__init__(replies)
        self.tool, self.confidence, self.quote = tool, confidence, quote
        self.verdicts: list[dict] = []

    def converse(self, *, system, messages, tools=None, max_tokens=None) -> LLMReply:
        from tracker.llm import ToolCall

        with self._lock:
            self.verdicts.append({"system": system, "messages": messages, "tools": tools})
        args: dict = {"reason": "one campus, filed twice"}
        if self.tool != "unsure":
            args["confidence"] = self.confidence
        if self.quote:
            args["quote"] = self.quote
        return LLMReply(
            text="",
            tool_calls=(
                ToolCall(id="v", name=self.tool, arguments=args, raw_arguments=json.dumps(args)),
            ),
        )


def _county_twin_reply() -> str:
    """An extraction reply that would create the county twin of the stored row."""
    return json.dumps(
        {
            "projects": [
                {
                    "name": "Racine County Data Center",
                    "company": "Microsoft",
                    "county": "Racine",
                    "state": "WI",
                    "mw_planned": 1030.0,
                    "quotes": {"mw_planned": "1,030 acres"},
                }
            ]
        }
    )


@pytest.fixture
def _city_row(session):
    """The row the arriving article duplicates, filed under the city."""
    project = Project(
        name="Fairwater",
        company="Microsoft",
        city="Mount Pleasant",
        county="Racine",
        state="WI",
        dedup_key="microsoft|city:mount pleasant|WI",
        phase="construction",
    )
    session.add(project)
    session.flush()
    return project


def test_verify_identity_prevents_a_duplicate_end_to_end(session, _city_row):
    """The whole point, through the real `crawl.run`: the second row is never made."""
    from tracker import gatekeeper

    body = article()
    llm = VerdictLLM([_county_twin_reply()], quote=body.split(".")[0][:80])
    fetcher = FakeFetcher({URL: fetched(markdown=body)})

    report = crawl.run(
        session,
        [URL],
        fetcher=fetcher,
        extractor=llm,
        arbiter=gatekeeper.same_site_arbiter(llm),
    )

    assert report.inserted == 0, "a duplicate row was created anyway"
    assert session.scalar(select(func.count()).select_from(Project)) == 1
    assert len(llm.verdicts) == 1, "the arbiter was not consulted exactly once"
    assert "routed an arriving record" in (_city_row.notes or "")


def test_verify_identity_off_creates_the_duplicate(session, _city_row):
    """The control. Without it the test above proves nothing about the arbiter."""
    fetcher = FakeFetcher({URL: fetched()})
    llm = FakeLLM([_county_twin_reply()])

    report = crawl.run(session, [URL], fetcher=fetcher, extractor=llm, require_figure=False)

    assert report.inserted == 1
    assert session.scalar(select(func.count()).select_from(Project)) == 2


def test_the_arbiter_is_handed_the_article_the_crawl_already_read(session, _city_row):
    """No second fetch: the fetcher is asked for the URL once, for extraction."""
    from tracker import gatekeeper

    body = article()
    llm = VerdictLLM([_county_twin_reply()], tool="unsure")
    fetcher = FakeFetcher({URL: fetched(markdown=body)})

    crawl.run(
        session,
        [URL],
        fetcher=fetcher,
        extractor=llm,
        arbiter=gatekeeper.same_site_arbiter(llm),
    )

    assert fetcher.calls == [URL], "the article was fetched more than once"
    sent = llm.verdicts[0]["messages"][0]["content"]
    assert body[:200] in sent, "the arbiter was not given the text already in hand"


def _two_projects_reply(second_city: str | None = "Mount Pleasant", second_county=None) -> str:
    """One article, two projects: the campus, and a phase of it named separately.

    Each carries different quoted fields, so a write that keeps only one of them is
    visible in the citation."""
    evidence_common = [
        {"field": "company", "quote": "Microsoft will operate the campus itself"},
        {"field": "state", "quote": "MOUNT PLEASANT, Wis."},
    ]
    second = {
        "name": "Fairwater Phase 1",
        "company": "Microsoft",
        "state": "WI",
        "investment_usd": 3_300_000_000,
        "expected_online": "2027-07-01",
        "evidence": [
            *evidence_common,
            {"field": "investment_usd", "quote": "has committed $3.3 billion to the site"},
            {
                "field": "expected_online",
                "quote": "Microsoft expects the\nremainder of the campus to come online by July 2027.",
            },
        ],
    }
    if second_city:
        second["city"] = second_city
        second["evidence"].append(
            {"field": "city", "quote": "a data\ncenter campus in Mount Pleasant, Wisconsin"}
        )
    if second_county:
        second["county"] = second_county
        second["evidence"].append(
            {"field": "county", "quote": "Microsoft first announced the Racine County project"}
        )
    return json.dumps(
        {
            "projects": [
                {
                    "name": "Fairwater",
                    "company": "Microsoft",
                    "city": "Mount Pleasant",
                    # The county is what makes the row a near-match for a record filed
                    # under the county alone, which is the arbiter's case below.
                    "county": "Racine County",
                    "state": "WI",
                    "mw_planned": 900,
                    "evidence": [
                        *evidence_common,
                        {
                            "field": "city",
                            "quote": "a data\ncenter campus in Mount Pleasant, Wisconsin",
                        },
                        {
                            "field": "county",
                            "quote": "Microsoft first announced the Racine County project",
                        },
                        {
                            "field": "mw_planned",
                            "quote": "will draw 900\nmegawatts at full buildout",
                        },
                    ],
                },
                second,
            ]
        }
    )


def test_two_projects_an_article_names_on_one_row_keep_every_claim(session):
    """The same company and town twice over is one row, and one citation. The second
    project's reading used to overwrite the first's on that citation."""
    llm = FakeLLM([_two_projects_reply()])
    report = crawl.run(session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm)

    assert session.scalar(select(func.count()).select_from(Project)) == 1
    assert report.inserted == 1
    (source,) = session.scalars(select(Source)).all()
    claims = json.loads(source.claims)
    assert claims["mw_planned"] == 900
    assert claims["investment_usd"] == 3_300_000_000
    assert claims["expected_online"] == "2027-07-01"
    project = session.scalar(select(Project))
    assert project.mw_planned == 900
    assert project.investment_usd == 3_300_000_000


def test_re_reading_a_two_project_article_changes_nothing(session):
    """Folded before the write, so a re-read is one upsert of the same union — not a
    replace by the first project and a restore by the second, which would report two
    updates and move `updated_at` on an article that did not change."""
    fetcher = FakeFetcher({URL: fetched()})
    crawl.run(session, [URL], fetcher=fetcher, extractor=FakeLLM([_two_projects_reply()]))
    session.commit()
    project = session.scalar(select(Project))
    stamped = project.updated_at
    claims = session.scalar(select(Source)).claims

    report = crawl.run(
        session, [URL], fetcher=fetcher, extractor=FakeLLM([_two_projects_reply()]), force=True
    )
    assert report.unchanged == 1
    assert report.updated == 0
    session.refresh(project)
    assert project.updated_at == stamped
    assert session.scalar(select(Source)).claims == claims


def test_a_project_the_arbiter_routes_onto_its_siblings_row_keeps_its_claims(session):
    """The arbiter's success case, through the real `crawl.run`: the article names the
    campus by town and again by county, the county record is judged the same site
    and routed onto the town row — and its quoted figures must survive the trip."""
    from tracker import gatekeeper

    body = article()
    llm = VerdictLLM(
        [_two_projects_reply(second_city=None, second_county="Racine")],
        quote=body.split(".")[0][:80],
    )
    report = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched(markdown=body)}),
        extractor=llm,
        arbiter=gatekeeper.same_site_arbiter(llm),
    )

    assert len(llm.verdicts) == 1, "the county record should have been put to the arbiter"
    assert session.scalar(select(func.count()).select_from(Project)) == 1
    assert report.inserted == 1
    (source,) = session.scalars(select(Source)).all()
    claims = json.loads(source.claims)
    assert claims["mw_planned"] == 900, "the first project's figure was overwritten"
    assert claims["investment_usd"] == 3_300_000_000
    assert claims["expected_online"] == "2027-07-01"


# --- no model call inside an open write transaction ------------------------------
#
# SQLite takes one writer. A crawl that makes a model call while its own writes are
# uncommitted holds the lock for the length of the call, and every other writer —
# the console's sign-in among them, with a five-second busy timeout — fails with
# "database is locked". Two places did: the identity arbiter for the second project
# of an article, which ran after the first project's writes, and every `--dry-run`,
# which held one transaction from the first URL to the last.


def _another_writer_can_write(db_path: Path) -> bool:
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


def test_the_arbiter_is_never_consulted_inside_an_open_write(session, db_path):
    """The first project's writes are committed before the second's arbitration."""
    seen: list[bool] = []

    def arbiter(*, candidate, **_):
        seen.append(_another_writer_can_write(db_path))
        return candidate.id

    llm = FakeLLM([_two_projects_reply(second_city=None, second_county="Racine")])
    crawl.run(session, [URL], fetcher=FakeFetcher({URL: fetched()}), extractor=llm, arbiter=arbiter)

    assert seen == [True], "another writer was locked out while the arbiter ran"


class _ProbingLLM(FakeLLM):
    """Asks, at every extraction call, whether another writer could write."""

    def __init__(self, replies, db_path):
        super().__init__(replies)
        self.db_path = db_path
        self.free: list[bool] = []

    def complete(self, **kwargs) -> LLMReply:
        self.free.append(_another_writer_can_write(self.db_path))
        return super().complete(**kwargs)


def test_a_dry_run_does_not_hold_the_lock_across_articles(session, db_path):
    other = "https://www.datacenterdynamics.com/en/news/another-article/"
    llm = _ProbingLLM(
        [canned("llm_response_microsoft_wi.json"), canned("llm_response_microsoft_wi.json")],
        db_path,
    )
    report = crawl.run(
        session,
        [URL, other],
        fetcher=FakeFetcher({URL: fetched(), other: fetched(other)}),
        extractor=llm,
        dry_run=True,
    )
    assert llm.free == [True, True], "the dry run's writes held the lock into the next call"
    assert report.inserted + report.updated >= 1, "a dry run still reports what it would do"
    assert session.scalar(select(func.count()).select_from(Project)) == 0


def test_a_dry_run_pays_for_no_identity_verdict(session, _city_row):
    """A verdict nothing will be written for is a cost with nothing to show. The
    dry run reports the insert the arbiter might have prevented instead."""
    from tracker import gatekeeper

    session.commit()
    body = article()
    llm = VerdictLLM([_county_twin_reply()], quote=body.split(".")[0][:80])
    report = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched(markdown=body)}),
        extractor=llm,
        arbiter=gatekeeper.same_site_arbiter(llm),
        dry_run=True,
        require_figure=False,
    )
    assert llm.verdicts == []
    assert report.inserted == 1


def test_an_unambiguous_article_costs_no_arbitration(session):
    """With no stored row to collide with there is no question, so no second call."""
    from tracker import gatekeeper

    llm = VerdictLLM([canned("llm_response_microsoft_wi.json")])
    fetcher = FakeFetcher({URL: fetched()})

    crawl.run(
        session,
        [URL],
        fetcher=fetcher,
        extractor=llm,
        arbiter=gatekeeper.same_site_arbiter(llm),
    )

    assert llm.verdicts == [], "paid for a verdict nobody needed"


# --- parties ----------------------------------------------------------------
#
# The axis `project.company` was collapsing: the prompt's own definition of that
# column is "who builds AND operates the site", so two roles arrive in one string
# and `customer` carries a third. See `tracker/parties.py` for the measured cost.


def test_a_quoted_party_with_a_licensed_role_is_confirmed():
    text = (
        "Crusoe is building the campus in Abilene, Texas.\n"
        "Oracle will lease the entire facility and OpenAI will occupy it.\n"
    )
    got = crawl._parties(
        {
            "parties": [
                {
                    "name": "Oracle",
                    "role": "customer",
                    "quote": "Oracle will lease the entire facility and OpenAI will occupy it.",
                }
            ]
        },
        text,
        "Crusoe",
    )
    assert len(got) == 1
    assert got[0].role == "customer"
    assert got[0].unconfirmed is None
    assert "Oracle will lease" in got[0].quote


def test_a_party_the_article_never_names_is_dropped_outright():
    """The one refusal here that deletes something, and the reason it does.

    A risk's `summary` is allowed to be the model's paraphrase because the quote
    beside it carries the evidence. A party's *name* is the claim, so a company
    nobody published has nothing left worth keeping.
    """
    text = "Crusoe is building the campus in Abilene, Texas.\n"
    got = crawl._parties(
        {"parties": [{"name": "Oracle", "role": "customer", "quote": "Oracle will lease it."}]},
        text,
        "Crusoe",
    )
    assert got == []


def test_the_projects_own_company_is_exempt_from_the_in_article_check():
    """`evidence_gate` has already ruled on it, one way or the other.

    Re-refusing it here would delete the one party every article has — and on a
    translated repost or a filing whose company name is only in the header, the
    string genuinely is not in the body.
    """
    text = "The Abilene site will draw 1,200 MW when complete.\n"
    got = crawl._parties(
        {"parties": [{"name": "Crusoe", "role": "operator"}]},
        text,
        "Crusoe",
    )
    assert len(got) == 1
    assert got[0].unconfirmed == "no_quote"


def test_a_party_whose_role_no_wording_licenses_is_kept_as_unconfirmed():
    """`_ROLE_MARKERS` exists because an unchecked label rots.

    `docs/plan-claim-envelope.md` records the two that did: `severity`, at `watch`
    on every risk in the database, and `scope`, at 96.9% `this_site`. The party is
    kept, because the company really is named and that is what raises a duplicate;
    only the role is refused.
    """
    text = "Oracle is involved in the Abilene project alongside Crusoe.\n"
    got = crawl._parties(
        {
            "parties": [
                {
                    "name": "Oracle",
                    "role": "customer",
                    "quote": "Oracle is involved in the Abilene project alongside Crusoe.",
                }
            ]
        },
        text,
        "Crusoe",
    )
    assert len(got) == 1
    assert got[0].role == "customer"
    assert got[0].unconfirmed == "quote_off_target"


def test_a_real_sentence_that_does_not_name_the_party_is_off_target():
    text = (
        "Crusoe is building the campus in Abilene, Texas.\n"
        "The site will be leased to an unnamed hyperscaler.\n"
    )
    got = crawl._parties(
        {
            "parties": [
                {
                    "name": "Crusoe",
                    "role": "customer",
                    "quote": "The site will be leased to an unnamed hyperscaler.",
                }
            ]
        },
        text,
        "Microsoft",
    )
    assert len(got) == 1
    assert got[0].unconfirmed == "quote_off_target"


def test_a_fabricated_party_quote_is_refused_but_the_party_survives():
    text = "Crusoe is building the campus in Abilene, Texas. Oracle is a partner.\n"
    got = crawl._parties(
        {
            "parties": [
                {
                    "name": "Oracle",
                    "role": "customer",
                    "quote": "Oracle has signed a fifteen-year lease for the whole campus.",
                }
            ]
        },
        text,
        "Crusoe",
    )
    assert len(got) == 1
    assert got[0].unconfirmed == "quote_unverified"
    assert got[0].quote is None


def test_an_unknown_role_is_dropped_and_duplicates_collapse():
    text = "Oracle will lease the facility. Oracle will lease the facility.\n"
    got = crawl._parties(
        {
            "parties": [
                {"name": "Oracle", "role": "landlord", "quote": "Oracle will lease the facility."},
                {"name": "Oracle", "role": "customer", "quote": "Oracle will lease the facility."},
                {"name": "Oracle", "role": "customer", "quote": "Oracle will lease the facility."},
            ]
        },
        text,
        "Crusoe",
    )
    assert [(p.name, p.role) for p in got] == [("Oracle", "customer")]


def test_the_party_list_is_capped():
    names = [f"Company{i}" for i in range(20)]
    text = " ".join(f"{n} will operate part of the site." for n in names)
    got = crawl._parties(
        {"parties": [{"name": n, "role": "operator"} for n in names]},
        text,
        "Crusoe",
    )
    assert len(got) == crawl.MAX_PARTIES_PER_PROJECT


def test_every_role_has_marker_wording():
    """A role with no markers would be unrefusable, which is how `scope` failed."""
    from tracker.vocab import PARTY_ROLES

    assert set(crawl._ROLE_MARKERS) == set(PARTY_ROLES)
    assert all(crawl._ROLE_MARKERS[role] for role in PARTY_ROLES)


# --- the basis axis ---------------------------------------------------------
#
# Which KIND of megawatt. Read out of the stored quote and never asked of the
# model, which is the correction `scope` earned: it failed its own kill criterion
# at 96.9% `this_site` because a label the model volunteers drifts to whatever is
# cheapest to say.


def test_it_load_wording_is_recognised():
    got = crawl.axis_gate(
        {},
        "The campus will draw 200 MW of critical IT load at full build.",
        field="mw_planned",
        value=200.0,
    )
    assert got["basis"] == "it_load"


def test_gross_wording_lands_on_facility():
    got = crawl.axis_gate(
        {},
        "Utility power to the site totals 260 MW gross.",
        field="mw_planned",
        value=260.0,
    )
    assert got["basis"] == "facility"


def test_generation_wording_lands_on_nameplate():
    got = crawl.axis_gate(
        {},
        "The adjacent power plant has a nameplate capacity of 360 MW.",
        field="mw_planned",
        value=360.0,
    )
    assert got["basis"] == "nameplate"


def test_an_unqualified_capacity_stays_unspecified():
    """The majority answer, and the measurement this axis exists to make."""
    got = crawl.axis_gate(
        {}, "Meta is building a 200 MW campus in Ohio.", field="mw_planned", value=200.0
    )
    assert got["basis"] == "unspecified"


def test_each_figure_in_a_contrasting_sentence_takes_its_own_basis():
    """The `bound` positional bug in a new place, now fixed rather than floored.

    A presence test cannot tell which of two basis phrases belongs to which of
    two figures, so it got one of the two wrong every time whichever way it was
    ordered. Each figure now takes the phrase nearest to itself.
    """
    sentence = "The 260 MW gross figure corresponds to roughly 200 MW of IT load."
    gross = crawl.axis_gate({}, sentence, field="mw_planned", value=260.0)
    it_load = crawl.axis_gate({}, sentence, field="mw_planned", value=200.0)
    assert gross["basis"] == "facility"
    assert it_load["basis"] == "it_load"


def test_a_basis_will_not_be_guessed_without_the_figure():
    """No anchor means no position, and a guess is what this axis refuses."""
    got = crawl.axis_gate(
        {}, "The campus will draw 200 MW of critical IT load.", field="mw_planned"
    )
    assert got["basis"] == "unspecified"


def test_a_basis_phrase_far_from_the_figure_does_not_qualify_it():
    """Distance is the whole mechanism; without a window it is a presence test again."""
    got = crawl.axis_gate(
        {},
        "The site will draw 200 MW. A separate filing describes the county's total "
        "generating capacity across every power plant in the wider region.",
        field="mw_planned",
        value=200.0,
    )
    assert got["basis"] == "unspecified"


def test_no_basis_is_recorded_for_a_field_that_cannot_have_one():
    """Money has a `scope`; a date has neither. Reporting one would be noise."""
    for field_name in ("investment_usd", "expected_online", None):
        got = crawl.axis_gate(
            {}, "The company will invest $2 billion of gross capital.", field=field_name
        )
        assert "basis" not in got


# --- the date a claim is "as of" is the model's, and why ----------------------
#
# `bound` and `modality` are checked against the wording; `as_of` is checked for
# parseability and for the one contradiction a date can have with a modality —
# something `achieved` cannot be dated in the future. It is deliberately **not**
# required to appear in the sentence. Measured on the snapshot: 8 of the 9
# terminal-phase claims carrying an `as_of` state no year in their own quote,
# because a cancellation is reported as news and the date is the article's. A
# year-in-quote rail would have dropped a real `cancelled` for Microsoft Racine,
# Cyxtera, the University of Delaware and Karis Critical. `docs/known-limitations.md`
# #23 records what that leaves open.


def test_an_as_of_the_sentence_does_not_state_is_kept():
    """The measured case, and the reason there is no rail here."""
    got = crawl.axis_gate(
        {"as_of": "2025-10-08"},
        "Microsoft will not move forward with a data center development in a "
        "Racine County community.",
        field="phase",
    )
    assert got["as_of"] == "2025-10-08"


# --- a name is not confirmed by a word that happens to contain it -------------


def test_a_company_is_not_confirmed_by_a_word_that_contains_it():
    """`company` is `FILL_ONLY`, so nothing downstream ever corrects a wrong one —
    and it decides the row's `dedup_key`. A bare substring test confirmed "Meta"
    from "the metaverse campus" and from "a metal plant in Texas"."""
    assert not crawl._stated_in("company", "Meta", "The metaverse campus in Abilene is large.")
    assert not crawl._stated_in("company", "Meta", "A metal plant in Texas.")


def test_a_company_the_sentence_names_is_still_confirmed():
    assert crawl._stated_in("company", "Meta", "Meta will build 2 GW at Richland Parish.")
    assert crawl._stated_in("company", "Meta", "Meta's campus in Abilene.")
    assert crawl._stated_in("county", "Loudoun", "The site sits in Loudoun County, Virginia.")


def test_the_basis_markers_cover_every_non_default_value():
    from tracker.vocab import CLAIM_AXIS_DEFAULTS, CLAIM_BASES

    assert set(crawl._BASIS_MARKERS) == set(CLAIM_BASES) - {CLAIM_AXIS_DEFAULTS["basis"]}


# --- a role has to attach to ITS company, not merely appear ------------------
#
# Measured defect, fixed. The presence test this replaced accepted every reading
# of a sentence naming two companies and two roles, so it licensed the two wrong
# answers as readily as the two right ones.

_TWO_PARTIES = "Crusoe is building the campus that Oracle will lease in Abilene, Texas."


def _role_verdict(name, role):
    """Ask the gate about one (name, role), with both companies in play."""
    got = crawl._parties(
        {
            "parties": [
                {"name": "Crusoe", "role": "developer", "quote": _TWO_PARTIES},
                {"name": "Oracle", "role": "customer", "quote": _TWO_PARTIES},
                {"name": name, "role": role, "quote": _TWO_PARTIES},
            ]
        },
        _TWO_PARTIES + "\n",
        "Crusoe",
    )
    return next(p for p in got if p.name == name and p.role == role).unconfirmed


@pytest.mark.parametrize(("name", "role"), [("Crusoe", "developer"), ("Oracle", "customer")])
def test_the_correct_reading_of_a_two_party_sentence_is_licensed(name, role):
    assert _role_verdict(name, role) is None


@pytest.mark.parametrize(("name", "role"), [("Crusoe", "customer"), ("Oracle", "developer")])
def test_the_swapped_reading_of_a_two_party_sentence_is_refused(name, role):
    """Both names and both role words are present; only position separates them."""
    assert _role_verdict(name, role) == "quote_off_target"


def test_one_company_alone_needs_no_position():
    """The ordinary case, and it must not get harder — most articles name one.

    With no rival in the sentence there is nothing to confuse the wording with,
    so presence is enough and the sentence is taken at its word.
    """
    text = "Vantage will operate the Ashburn campus."
    got = crawl._parties(
        {"parties": [{"name": "Vantage", "role": "operator", "quote": text}]},
        text + "\n",
        "Vantage",
    )
    assert got[0].unconfirmed is None


def test_a_company_named_inside_another_does_not_compete_with_itself():
    """ "Oracle" inside "Oracle Cloud" is one mention, not a rival."""
    text = "Oracle Cloud will lease the whole facility from Vantage."
    got = crawl._parties(
        {
            "parties": [
                {"name": "Oracle Cloud", "role": "customer", "quote": text},
                {"name": "Vantage", "role": "owner", "quote": text},
            ]
        },
        text + "\n",
        "Vantage",
    )
    verdicts = {p.name: p.unconfirmed for p in got}
    assert verdicts["Oracle Cloud"] is None


def test_two_roles_in_one_sentence_each_land_on_their_own_company():
    """Three entries, and the gate has to separate all of them by position."""
    text = "Turner is building the site that Aligned will operate."
    got = crawl._parties(
        {
            "parties": [
                {"name": "Turner", "role": "developer", "quote": text},
                {"name": "Aligned", "role": "operator", "quote": text},
                # Wrong: "is building" sits next to Turner, not Aligned.
                {"name": "Aligned", "role": "developer", "quote": text},
            ]
        },
        text + "\n",
        "Aligned",
    )
    verdicts = {(p.name, p.role): p.unconfirmed for p in got}
    assert verdicts[("Turner", "developer")] is None
    assert verdicts[("Aligned", "operator")] is None
    assert verdicts[("Aligned", "developer")] == "quote_off_target"


def test_a_role_the_sentence_never_states_is_refused_even_with_one_company():
    """Position is the second check, not a replacement for the first.

    "Turner Construction is building it" says Turner develops the site. It does
    not say Turner is somebody else's contractor, and the company happening to
    have "Construction" in its name is not the article saying so.
    """
    text = "Turner Construction is building the Ashburn site."
    got = crawl._parties(
        {"parties": [{"name": "Turner Construction", "role": "contractor", "quote": text}]},
        text + "\n",
        "Turner Construction",
    )
    assert got[0].unconfirmed == "quote_off_target"


# --- a phase is not a verb in the sentence ---------------------------------------
#
# 2026-10-20: Cyxtera's SFO4 (#49) went from operational to construction. The first
# step was "Cyxtera announced 1.6-megawatt and 2-megawatt capacity expansions in its
# existing Silicon Valley (SFO1) and Chicago facilities", stored as the campus being
# `announced` — the verb, in a sentence saying the facilities exist.

CYXTERA = (
    "Additionally, Cyxtera announced 1.6-megawatt and 2-megwatt capacity expansions in "
    "its existing Silicon Valley (SFO1) and Chicago facilities (ORD2), respectively."
)


@pytest.mark.parametrize(
    "sentence",
    [
        CYXTERA,
        "The latest announcement includes a planned $11 billion expansion of the "
        "company's existing data center operations in Madison County.",
        "Evoque will offer capacity at an existing data center on the plot, and is "
        "planning to expand the site further.",
    ],
)
def test_growing_a_site_that_exists_does_not_announce_it(sentence):
    assert not crawl._stated_in("phase", "announced", sentence)
    assert not crawl._stated_in("phase", "permitting", sentence + " A permit was filed.")


@pytest.mark.parametrize(
    "sentence",
    [
        # Something existing that is not the site.
        "Prime proposed a data center next to an existing substation.",
        "NextEra Energy plans to develop two gigawatts of new generation, upgrade existing "
        "transmission infrastructure, and deploy up to 2.6 GW of battery energy storage.",
        # An expansion that is itself the project, with nothing said to exist.
        "Crusoe announced a 1.2 GW expansion in Abilene.",
    ],
)
def test_an_announcement_that_grows_nothing_existing_still_announces(sentence):
    assert crawl._stated_in("phase", "announced", sentence)


@pytest.mark.parametrize(
    ("phase", "sentence"),
    [
        ("operational", "Our 750MW Childress site has been operating since April 2023."),
        ("operational", "Facebook's newest data center in Altoona, Iowa, is now online."),
        ("operational", "Currently, the xAI facility is online and using temporary turbines."),
        ("operational", "Its Core Campus includes eleven operating data centers."),
        ("operational", "This facility has been commissioned."),
        ("operational", "The company this week announced the completion of COL4."),
        ("operational", "While initial construction was completed late last year, more follows."),
        ("operational", "These facilities have been serving Atlanta businesses for years."),
        ("construction", "Meta has officially broken ground on a new campus in Lebanon, Indiana."),
        ("construction", "Sabey breaks ground on third building at Ashburn, Virginia, campus"),
        ("construction", "Meta is building a data center in rural Louisiana."),
        ("construction", "phoenixNAP is currently building a new data center campus."),
        ("construction", "Site work is starting this month."),
    ],
)
def test_past_and_present_wording_states_the_phase(phase, sentence):
    """A fresh read refused each of these (2026-10-21 copy: 73 of 312 confirmed
    `operational` claims, 44 of 729 `construction`), and a re-read that refuses a
    stored claim moves its row backwards."""
    assert crawl._stated_in("phase", phase, sentence)


@pytest.mark.parametrize(
    ("phase", "sentence"),
    [
        ("operational", "This facility has not yet been commissioned or leased."),
        ("operational", "DFW02A is under construction, with an estimated completion of Mar 2027."),
        ("operational", "Core Scientific will provide a customary completion guarantee."),
        ("operational", "Oracle will occupy the campus once construction is complete."),
        ("operational", "The county's approval steps were completed on 9 October 2026."),
        ("operational", "Phase 1 is expected to be online in 2027."),
        ("construction", "This building is predominantly full today."),
    ],
)
def test_a_forecast_or_a_lookalike_does_not_state_the_phase(phase, sentence):
    assert not crawl._stated_in("phase", phase, sentence)


def test_a_write_that_would_break_a_held_relationship_is_refused_alone(
    session, prompt, monkeypatch
):
    """Step 4.6: the record is rolled back and counted, the run goes on, and the page
    is left read-but-not-written so a re-read after the fix writes it."""
    from tracker import invariants

    def refuse(session_, record, **_kwargs):
        raise invariants.HeldBroken(None, [])

    monkeypatch.setattr(crawl, "upsert_record", refuse)
    report = crawl.run(
        session,
        [URL],
        fetcher=FakeFetcher({URL: fetched()}),
        extractor=FakeLLM([canned("llm_response_microsoft_wi.json")]),
        run_id="held",
    )
    assert (report.held_refused, report.written) == (1, 0)
    assert ("refused: would break a held relationship", 1) in report.as_rows()
    row = session.scalar(select(IngestUrl))
    assert row.status == "parse_error" and "write refused" in (row.error or "")
    assert session.scalar(select(func.count()).select_from(Project)) == 0


def test_a_read_stops_at_the_spend_ceiling_and_says_so(session, tmp_path, monkeypatch, caplog):
    """The night's money is asked about before each article; once spent, nothing
    more is read, and the run says how many it left."""
    ledger = tmp_path / "night.spend"
    ledger.write_text(
        "2026-09-26T12:00:00Z\t1\tingest\tdeepseek-flash\t0\t9000000\t0\t0\n", encoding="utf-8"
    )
    monkeypatch.setenv("TRACKER_SPEND_LEDGER", str(ledger))
    monkeypatch.setenv("TRACKER_SPEND_CEILING_CNY", "1")
    get_settings.cache_clear()
    second = URL + "?b"
    llm = FakeLLM([canned("llm_response_microsoft_wi.json")] * 2)
    with caplog.at_level("WARNING"):
        report = crawl.run(
            session,
            [URL, second],
            fetcher=FakeFetcher({URL: fetched(), second: fetched(second)}),
            extractor=llm,
            settings=get_settings(),
        )
    assert llm.seen == [], "nothing was read past the ceiling"
    assert report.not_read_ceiling == 2
    assert ("not read: spend ceiling reached", 2) in report.as_rows()
    assert "spend ceiling reached" in caplog.text


# --- a new row needs a size, money figure or online date --------------------

_BARE = "https://example.test/acme-springfield-announced"
_SIZED = "https://example.test/acme-springfield-300mw"
_BARE_TEXT = (
    "Acme Data announced plans for a data center campus in Springfield, Ohio. " * 8
    + "City officials welcomed the news."
)
_SIZED_TEXT = (
    "Acme Data will build a 300 MW data center campus in Springfield, Ohio. " * 8
    + "Construction is expected to begin next year."
)


def _acme(evidence: list[dict], **fields) -> str:
    return json.dumps(
        {
            "projects": [
                {
                    "name": "Acme Springfield Campus",
                    "company": "Acme Data",
                    "city": "Springfield",
                    "state": "OH",
                    **fields,
                    "evidence": evidence,
                }
            ]
        }
    )


_BARE_REPLY = _acme([])
_SIZED_REPLY = _acme(
    [{"field": "mw_planned", "quote": "Acme Data will build a 300 MW data center campus"}],
    mw_planned=300,
)


def test_a_bare_announcement_starts_no_row_and_is_kept_as_a_lead(session):
    from tracker.models import ProjectLead

    report = crawl.run(
        session,
        [_BARE],
        fetcher=FakeFetcher({_BARE: fetched(url=_BARE, markdown=_BARE_TEXT)}),
        extractor=FakeLLM([_BARE_REPLY]),
    )

    assert report.inserted == 0
    assert report.thin_new == 1
    assert session.scalar(select(func.count()).select_from(Project)) == 0
    lead = session.scalar(select(ProjectLead))
    assert lead.url == _BARE and lead.attached_at is None
    assert ("not created: no size, money or online date", 1) in report.as_rows()


def test_a_quoted_size_starts_the_row(session):
    report = crawl.run(
        session,
        [_SIZED],
        fetcher=FakeFetcher({_SIZED: fetched(url=_SIZED, markdown=_SIZED_TEXT)}),
        extractor=FakeLLM([_SIZED_REPLY]),
    )

    assert report.inserted == 1
    assert session.scalar(select(Project.mw_planned)) == 300


def test_a_bare_mention_of_a_campus_already_held_still_lands_on_it(session):
    from tracker.dedup import dedup_key

    held = Project(
        name="Acme Springfield Campus",
        company="Acme Data",
        city="Springfield",
        state="OH",
        dedup_key=dedup_key("Acme Data", "Springfield", None, "OH"),
        phase="announced",
        confidence=1,
    )
    session.add(held)
    session.flush()

    report = crawl.run(
        session,
        [_BARE],
        fetcher=FakeFetcher({_BARE: fetched(url=_BARE, markdown=_BARE_TEXT)}),
        extractor=FakeLLM([_BARE_REPLY]),
    )

    assert report.thin_new == 0
    assert session.scalar(
        select(func.count()).select_from(Source).where(Source.project_id == held.id)
    )


def test_the_kept_article_is_read_onto_the_row_a_later_article_starts(session):
    from tracker.models import ProjectLead

    crawl.run(
        session,
        [_BARE],
        fetcher=FakeFetcher({_BARE: fetched(url=_BARE, markdown=_BARE_TEXT)}),
        extractor=FakeLLM([_BARE_REPLY]),
    )
    fetcher = FakeFetcher(
        {
            _SIZED: fetched(url=_SIZED, markdown=_SIZED_TEXT),
            _BARE: fetched(url=_BARE, markdown=_BARE_TEXT),
        }
    )
    report = crawl.run(
        session, [_SIZED], fetcher=fetcher, extractor=FakeLLM([_SIZED_REPLY, _BARE_REPLY])
    )

    row = session.scalar(select(Project))
    cited = set(session.scalars(select(Source.url).where(Source.project_id == row.id)))
    assert cited == {_SIZED, _BARE}
    assert report.leads_read == 1
    lead = session.scalar(select(ProjectLead))
    assert lead.attached_to == row.id and lead.attached_at is not None


def test_an_unquoted_size_does_not_start_a_row():
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.upsert import states_a_figure

    def record(unconfirmed: frozenset[str]) -> IngestRecord:
        return IngestRecord(
            project={"company": "Acme Data", "city": "Springfield", "state": "OH"},
            sources=[
                SourceRecord(
                    url=_SIZED,
                    source_type="news",
                    fetched_at=NOW,
                    claims={"mw_planned": 300, "first_announced": dt.date(2026, 12, 1)},
                    unconfirmed=unconfirmed,
                )
            ],
        )

    assert states_a_figure(record(frozenset()))
    assert not states_a_figure(record(frozenset({"mw_planned"})))
