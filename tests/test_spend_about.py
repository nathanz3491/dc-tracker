"""The spend ledger's last column: which page, campus or pair a call was about.

The ledger said what a call cost and which step made it, and the 152,554 calls recorded
by 2026-12-23 say no more. What one page or one campus cost could only be guessed from
the clock, which tied 1,356 of 7,536 readings to a line. What these pin: every place that
reads a page, asks about a campus or judges a pair names it, on the thread that asks; a
page read for a campus names both; and whatever reads the ledger takes the lines of every
age.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path

import httpx
import pytest
import respx

from tracker import llm, spend
from tracker.config import get_settings
from tracker.ingest.fetch import cache_path

ENDPOINT = "https://api.deepseek.com/chat/completions"
URL = "https://a.test/2026/12/a-campus-near-waco"


def _page(url: str) -> str:
    """The name the page's saved text goes by, cut to twelve."""
    return cache_path(url, Path()).stem[:12]


def _about() -> str:
    """What a line written now, on this thread, would end with."""
    return "".join(llm._ABOUT.get())


class Noting:
    """A model that answers `reply` and notes what each call was said to be about."""

    model = "fake-flash"

    def __init__(self, reply: str = "{}"):
        self.reply = reply
        self.about: list[str] = []

    def complete(self, *, system, user, max_tokens=None):
        self.about.append(_about())
        return llm.LLMReply(self.reply, "stop")

    def converse(self, *, system, messages, tools=None, max_tokens=None):
        self.about.append(_about())
        return llm.LLMReply("nothing to say", "stop")


@pytest.fixture
def ledger(monkeypatch, tmp_path):
    monkeypatch.setenv("TRACKER_DEEPSEEK_API_KEY", "test-key-not-real")
    monkeypatch.setenv("TRACKER_SPEND_LEDGER", str(tmp_path / "night.spend"))
    get_settings.cache_clear()
    yield tmp_path / "night.spend"
    get_settings.cache_clear()


def _columns(ledger) -> list[list[str]]:
    return [line.split("\t") for line in ledger.read_text(encoding="utf-8").splitlines()]


# --- the column --------------------------------------------------------------------------


def test_a_line_ends_with_what_the_call_was_about(ledger):
    usage = {"prompt_tokens": 10, "completion_tokens": 2, "prompt_cache_hit_tokens": 4}
    body = {"model": "m", "choices": [{"message": {"content": "{}"}}], "usage": usage}
    with respx.mock:
        respx.post(ENDPOINT).respond(200, json=body)
        quiet = llm.DeepSeekExtractor(get_settings())
        thinking = llm.DeepSeekExtractor(get_settings(), effort="high")
        with llm.spend_about(url=URL):
            quiet.complete(system="s", user="u")
        with llm.spend_about(projects=[12]):
            thinking.complete(system="s", user="u")
            with llm.spend_about(url=URL):  # a page read for the campus
                thinking.complete(system="s", user="u")
            llm.record_search(get_settings(), "search")
        with llm.spend_about(projects=[12, 34]):
            thinking.complete(system="s", user="u")
        thinking.complete(system="s", user="u")
        quiet.complete(system="s", user="u")
    lines = _columns(ledger)
    assert [line[8:] for line in lines] == [
        ["-", "off", _page(URL)],
        ["-", "-", "#12"],
        ["-", "-", f"{_page(URL)}#12"],
        ["search", "-", "#12"],
        ["-", "-", "#12#34"],
        ["-"],
        ["-", "off"],
    ]
    read = spend.read(ledger)
    assert [(call.switch, call.about) for call in read] == [
        ("off", _page(URL)), ("", "#12"), ("", f"{_page(URL)}#12"), ("", "#12"), ("", "#12#34"),
        ("", ""), ("off", ""),
    ]  # fmt: skip


