"""The page score, offline: what it sets aside, what it may never, and how its cut moves.

The model in most of these is hand-made (:func:`liking`): a page holding "zzdull" scores
0, one holding "zzbright" nearly 1, any other a half. What the design rests on:

* :func:`test_a_page_set_aside_costs_no_call_and_is_not_marked_as_read`
* :func:`test_the_score_has_no_say_in_a_page_read_before_put_back_or_asked_for`
* :func:`test_a_developer_beside_a_place_it_holds_no_row_in_may_be_a_new_campus`
* :func:`test_one_read_in_twenty_stands_for_twenty`
* :func:`test_a_worse_model_does_not_replace_the_one_in_use`
* :func:`test_without_a_model_every_page_is_read_and_one_line_says_so`
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import random
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from tracker import conditions
from tracker.cli import app
from tracker.config import get_settings
from tracker.ingest import crawl, discover, enrich, links, pagescore
from tracker.ingest.fetch import FetchResult, cache_path
from tracker.llm import LLMReply
from tracker.models import Fact, IngestUrl, Project, Source, utcnow
from tracker.vocab import PENDING_URL_STATUS

np = pytest.importorskip("numpy", reason="the page score needs the `head` extra")

DAY = dt.timedelta(days=1)
TODAY = dt.date(2026, 12, 24)
#: Prose long enough to pass the check for an article.
PROSE = (
    "The planning board met on Tuesday evening to hear from residents about the proposal. "
    "Members asked how much water the buildings would use and who would pay for the roads. "
    "A vote is expected at the next meeting, after the staff report has been published.\n"
)


@pytest.fixture(autouse=True)
def _a_new_process():
    """What the module remembers for a process: the reasons it gave, the model it read."""
    pagescore._said.clear()
    pagescore._loaded.clear()


def liking(bright: str = "zzbright", dull: str = "zzdull", *, start: float = 0.2):
    """A model that knows two words."""
    idf, weight = np.zeros(pagescore.DIM), np.zeros(pagescore.DIM)
    for word, sign in ((bright, 1), (dull, -1)):
        for prefix in ("", "t:"):
            (term,) = pagescore._terms([word], prefix)
            idf[term], weight[term] = 1.0, sign
    scorer = pagescore.Scorer(idf, weight, np.linspace(-10, 10, 1001))
    about = {
        "fitted": TODAY.isoformat(),
        "reads": 12_000,
        "from": "2026-11-20",
        "to": "2026-12-16",
        "held_out": "2026-12-17 to 2026-12-23",
        "held_out_pages": 3_000,
        "nothing": 0.83,
        "adds": 0.79,
        "start": start,
    }
    return pagescore.Model(scorer, scorer, about)


@pytest.fixture
def model(db_path):
    """The two-word model, in use, with a cut of 20."""
    made = liking()
    pagescore.save(db_path, made)
    return made


def page(url: str, text: str = PROSE) -> FetchResult:
    return FetchResult(
        url=url, ok=True, markdown=text, status=200, fetched_at=utcnow(), via="httpx"
    )


class Fetcher:
    def __init__(self, *results: FetchResult) -> None:
        self.results = {r.url: r for r in results}

    async def fetch(self, url: str) -> FetchResult:
        return self.results[url]


class EmptyLLM:
    """Finds no campus in anything, and counts what it was asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMReply:
        self.asked.append(user)
        return LLMReply('{"projects": []}', "stop", 1000, 6, "fake-model")


def unsampled(stem: str) -> str:
    """An address the one-in-twenty sample does not draw."""
    return next(
        u for n in range(99) if not pagescore.sampled(u := f"https://news.example/{stem}-{n}")
    )


def drawn(stem: str) -> str:
    """An address the sample does draw."""
    return next(u for n in range(999) if pagescore.sampled(u := f"https://news.example/{stem}-{n}"))


def queued(session, url: str, title: str | None = None, **kwargs) -> IngestUrl:
    kwargs.setdefault("status", PENDING_URL_STATUS)
    row = IngestUrl(url=url, title=title, run_id="test", **kwargs)
    session.add(row)
    session.flush()
    return row


def project(session, name: str, company: str, city: str | None, **kwargs) -> Project:
    row = Project(
        name=name,
        company=company,
        city=city,
        state=kwargs.pop("state", "NV"),
        country="US",
        phase="announced",
        confidence=1,
        dedup_key=f"{company}|{city}|{kwargs.get('county')}".lower(),
        **kwargs,
    )
    session.add(row)
    session.flush()
    return row


def cited(session, row: Project, url: str, **kwargs) -> Source:
    source = Source(
        project_id=row.id,
        url=url,
        source_type="trade_press",
        fetched_at=utcnow(),
        extractor=kwargs.pop("extractor", "crawl:extract-v1@x:m:httpx"),
        **kwargs,
    )
    session.add(source)
    session.flush()
    return source


def gate(session, *urls: str, by: str = "ingest queue", **kwargs):
    session.commit()
    return pagescore.gate(session, urls, by=by, **kwargs)


# --- words and the model ----------------------------------------------------------------


def test_figures_are_read_by_their_kind_not_their_size():
    said = pagescore.words("A $1.2 billion, 450MW site by 2027; Data-Center &amp; 1,200 jobs", 99)
    assert said == ["$n", "billion", "n", "mw", "site", "by", "yyyy", "data-center", "n", "jobs"]


def test_a_page_and_a_headline_know_their_words_apart():
    """ "Approved" in a headline and "approved" in the text are different evidence."""
    title = pagescore.page_terms("Approved", "https://a.example/x", "")
    text = pagescore.page_terms("", "https://a.example/x", "Approved")
    assert title != text and title & text == pagescore._site("https://www.a.example/y")


