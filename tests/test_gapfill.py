"""Agent-backed gap filling: the fact must arrive as a citation, not a column.

Why this path exists at all: `fields_present` is the sole condition holding 283 of
437 rows at T1 on the live database. Every other T2 condition passes on all of
them, so nothing in `logic resolve` or `duplicates resolve` can move one — they are
not wrong, they are empty.

The two properties that matter here are
`test_a_filled_field_survives_a_recompute` (a value stored as a claim is durable,
where an assigned column is not) and `test_a_value_without_a_real_quote_is_refused`
(this must not become `infer` with a search engine attached).
"""

from __future__ import annotations

import datetime as dt
import json
from unittest import mock

import pytest

from tracker import gapfill
from tracker.llm import LLMReply, ToolCall
from tracker.models import Project, Source, utcnow

_ARTICLE = (
    "Vantage Data Centers said its Port Washington campus in Ozaukee County will "
    "reach 1,400 MW at full build-out, representing a total investment of "
    "$2.5 billion across the site. The first hall is expected online in 2027. "
    "The company named OpenAI as the anchor tenant for the campus."
)

_URL = "https://example.test/port-washington"


@pytest.fixture
def thin(session):
    """A real row with an identity, one citation, and empty measurables."""
    project = Project(
        name="Port Washington Campus",
        company="Vantage Data Centers",
        city="Port Washington",
        county="Ozaukee",
        state="WI",
        dedup_key="vantage|city:port washington|WI",
        phase="construction",
    )
    session.add(project)
    session.flush()
    session.add(
        Source(
            project_id=project.id,
            url="https://example.test/announcement",
            source_type="trade_press",
            excerpt="Vantage announced a campus in Port Washington.",
        )
    )
    session.flush()
    return project


@pytest.fixture
def cached(tmp_path, monkeypatch):
    """`_ARTICLE` where `read_article` will find it without a fetch."""
    from tracker import agent
    from tracker.ingest.fetch import cache_path

    cache_path(_URL, tmp_path).write_text(_ARTICLE, encoding="utf-8")
    real = agent.evidence_toolkit
    monkeypatch.setattr(
        agent,
        "evidence_toolkit",
        lambda s, **kw: real(s, cache_dir=tmp_path, allow_search=kw.get("allow_search", True)),
    )
    return tmp_path


class _Model:
    """Reads the article, then reports whatever facts it was built with, every run."""

    def __init__(self, *facts, read: str | None = _URL, tool: str = "record_facts"):
        self.facts, self.read, self.tool = list(facts), read, tool
        self.answers = 0

    def converse(self, *, system, messages, tools=None, max_tokens=None):
        if len(messages) == 1 and self.read:
            args = {"url": self.read}
            return LLMReply(
                text="",
                tool_calls=(
                    ToolCall(
                        id="r", name="read_article", arguments=args, raw_arguments=json.dumps(args)
                    ),
                ),
            )
        self.answers += 1
        args = (
            {"facts": self.facts, "reason": "found in the operator's own release"}
            if self.tool == "record_facts"
            else {"reason": "nobody has published a capacity figure"}
        )
        return LLMReply(
            text="",
            tool_calls=(
                ToolCall(id="f", name=self.tool, arguments=args, raw_arguments=json.dumps(args)),
            ),
        )


# --- the property this path exists for ---------------------------------------


def test_a_filled_field_survives_a_recompute(session, thin, cached):
    """Stored as a claim on a citation, so `backfill derive` re-derives it rather
    than reverting it. An assigned column would not survive — see
    `test_triage.py::test_assigning_the_column_does_not_survive`."""
    from tracker.upsert import recompute_from_sources

    model = _Model(
        {
            "field": "mw_planned",
            "value": 1400,
            "url": _URL,
            "quote": (
                "Vantage Data Centers said its Port Washington campus in Ozaukee "
                "County will reach 1,400 MW at full build-out"
            ),
        }
    )

    out = gapfill.fill(session, thin, extractor=model)

    assert out.verdict == "filled", (out.note, out.refused)
    assert thin.mw_planned == 1400.0

    recompute_from_sources(session, thin)
    assert thin.mw_planned == 1400.0, "the filled value did not survive a re-derive"


def test_the_fact_is_stored_as_a_quote_backed_citation(session, thin, cached):
    """The quote is what makes the value `reported` rather than `inferred`, and
    `capex` does not sum `inferred`."""
    model = _Model(
        {
            "field": "mw_planned",
            "value": 1400,
            "url": _URL,
            "quote": "Port Washington campus in Ozaukee County will reach 1,400 MW at full",
        }
    )

    out = gapfill.fill(session, thin, extractor=model)
    assert out.verdict == "filled", (out.note, out.refused)

    added = next(s for s in thin.sources if s.url == _URL)
    assert json.loads(added.claims)["mw_planned"] == 1400
    assert "mw_planned" in (added.fields or ""), "not counted as a quote-backed field"


def test_the_agent_looks_for_investment_and_never_sets_it(session, thin, cached):
    """Against the verified answers every investment figure this path had set was
    wrong, 0 of 5, on 2026-11-11. Not asking it at all cost more: nothing could mark
    investment searched out, which held 928 rows below T2 on 2026-12-17. So it is
    asked, and a figure it finds is kept on the citation and set nowhere."""
    from tracker import attempts

    asked = gapfill.question(thin)
    assert "investment_usd" in asked.wanted

    model = _Model(
        {
            "field": "investment_usd",
            "value": 2500000000,
            "url": _URL,
            "quote": "representing a total investment of $2.5 billion across the site",
        }
    )
    out = gapfill.fill(session, thin, extractor=model, gaps=["investment_usd"])
    assert thin.investment_usd is None
    assert "investment_usd" in out.missed, (
        "a figure it may not set is still a look that set nothing"
    )
    assert out.verdict == "kept" and out.refused == []
    assert any("kept as evidence, not set" in line for line in out.kept)
    cited = [s for s in thin.sources if s.url == _URL]
    assert cited and json.loads(cited[0].claims)["investment_usd"] == 2500000000
    attempts.record(thin, list(out.missed))
    assert "investment_usd" in attempts.attempts(thin)


def test_an_investment_figure_the_agent_set_before_is_left_out_of_the_merge(session, thin):
    """Its citation stays as evidence; its figure no longer sets the field."""
    from tracker.models import Source
    from tracker.upsert import recompute_from_sources

    session.add(
        Source(
            project_id=thin.id,
            url="https://example.test/agent-estimate",
            source_type="trade_press",
            claims=json.dumps({"investment_usd": 25_000_000_000}),
            fields="investment_usd",
            quotes=json.dumps(
                {"investment_usd": "Total investment is estimated to exceed $25 billion."}
            ),
            extractor="gapfill-agent-v1",
        )
    )
    session.flush()
    recompute_from_sources(session, thin)
    assert thin.investment_usd is None