def test_a_ledger_of_every_age_adds_up(tmp_path):
    """Nine columns until 2026-12-22, ten on 12-23, eleven since; and eight before the
    stage was recorded. One night's file may hold them all, and the month's sum does."""
    from tracker.night import record
    from tracker.webui import statussite

    old = "2026-12-20T10:00:00Z\t1\tenrich\tdeepseek-v4.1-flash-1214\t1000\t500\t800\t200"
    ages = [old, f"{old}\textract", f"{old}\textract\tignored", f"{old}\textract\t-\t#12",
            f"{old}\textract\toff\t{_page(URL)}"]  # fmt: skip
    path = tmp_path / "overnight-20261220-180100.spend"
    path.write_text("\n".join(ages) + "\n", encoding="utf-8")

    calls = spend.read(path)
    assert [c.stage for c in calls] == ["", *["extract"] * 4]
    assert [c.switch for c in calls] == ["", "", "ignored", "", "off"]
    assert [c.about for c in calls] == ["", "", "", "#12", _page(URL)]
    assert len({(c.when, c.command, c.model, c.tokens, c.cost()) for c in calls}) == 1
    assert spend.total(calls) == pytest.approx(5 * calls[0].cost())
    assert spend.ledger_spent(path) == (pytest.approx(spend.total(calls)), 5 * 1500)
    assert [c.about for c in record.ledger_slice(path, 0)] == [c.about for c in calls]
    assert {row.phase: row.calls for row in spend.by_phase(calls)} == {
        "enrich": 1,
        "enrich/extract": 4,
    }
    assert any("1 of 2 call(s) sent with reasoning off" in line for line in spend.report(calls))
    started = dt.datetime(2026, 12, 20, 18, 1, tzinfo=spend.BEIJING)
    night = statussite.Night(started_at=started)
    assert statussite._ledger_last(tmp_path, night) is not None