def test_a_fit_ranks_what_gave_something_over_what_gave_nothing():
    rng = random.Random(1)
    said = {pagescore.NOTHING: "webinar", pagescore.SAME: "campus", pagescore.CAMPUS: "rezoning"}

    def pages(kind: str, n: int) -> list[set[int]]:
        """Five words any page might hold, and one its kind does."""
        return [
            pagescore._terms([*(f"word{rng.randrange(30)}" for _ in range(5)), said[kind]])
            for _ in range(n)
        ]

    learn = [page for kind in said for page in pages(kind, 80)]
    gave = [kind for kind in said for _ in range(80)]
    held = {kind: pages(kind, 40) for kind in said}
    scorer = pagescore.fit(learn, gave, [1.0] * len(gave), [p for ps in held.values() for p in ps])

    ranks = {kind: scorer.ranks(ps) for kind, ps in held.items()}
    dull, same, bright = (sum(ranks[kind]) / 40 for kind in said)
    assert dull < same < bright
    every = [r for rs in ranks.values() for r in rs]
    # A rank: the pages it is measured against run from the bottom of it to the top.
    assert min(every) < 0.02 and max(every) > 0.98
    assert pagescore.auc([True] * 40 + [False] * 80, [-r for r in every], [1.0] * 120) > 0.9
    assert pagescore.auc([False] * 80 + [True] * 40, every, [1.0] * 120) > 0.9
    assert pagescore.auc([True, True], [1, 2], [1, 1]) is None, "nothing to compare with"
    # Measured against the pages held out, not the ones learned from: beside empty pages
    # alone, one that names a campus stands at the top.
    beside = pagescore.fit(learn, gave, [1.0] * len(gave), held[pagescore.NOTHING])
    assert sum(beside.ranks(held[pagescore.SAME])) / 40 > 0.9 > same


def test_a_saved_model_scores_as_the_one_fitted(db_path, model):
    pages = [pagescore.page_terms("", "https://a.example/x", t) for t in ("zzdull", "", "zzbright")]
    held = pagescore.load(db_path)
    assert held.page.ranks(pages) == model.page.ranks(pages) == [0.0, 500 / 1001, 1000 / 1001]
    assert held.about == model.about
    assert not list(db_path.parent.glob("models/*.part")), (
        "the half-written file is moved, not left"
    )


def test_a_crash_part_way_through_a_write_leaves_the_file_as_it_was(tmp_path):
    path = tmp_path / "models" / "a.json"
    pagescore._replace(path, lambda handle: handle.write(b"whole"))

    def killed(handle) -> None:
        handle.write(b"ha")
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        pagescore._replace(path, killed)
    assert path.read_bytes() == b"whole"


def test_a_saved_cut_is_kept_inside_the_limits_and_a_broken_one_is_the_start(db_path, model):
    path = db_path.parent / "models" / pagescore.CUT
    for saved, used in ((0.9, pagescore.HIGHEST), (0.0, pagescore.LOWEST), (0.15, 0.15)):
        path.write_text(json.dumps({"cut": saved, "night": "2026-12-24", "why": ""}))
        assert pagescore.cut_of(db_path, model) == used
    path.write_text('{"cut": ')
    assert pagescore.cut_of(db_path, model) == 0.2


# --- when it does nothing ---------------------------------------------------------------


def test_without_a_model_every_page_is_read_and_one_line_says_so(session, db_path, caplog):
    urls = [unsampled("a"), unsampled("b")]
    assert gate(session, *urls) is None
    assert gate(session, *urls) is None
    said = [r.message for r in caplog.records if "page score off" in r.message]
    assert said == [
        "page score off, every page is read: no model yet "
        "(`tracker queue score --train` fits one from past reads)"
    ]


def test_a_broken_model_file_costs_the_saving_and_not_the_night(session, db_path, model, caplog):
    path = db_path.parent / "models" / pagescore.MODEL
    path.write_bytes(path.read_bytes()[:500])
    assert gate(session, unsampled("a")) is None
    assert "the saved model cannot be used" in caplog.text


def test_without_numpy_every_page_is_read(session, model, monkeypatch, caplog):
    monkeypatch.setattr(pagescore, "_numpy", lambda: None)
    assert gate(session, unsampled("a")) is None
    assert "numpy is not installed" in caplog.text


def test_it_can_be_switched_off(session, model, monkeypatch):
    url = unsampled("a")
    assert gate(session, url) is not None
    monkeypatch.setenv("TRACKER_PAGE_SCORE", "false")
    get_settings.cache_clear()
    assert gate(session, url) is None
    assert pagescore.headline_ranks(session, []) == {}


# --- the decision -----------------------------------------------------------------------


def test_the_cut_decides_and_one_page_in_twenty_under_it_is_read_anyway(session, model):
    dull, bright, chosen = unsampled("dull"), unsampled("bright"), drawn("dull")
    asked = gate(session, dull, bright, chosen)

    aside = asked.judge(page(dull, "zzdull " + PROSE))
    assert (aside.action, aside.score, aside.cut, aside.p) == ("aside", 0.0, 0.2, 1 / 20)
    assert aside.reason == "set aside by the page score: 0 of 100, under the cut of 20"

    read = asked.judge(page(bright, "zzbright " + PROSE))
    assert (read.action, read.p) == ("read", 1.0) and read.score > 0.99
    sample = asked.judge(page(chosen, "zzdull " + PROSE))
    assert (sample.action, sample.p) == ("sample", 1 / 20)


def test_the_sample_is_a_twentieth_of_pages_and_the_same_one_each_time():
    urls = [f"https://news.example/{n}" for n in range(4000)]
    first = [u for u in urls if pagescore.sampled(u)]
    assert 150 < len(first) < 250
    assert first == [u for u in urls if pagescore.sampled(u)]


def test_a_filing_is_read_whatever_it_scores(session, model):
    for url in (
        "https://www.sec.gov/Archives/edgar/data/1/a.htm",
        "https://www.loudoun.gov/news/a",
    ):
        assert gate(session, url).judge(page(url, "zzdull " + PROSE)) is None