# --- a figure it may not set, in the pass the night runs ---------------------------
#
# `fill` above keeps such a find. The night runs `fill_rows`, which rolled it back as
# "unusable" from 2026-12-18: no evidence, no look on record, and the row came back the
# next night at full price. So these go through `fill_rows`, a night at a time.

_COST = {
    "field": "investment_usd",
    "value": 2500000000,
    "url": _URL,
    "quote": "representing a total investment of $2.5 billion across the site",
}
_CAPACITY = {
    "field": "mw_planned",
    "value": 1400,
    "url": _URL,
    "quote": "Port Washington campus in Ozaukee County will reach 1,400 MW at full",
}


def _night(session, project, model, *fields: str, same: bool = False) -> gapfill.Row:
    """One night's pass over the one row, asked about `fields` until asked twice. Each call
    is a night after the last, or with `same` the next pass of that same night."""
    nights = session.info["nights"] = session.info.get("nights", 0) + (not same)
    now = utcnow() + dt.timedelta(days=nights)
    with mock.patch("tracker.models.utcnow", lambda: now):
        got = gapfill.fill_rows(
            session, [project.id], extractor=model, only_fields=fields, max_attempts=2
        )
    session.refresh(project)
    return got.results[0]


def _looks(project) -> dict[str, int]:
    from tracker import attempts

    return {name: found.attempts for name, found in attempts.attempts(project).items()}


def _claim(source, name: str = "investment_usd"):
    """What a citation claims for a field, and why the claim is 待确认, if it is."""
    return (
        json.loads(source.claims or "{}").get(name),
        json.loads(source.unconfirmed_reasons or "{}").get(name),
    )


def _read(session, project, value=None, why=None, *, url=_URL, quote=None, **more) -> Source:
    """A citation the article reader wrote: its investment claim, refused for `why`."""
    claims = {**more, **({"investment_usd": value} if value else {})}
    source = Source(
        project_id=project.id,
        url=url,
        source_type="trade_press",
        claims=json.dumps(claims, sort_keys=True),
        quotes=json.dumps({"investment_usd": quote}) if quote else None,
        fields=",".join(more) or None,
        unconfirmed_fields="investment_usd" if why else None,
        unconfirmed_reasons=json.dumps({"investment_usd": why}) if why else None,
        extractor="crawl:extract-v1@f49e83e1:reader:httpx",
    )
    session.add(source)
    session.commit()
    session.refresh(project)
    return source


def _said(session, project) -> tuple[str, str]:
    """What the console and `tracker clean` say of the empty investment."""
    from tracker import clean
    from tracker.webui.dataset import _nulls

    held = _nulls(project)["investment_usd"]
    return held["status"], clean.card(session, project).by_key["fields_published"].detail


def test_a_find_it_may_not_set_is_kept_and_two_looks_close_the_question(session, thin, cached):
    """Plano Expansion's $11M was found and thrown away eight times in five nights."""
    from tracker import clean
    from tracker.gaps import t2_gaps
    from tracker.upsert import recompute_from_sources
    from tracker.webui.dataset import _nulls

    model = _Model(_COST)
    first = _night(session, thin, model, "investment_usd")
    assert (first.filled.verdict, first.landed, first.unlanded) == ("kept", (), ())
    assert _looks(thin) == {"investment_usd": 1}
    assert "investment_usd" in t2_gaps(thin), "one look is not enough"

    assert _night(session, thin, model, "investment_usd").filled.verdict == "kept"
    third = _night(session, thin, model, "investment_usd")
    assert (third.asked, third.filled, model.answers) == ((), None, 2), "asked a third time"
    assert _looks(thin) == {"investment_usd": 2}

    (cited,) = [s for s in thin.sources if s.url == _URL]
    assert _claim(cited) == (2500000000, "agent_only")
    assert "$2.5 billion" in json.loads(cited.quotes)["investment_usd"]
    recompute_from_sources(session, thin)
    assert thin.investment_usd is None, "the merge took a figure the agent may not set"

    # Answered as far as T2 asks, and both surfaces say a figure was seen.
    assert "investment_usd" not in t2_gaps(thin)
    held = _nulls(thin)["investment_usd"]
    assert held["status"] == "unconfirmed_find" and "$2.5B" in held["reason"]
    searched_out = clean.card(session, thin).by_key["fields_published"]
    assert searched_out.detail == "found, not confirmed: investment_usd"


def test_a_find_it_may_not_set_beside_one_it_may_keeps_both(session, thin, cached):
    out = _night(session, thin, _Model(_COST, _CAPACITY), "investment_usd", "mw_planned")

    assert (out.filled.verdict, out.landed) == ("filled", ("mw_planned",))
    assert len(out.filled.kept) == 1 and out.filled.refused == []
    assert (thin.mw_planned, thin.investment_usd) == (1400.0, None)
    (cited,) = [s for s in thin.sources if s.url == _URL]
    assert _claim(cited) == (2500000000, "agent_only")
    assert (cited.fields, cited.unconfirmed_fields) == ("mw_planned", "investment_usd")
    assert _looks(thin) == {"investment_usd": 1}, "a filled field needs no look on record"


def test_a_fact_refused_beside_the_find_costs_nothing_and_is_asked_again(session, thin, cached):
    """A bad quote says something about the answer, not about whether anybody published
    the figure; and it is no reason to lose evidence that did pass."""
    invented = {**_CAPACITY, "quote": "the campus is planned at 1,400 megawatts in three phases"}
    fields = ("expected_online", "investment_usd", "mw_planned")
    model = _Model(_COST, invented)
    out = _night(session, thin, model, *fields)

    assert (out.filled.verdict, out.filled.unproven) == ("kept", ("mw_planned",))
    assert any("not in the source text" in r for r in out.filled.refused), out.filled.refused
    (cited,) = [s for s in thin.sources if s.url == _URL]
    assert _claim(cited) == (2500000000, "agent_only")
    # The online date was asked for and not reported, as in a run that filled something.
    assert _looks(thin) == {"expected_online": 1, "investment_usd": 1}

    _night(session, thin, model, *fields)
    assert _night(session, thin, model, *fields).asked == ("mw_planned",)


