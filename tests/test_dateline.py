"""An announcement dated by its article (`tracker.ingest.dateline`).

"Yondr has announced plans to enter the Northern Virginia market" prints no date: the
paper's own does. Each test is one condition on letting that date stand: it is the
article's day or the day before, the page reports rather than lists, and one of its
sentences makes this project public without saying it was public already.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from tracker import backfill
from tracker.ingest import crawl, dateline
from tracker.ingest.fetch import FetchResult, cache_path
from tracker.llm import LLMReply
from tracker.models import Project, Source
from tracker.prompts import load_prompt
from tracker.upsert import recompute_from_sources

NAMES = crawl.site_names({"name": "Yondr Loudoun", "city": "Sterling", "county": "Loudoun County"})
PAGE = """Yondr Enters Northern Virginia Market

Yondr has announced plans to enter the Northern Virginia market with a 96-megawatt campus.
The company bought 270 acres in Loudoun County for the project. It is based in Europe.
"""


@pytest.mark.parametrize(
    ("value", "stands"),
    [
        (dt.date(2021, 6, 3), True),
        # "announced Wednesday", in Thursday's paper.
        ("2021-06-02", True),
        (dt.date(2021, 6, 1), False),
        # After the article was printed: not something it reports.
        (dt.date(2021, 6, 4), False),
        (None, False),
    ],
)
def test_only_the_articles_own_day_or_the_day_before_is_answered(value, stands):
    assert dateline.own_day(value, dt.datetime(2021, 6, 3, 14, 0)) is stands
    assert not dateline.own_day(value, None), "an undated page dates nothing"


@pytest.mark.parametrize(
    "sentence",
    [
        "Yondr has announced plans to enter the Northern Virginia market.",
        "CyrusOne says it will build a data center campus in Santa Clara, California.",
        "Google announces 2 data center campuses in Muskogee County",
        "Savvis announced plans this week to open a data center in the spring of 2014.",
    ],
)
def test_a_sentence_making_a_project_public_announces_it(sentence):
    assert dateline.announces(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "Richland Parish, where Meta previously announced a $10 billion data center.",
        "Skybox first announced the project with a 26 MW building.",
        "The campus, announced in 2021, is taking shape.",
        "The park was announced last year by the county.",
        "The building has 270 employees.",
    ],
)
def test_a_retelling_does_not(sentence):
    assert not dateline.announces(sentence)


def test_the_sentence_cited_names_the_developer_and_the_place_where_one_does():
    text = "Yondr will build in Europe, it said today, as in every year before this one.\n" + PAGE
    found = dateline.announcing_sentence(text, names=NAMES, company="Yondr Group")
    assert found == "Yondr will build in Europe, it said today, as in every year before this one."

    text += "Yondr plans to develop its Loudoun County land in three stages over six years."
    found = dateline.announcing_sentence(text, names=NAMES, company="Yondr Group")
    assert found.startswith("Yondr plans to develop its Loudoun County land")
    assert dateline.announcing_sentence(PAGE, names=frozenset({"reno"}), company="Tract") is None


def test_a_directory_dates_nothing():
    asked = (dt.date(2021, 6, 3), dt.datetime(2021, 6, 3))
    answer = dateline.evidence(
        *asked, "https://news.example/y", PAGE, names=NAMES, company="Yondr Group"
    )
    assert answer == (
        "Yondr has announced plans to enter the Northern Virginia market with a 96-megawatt campus."
    )
    for listing in ("https://www.datacentermap.com/y", "https://baxtel.com/y"):
        assert dateline.evidence(*asked, listing, PAGE, names=NAMES, company="Yondr Group") is None


# --- where it is applied ------------------------------------------------------------------


def _read(published, quote, *, text=PAGE):
    reply = {
        "projects": [
            {
                "name": "Yondr Loudoun",
                "company": "Yondr Group",
                "county": "Loudoun County",
                "state": "VA",
                "first_announced": "2021-06-03",
                "evidence": [{"field": "first_announced", "quote": quote}],
            }
        ]
    }
    page = FetchResult("https://news.example/yondr", True, text, 200, published_at=published)
    answer = LLMReply("", "stop", 1, 1, "fake-model")
    (record,) = crawl.build_records(page, reply, prompt=load_prompt("extract-v1"), reply=answer)
    return record.sources[0]


ANNOUNCED = "Yondr has announced plans to enter the Northern Virginia market"


def test_reading_a_page_keeps_the_date_its_sentence_does_not_state():
    source = _read(dt.datetime(2021, 6, 3), ANNOUNCED)

    assert "first_announced" not in source.unconfirmed
    assert source.quotes["first_announced"] == ANNOUNCED
    assert source.claims["first_announced"] == dt.date(2021, 6, 3)
    assert source.claim_meta["first_announced"]["dated_by"] == "article"


def test_reading_a_page_still_refuses_a_date_that_is_not_its_own():
    source = _read(dt.datetime(2021, 9, 1), ANNOUNCED)

    assert dict(source.unconfirmed_reasons)["first_announced"] == "quote_off_target"


def _refused(session, **claims):
    project = Project(
        name="Yondr Loudoun",
        company="Yondr Group",
        county="Loudoun County",
        state="VA",
        dedup_key="yondr|county:loudoun|VA",
        phase="announced",
    )
    session.add(project)
    session.flush()
    source = Source(
        project_id=project.id,
        url="https://news.example/yondr",
        source_type="trade_press",
        fetched_at=dt.datetime(2026, 9, 1),
        published_at=dt.datetime(2021, 6, 3),
        claims=json.dumps({"first_announced": "2021-06-03", **claims}),
        quotes=json.dumps({}),
        unconfirmed_fields="first_announced",
        unconfirmed_reasons=json.dumps({"first_announced": "quote_off_target"}),
    )
    session.add(source)
    session.commit()
    return project, source


def test_the_nightly_free_step_answers_a_refusal_on_file_from_the_saved_page(session, tmp_path):
    project, source = _refused(session)
    cache_path(source.url, tmp_path).write_text(PAGE, encoding="utf-8")
    recompute_from_sources(session, project)
    assert project.first_announced is None

    assert backfill.regate_scope(session, apply=False, articles=tmp_path).announced == 1
    assert source.unconfirmed_fields == "first_announced", "a preview writes nothing"

    report = backfill.regate_scope(session, apply=True, articles=tmp_path)
    recompute_from_sources(session, project)

    assert report.announced == 1
    assert project.first_announced == dt.date(2021, 6, 3)
    assert source.unconfirmed_reasons is None and source.fields == "first_announced"
    assert json.loads(source.quotes)["first_announced"].startswith("Yondr has announced plans")
    assert backfill.regate_scope(session, apply=True, articles=tmp_path).announced == 0


def test_a_refusal_with_no_saved_page_or_no_announcement_stands(session, tmp_path):
    _project, source = _refused(session)
    assert backfill.regate_scope(session, apply=True, articles=tmp_path).announced == 0

    page = "Yondr previously announced its Loudoun County campus. " * 3
    cache_path(source.url, tmp_path).write_text(page, encoding="utf-8")
    assert backfill.regate_scope(session, apply=True, articles=tmp_path).announced == 0
    assert source.unconfirmed_fields == "first_announced"


# --- it fills a gap and never argues -------------------------------------------------------


def _also(session, project, url, published, first_announced=None, quote=None, precision=None):
    meta = {"first_announced": {"date_precision": precision}} if precision else {}
    source = Source(
        project_id=project.id,
        url=url,
        source_type="trade_press",
        fetched_at=dt.datetime(2026, 9, 1),
        published_at=published,
        claims=json.dumps({"company": "Yondr Group"}
                          | ({"first_announced": first_announced} if first_announced else {})),
        fields="company" + (",first_announced" if first_announced else ""),
        quotes=json.dumps({"first_announced": quote} if quote else {}),
        claim_meta=json.dumps(meta) if meta else None,
    )  # fmt: skip
    session.add(source)
    session.commit()
    session.refresh(project)


@pytest.mark.parametrize(
    ("other", "expected"),
    [
        # Nothing else on the row: the article's day stands.
        (None, dt.date(2021, 6, 3)),
        # The same news on another page, a day before.
        ((dt.datetime(2021, 6, 2), None, None, None), dt.date(2021, 6, 3)),
        # Somebody had already reported the campus: this article announced something later.
        ((dt.datetime(2020, 1, 15), None, None, None), None),
        # A sentence states a year that contains the day: the day is the finer telling.
        ((dt.datetime(2026, 8, 1), "2021-01-01", "announced in 2021", "year"),
         dt.date(2021, 6, 3)),
        # A sentence states another day.
        ((dt.datetime(2026, 8, 1), "2021-03-09", "announced on March 9, 2021", None),
         dt.date(2021, 3, 9)),
        # A year that does not contain it: a third building, or a contractor's repost.
        ((dt.datetime(2026, 8, 1), "2018-01-01", "announced in 2018", "year"),
         dt.date(2018, 1, 1)),
    ],
)  # fmt: skip
def test_the_articles_day_fills_a_gap_or_narrows_a_year_and_nothing_else(
    session, tmp_path, other, expected
):
    project, source = _refused(session, company="Yondr Group")
    cache_path(source.url, tmp_path).write_text(PAGE, encoding="utf-8")
    backfill.regate_scope(session, apply=True, articles=tmp_path)
    if other:
        _also(session, project, "https://other.example/x", *other)

    recompute_from_sources(session, project)

    assert project.first_announced == expected


def test_a_directory_seen_earlier_does_not_push_the_articles_day_out(session, tmp_path):
    project, source = _refused(session, company="Yondr Group")
    cache_path(source.url, tmp_path).write_text(PAGE, encoding="utf-8")
    backfill.regate_scope(session, apply=True, articles=tmp_path)
    _also(session, project, "https://www.datacentermap.com/y", dt.datetime(2020, 1, 15))
    recompute_from_sources(session, project)
    assert project.first_announced == dt.date(2021, 6, 3)


def test_the_claim_list_says_which_date_is_only_its_articles(session, tmp_path):
    """Set aside for a date a sentence states, it stood in the list beside "the earliest
    anybody saw", an earlier day with nothing to say why it did not win."""
    from tracker import export, facts

    project, source = _refused(session, company="Yondr Group")
    cache_path(source.url, tmp_path).write_text(PAGE, encoding="utf-8")
    backfill.regate_scope(session, apply=True, articles=tmp_path)
    _also(session, project, "https://other.example/x", dt.datetime(2026, 8, 1), "2022-03-09",
          "announced on March 9, 2022")  # fmt: skip
    recompute_from_sources(session, project)
    session.commit()

    told = export.claims_for(session, project.id)["first_announced"]["claims"]
    assert {c["value"]: (c["is_winner"], c["by_article"]) for c in told} == {
        "2022-03-09": (True, False),
        "2021-06-03": (False, True),
    }
    claims = facts.Statements(project).claims_by_field()["first_announced"]
    assert {str(c.value): c.by_article for c in claims} == {"2022-03-09": False, "2021-06-03": True}