def test_the_score_has_no_say_in_a_page_read_before_put_back_or_asked_for(session, model):
    row = project(session, "Fairwater", "Microsoft", "Mount Pleasant", state="WI")
    read, thin, cites, back, named, sought, new = (unsampled(n) for n in "abcdefg")
    queued(session, read, status="no_project")
    # Refused as too thin, then queued again: the reader has looked at it.
    queued(session, thin, read_by="extract-v1@x")
    queued(session, cites)
    cited(session, row, cites)
    queued(session, back, error=pagescore.PUT_BACK)
    # About an operator with no row here, which the rule for a new campus cannot see.
    queued(session, sought, feed="prospect:Nebius")
    queued(session, new)
    spared = (read, thin, cites, back, named, sought)
    asked = gate(session, *spared, new, exempt=[named])

    judged = {u: asked.judge(page(u, "zzdull " + PROSE)) for u in spared}
    assert set(judged.values()) == {None}
    assert asked.judge(page(new, "zzdull " + PROSE)).aside


def test_a_page_read_for_one_campus_is_kept_when_it_names_it(session, model):
    row = project(session, "Lyon Ridge Campus", "Microsoft", "Silver Springs", county="Lyon County")
    url = unsampled("a")
    asked = gate(session, url, by="enrich", focus=row)
    dull = "zzdull " + PROSE

    for said in (
        "Microsoft bought land in Silver Springs.",
        "Lyon County approved Microsoft's plan.",
        "Microsoft's Ridge site is on hold.",
    ):
        kept = asked.judge(page(url, dull + said))
        assert (kept.action, kept.why) == ("read", "names its campus"), said
    for said in ("Microsoft reported earnings.", "Silver Springs has a new mayor.", ""):
        assert asked.judge(page(url, dull + said)).aside, said
    # A read for one campus can open no other, so a new one is not a reason to pay for it.
    assert asked.judge(page(url, dull + "Google plans a data center in Reno, Nevada.")).aside


def test_a_campus_is_named_by_its_name_as_the_page_prints_it(session, model):
    """Its key reads "h and h", "jp morgan" and "san jose". Compared with the page as
    printed, none of these was named by the very name its row holds."""
    url = unsampled("a")
    for company, city in (
        ("H&H Timberlands", "Forsyth"),
        ("J.P. Morgan", "Orangeburg"),
        ("Prologis, L.P.", "San José"),
    ):
        row = project(session, company, company, city)
        said = page(url, f"zzdull {company} plans a data center in {city}. {PROSE}")
        assert gate(session, url, by="enrich", focus=row).judge(said).why, company
    kept = gate(session, url).judge(
        page(url, f"zzdull H&H Timberlands wants a data center in Boise, Idaho. {PROSE}")
    )
    assert kept.why == "names h and h timberlands beside Boise, Idaho, where it has no row"


def test_a_developer_beside_a_place_it_holds_no_row_in_may_be_a_new_campus(session, model):
    project(session, "Lyon", "Microsoft", "Silver Springs", county="Lyon County")
    project(session, "Reno", "xAI", "Reno", county="Washoe County")
    url = unsampled("a")
    asked = gate(session, url)

    def judged(said: str):
        return asked.judge(page(url, f"zzdull {said} {PROSE}"))

    for said, why in (
        (
            "Storey County gave Microsoft's data center a tax break.",
            "microsoft beside Storey County",
        ),
        ("xAI wants a data center in Boca Chica, Texas.", "xai beside Boca Chica, Texas"),
        ("SEVERN, MD - Microsoft filed plans for a campus.", "microsoft beside SEVERN, MD"),
    ):
        kept = judged(said)
        assert (kept.action, kept.why) == ("read", f"names {why}, where it has no row"), said
    for said in (
        # It has a row there, by its county, its town, or the tail of a longer name.
        "Microsoft's Lyon County data center got a tax break.",
        "Microsoft's data center in Downtown Silver Springs, Nevada opened.",
        # No developer held, no place, no data center, or a word that is not the name.
        "Dream Design wants a data center in Rapid City, South Dakota.",
        "Microsoft plans another data center.",
        "Microsoft opened a store in Boise, Idaho.",
        "The xai of a data center in Boise, Idaho.",
        # Named, but nowhere near each other.
        "Microsoft reported earnings. " + PROSE * 2 + "A data center opened in Boise, Idaho.",
    ):
        assert judged(said).aside, said


def test_a_rule_is_noted_over_the_cut_too(session, model):
    """The tuner weighs a higher cut on tonight's lines, and must know what a rule keeps."""
    project(session, "Lyon", "Microsoft", "Silver Springs")
    url = unsampled("a")
    asked = pagescore.Gate(**{**vars(gate(session, url)), "cut": 0.0})
    kept = asked.judge(page(url, "zzdull Microsoft's data center in Boise, Idaho. " + PROSE))
    assert kept.action == "read" and kept.why


# --- the crawl --------------------------------------------------------------------------


def test_a_page_set_aside_costs_no_call_and_is_not_marked_as_read(session, db_path, model):
    dull, bright = unsampled("dull"), unsampled("bright")
    for url in (dull, bright):
        queued(session, url, feed="watch:#7")
    llm = EmptyLLM()
    report = crawl.run(
        session,
        [dull, bright],
        fetcher=Fetcher(page(dull, "zzdull " + PROSE), page(bright, "zzbright " + PROSE)),
        extractor=llm,
        force=True,
        gate=gate(session, dull, bright),
    )
    assert len(llm.asked) == 1 and "zzbright" in llm.asked[0]
    assert (report.set_aside, report.not_english, report.llm_calls) == (1, 0, 1)
    assert ("set aside by the page score", 1) in report.as_rows()

    row = session.scalar(select(IngestUrl).where(IngestUrl.url == dull))
    assert (row.status, row.error) == (
        "skipped",
        "set aside by the page score: 0 of 100, under the cut of 20",
    )
    assert row.read_by is None and row.content_sha1 is None, "nothing read it"

    lines = {line["page"]: line for line in pagescore.read_log(db_path)}
    assert {
        k: lines[pagescore.page_id(dull)][k] for k in ("by", "score", "cut", "action", "p")
    } == {
        "by": "ingest queue",
        "score": 0.0,
        "cut": 0.2,
        "action": "aside",
        "p": 0.05,
    }
    assert lines[pagescore.page_id(bright)]["action"] == "read"