def test_a_fact_refused_beside_a_stored_one_is_no_look_and_is_asked_again(session, thin, cached):
    """The run that did fill something is the one that used to count the rest as looked for."""
    invented = {
        "field": "expected_online",
        "value": "2028-01-01",
        "url": _URL,
        "quote": "the campus is due to come online at the start of 2028",
    }
    fields = ("customer", "expected_online", "mw_planned")
    out = _night(session, thin, _Model(_CAPACITY, invented), *fields)

    assert (out.filled.verdict, out.landed) == ("filled", ("mw_planned",))
    assert out.filled.unproven == ("expected_online",) and out.unlanded == ()
    # Asked for and not reported is a look; misquoted is not.
    assert _looks(thin) == {"customer": 1}

    # Not in the night's next pass, which would meet the same page; the next night.
    later = _night(session, thin, _Model(tool="nothing_found"), *fields, same=True)
    assert later.asked == ("customer",)
    assert _night(session, thin, _Model(invented), *fields).asked == ("expected_online",)
    assert _looks(thin) == {"customer": 2}


def test_a_find_quoted_wrongly_once_and_rightly_once_is_a_find(session, thin, cached):
    """5 of the 6 mixed runs of 2026-12-18 to 12-22 were this shape."""
    misquoted = {**_COST, "quote": "a $2.5 billion investment, the county executive confirmed"}
    for facts in ((misquoted, _COST), (_COST, misquoted)):
        out = _night(session, thin, _Model(*facts), "investment_usd").filled
        assert (out.verdict, out.missed, out.unproven) == ("kept", ("investment_usd",), ())
        assert len(out.kept) == len(out.refused) == 1


def test_a_run_whose_every_fact_failed_is_asked_again_another_night(session, thin, cached):
    """Nothing stored and nothing counted: a bad quote does not show that nobody published
    the figure. But the night's next pass asked the same row again, 22 times in five
    nights, 14 of them to fail the same way. It rests until the next night."""
    from tracker import attempts
    from tracker.gaps import t2_gaps
    from tracker.ingest import enrich

    model = _Model({**_COST, "value": 9000000000})
    fields = ("expected_online", "investment_usd")
    for night in (1, 2, 3):
        out = _night(session, thin, model, *fields)
        assert (out.asked, out.filled.verdict) == (fields, "unusable")
        again = _night(session, thin, model, *fields, same=True)
        assert (again.asked, again.filled, model.answers) == ((), None, night)
    assert (_looks(thin), len(thin.sources)) == ({}, 1)
    assert "investment_usd" in t2_gaps(thin), "it counts toward nothing"
    assert sum("gave no usable answer" in line for line in thin.notes.splitlines()) == 2

    # The row is not chosen either, neither for that field nor by a pass of rows not asked.
    tonight = utcnow() + dt.timedelta(days=session.info["nights"])
    with mock.patch("tracker.models.utcnow", lambda: tonight):
        assert not enrich.pursuable(thin, max_attempts=2, fields={"investment_usd"})
        assert "investment_usd" in enrich.pursuable(thin, max_attempts=0), "0 asks every time"
        assert thin.id in enrich.select_projects(session, 5, toward_t2=True), "its other gaps"
    assert attempts.asked_since(thin, tonight.date())
    assert not attempts.asked_since(thin, tonight.date() + dt.timedelta(days=1))

    # A real look, once there is one, is counted from one.
    _night(session, thin, _Model(tool="nothing_found"), "investment_usd")
    assert _looks(thin) == {"investment_usd": 1}
    assert "gave no usable answer for `investment_usd`" not in thin.notes


def test_a_provider_error_is_not_a_look(session, thin, cached):
    """The call failed, so nobody looked: rolled back, and asked again the same night. Held
    like an answer that could not be used, an outage in one pass would cost the next too."""
    from tracker.llm import LLMError

    class Down(_Model):
        def converse(self, **said):
            if len(said["messages"]) > 1:
                raise LLMError("HTTP 503")
            return super().converse(**said)

    out = _night(session, thin, Down(_COST), "investment_usd")
    assert (out.filled.verdict, out.filled.kept) == ("error", [])
    assert (_looks(thin), len(thin.sources)) == ({}, 1)

    again = _night(session, thin, _Model(_COST), "investment_usd", same=True)
    assert again.filled.verdict == "kept"


def test_a_refused_search_leaves_only_the_find_on_record(session, thin, monkeypatch):
    """The figure it found in a page it could read is a look. The field its refused
    searches were for was never looked for, as when it finds nothing at all."""
    from tracker import agent

    def run(*_a, **_k):
        return agent.AgentResult(
            outcome="answered",
            answer={"facts": [_COST]},
            tool_name="record_facts",
            steps=[
                agent.Step("read_article", {"url": _URL}, _ARTICLE),
                agent.Step("search_web", {"query": "q"}, f"{agent.SEARCH_REFUSED} the night's cap"),
            ],
        )

    monkeypatch.setattr(agent, "run", run)
    out = _night(session, thin, object(), "expected_online", "investment_usd")
    assert out.filled.verdict == "kept"
    assert _looks(thin) == {"investment_usd": 1}


@pytest.mark.parametrize(
    ("claimed", "why", "standing"),
    [
        (None, None, "agent_only"),
        (2500000000, "purchase_price", "purchase_price"),
        (2500000000, "misread", "misread"),
    ],
)
def test_a_find_in_an_article_the_row_already_cites_never_becomes_the_value(
    session, thin, cached, claimed, why, standing
):
    """It is folded into the article reader's citation, where a rule keyed on who wrote
    the citation no longer sees whose figure it is. It became the row's investment, over
    the reader's own refusal of it; 34 of 85 finds were in such an article."""
    from tracker.upsert import recompute_from_sources
    from tracker.webui.dataset import _nulls

    date = {"expected_online": "2027-01-01"}
    session.add(
        Source(
            project_id=thin.id,
            url=_URL,
            source_type="trade_press",
            claims=json.dumps({**date, **({"investment_usd": claimed} if claimed else {})}),
            quotes=json.dumps({"expected_online": "The first hall is expected online in 2027."}),
            fields="expected_online",
            unconfirmed_fields="investment_usd" if claimed else None,
            unconfirmed_reasons=json.dumps({"investment_usd": why}) if why else None,
            extractor="crawl:extract-v1@f49e83e1:reader:httpx",
        )
    )
    session.commit()
    session.refresh(thin)

    out = None
    for _ in range(2):
        out = _night(session, thin, _Model(_COST), "investment_usd")
        assert (out.filled.verdict, out.landed) == ("kept", ())
    (cited,) = [s for s in thin.sources if s.url == _URL]
    assert _claim(cited) == (2500000000, standing), "the reader's own reading was replaced"
    assert cited.extractor.startswith("crawl:") and cited.fields == "expected_online"
    recompute_from_sources(session, thin)
    assert thin.investment_usd is None
    assert _looks(thin) == {"investment_usd": 2}

    # Evidence where the reader had said nothing; where it had refused the figure, that
    # stands, and neither the report nor the console offers it as a lead.
    if why is None:
        assert out.filled.kept[0].startswith("kept as evidence, not set")
        assert _nulls(thin)["investment_usd"]["status"] == "unconfirmed_find"
    else:
        assert f"refused there ({why})" in out.filled.kept[0]
        assert _nulls(thin)["investment_usd"]["status"] == "not_stated"