def test_each_thread_names_its_own(ledger):
    """Six pages are read at once; the stage is the process's, what a call is about is not."""
    together = threading.Barrier(2)
    seen: dict[str, str] = {}

    def read(url: str) -> None:
        with llm.spend_about(url=url):
            together.wait(5)
            seen[url] = _about()
            together.wait(5)

    threads = [threading.Thread(target=read, args=(f"https://a.test/{n}",)) for n in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert seen == {url: _page(url) for url in ("https://a.test/0", "https://a.test/1")}
    assert _about() == ""


# --- the places ------------------------------------------------------------------------------


def test_reading_an_article_names_the_page():
    from tests.test_ingest_crawl import fetched
    from tracker.ingest import crawl
    from tracker.prompts import load_prompt

    model = Noting("not json")  # asked twice, and both tries are the page's
    page = fetched()
    crawl.extract_one(page, prompt=load_prompt("extract-v1"), extractor=model)
    assert model.about == [_page(page.url)] * 2


def test_a_judged_question_names_its_campus_and_a_pair_both(session):
    from tracker import judged

    model = Noting()

    def run(items, projects, workers):
        judged.run(
            session,
            items,
            kind=None,
            subject=str,
            fingerprint=str,
            projects=projects,
            prepare=lambda item: item,
            ask=lambda _item, _db: model.complete(system="s", user="u"),
            apply=lambda *_: judged.Done(None),
            workers=workers,
        )

    run([7], lambda n: [n], 1)
    run([(12, 34)], lambda pair: pair, 1)
    run([1, 2, 3], lambda n: [n], 3)
    assert model.about[:2] == ["#7", "#12#34"] and sorted(model.about[2:]) == ["#1", "#2", "#3"]


def test_the_calls_that_go_past_the_shared_runner_name_theirs(session):
    """A pair put to the model in one call, as `duplicates resolve --no-agent` and `--ask`
    do, and the console's briefing of a campus."""
    from tests.test_dupresolve import _tranche_pair
    from tracker import dupresolve, overview

    model = Noting()
    a, b, pair = _tranche_pair(session)
    dupresolve.resolve_one(session, pair, extractor=model)
    overview.write(a, extractor=model)
    assert model.about == [f"#{a.id}#{b.id}", f"#{a.id}"]


def test_a_page_read_for_its_rules_is_named_though_it_is_about_no_campus(session):
    from tests.test_conditions import _page as saved_page
    from tracker import conditions

    model = Noting('{"rules": []}')
    page = saved_page("https://news.example/rule", "A county adopted a data center moratorium.")
    conditions.read(session, [page], extractor=model)
    assert model.about == [_page("https://news.example/rule")]


def _campus(session):
    from tracker.models import Project

    project = Project(
        dedup_key="co|city:waco|TX",
        name="C",
        company="Co",
        city="Waco",
        state="TX",
        phase="announced",
    )
    session.add(project)
    session.commit()
    return project


def test_asking_whether_an_article_is_a_campus_we_hold_is_part_of_reading_it(session):
    from types import SimpleNamespace

    from tracker import gatekeeper

    model = Noting()
    arbiter = gatekeeper.same_site_arbiter(model)
    routed = arbiter(
        session=session,
        record=SimpleNamespace(sources=[SimpleNamespace(url=URL)]),
        payload={"name": "C", "company": "Co", "state": "TX"},
        key="co|county:mclennan|TX",
        candidate=_campus(session),
        context=SimpleNamespace(url=URL, body=lambda: "the article"),
    )
    assert routed is None and model.about == [_page(URL)]


def test_what_enrich_spends_on_a_campus_names_it(monkeypatch, session):
    """Its searches, and the pages it reads for the campus, two at a time as on the host.
    Those pages are 71% of its bill, and on a page's own line nothing else says whose they
    were."""
    from tests.test_enrich import FakeFetcher
    from tracker.ingest import enrich
    from tracker.ingest.search import SearchHit

    monkeypatch.setenv("TRACKER_LLM_CONCURRENCY", "2")
    get_settings.cache_clear()
    pages = ["https://a.test/co-waco-campus", "https://b.test/co-waco-campus"]
    searches: list[str] = []

    class Provider:
        def search(self, query, *, limit=10):
            searches.append(_about())
            return [SearchHit(url=url, title="Co in Waco") for url in pages]

    project, model = _campus(session), Noting('{"projects": []}')
    enrich.run(
        session,
        project.id,
        search_provider=Provider(),
        fetcher=FakeFetcher(),
        extractor=model,
        skip_archive=True,
        skip_settle=True,
    )
    assert searches and set(searches) == {f"#{project.id}"}
    assert sorted(model.about) == sorted(f"{_page(url)}#{project.id}" for url in pages)
    assert _about() == ""


@respx.mock
def test_a_page_bought_through_deepseeks_fetch_is_named(ledger):
    import asyncio

    from tracker.ingest import fetch

    respx.route().mock(
        return_value=httpx.Response(200, json={"data": {"content": "word " * 400, "title": "T"}})
    )
    result = asyncio.run(fetch.DeepSeekFetcher(get_settings()).fetch(URL))
    assert result.ok, result.error
    (line,) = _columns(ledger)
    assert (line[3], line[8:]) == (spend.FETCH_MODEL, ["fetch", "-", _page(URL)])


def test_every_model_call_about_a_page_or_a_campus_is_named():
    """A new step that asks about one must say so, or its cost cannot be traced. These are
    about neither: a batch of headlines, one place's rules, a list of queries or sites, a
    typed name, ten of a night's changes, the night's own review and its director."""
    import ast

    from tracker.config import package_root

    neither = {
        "conditions.py:fold",
        "ingest/headlines.py:_ask",
        "ingest/search.py:generate_queries",
        "night/analyst.py:_ask",
        "night/director.py:_call",
        "night/doubts.py:_ask",
        "point.py:identify",
        "point.py:identify_extracted",
        "prospect.py:propose_campuses",
    }
    #: Asked from inside a block that names the campus: `judged.run`, `logic.review`, the
    #: identity check; and the console's streamed briefings, which leave no line at all.
    named_outside = {
        "agent.py:run",
        "audit.py:ask_context",
        "conflicts.py:_challenge",
        "conflicts.py:solve",
        "gatekeeper.py:_warm_verdict",
        "logic.py:audit_evidence",
        "logic.py:decide",
        "logic.py:examine",
        "nesting.py:ask",
        "overview.py:stream",
        "overview.py:stream_position",
        "riskcheck.py:ask",
    }
    asks = {"complete", "converse", "stream", "complete_json"}
    found = set()
    for path in package_root().rglob("*.py"):
        where = path.relative_to(package_root()).as_posix()
        if where in {"llm.py", "webui/server.py", "tui/commands.py"}:
            continue
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            functions = [node] if isinstance(node, ast.FunctionDef) else []
            if isinstance(node, ast.ClassDef):
                functions = [n for n in node.body if isinstance(n, ast.FunctionDef)]
            for function in functions:
                calls = [n.func for n in ast.walk(function) if isinstance(n, ast.Call)]
                named = {getattr(f, "attr", None) or getattr(f, "id", None) for f in calls}
                if named & asks and "spend_about" not in named:
                    found.add(f"{where}:{function.name}")
    assert found == neither | named_outside, json.dumps(sorted(found ^ (neither | named_outside)))