def test_a_page_a_search_brings_back_and_sets_aside_again_is_counted_once(
    session, db_path, model, monkeypatch
):
    """A line a night would report it saved each night, and charge the cut for it each
    night. It is still judged: the next search may be for a campus it names."""
    url, now = unsampled("dull"), utcnow()
    other = project(session, "Reno", "xAI", "Reno")
    named = project(session, "Fairwater", "Microsoft", "Mount Pleasant", state="WI")
    text = page(url, "zzdull Microsoft was in Mount Pleasant. " + PROSE)
    for nights, focus, action in ((0, other, "aside"), (1, other, "aside"), (2, named, "read")):
        monkeypatch.setattr(pagescore, "utcnow", lambda nights=nights: now + nights * DAY)
        report = crawl.run(
            session,
            [url],
            fetcher=Fetcher(text),
            extractor=EmptyLLM(),
            force=True,
            gate=gate(session, url, by="enrich", focus=focus),
        )
        assert report.set_aside == (action == "aside"), "unpaid for, every time"
    logged = [(x["night"], x["action"]) for x in pagescore.read_log(db_path)]
    first, last = (now.date() + n * DAY for n in (0, 2))
    assert logged == [(first.isoformat(), "aside"), (last.isoformat(), "read")]


def test_a_dry_run_reports_what_it_would_set_aside_and_logs_nothing(session, db_path, model):
    url = unsampled("dull")
    queued(session, url)
    report = crawl.run(
        session,
        [url],
        fetcher=Fetcher(page(url, "zzdull " + PROSE)),
        extractor=EmptyLLM(),
        gate=gate(session, url),
        dry_run=True,
    )
    assert report.set_aside == 1
    assert pagescore.read_log(db_path) == []
    assert session.scalar(select(IngestUrl)).status == PENDING_URL_STATUS


def test_a_thin_page_is_refused_before_the_score_is_asked(session, db_path, model):
    """It would teach the tuner about pages the reader never pays for."""
    url = unsampled("thin")
    asked = gate(session, url)
    report = crawl.run(
        session, [url], fetcher=Fetcher(page(url, "zzdull")), extractor=EmptyLLM(), gate=asked
    )
    assert (report.thin_content, report.set_aside) == (1, 0)
    assert pagescore.read_log(db_path) == []


def test_enrich_gives_the_budget_of_a_page_set_aside_to_the_next(session, db_path, model):
    """A page nobody paid for is not one of the articles the row was allowed."""
    from tests.test_enrich import ARTICLE, FakeLLM, FakeSearch, add_project

    row = add_project(session)
    dull, one, two = unsampled("dull"), unsampled("one"), unsampled("two")
    # All three score nothing; two of them name the campus, which is reason enough to read.
    texts = {dull: "zzdull " + PROSE, one: "zzdull " + ARTICLE, two: "zzdull again " + ARTICLE}
    session.commit()
    llm = FakeLLM()
    report = enrich.run(
        session,
        row.id,
        fetcher=Fetcher(*(page(u, t) for u, t in texts.items())),
        extractor=llm,
        search_provider=FakeSearch(list(texts)),
        skip_archive=True,
        skip_settle=True,
        max_articles=2,
        budget=2,
    )
    assert llm.calls == 2 and report.articles_read == 2, "the budget bought two articles, not one"
    logged = {x["page"]: (x["action"], x["why"], x["by"]) for x in pagescore.read_log(db_path)}
    assert logged[pagescore.page_id(dull)] == ("aside", "", "enrich")
    assert logged[pagescore.page_id(one)] == ("read", "names its campus", "enrich")


def test_only_the_reads_that_choose_their_own_pages_ask_the_score(
    session, db_path, model, monkeypatch
):
    """A link a person names is read whatever it looks like, and so are a result a delay
    flag waits on and what `sync` found for an operator with no row."""
    asked: dict[str, object] = {}

    def run(session, urls, **kwargs):
        asked[kwargs.get("prompt_name", "")] = kwargs.get("gate")
        return crawl.IngestReport()

    from tracker import llm, prospect

    monkeypatch.setattr(crawl, "run", run)
    monkeypatch.setattr(llm, "build_extractor", lambda settings: EmptyLLM())
    new, late, sought = unsampled("new"), unsampled("late"), unsampled("sought")
    queued(session, new)
    queued(session, sought)
    # A result about a campus that is late by the record: a flag waits on what it says.
    row = project(session, "Late", "Microsoft", "Reno", expected_online=dt.date(2025, 1, 1))
    cited(session, row, "https://news.example/late", claims='{"expected_online": "2025-01-01"}')
    queued(session, late, feed=f"watch:#{row.id}")
    session.commit()

    def ran(*args: str):
        asked.clear()
        result = CliRunner().invoke(app, ["--db", str(db_path), *args])
        assert result.exit_code == 0, result.output
        return next(iter(asked.values()))

    by_queue = ran("ingest", "queue", "--new-first")
    assert by_queue.by == "ingest queue" and by_queue.exempt == {late}
    # `prospect` names a page some feed had queued before: its label does not say so.
    found = SimpleNamespace(queued=0, queued_urls=[sought], outcomes=[], errors=[], queries_run=0)
    monkeypatch.setattr(prospect, "run", lambda *_, **__: found)
    monkeypatch.setattr(enrich, "sweep_archives", lambda _: None)
    skipped = ("--skip-discover", "--skip-refresh", "--skip-derive", "--search", "0")
    by_sync = ran("sync", *skipped, "--prospect", "1")
    assert by_sync.by == "sync" and by_sync.exempt == {late, sought}
    assert ran("ingest", "crawl", "--url", new) is None


# --- pages set aside, and what else looks at them ---------------------------------------


def aside(session, url: str, score: int = 3, **kwargs) -> IngestUrl:
    error = f"{pagescore.ASIDE}{score} of 100, under the cut of 20"
    return queued(session, url, status="skipped", error=error, last_tried_at=utcnow(), **kwargs)