@pytest.mark.parametrize("why", ["no_quote", "quote_unverified", "quote_off_target", None])
def test_a_find_brings_the_sentence_the_readers_claim_lacked(session, thin, cached, why):
    """The first reading stood here too, so the sentence was thrown away and, two looks
    later, the console said that no source had published an investment."""
    from tracker.upsert import recompute_from_sources

    cited = _read(session, thin, 2500000000, why or "no_quote", customer="OpenAI")
    if why is None:
        cited.unconfirmed_reasons = None  # a citation older than the reasons
        session.commit()

    for _ in range(2):
        out = _night(session, thin, _Model(_COST), "investment_usd")
        assert out.filled.kept[0].startswith("kept as evidence, not set: investment_usd = 25")
    assert _claim(cited) == (2500000000, "agent_only")
    assert "$2.5 billion" in json.loads(cited.quotes)["investment_usd"]
    assert (cited.fields, cited.unconfirmed_fields) == ("customer", "investment_usd")
    assert cited.extractor.startswith("crawl:"), "still the article reader's citation"
    recompute_from_sources(session, thin)
    assert thin.investment_usd is None
    assert _said(session, thin) == ("unconfirmed_find", "found, not confirmed: investment_usd")


def test_a_find_beside_another_figure_ruled_out_there_is_said_not_to_be_kept(session, thin, cached):
    """Project Jupiter, 2026-12-20: the article gives $50 billion over five years and up to
    $165 billion over thirty. The citation holds the $165 billion, ruled out, and the $50
    billion was reported as "already on that citation" and noted as "kept as evidence"."""
    from tracker.webui.dataset import _nulls

    cited = _read(session, thin, 165_000_000_000, "superseded", quote="up to $165 billion")
    for _ in range(2):
        out = _night(session, thin, _Model(_COST), "investment_usd")

    assert out.filled.kept[0].startswith(
        "not kept: that citation already holds 165,000,000,000 (superseded), and this figure is "
        "only in the row's notes: investment_usd = 2500000000"
    )
    assert _claim(cited) == (165_000_000_000, "superseded"), "a ruling is never the one to go"
    noted = [line for line in thin.notes.splitlines() if "2500000000" in line]
    assert any("agent found investment_usd = 2500000000 (which it may not set)" in n for n in noted)
    assert any("165000000000 (superseded) was kept on the citation" in n for n in noted)
    assert "kept as evidence" not in thin.notes
    assert _looks(thin) == {"investment_usd": 2}, "found and proven, so it was looked for"

    # Nothing to offer, and still not "nobody published one".
    assert _said(session, thin) == ("not_stated", "published and set aside: investment_usd")
    assert "set aside" in _nulls(thin)["investment_usd"]["reason"]


def test_a_refusal_of_another_figure_does_not_cost_the_find(session, thin, cached):
    """The price of the land says nothing of what the campus costs."""
    cited = _read(session, thin, 30_000_000, "purchase_price", quote="the land for $30 million")
    for _ in range(2):
        out = _night(session, thin, _Model(_COST), "investment_usd")
    assert out.filled.kept[0].startswith("kept as evidence, not set: investment_usd = 25")
    assert _claim(cited) == (2500000000, "agent_only")
    assert _said(session, thin)[0] == "unconfirmed_find"


def test_a_second_find_on_the_same_page_is_not_reported_as_kept(session, thin, cached):
    """The citation keeps the first; the other is named in the notes."""
    from tracker.ingest.fetch import cache_path

    said = "the first phase is under way at a cost of about $1.1 billion"
    phase = {**_COST, "value": 1_100_000_000, "quote": said}
    page = f"{_ARTICLE} Officials said {said}."
    cache_path(_URL, cached).write_text(page, encoding="utf-8")
    assert _night(session, thin, _Model(_COST), "investment_usd").filled.verdict == "kept"
    out = _night(session, thin, _Model(phase), "investment_usd").filled
    assert out.kept[0].startswith(
        "not kept: that citation already holds 2,500,000,000 (agent_only)"
    )
    (cited,) = [s for s in thin.sources if s.url == _URL]
    assert _claim(cited) == (2500000000, "agent_only")
    assert "investment_usd = 1100000000 (which it may not set)" in thin.notes


# --- a figure the row has already answered ------------------------------------------


@pytest.mark.parametrize(
    ("why", "offered"),
    [
        ("superseded", False),
        ("misread", False),
        ("purchase_price", False),
        ("covers_more", False),
        ("out_of_scale", False),
        ("no_quote", True),
        ("quote_off_target", True),
    ],
)
def test_a_figure_answered_on_another_citation_is_not_offered(session, thin, cached, why, offered):
    """Kansas City's $1 billion was ruled out on eight citations on 2026-12-20, and the agent
    found it again on a page the row did not cite: 4 of the 13 campuses that would have
    read "found, unconfirmed" showed such a figure. A missing sentence answers nothing."""
    from tracker.webui.dataset import _nulls

    _read(session, thin, 2_500_000_001, why, url="https://example.test/county-agenda")
    for _ in range(2):
        _night(session, thin, _Model(_COST), "investment_usd")
    (found,) = [s for s in thin.sources if s.url == _URL]
    assert _claim(found) == (2500000000, "agent_only"), "still evidence on its own citation"
    status, detail = _said(session, thin)
    if offered:
        assert (status, detail) == ("unconfirmed_find", "found, not confirmed: investment_usd")
    else:
        assert (status, detail) == ("not_stated", "published and set aside: investment_usd")
        assert "$" not in _nulls(thin)["investment_usd"]["reason"]


def test_another_figure_ruled_out_elsewhere_does_not_hide_the_find(session, thin, cached):
    _read(session, thin, 9_000_000_000, "misread", url="https://example.test/county-agenda")
    for _ in range(2):
        _night(session, thin, _Model(_COST), "investment_usd")
    assert _said(session, thin)[0] == "unconfirmed_find"