def test_pages_set_aside_are_queued_again_and_then_left_alone(session, model):
    url, other = unsampled("a"), unsampled("b")
    aside(session, url, title="A page")
    queued(session, other, status="skipped", error="set aside: the same story as x")
    assert pagescore.nearest_aside(session) == [(3, "A page", url)]

    assert pagescore.put_back(session) == 1
    back = session.scalar(select(IngestUrl).where(IngestUrl.url == url))
    assert back.status == PENDING_URL_STATUS
    assert gate(session, url).judge(page(url, "zzdull " + PROSE)) is None, "set aside twice"


def test_the_rule_reader_still_sees_a_page_set_aside(session, tmp_path):
    """A county's ban names no campus, which is what the score looks for. Of 1,503 news
    pages a cut of 20 would have set aside, 244 stated a rule."""
    ban = "The county council voted for a moratorium on data centers. The ban, a pause on permits. "
    url, other = unsampled("ban"), unsampled("other")
    aside(session, url)
    queued(session, other, status="skipped", error="not an English-language article")
    for each in (url, other):
        cache_path(each, tmp_path).write_text(ban * 3, encoding="utf-8")
    pages, _ = conditions.pages(session, since=utcnow() - DAY, cache_dir=tmp_path)
    assert [p.url for p in pages] == [url]


def test_a_page_set_aside_shows_its_publisher_answered(session):
    """It loaded, so four refusals before it are no longer four in a row."""
    now = utcnow()
    for n in range(4):
        queued(
            session, f"https://paper.example/{n}", status="fetch_error", http_status=403,
            via="httpx", last_tried_at=now - (6 - n) * DAY,
        )  # fmt: skip
    assert "paper.example" in discover.refusing_publishers(session)
    row = aside(session, "https://paper.example/read", via="httpx")
    assert discover.refusing_publishers(session) == {}
    row.error = "set aside: the same story as x"
    session.flush()
    assert "paper.example" in discover.refusing_publishers(session), "nothing fetched that one"


def test_a_story_set_aside_is_settled_for_its_other_copies(session):
    """They hold the text it was judged by. Put back in the queue they would be fetched and
    scored in their turn: 2,298 of them, for the pages five weeks would have set aside."""
    title = "Developer files plans for a data center campus in Storey County"
    kept = aside(session, "https://paper.example/plans", title=title)
    held = {"status": "skipped", "error": f"{discover.SAME_STORY}{kept.url}"}
    before = queued(session, "https://paper.example/plans-again", title, **held)
    later = queued(session, "https://other.example/plans", title)

    dropped, restored = discover.drop_same_story(session)
    assert [(row.url, url) for row, url in dropped] == [(later.url, kept.url)]
    assert restored == 0 and before.status == "skipped"

    kept.error = "not an English-language article"
    assert discover.drop_same_story(session)[1] == 2, "nothing judged the story after all"


def test_a_story_set_aside_is_in_hand_for_its_redirect_links(session):
    """Or each of its Google links would be turned into one more page to fetch."""
    title = "Developer files plans for a data center campus in Storey County"
    kept = aside(session, "https://paper.example/plans", title=title)
    link = "https://www.google.com/goto?url=abc"
    held = {"status": "skipped", "error": f"{discover.SAME_STORY}{kept.url}", "feed": "watch:#1"}
    queued(session, link, title, **held)
    asked = select(IngestUrl.url).where(links.waiting())
    assert session.scalars(asked).all() == []
    kept.error = "not an English-language article"
    session.flush()
    assert session.scalars(asked).all() == [link]


# --- the queue's order ------------------------------------------------------------------


def test_the_best_headline_goes_first_inside_each_class_of_the_queue(session, db_path):
    now = utcnow()

    def row(name: str, days: int, title: str, feed: str) -> None:
        queued(
            session, f"https://{name}.example/x", title, feed=feed, published_at=now - days * DAY
        )

    row("news-dull", 1, "zzdull story", "feed-a")
    row("news-plain", 2, "A story", "feed-a")
    row("news-bright", 9, "zzbright story", "feed-a")
    row("watch-plain", 200, "A find", "watch:#1")
    row("watch-bright", 300, "zzbright find", "watch:#2")
    row("old-dull", 400, "zzdull old", "feed-b")
    row("old-bright", 500, "zzbright old", "feed-b")
    session.commit()

    def order() -> list[str]:
        found = discover.pending(session, new_first=True)
        return [r.url.split("//")[1].split(".")[0] for r in found]

    assert order() == [
        "news-dull", "news-plain", "news-bright", "watch-plain", "watch-bright",
        "old-dull", "old-bright",
    ], "no model: newest first inside each class, as before"  # fmt: skip
    pagescore.save(db_path, liking())
    assert order() == [
        "news-bright", "news-plain", "news-dull", "watch-bright", "watch-plain",
        "old-bright", "old-dull",
    ]  # fmt: skip


# --- what a read gave -------------------------------------------------------------------


def held(session, source: Source, field: str, **kwargs) -> None:
    session.add(
        Fact(
            project_id=source.project_id,
            entity=kwargs.pop("entity", "campus"),
            entity_key="",
            field=field,
            value="1",
            source_id=source.id,
            tier="confirmed",
            held=kwargs.pop("held", 1),
        )
    )
    session.flush()


def test_what_a_read_gave_is_read_from_what_the_database_holds_now(session):
    a, b = (project(session, n, "Microsoft", n, state="WI") for n in ("Ash", "Birch"))
    urls = {n: f"https://news.example/{n}" for n in ("opened", "alone", "agrees", "name", "none")}
    for name, url in urls.items():
        queued(session, url, status="no_project" if name == "none" else "ok")
    queued(session, "https://news.example/aside", status="skipped")
    cited(session, a, "https://census.example/a", extractor="derived:census")
    opened, alone, agrees = (cited(session, a, urls[n]) for n in ("opened", "alone", "agrees"))
    cited(session, b, "https://news.example/first-of-b")
    name = cited(session, b, urls["name"])
    held(session, alone, "mw_planned")
    for source in (opened, agrees):
        held(session, source, "phase")
    held(session, agrees, "investment_usd", held=0)  # said, not what the row holds
    held(session, name, "name")  # nobody's figure

    assert pagescore.gave(session) == {
        urls["opened"]: "campus",
        urls["alone"]: "figure",
        urls["agrees"]: "nothing new",
        urls["name"]: "nothing new",
        urls["none"]: "no campus",
    }