@pytest.mark.parametrize("filed", [True, False])
def test_a_find_struck_on_its_own_citation_is_not_offered(session, thin, cached, filed):
    """Filed `agent_only` as the pass does now, or quoted as it did until 2026-12-23."""
    from tracker.conflicts import supersede

    for _ in range(2):
        _night(session, thin, _Model(_COST), "investment_usd")
    (found,) = [s for s in thin.sources if s.url == _URL]
    if not filed:
        found.fields, found.unconfirmed_fields = "investment_usd", None
        found.unconfirmed_reasons = found.claim_meta = None
    assert _said(session, thin)[0] == "unconfirmed_find"

    assert supersede(found, "investment_usd", by="operator", reason="misread")
    assert _said(session, thin) == ("not_stated", "published and set aside: investment_usd")


# --- a find whose own sentence says it is something else ------------------------------

_SALE = {
    "field": "investment_usd",
    "value": 64_000_000,
    "url": "https://example.test/land-sale",
    "quote": "the company acquired the Port Washington property for $64 million in a sale",
}


@pytest.fixture
def sold(cached):
    """A page whose only money is what was paid for the land."""
    from tracker.ingest.fetch import cache_path

    page = f"County records show that {_SALE['quote']} that closed in May. " * 3
    cache_path(_SALE["url"], cached).write_text(page, encoding="utf-8")
    return cached


@pytest.mark.parametrize("cited", [False, True])
def test_a_find_that_is_a_purchase_price_is_filed_as_one(session, thin, sold, monkeypatch, cited):
    """NTT Hillsboro's $63.5 million bought a building. The nightly step that reads such
    sentences passes over claims that are 待确认 for another reason, so filed as only the
    agent's it would have been offered as the campus's possible cost for good."""
    from tracker import backfill
    from tracker.upsert import recompute_from_sources

    if cited:
        _read(session, thin, url=_SALE["url"], customer="OpenAI")
    for _ in range(2):
        out = _night(session, thin, _Model(_SALE, read=_SALE["url"]), "investment_usd")
    assert (out.filled.verdict, _looks(thin)) == ("kept", {"investment_usd": 2})
    assert "refused by its own sentence (purchase_price)" in out.filled.kept[0]
    (found,) = [s for s in thin.sources if s.url == _SALE["url"]]
    assert _claim(found) == (64_000_000, "purchase_price")
    assert _said(session, thin) == ("not_stated", "published and set aside: investment_usd")
    assert backfill.regate_scope(session, apply=True).money_marked == {}, "filed as it reads it"

    # The day the rule no longer reads it so, the mark comes off and the figure is still
    # one nobody but the agent vouches for, on the article reader's citation too.
    monkeypatch.setattr(backfill, "_reading", lambda *_a: None)
    assert backfill.regate_scope(session, apply=True).money_restored == 1
    assert _claim(found) == (64_000_000, "agent_only")
    assert "investment_usd" not in (found.fields or "")
    recompute_from_sources(session, thin)
    assert thin.investment_usd is None
    assert backfill.regate_scope(session, apply=True).money_restored == 0


@pytest.mark.parametrize("cited", [False, True])
def test_a_rule_made_later_reaches_a_find_already_filed(session, thin, sold, monkeypatch, cited):
    from tracker import backfill

    if cited:
        _read(session, thin, url=_SALE["url"], customer="OpenAI")
    with monkeypatch.context() as before:
        before.setattr(backfill, "_reading", lambda *_a: None)
        for _ in range(2):
            _night(session, thin, _Model(_SALE, read=_SALE["url"]), "investment_usd")
    (found,) = [s for s in thin.sources if s.url == _SALE["url"]]
    assert _claim(found) == (64_000_000, "agent_only")
    assert _said(session, thin)[0] == "unconfirmed_find"
    # As the first version of this repair left it: the reason says whose it is, and
    # nothing else on the article reader's citation does.
    found.claim_meta = None
    session.commit()

    assert backfill.regate_scope(session).money_marked == {"purchase_price": 1}, "a preview"
    assert _claim(found) == (64_000_000, "agent_only")
    assert backfill.regate_scope(session, apply=True).money_marked == {"purchase_price": 1}
    assert _claim(found) == (64_000_000, "purchase_price")
    assert _said(session, thin)[0] == "not_stated"

    monkeypatch.setattr(backfill, "_reading", lambda *_a: None)
    backfill.regate_scope(session, apply=True)
    assert _claim(found) == (64_000_000, "agent_only"), "and back, never to a quoted figure"


# --- the page is read again between the two looks --------------------------------------


class _Reader:
    """The article reader over `_ARTICLE`: the campus, its tenant, and `more` of its money."""

    def __init__(self, **more):
        self.more, self.calls = more, 0

    def complete(self, *, system, user, max_tokens=None):
        self.calls += 1
        said = {"customer": ("OpenAI", "named OpenAI as the anchor tenant for the campus")}
        said |= self.more
        project = {
            "name": "Port Washington Campus",
            "company": "Vantage Data Centers",
            "city": "Port Washington",
            "state": "WI",
            "country": "US",
            **{name: value for name, (value, _quote) in said.items()},
            "evidence": [{"field": n, "quote": quote} for n, (_v, quote) in said.items() if quote],
        }
        return LLMReply(json.dumps({"projects": [project]}), "stop", 900, 300, "fake-model")


def _harvest(session, project, reader) -> None:
    """What `enrich` does to a row before the agent is asked: read its own pages again."""
    from tracker.ingest import enrich
    from tracker.ingest.fetch import FetchResult

    class Fetcher:
        async def fetch(self, url):
            return FetchResult(
                url=url, ok=True, markdown=_ARTICLE, status=200, fetched_at=utcnow(), via="httpx"
            )

    enrich.run(
        session,
        project.id,
        fetcher=Fetcher(),
        extractor=reader,
        skip_archive=True,
        skip_search=True,
        skip_settle=True,
        max_rounds=1,
        reread=True,
    )
    session.commit()
    session.refresh(project)


_COSTS = "representing a total investment of $2.5 billion across the site"