# --- what skipping costs ----------------------------------------------------------------


def line(night: dt.date, score: float, gave: str = "no campus", **kwargs) -> dict:
    n = kwargs.pop("n", random.random())
    return {
        "night": night.isoformat(), "page": f"{score}-{gave}-{n}", "by": "ingest queue",
        "score": score, "cut": 0.2, "action": "read", "p": 1.0, "why": "", "gave": gave, **kwargs,
    }  # fmt: skip


def an_open_night(night: dt.date, *, useful_low: int = 1, low: int = 100) -> list[dict]:
    """A night every page was read: `low` pages spread evenly under 20, 50 useful in all."""
    return [
        *(line(night, 0.1, "campus", n=i) for i in range(useful_low)),
        *(line(night, 0.2 * i / low, n=i) for i in range(low - useful_low)),
        *(line(night, 0.6, "figure", n=i) for i in range(50 - useful_low)),
    ]


def test_the_loss_is_the_useful_pages_under_the_cut_over_all_of_them():
    got = pagescore.loss(an_open_night(TODAY), 0.2, today=TODAY)
    assert got.share == pytest.approx(0.95 * 1 / 50), "one page in twenty would still be read"
    assert got.low < got.share < got.high and got.reads == 100
    over = [line(TODAY, 0.6, "figure")]
    assert pagescore.loss(over, 0.2, today=TODAY) is None, "nothing under it was read"
    dull = [line(TODAY, 0.1)]
    assert pagescore.loss(dull, 0.2, today=TODAY) is None, "no useful page to lose a share of"


def test_one_read_in_twenty_stands_for_twenty():
    """Forty pages set aside and two read, one of them useful: about twenty were."""
    night = [
        *(line(TODAY, 0.1, "", n=i, action="aside", p=0.05) for i in range(38)),
        line(TODAY, 0.1, "campus", action="sample", p=0.05),
        line(TODAY, 0.1, action="sample", p=0.05),
        *(line(TODAY, 0.6, "figure", n=i) for i in range(20)),
    ]
    got = pagescore.loss(night, 0.2, today=TODAY)
    assert got.reads == pytest.approx(2)
    assert got.share == pytest.approx(0.95 * 20 / 40)


def test_a_night_counts_by_what_it_read_and_less_as_it_ages():
    """Five hundred open reads outweigh two sampled ones, and fade by half in 120 days."""
    old = TODAY - 120 * DAY
    sampled = [
        line(TODAY, 0.1, "campus", action="sample", p=0.05),
        line(TODAY, 0.1, action="sample", p=0.05),
        line(TODAY, 0.6, "figure"),
    ]
    got = pagescore.loss([*an_open_night(old, low=500), *sampled], 0.2, today=TODAY)
    assert got.reads == pytest.approx(250 + 2)
    # One useful in five hundred, and one in two: (0.5 + 1) of the 252 it weighs.
    skipped = 0.95 * (250 + 2) / (0.5 * 50 + 20 + 1)
    assert got.share == pytest.approx(skipped * 1.5 / 252)


def test_a_page_a_rule_keeps_is_not_what_skipping_costs():
    kept = [line(TODAY, 0.1, "campus", n=f"k{i}", why="names its campus") for i in range(5)]
    got = pagescore.loss([*an_open_night(TODAY), *kept], 0.2, today=TODAY)
    assert got.share == pytest.approx(0.95 * 1 / 55), "useful all the same, so it is counted there"


def test_the_cut_goes_down_two_steps_up_one_and_stays_inside_its_limits():
    clean = [x for n in range(10) for x in an_open_night(TODAY - n * DAY, useful_low=0)]
    up = pagescore.tune(clean, 0.2, today=TODAY)
    assert (up.before, up.after) == (0.2, 0.21) and up.loss.high < pagescore.LIMIT
    assert pagescore.tune(clean, pagescore.HIGHEST, today=TODAY).after == pagescore.HIGHEST

    costly = [x for n in range(10) for x in an_open_night(TODAY - n * DAY, useful_low=3)]
    down = pagescore.tune(costly, 0.2, today=TODAY)
    assert (down.after, down.why) == (0.18, "the loss may be over 2%")
    low = [{**x, "score": 0.01} if x["score"] < 0.2 else x for x in costly]
    assert pagescore.tune(low, pagescore.LOWEST, today=TODAY).after == pagescore.LOWEST

    # Pages that proved useful sit just over the cut: the step that would lose them waits.
    edge = [*clean, *(line(TODAY, 0.205, "campus", n=i) for i in range(30))]
    stay = pagescore.tune(edge, 0.2, today=TODAY)
    assert (stay.after, stay.why) == (0.2, "21% might lose over 2%")
    assert pagescore.tune([], 0.2, today=TODAY).after == 0.2, "nothing known, nothing moved"


def test_the_back_test_starts_the_cut_as_high_as_it_supports():
    lines = [x for n in range(10) for x in an_open_night(TODAY - n * DAY, useful_low=0)]
    lines += [line(TODAY, 0.145, "campus", n=i) for i in range(30)]
    assert pagescore.start_cut(lines, today=TODAY) == 0.14


# --- the night's end --------------------------------------------------------------------