@pytest.mark.parametrize(
    ("reads", "stands"),
    [
        ({}, (2500000000, "agent_only")),
        # The figure with no sentence, or with one that is not on the page: the agent's has.
        ({"investment_usd": (2_500_000_000, None)}, (2500000000, "agent_only")),
        ({"investment_usd": (2_500_000_000, "costing $2.5bn")}, (2500000000, "agent_only")),
        # The reader's own quoted figure is what the find was waiting for.
        ({"investment_usd": (2_500_000_000, _COSTS)}, (2500000000, None)),
    ],
)
def test_a_find_outlives_the_harvest_between_the_two_looks(session, thin, cached, reads, stands):
    """The night's real order. `enrich` reads the row's own pages before the agent is asked
    again, the agent's page among them, and that reading replaced the citation: the find
    was gone, the second look found nothing, and the console said nobody had published one."""
    from tracker.upsert import recompute_from_sources

    thin.sources.remove(next(iter(thin.sources)))
    session.commit()
    assert _night(session, thin, _Model(_COST), "investment_usd").filled.verdict == "kept"
    (cited,) = thin.sources
    cited.claim_meta = json.dumps({"investment_usd": {"modality": "contracted"}})
    session.commit()

    reader = _Reader(**reads)
    _harvest(session, thin, reader)
    assert reader.calls == 1 and cited.extractor.startswith("crawl:")
    assert json.loads(cited.claims)["customer"] == "OpenAI"
    assert _claim(cited) == stands
    assert "$2.5 billion" in json.loads(cited.quotes)["investment_usd"]
    if stands[1] is None:
        assert thin.investment_usd == 2500000000
        return
    assert json.loads(cited.claim_meta)["investment_usd"]["modality"] == "contracted"
    assert cited.unconfirmed_fields == "investment_usd", "nor did it come back as quoted"
    assert "investment_usd" not in cited.fields.split(",")

    _night(session, thin, _Model(tool="nothing_found"), "investment_usd")
    assert _looks(thin) == {"investment_usd": 2}
    assert _said(session, thin) == ("unconfirmed_find", "found, not confirmed: investment_usd")

    # The question is closed. Whatever reads the page after that leaves it there as well.
    before = (cited.claims, cited.quotes, cited.claim_meta, cited.unconfirmed_reasons)
    _harvest(session, thin, reader)
    after = (cited.claims, cited.quotes, cited.claim_meta, cited.unconfirmed_reasons)
    assert (reader.calls, after) == (2, before)
    recompute_from_sources(session, thin)
    assert thin.investment_usd is None


def test_a_struck_find_stays_struck_when_its_page_is_read_again(session, thin, cached):
    """A person ruled it out. Read again by somebody who says nothing of the money, the
    claim went and the ruling with it, and the next page to print the figure was a lead."""
    from tracker.conflicts import ruling_of, supersede

    _night(session, thin, _Model(_COST), "investment_usd")
    (found,) = [s for s in thin.sources if s.url == _URL]
    supersede(found, "investment_usd", by="operator", reason="misread")
    session.commit()

    _harvest(session, thin, _Reader())
    assert _claim(found) == (2500000000, "misread")
    assert ruling_of(found, "investment_usd").by == "operator"


def test_the_article_readers_own_reading_of_the_page_confirms_the_find(session, thin, cached):
    """What the console tells a reader the figure waits for. Enrich reads a row's own
    citations again, so the article reader gets to the agent's page the next time."""
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.models import utcnow
    from tracker.upsert import upsert_record

    _night(session, thin, _Model(_COST), "investment_usd")
    where = {"company": thin.company, "city": thin.city, "state": thin.state, "name": thin.name}
    read = SourceRecord(
        url=_URL,
        source_type="trade_press",
        fetched_at=utcnow(),
        claims={"investment_usd": _COST["value"]},
        quotes={"investment_usd": _COST["quote"]},
        extractor="crawl:extract-v1@f49e83e1:reader:httpx",
    )
    upsert_record(session, IngestRecord(project=where, sources=[read]), route_to=thin.id)

    assert thin.investment_usd == 2500000000
    (cited,) = [s for s in thin.sources if s.url == _URL]
    assert _claim(cited) == (2500000000, None)


def test_the_page_does_not_mark_a_figure_it_may_not_set_as_the_one_kept(session, thin, cached):
    """The project page's list of claims reads the fact table, which did not know the
    rule: on 2026-12-23 it marked the agent's figure as the one kept on 20 campuses that
    hold another or none. One citation is as this pass writes it now, one as it did."""
    from tracker import facts
    from tracker.export import _claims_json

    _night(session, thin, _Model(_COST), "investment_usd")
    thin.sources.append(
        Source(
            url="https://example.test/agent-estimate",
            source_type="trade_press",
            claims=json.dumps({"investment_usd": 9_000_000_000}),
            fields="investment_usd",
            extractor="gapfill-agent-v1",
        )
    )
    session.flush()
    facts.rebuild(session, thin)

    listed = _claims_json(thin)["investment_usd"]["claims"]
    assert {(c["value"], c["is_winner"]) for c in listed} == {
        (2_500_000_000, False),
        (9_000_000_000, False),
    }


def test_the_page_never_explains_a_choice_over_a_figure_that_was_not_in_the_running(
    session, thin, cached
):
    """DC Blox Conyers, 2026-12-23: beside $800 million kept, "kept the newer reading
    (2026-09-15 over 2026-10-05)" was said of the search agent's $1.176 billion, the later
    of the two dates being the one that lost. The figure was never weighed."""
    from tracker import facts
    from tracker.export import _claims_json
    from tracker.upsert import recompute_from_sources

    def sentence(**changes):
        for name, value in changes.items():
            setattr(found, name, value)
        session.flush()
        recompute_from_sources(session, thin)
        facts.rebuild(session, thin)
        env = _claims_json(thin)["investment_usd"]
        assert "why" not in env and "decided_by" not in env
        return env["set_aside"]

    _night(session, thin, _Model(_COST), "investment_usd")
    (found,) = [s for s in thin.sources if s.url == _URL]
    kept = _read(session, thin, 800_000_000, url="https://example.test/county", quote="$800M")
    kept.fields = "investment_usd"
    only_agent = (
        "Not weighed against it: 1 found only by the search agent, which may not set this field."
    )
    assert sentence() == only_agent
    assert thin.investment_usd == 800_000_000
    # As the agent's citations were written until 2026-12-23, and once it is ruled out.
    old = {"unconfirmed_fields": None, "unconfirmed_reasons": None, "fields": "investment_usd"}
    assert sentence(**old) == only_agent
    ruled = {
        "unconfirmed_fields": "investment_usd",
        "unconfirmed_reasons": json.dumps({"investment_usd": "misread"}),
    }
    assert sentence(**ruled) == "Not weighed against it: 1 ruled out."

    # With the other one refused too, none is kept and nothing "won".
    kept.unconfirmed_fields, kept.fields = "investment_usd", None
    kept.unconfirmed_reasons = json.dumps({"investment_usd": "purchase_price"})
    assert sentence() == (
        "None of these is used: 1 refused as not this campus's figure; 1 ruled out."
    )


def test_a_fact_added_to_a_citation_leaves_its_tranches_ruled_out(session, thin, cached):
    """An operator ruled this article's tranches out of the row. Adding a fact to the
    citation dropped the ruling, and the tranches came back."""
    from tracker import blocks

    cited = Source(
        project_id=thin.id,
        url=_URL,
        source_type="trade_press",
        claims=json.dumps({"customer": "OpenAI"}),
        fields="customer",
        blocks=json.dumps([{"label": "Phase 2", "mw": 700, "status": "planned"}]),
        extractor="crawl:extract-v1@f49e83e1:reader:httpx",
    )
    session.add(cited)
    session.flush()
    blocks.rule_out(cited, by="operator", reason="misread")
    session.commit()
    session.refresh(thin)

    _night(session, thin, _Model(_COST, _CAPACITY), "investment_usd", "mw_planned")
    assert thin.mw_planned == 1400.0
    assert blocks.ruled_out(cited)
    assert thin.blocks == []


def test_a_year_the_agent_found_is_stored_as_a_year(session, thin, cached):
    """ "online in 2027" arrives as 2027-01-01. Without the precision the row read it
    as a promised New Year's Day, overdue the morning 2027 began (2026-10-13)."""
    model = _Model(
        {
            "field": "expected_online",
            "value": "2027-01-01",
            "url": _URL,
            "quote": "The first hall is expected online in 2027.",
        }
    )

    out = gapfill.fill(session, thin, extractor=model)
    assert out.verdict == "filled", (out.note, out.refused)

    added = next(s for s in thin.sources if s.url == _URL)
    assert json.loads(added.claim_meta)["expected_online"] == {"date_precision": "year"}
    assert thin.expected_online_precision == "year"


def test_several_facts_from_one_article_become_one_citation(session, thin, cached):
    """Independence is counted by domain, so three citations for one article would
    look like three sources agreeing."""
    model = _Model(
        {
            "field": "mw_planned",
            "value": 1400,
            "url": _URL,
            "quote": "Port Washington campus in Ozaukee County will reach 1,400 MW at full",
        },
        {
            "field": "expected_online",
            "value": "2027-01-01",
            "url": _URL,
            "quote": "The first hall is expected online in 2027.",
        },
        {
            "field": "customer",
            "value": "OpenAI",
            "url": _URL,
            "quote": "The company named OpenAI as the anchor tenant for the campus",
        },
    )

    out = gapfill.fill(session, thin, extractor=model)

    assert out.verdict == "filled", (out.note, out.refused)
    assert len(out.stored) == 3
    assert sum(1 for s in thin.sources if s.url == _URL) == 1


def test_an_article_the_row_already_cites_keeps_what_it_said(session, thin, cached):
    """The agent's facts are a second reading of that article, not a re-read of it.

    A re-read replaces a citation's claims, which is right when the whole article
    was read again. The agent reports only the gaps it came for, so replacing
    erased every other claim the citation made, and a value those claims were the
    only evidence for was cleared at the next derive.
    """
    from tracker.upsert import recompute_from_sources

    session.add(
        Source(
            project_id=thin.id,
            url=_URL,
            source_type="trade_press",
            excerpt=_ARTICLE[:200],
            claims=json.dumps({"customer": "OpenAI"}),
            quotes=json.dumps(
                {"customer": "The company named OpenAI as the anchor tenant for the campus"}
            ),
            fields="customer",
        )
    )
    session.flush()
    recompute_from_sources(session, thin)
    assert thin.customer == "OpenAI"

    model = _Model(
        {
            "field": "mw_planned",
            "value": 1400,
            "url": _URL,
            "quote": "Port Washington campus in Ozaukee County will reach 1,400 MW at full",
        }
    )
    out = gapfill.fill(session, thin, extractor=model)

    assert out.verdict == "filled", (out.note, out.refused)
    cited = [s for s in thin.sources if s.url == _URL]
    assert len(cited) == 1
    claims = json.loads(cited[0].claims)
    assert claims["customer"] == "OpenAI", "the citation's own claim was replaced"
    assert claims["mw_planned"] == 1400
    assert set((cited[0].fields or "").split(",")) == {"customer", "mw_planned"}

    recompute_from_sources(session, thin)
    assert (thin.customer, thin.mw_planned) == ("OpenAI", 1400.0)


# --- the refusals, which are the whole safety argument -----------------------


def test_a_value_without_a_real_quote_is_refused(session, thin, cached):
    """Otherwise this is `infer` with a search engine bolted on."""
    model = _Model(
        {
            "field": "mw_planned",
            "value": 900,
            "url": _URL,
            "quote": "the campus is planned at 900 megawatts across three phases",
        }
    )

    out = gapfill.fill(session, thin, extractor=model)

    assert out.verdict == "unusable"
    assert thin.mw_planned is None
    assert any("not in the source text" in r for r in out.refused), out.refused


def test_a_quote_from_a_url_the_run_never_read_is_refused(session, thin, cached):
    """A search snippet is not a document. The quote is checked against what the
    run actually fetched."""
    model = _Model(
        {
            "field": "mw_planned",
            "value": 1400,
            "url": "https://example.test/never-opened",
            "quote": "will reach 1,400 MW at full build-out across the whole campus",
        }
    )

    out = gapfill.fill(session, thin, extractor=model)

    assert out.verdict == "unusable"
    assert any("never read" in r for r in out.refused), out.refused


def test_a_short_quote_is_refused(session, thin, cached):
    """ "1,400 MW" appears in every article about a 1,400 MW site."""
    model = _Model({"field": "mw_planned", "value": 1400, "url": _URL, "quote": "1,400 MW"})

    out = gapfill.fill(session, thin, extractor=model)

    assert out.verdict == "unusable"
    assert any("under" in r for r in out.refused), out.refused


def test_an_unusable_value_is_refused_rather_than_coerced(session, thin, cached):
    model = _Model(
        {
            "field": "mw_planned",
            "value": "about a gigawatt",
            "url": _URL,
            "quote": "Port Washington campus in Ozaukee County will reach 1,400 MW at full",
        }
    )

    out = gapfill.fill(session, thin, extractor=model)

    assert out.verdict == "unusable"
    assert thin.mw_planned is None
    assert any("not a usable mw_planned" in r for r in out.refused), out.refused