def test_the_night_closes_by_filing_what_its_reads_gave_and_moving_the_cut_once(
    session, db_path, model, tmp_path
):
    today = utcnow().date()
    row = project(session, "Fairwater", "Microsoft", "Mount Pleasant", state="WI")
    opened, empty, lost = (f"https://news.example/{n}" for n in ("opened", "empty", "lost"))
    queued(session, opened, status="ok")
    cited(session, row, opened)
    queued(session, empty, status="no_project")
    queued(session, lost, status="llm_error")
    session.commit()

    def decided(url: str, night: dt.date, **kwargs) -> dict:
        return line(night, 0.5, "", page=pagescore.page_id(url), **kwargs)

    # The nights before, all read, leave room; one line of yesterday's never got its outcome.
    before = [x for n in range(2, 9) for x in an_open_night(today - n * DAY, useful_low=0)]
    pagescore.append(
        db_path,
        [
            *before,
            decided(empty, today - DAY),
            decided(opened, today),
            decided(lost, today),
            line(today, 0.1, "", action="aside", p=0.05),
            line(today, 0.1, "", action="aside", p=0.05, by="enrich"),
        ],
    )
    ledger = tmp_path / "night.spend"
    called = "2026-12-24T12:00:00Z\t1\t{}\tdeepseek-v4.1-flash-1214\t0\t{}\t0\t0\t{}\n"
    ledger.write_text(
        called.format("ingest queue", 1000, "")
        + called.format("ingest queue", 3000, "")
        + called.format("ingest queue", 90_000, "headline screen")
        + called.format("enrich", 5000, "extract"),
        encoding="utf-8",
    )

    night = pagescore.close_night(session, db_path, ledger=ledger, today=today)
    assert (night.judged, night.aside, night.sampled) == (4, 2, 0)
    reply = 4.26 / 1e6
    assert night.saved == pytest.approx(0.86 * (2000 + 5000) * reply, rel=0.01)
    assert (night.move.before, night.move.after) == (0.2, 0.21)
    gave = {x["page"]: x["gave"] for x in pagescore.read_log(db_path)}
    assert gave[pagescore.page_id(opened)] == "campus"
    assert gave[pagescore.page_id(empty)] == "no campus"
    assert gave[pagescore.page_id(lost)] == "", "the model never answered, so nothing is known"
    assert pagescore.cut_of(db_path, model) == 0.21

    again = pagescore.close_night(session, db_path, ledger=ledger, today=today)
    assert again.move is None and pagescore.cut_of(db_path, model) == 0.21


def test_a_night_that_judged_nothing_leaves_the_cut_alone(session, db_path, model):
    pagescore.append(db_path, an_open_night(utcnow().date() - DAY, useful_low=0))
    assert pagescore.close_night(session, db_path).move is None
    assert pagescore.cut_of(db_path, model) == 0.2


# --- fitting ----------------------------------------------------------------------------


@pytest.fixture
def small(monkeypatch):
    """Fits small enough for a test: forty reads to learn from, fifteen to rank against."""
    for name, value in {"DIM": 1 << 12, "MIN_READS": 40, "MIN_HELD_OUT": 15}.items():
        monkeypatch.setattr(pagescore, name, value)


def past(session, cache, *, nights: int = 50, last: dt.date | None = None) -> None:
    """Three pages a night: an empty one, one that adds nothing, one that opens a campus."""
    last = last or utcnow().date()
    for back in range(nights):
        when = dt.datetime.combine(last - back * DAY, dt.time(12))
        for kind, words in (
            ("dull", "webinar tips"),
            ("same", "a campus"),
            ("new", "rezoning vote"),
        ):
            url = f"https://news.example/{kind}-{when:%Y%m%d}"
            queued(
                session, url, f"{kind} headline", attempts=1, first_seen_at=when,
                last_tried_at=when, feed="watch:#1",
                status="no_project" if kind == "dull" else "ok",
            )  # fmt: skip
            if kind == "new":
                row = project(session, f"Site {back}", f"Builder {back}", f"Town {back}")
                cited(session, row, url)
            cache_path(url, cache).write_text(f"{words} on a campus {PROSE}", encoding="utf-8")
    session.commit()


def test_the_first_model_opens_the_log_with_a_back_test_and_its_cut(
    session, db_path, tmp_path, small
):
    past(session, tmp_path)
    assert pagescore.due(db_path)
    report = pagescore.train(session, db_path, tmp_path)
    assert report["kept"] == "the new one" and report["nothing"] > 0.9 and report["adds"] > 0.9

    lines = pagescore.read_log(db_path)
    newest = utcnow().date()
    assert len(lines) == report["backtest"] == 4 * 7 * 3, "four weeks of nights, every page"
    assert {x["night"] for x in lines} == {(newest - n * DAY).isoformat() for n in range(28)}
    assert {(x["action"], x["p"], x["by"]) for x in lines} == {("read", 1.0, "back-test")}
    model = pagescore.load(db_path)
    # The pages ranked against were not learned from: the fit stops a week before the end.
    assert model.about["to"] == (newest - 7 * DAY).isoformat()
    assert pagescore.cut_of(db_path, model) == report["start"] >= pagescore.LOWEST
    assert not pagescore.due(db_path)
    assert pagescore.due(db_path, today=newest + 7 * DAY)
    assert pagescore.by_night(lines) == [], "no gate judged those nights"


def test_a_worse_model_does_not_replace_the_one_in_use(
    session, db_path, tmp_path, small, monkeypatch
):
    past(session, tmp_path)
    pagescore.train(session, db_path, tmp_path)
    today, lines = utcnow().date(), len(pagescore.read_log(db_path))
    first = pagescore.load(db_path)
    old = {**first.about, "fitted": (today - 7 * DAY).isoformat()}
    pagescore.save(db_path, dataclasses.replace(first, about=old))
    assert pagescore.due(db_path)
    real = pagescore.scores
    worse = iter([{"nothing": 0.80, "adds": 0.70}, {"nothing": 0.81, "adds": 0.70}])
    monkeypatch.setattr(pagescore, "scores", lambda *_: next(worse))
    report = pagescore.train(session, db_path, tmp_path)
    assert report["kept"] == "the one in use, which is better"
    assert pagescore.load(db_path).about["fitted"] == old["fitted"]
    # Losing used the week's turn: refitting every night until one wins is not once a week.
    assert not pagescore.due(db_path)
    assert pagescore.due(db_path, today=today + 7 * DAY)

    monkeypatch.setattr(pagescore, "scores", real)
    report = pagescore.train(session, db_path, tmp_path)
    assert report["kept"] == "the new one" and report["before"]["nothing"] > 0.9
    assert pagescore.load(db_path).about["fitted"] == today.isoformat()
    assert pagescore.load(db_path).about["start"] == first.about["start"]
    assert len(pagescore.read_log(db_path)) == lines, "the back-test is the first model's alone"


def test_too_few_reads_fit_nothing(session, db_path, tmp_path, small):
    past(session, tmp_path, nights=15)
    assert pagescore.train(session, db_path, tmp_path)["kept"].startswith("none: 45 page(s)")
    assert pagescore.load(db_path) is None


def test_what_was_skipped_does_not_teach_that_every_low_page_is_dull(session, db_path, tmp_path):
    """The sampled read counts for twenty; the page nobody read is ranked, not learned."""
    sample, unread, plain = "https://n.example/s", "https://n.example/u", "https://n.example/p"
    seen = utcnow() - 9 * DAY
    queued(session, sample, status="no_project", attempts=1)
    aside(session, unread, attempts=1)
    queued(
        session, plain, status="no_project", feed="enrich:search", attempts=3,
        first_seen_at=seen, last_tried_at=utcnow(),
    )  # fmt: skip
    queued(session, "https://n.example/no-text", status="no_project")
    for url in (sample, unread, plain):
        cache_path(url, tmp_path).write_text(PROSE, encoding="utf-8")
    drawn = line(utcnow().date(), 0.1, action="sample", p=0.05, page=pagescore.page_id(sample))
    pagescore.append(db_path, [drawn])

    reads = {r.url: r for r in pagescore.past_reads(session, tmp_path, db_path=db_path)}
    assert {u: (r.gave, round(r.weight), r.news) for u, r in reads.items()} == {
        sample: ("no campus", 20, True),
        unread: ("", 1, True),
        plain: ("no campus", 1, False),
    }
    assert reads[plain].night == seen.date(), "a later try moved the date it was tried"


def test_a_page_nobody_read_still_counts_in_the_rank(session, db_path, tmp_path, small):
    """Ranked among read pages alone, each new model would take its fifth from what the last
    one had left, and the same cut would set more and more aside."""
    past(session, tmp_path)
    for n in range(20):
        row = aside(session, f"https://news.example/aside-{n}", title="dull headline", attempts=1)
        cache_path(row.url, tmp_path).write_text(f"webinar tips on a campus {PROSE}")
    reads = pagescore.past_reads(session, tmp_path, db_path=db_path)
    fitted, held = pagescore._fit_to(reads, reads[-1].night, tmp_path)
    assert fitted.about["held_out_pages"] == len(held) == 7 * 3 + 20
    same = next(r for r in held if "/same-" in r.url)
    # Under it: the week's seven empty pages, and the twenty that were not read.
    assert fitted.page.ranks([same.page])[0] == pytest.approx(27 / 41, abs=0.03)


def test_the_back_test_applies_the_new_campus_rule_as_it_stood_that_night(session, tmp_path):
    url, now = "https://n.example/x", utcnow()
    row = project(session, "Storey", "Microsoft", None, county="Storey County", created_at=now)
    project(session, "Lyon", "Microsoft", "Silver Springs", created_at=now - 9 * DAY)
    cache_path(url, tmp_path).write_text(
        "Storey County gave Microsoft's data center a tax break.", encoding="utf-8"
    )
    why = pagescore._rows_as_of(session, tmp_path)
    read = pagescore.Read(url, None, now.date(), True, "campus")
    assert why(read) == "names microsoft beside Storey County, where it has no row"
    row.created_at = now - 2 * DAY
    session.flush()
    assert pagescore._rows_as_of(session, tmp_path)(read) == ""


# --- the command ------------------------------------------------------------------------


def cli(db_path, *args: str) -> str:
    result = CliRunner().invoke(app, ["--db", str(db_path), "queue", "score", *args])
    assert result.exit_code == 0, result.output
    return " ".join(result.output.split())


def test_the_command_shows_the_cut_what_it_costs_and_what_came_nearest(session, db_path, model):
    aside(session, unsampled("a"), 4, title="A cooling webinar")
    aside(session, unsampled("b"), 19, title="Three campuses to watch")
    session.commit()
    today = utcnow().date()
    lines = [
        *an_open_night(today - DAY, useful_low=0),
        line(today, 0.1, "", action="aside", p=0.05),
    ]
    pagescore.append(db_path, [{**x, "cut": 0.0} if x["action"] == "read" else x for x in lines])
    said = cli(db_path)
    assert "fitted 2026-12-24 on 12,000 reads" in said
    assert "cut: the least promising 20% of new pages" in said
    assert "2 page(s) set aside unread" in said
    assert said.index("Three campuses to watch") < said.index("A cooling webinar")

    state = json.loads(
        CliRunner().invoke(app, ["--json", "--db", str(db_path), "queue", "score"]).output
    )
    assert (state["cut"], state["aside"], len(state["nights"])) == (0.2, 2, 1)
    assert state["loss"]["share"] == 0.0 < state["loss"]["high"], "numbers, not a sentence"

    assert "2 page(s) set aside by the page score are queued again" in cli(db_path, "--undo")
    assert "0 page(s) set aside unread" in cli(db_path)


def test_the_nightly_run_says_what_it_did_and_fits_the_first_model(
    session, db_path, small, monkeypatch, tmp_path
):
    monkeypatch.setattr("tracker.cli.queue.article_cache", lambda kind: tmp_path)
    past(session, tmp_path)
    said = cli(db_path, "--nightly")
    assert "page score: fitted" in said and "back-test start the cut at" in said
    assert "set aside unread" not in said, "nothing was judged before there was a model"
    assert cli(db_path, "--nightly") == (
        "page score: no new page was put to it tonight, so the cut stays"
    )

    today = utcnow().date()
    pagescore.append(db_path, [line(today, 0.01, "", action="aside", p=0.05)])
    said = cli(db_path, "--nightly")
    assert "page score: 1 of 1 new page(s) set aside unread" in said
    assert "of the useful pages" in said and "for tomorrow" in said
    assert "fitted" not in said, "a week has not passed"

    monkeypatch.setenv("TRACKER_PAGE_SCORE", "false")
    get_settings.cache_clear()
    assert cli(db_path, "--nightly") == "page score: off (`TRACKER_PAGE_SCORE=false`)"