def test_a_real_quote_that_does_not_state_the_value_is_refused(session, thin, cached):
    """Being in the article is not the same as stating the figure.

    This path checked only that the sentence was published. `crawl.evidence_gate`
    also runs `_stated_in`, so without that an agent could cite a real sentence
    from a real article and attach a number the sentence never mentions — and it
    then landed in `claims` with no 待确认 marker, which `upsert.derive_fields`
    counts as quote-backed: it raises confidence, counts toward "9 of 12", and
    takes the field off the worklist, so the right value has to be found again at
    full price or never is.
    """
    model = _Model(
        {
            "field": "mw_planned",
            "value": 900,
            "url": _URL,
            "quote": (
                "Vantage Data Centers said its Port Washington campus in Ozaukee County "
                "will reach 1,400 MW at full build-out, representing a total investment "
                "of $2.5 billion across the site."
            ),
        }
    )

    out = gapfill.fill(session, thin, extractor=model)

    assert out.verdict == "unusable"
    assert thin.mw_planned is None
    assert any("does not state" in r for r in out.refused), out.refused


def test_a_phase_the_agent_writes_is_normalised(session, thin, cached):
    """Every other ingest path normalises before storing, so a model writing
    "Cancelled" arrived here as a string outside `vocab.PHASES` — and
    `upsert._resolve_ladder` compares by exact membership, so the terminal stop
    was ignored and the row kept its old phase while `source.claims` and
    `source.fields` both said otherwise. `phase` is a `CLAIM_OWNED_FIELD`, so
    nothing downstream complained."""
    from tracker.vocab import PHASES

    for written, expected in (("Cancelled", "cancelled"), ("Operational", "operational")):
        assert gapfill._coerce("phase", written) == expected
        assert expected in PHASES
    assert gapfill._coerce("phase", "construction halted") == "paused"
    assert gapfill._coerce("phase", "banana") is None, "a phase the vocabulary lacks is refused"


def test_a_phase_the_agent_writes_reaches_the_evidence_gate():
    """The two halves together: normalised, then checked against the wording.

    Before, "Cancelled" never reached the gate at all. It was stored as a string
    outside `vocab.PHASES`, and `upsert._resolve_ladder` compares by exact
    membership, so the terminal stop was ignored and the row kept its old phase
    while `source.claims` and `source.fields` both said otherwise.
    """
    from tracker.ingest.crawl import _stated_in

    value = gapfill._coerce("phase", "Cancelled")
    assert value == "cancelled"
    assert _stated_in("phase", value, "The company has cancelled the project.")
    assert not _stated_in("phase", value, "The company announced the project.")


def test_a_field_that_is_not_a_gap_is_not_overwritten(session, thin, cached):
    thin.mw_planned = 500.0
    session.flush()

    model = _Model(
        {
            "field": "mw_planned",
            "value": 1400,
            "url": _URL,
            "quote": "Port Washington campus in Ozaukee County will reach 1,400 MW at full",
        }
    )

    out = gapfill.fill(session, thin, extractor=model, gaps=["expected_online"])

    assert out.verdict == "unusable"
    assert thin.mw_planned == 500.0
    assert any("not a gap" in r for r in out.refused), out.refused


def test_an_identity_field_cannot_be_filled_this_way(session, thin, cached):
    """Identity is never overwritten once set, so a citation claiming it would
    change nothing and only look like it had."""
    assert "company" not in gapfill.FILLABLE_FIELDS
    assert "name" not in gapfill.FILLABLE_FIELDS
    assert "blocker" not in gapfill.FILLABLE_FIELDS


# --- absence is an answer ----------------------------------------------------


def test_nothing_found_is_recorded_as_a_real_answer(session, thin, cached):
    model = _Model(tool="nothing_found")

    out = gapfill.fill(session, thin, extractor=model)

    assert out.verdict == "nothing"
    assert "nobody has published" in out.note
    assert thin.mw_planned is None


def test_a_row_with_no_gaps_costs_nothing(session, thin):
    """No call is made at all — the cheapest possible outcome."""

    class _Never:
        def converse(self, **_kwargs):
            raise AssertionError("should not have called the model")

    out = gapfill.fill(session, thin, extractor=_Never(), gaps=[])

    assert out.verdict == "nothing"
    assert out.prompt_tokens == 0


def test_a_run_whose_searches_the_cap_refused_retires_nothing(session, thin, monkeypatch):
    """A search the night's cap refused never looked: "nothing found" after it is not
    evidence that nobody published the field, so no attempt is recorded."""
    from tracker import agent

    def refused(*_a, **_k):
        return agent.AgentResult(
            outcome="answered",
            answer={"reason": "no results"},
            tool_name="nothing_found",
            steps=[
                agent.Step("search_web", {"query": "q"}, f"{agent.SEARCH_REFUSED} the night's cap")
            ],
        )

    monkeypatch.setattr(agent, "run", refused)
    out = gapfill.fill(session, thin, extractor=object(), gaps=["mw_planned"])
    assert out.verdict == "error" and out.missed == ()


def test_a_searched_out_investment_reads_not_stated_or_a_figure_seen(session, thin):
    """Two looks that set nothing are an answer, and the console says which one."""
    from tracker import attempts
    from tracker.models import Source
    from tracker.webui.dataset import _nulls

    attempts.record(thin, ["investment_usd"])
    attempts.record(thin, ["investment_usd"])
    assert _nulls(thin)["investment_usd"]["status"] == "not_stated"
    assert "No investment stated" in _nulls(thin)["investment_usd"]["reason"]

    thin.sources.append(
        Source(
            url="https://example.test/agent-estimate",
            source_type="trade_press",
            claims=json.dumps({"investment_usd": 25_000_000_000}),
            fields="investment_usd",
            extractor="gapfill-agent-v1",
        )
    )
    seen = _nulls(thin)["investment_usd"]
    assert seen["status"] == "unconfirmed_find"
    assert "$25.0B" in seen["reason"]


@pytest.mark.parametrize(
    ("field", "claimed"), [("expected_online", "2027-01-01"), ("mw_planned", 250.0)]
)
def test_a_searched_out_date_or_capacity_reads_not_stated_whatever_the_agent_claimed(
    session, thin, field, claimed
):
    """The agent sets these itself, so a claim of its that set nothing was ruled out.

    One such date, formatted as money, kept the console's Projects table from loading
    at all from 2026-12-18; one such capacity read "$0M".
    """
    from tracker import attempts
    from tracker.models import Source
    from tracker.webui.dataset import _nulls

    setattr(thin, field, None)
    attempts.record(thin, [field])
    attempts.record(thin, [field])
    thin.sources.append(
        Source(
            url="https://example.test/agent-find",
            source_type="trade_press",
            claims=json.dumps({field: claimed}),
            fields=field,
            extractor="gapfill-agent-v1",
        )
    )
    held = _nulls(thin)[field]
    assert held["status"] == "not_stated"
    assert "$" not in held["reason"]
