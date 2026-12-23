"""When a decision stops holding (`tracker.expiry`, `tracker logic expire`).

Each test is one promise: a ruling records when and by whom; a sentence reporting a
change reads as one and an echo of an old figure does not; an answer reopens on a
change report published after it and on nothing else, and then is neither scored nor
applied until it is loaded again; a `superseded` ruling lifts when a later report goes
back to its figure and a `misread` never does; an answer's claim is dated, so it
grows stale like any other.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from tracker import answer_apply, answer_key, expiry
from tracker.conflicts import DATED_FROM, lift_ruling, ruling_of, supersede
from tracker.ingest.crawl import reports_change
from tracker.ingest.records import IngestRecord, SourceRecord
from tracker.models import AnswerKey, IngestUrl, Project, Source
from tracker.upsert import recompute_from_sources, upsert_record

# --- reading a change -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("quote", "value", "field", "year"),
    [
        (
            "Amazon recently announced it was expanding its planned data center investment "
            "in Caddo and Bossier Parishes, increasing its investment from $12 billion to "
            "$18 billion.",
            18e9,
            "investment_usd",
            2026,
        ),
        ("In July this year, it raised the investment to more than $50 billion.", 50e9,
         "investment_usd", 2026),
        ("Dalton, Georgia is being expanded to 450 megawatts gross", 450.0, "mw_planned", 2026),
        ("The campus will now total $18 billion, up from $12 billion.", 18e9, "investment_usd",
         2026),
        ("The first phase, now delayed to 2028, was due in 2027.", "2028-01-01",
         "expected_online", 2026),
        ("Opening moved from late 2027 to mid-2028.", "2028-07-01", "expected_online", 2026),
    ],
)  # fmt: skip
def test_a_sentence_saying_the_figure_moved_reports_a_change(quote, value, field, year):
    assert reports_change(quote, value, field, year)


@pytest.mark.parametrize(
    ("quote", "value", "field", "year"),
    [
        # The echo: an old launch figure, printed again two years on.
        ("Meta announced it will build a $10 billion artificial intelligence data center",
         10e9, "investment_usd", 2026),
        # A retelling of an old change, dated by its own clause.
        ("In September 2025, Microsoft revealed it was increasing its investment in the "
         "project to $7.3 billion.", 7.3e9, "investment_usd", 2026),
        # A possibility is a ceiling, not a change.
        ("It has since scaled to 2.7GW with a potential buildout to 10GW", 10000.0,
         "mw_planned", 2026),
        ("The project could grow to 5 GW.", 5000.0, "mw_planned", 2026),
        ("Oracle is brushing off the growing worries around Project Jupiter, its $165 "
         "billion AI data centre campus.", 165e9, "investment_usd", 2026),
        # The old figure of a change is not where it landed.
        ("increasing its investment from $12 billion to $18 billion", 12e9, "investment_usd",
         2026),
        ("Completion is scheduled for 2028.", "2028-01-01", "expected_online", 2026),
    ],
)  # fmt: skip
def test_an_echo_or_a_possibility_is_not_a_change(quote, value, field, year):
    assert not reports_change(quote, value, field, year)


# --- rows -----------------------------------------------------------------------------


def _row(session, name, *sources):
    """A campus cited by `(url, field, value, quote, published)` sources."""
    records = [
        SourceRecord(
            url=url,
            source_type="trade_press",
            excerpt="excerpt",
            claims={field: value},
            quotes={field: quote},
            fetched_at=dt.datetime(2026, 11, 13),
        )
        for url, field, value, quote, _ in sources
    ]
    result = upsert_record(
        session,
        IngestRecord(
            # A company of its own, so two rows in one test are two campuses.
            project={
                "company": f"Owner of {name}",
                "name": name,
                "city": "Englewood",
                "state": "CO",
            },
            sources=records,
        ),
    )
    session.flush()
    project = session.get(Project, result.project_id)
    for url, _f, _v, _q, published in sources:
        source = next(s for s in project.sources if s.url == url)
        source.published_at = published
    session.flush()
    recompute_from_sources(session, project)
    session.commit()
    return project


def _source(project, url) -> Source:
    return next(s for s in project.sources if s.url == url)


def _answer(session, project, field, value, recorded, **kw) -> AnswerKey:
    answer = AnswerKey(
        project_id=project.id,
        field=field,
        value=value,
        status="verified",
        method="test",
        recorded_at=recorded,
        **kw,
    )
    session.add(answer)
    session.commit()
    return answer


# --- rulings carry a date and a name ---------------------------------------------------


def test_a_ruling_records_when_and_by_whom_and_a_lift_forgets_it(session):
    project = _row(
        session,
        "Campus R",
        ("https://a.example/1", "mw_planned", 300.0, "a 300 MW campus", None),
    )
    source = _source(project, "https://a.example/1")

    assert supersede(source, "mw_planned", by="operator", reason="misread")
    ruling = ruling_of(source, "mw_planned")
    assert ruling.reason == "misread" and ruling.by == "operator"
    assert ruling.on == dt.datetime.now(dt.UTC).date()

    assert lift_ruling(source, "mw_planned")
    assert ruling_of(source, "mw_planned") is None
    assert "mw_planned" not in json.loads(source.rulings or "{}")


def test_an_undated_ruling_counts_as_made_when_dating_began(session):
    project = _row(
        session,
        "Campus U",
        ("https://a.example/1", "mw_planned", 300.0, "a 300 MW campus", None),
    )
    source = _source(project, "https://a.example/1")
    source.unconfirmed_reasons = json.dumps({"mw_planned": "superseded"})
    source.rulings = None

    ruling = ruling_of(source, "mw_planned")
    assert ruling.on is None and ruling.made == DATED_FROM


def test_an_entry_left_behind_by_a_dropped_ruling_is_ignored(session):
    project = _row(
        session,
        "Campus D",
        ("https://a.example/1", "mw_planned", 300.0, "a 300 MW campus", None),
    )
    source = _source(project, "https://a.example/1")
    source.rulings = json.dumps({"mw_planned": {"on": "2026-01-01", "by": "agent"}})

    assert ruling_of(source, "mw_planned") is None, "no decision stands, whatever the entry"


# --- answers ----------------------------------------------------------------------------


def test_an_answer_reopens_on_a_later_report_that_the_figure_changed(session):
    project = _row(
        session,
        "Campus A",
        ("https://a.example/old", "investment_usd", 3e9, "a $3 billion campus",
         dt.datetime(2026, 3, 1)),
        ("https://a.example/new", "investment_usd", 5e9,
         "the developer raised its investment to $5 billion", dt.datetime(2026, 12, 2)),
    )  # fmt: skip
    answer = _answer(
        session,
        project,
        "investment_usd",
        "3000000000",
        dt.datetime(2026, 11, 1),
        source_url="https://a.example/old",
        quote="a $3 billion campus",
    )

    found = expiry.expire(session, apply=True)
    session.commit()

    (item,) = found.answers
    assert item.report.source_id == _source(project, "https://a.example/new").id
    assert answer.reopened_on is not None
    assert answer.reopened_by == item.report.source_id
    ruling = ruling_of(_source(project, "https://a.example/old"), "investment_usd")
    assert ruling.reason == "superseded" and ruling.by == expiry.BY
    assert project.investment_usd == 5e9
    assert "answer_reopened" in (project.notes or "")

    assert answer_key.answers(session) == [], "a reopened answer is not scored or applied"
    assert answer_key.score(session).reopened == 1
    assert answer_apply.plan(session) == []
    assert expiry.expire(session, apply=False).answers == [], "reopened once"


def test_an_echo_after_the_answer_does_not_reopen_it(session):
    project = _row(
        session,
        "Campus E",
        ("https://a.example/old", "investment_usd", 3e9, "a $3 billion campus",
         dt.datetime(2026, 3, 1)),
        ("https://a.example/echo", "investment_usd", 10e9,
         "Meta announced it will build a $10 billion data center", dt.datetime(2026, 12, 2)),
    )  # fmt: skip
    _answer(session, project, "investment_usd", "3000000000", dt.datetime(2026, 11, 1))

    assert expiry.expire(session, apply=False).answers == []


def test_a_change_reported_before_the_answer_was_recorded_does_not_reopen_it(session):
    project = _row(
        session,
        "Campus B",
        ("https://a.example/new", "investment_usd", 5e9,
         "the developer raised its investment to $5 billion", dt.datetime(2026, 6, 1)),
    )  # fmt: skip
    _answer(session, project, "investment_usd", "3000000000", dt.datetime(2026, 11, 1))

    assert expiry.expire(session, apply=False).answers == [], "the researcher saw it"


def test_a_later_stage_reopens_a_phase_answer_and_an_earlier_one_does_not(session):
    project = _row(
        session,
        "Campus P",
        ("https://a.example/built", "phase", "operational",
         "the data center began operations this month", dt.datetime(2027, 2, 1)),
    )  # fmt: skip
    _answer(session, project, "phase", "construction", dt.datetime(2026, 11, 1))
    assert [i.field for i in expiry.expire(session, apply=False).answers] == ["phase"]

    other = _row(
        session,
        "Campus Q",
        ("https://a.example/news", "phase", "announced",
         "the project was announced last year", dt.datetime(2027, 2, 1)),
    )  # fmt: skip
    _answer(session, other, "phase", "construction", dt.datetime(2026, 11, 1))
    assert [i.project_id for i in expiry.expire(session, apply=False).answers] == [project.id]


def test_loading_an_answer_again_clears_its_reopening(session):
    project = _row(
        session,
        "Campus L",
        ("https://a.example/x", "mw_planned", 300.0, "a 300 MW campus", None),
    )
    answer = _answer(
        session,
        project,
        "mw_planned",
        "300",
        dt.datetime(2026, 11, 1),
        reopened_on=dt.date(2026, 12, 3),
    )
    record = answer_key.parse(
        {
            "project_id": project.id,
            "name": project.name,
            "field": "mw_planned",
            "value": "300",
            "status": "verified",
            "method": "re-checked",
        }
    )
    answer_key.load(session, [record], replace=True)

    assert answer.reopened_on is None and answer.reopened_by is None


# --- superseded rulings ------------------------------------------------------------------


def _ruled(source, field, reason, on):
    source.unconfirmed_reasons = json.dumps({field: reason})
    source.unconfirmed_fields = field
    source.rulings = json.dumps({field: {"on": on, "by": "model"}})


def test_a_superseded_ruling_lifts_when_a_later_report_goes_back_to_its_figure(session):
    project = _row(
        session,
        "Campus S",
        ("https://a.example/2024", "mw_planned", 300.0, "a 300 MW campus",
         dt.datetime(2024, 5, 1)),
        ("https://a.example/2025", "mw_planned", 500.0, "now a 500 MW campus",
         dt.datetime(2025, 5, 1)),
        ("https://a.example/2026", "mw_planned", 300.0,
         "the developer scaled back the campus to 300 MW", dt.datetime(2026, 5, 1)),
    )  # fmt: skip
    old = _source(project, "https://a.example/2024")
    _ruled(old, "mw_planned", "superseded", "2025-06-01")
    session.commit()

    found = expiry.expire(session, apply=True)
    session.commit()

    (item,) = found.rulings
    assert item.source_id == old.id
    assert ruling_of(old, "mw_planned") is None
    assert "ruling_reopened" in (project.notes or "")


def test_a_misread_never_lifts_and_a_report_before_the_ruling_lifts_nothing(session):
    project = _row(
        session,
        "Campus M",
        ("https://a.example/misread", "mw_planned", 300.0, "Building A is 300 MW",
         dt.datetime(2024, 5, 1)),
        ("https://a.example/early", "mw_planned", 200.0, "a 200 MW campus",
         dt.datetime(2024, 5, 1)),
        ("https://a.example/2026", "mw_planned", 300.0,
         "the developer scaled back the campus to 300 MW", dt.datetime(2026, 5, 1)),
        ("https://a.example/2026b", "mw_planned", 200.0,
         "the developer cut the campus to 200 MW", dt.datetime(2026, 5, 1)),
    )  # fmt: skip
    _ruled(_source(project, "https://a.example/misread"), "mw_planned", "misread", "2025-06-01")
    _ruled(_source(project, "https://a.example/early"), "mw_planned", "superseded", "2026-09-01")
    session.commit()

    assert expiry.expire(session, apply=False).rulings == []


# --- a repeat inherits a misreading -------------------------------------------------------


def _louisa(session, name="Campus Echo"):
    """Amazon's Louisa County shape: "$11 billion" is two campuses' figure, ruled a
    misreading on the first article, then printed again by a later one."""
    project = _row(
        session,
        name,
        ("https://a.example/county", "investment_usd", 11e9,
         "AWS is planning an $11 billion investment to establish two data center campuses",
         dt.datetime(2023, 8, 31)),
        ("https://a.example/repeat", "investment_usd", 11e9,
         "Louisa County is excited about AWS's $11 billion investment there",
         dt.datetime(2023, 9, 6)),
    )  # fmt: skip
    return (
        project,
        _source(project, "https://a.example/county"),
        _source(project, "https://a.example/repeat"),
    )


def test_a_later_repeat_of_a_misread_figure_is_ruled_out_with_it(session):
    project, ruled, repeat = _louisa(session)
    _ruled(ruled, "investment_usd", "misread", "2026-11-01")  # before the repeat was fetched
    session.commit()

    found = expiry.expire(session, apply=True)
    session.commit()

    (item,) = found.echoes
    assert (item.source_id, item.report.source_id) == (ruled.id, repeat.id)
    ruling = ruling_of(repeat, "investment_usd")
    assert ruling.reason == "misread" and ruling.by == expiry.BY_ECHO
    assert project.investment_usd is None
    assert "misread_carried" in (project.notes or "")
    assert expiry.expire(session, apply=False).echoes == [], "carried once"


def _reread(session, source, on, status="ok"):
    """The queue's record of the page's last visit: a re-read moves this, not the citation."""
    session.add(IngestUrl(url=source.url, run_id="t", status=status, last_tried_at=on))


def test_a_misread_figure_a_later_re_read_wrote_back_is_ruled_out_again(session):
    """Amazon's Louisa County again: the page was on the row before the ruling, and the
    re-read that wrote "$11 billion" afterwards left its fetch date where it was."""
    project, ruled, repeat = _louisa(session)
    _ruled(ruled, "investment_usd", "misread", "2026-11-20")  # after the page was fetched
    _reread(session, repeat, dt.datetime(2026, 12, 3))
    session.commit()

    (item,) = expiry.expire(session, apply=True).echoes

    assert item.report.source_id == repeat.id
    assert project.investment_usd is None


def test_a_page_that_failed_to_load_again_keeps_the_day_it_was_read(session):
    _, ruled, repeat = _louisa(session)
    _ruled(ruled, "investment_usd", "misread", "2026-11-20")
    _reread(session, repeat, dt.datetime(2026, 12, 3), status="fetch_error")
    session.commit()

    assert expiry.expire(session, apply=False).echoes == []


def test_an_undated_misreading_reaches_every_repeat(session):
    """Ruled before rulings carried a day, so nothing says which came first."""
    _, ruled, repeat = _louisa(session)
    ruled.unconfirmed_reasons = json.dumps({"investment_usd": "misread"})
    repeat.fetched_at = dt.datetime(2026, 10, 2)  # before `conflicts.DATED_FROM`
    session.commit()

    (item,) = expiry.expire(session, apply=False).echoes

    assert item.report.source_id == repeat.id


@pytest.mark.parametrize(
    ("reason", "ruled_on", "quote", "answered"),
    [
        # In front of whoever ruled, and left standing.
        ("misread", "2026-11-20", None, False),
        # A campus can go back to an earlier plan: a superseded figure is not carried.
        ("superseded", "2026-11-01", None, False),
        # The repeat reports a change to the figure.
        ("misread", "2026-11-01", "AWS raised its investment to $11 billion", False),
        # A verified answer says the figure is right.
        ("misread", "2026-11-01", None, True),
    ],
)
def test_a_repeat_keeps_its_claim_when_the_ruling_does_not_reach_it(
    session, reason, ruled_on, quote, answered
):
    project, ruled, repeat = _louisa(session)
    _ruled(ruled, "investment_usd", reason, ruled_on)
    if quote:
        repeat.quotes = json.dumps({"investment_usd": quote})
    if answered:
        _answer(session, project, "investment_usd", "11000000000", dt.datetime(2026, 11, 2))
    session.commit()

    assert expiry.expire(session, apply=False).echoes == []


@pytest.mark.parametrize(
    ("ruled", "repeat", "quote", "carried"),
    [
        (672.0, 672.0, "a 672 MW campus", True),
        # Rounded by its own sentence: Microsoft's Abilene lease, 672 MW.
        (672.0, 700.0, "agreed to lease a roughly 700-megawatt data center project", True),
        # Within 5%, stated outright, and another figure.
        (672.0, 700.0, "a 700 MW campus", False),
    ],
)
def test_a_repeat_is_the_same_figure_and_not_one_near_it(session, ruled, repeat, quote, carried):
    project = _row(
        session,
        "Campus Near",
        ("https://a.example/1", "mw_planned", ruled, "672 MW", dt.datetime(2026, 3, 1)),
        ("https://a.example/2", "mw_planned", repeat, quote, dt.datetime(2026, 4, 1)),
    )  # fmt: skip
    _ruled(_source(project, "https://a.example/1"), "mw_planned", "misread", "2026-11-01")
    session.commit()

    assert bool(expiry.expire(session, apply=False).echoes) is carried


def _listed(session, *, by="agent", fields="investment_usd"):
    """Project Spring's shape: the agent struck a directory's $3 billion, and two articles
    citing the city's filings were struck after it, one by one."""
    project = _row(
        session,
        "Campus Spring",
        ("https://www.datacentermap.com/spring", "investment_usd", 3e9, "$3B", None),
        ("https://news.example/filings", "investment_usd", 3e9,
         "The campus is estimated at $3 billion, according to city filings.",
         dt.datetime(2026, 11, 20)),
    )  # fmt: skip
    listing = _source(project, "https://www.datacentermap.com/spring")
    _ruled(listing, "investment_usd", "misread", "2026-11-01")
    listing.rulings = json.dumps({"investment_usd": {"on": "2026-11-01", "by": by}})
    listing.fields = fields
    session.commit()
    return project, listing, _source(project, "https://news.example/filings")


def test_an_agents_ruling_on_a_listing_does_not_reach_a_report(session):
    project, listing, report = _listed(session)
    assert expiry.expire(session, apply=False).echoes == []

    # Struck before the rule knew better: let back in, once.
    supersede(report, "investment_usd", by=expiry.BY_ECHO, reason="misread")
    recompute_from_sources(session, project)
    session.commit()
    assert project.investment_usd is None

    (item,) = expiry.expire(session, apply=True).released
    assert (item.source_id, item.report.source_id) == (listing.id, report.id)
    assert project.investment_usd == 3e9
    assert expiry.expire(session, apply=False).released == []


@pytest.mark.parametrize("by", ["operator", "answer key", "model"])
def test_anybody_elses_ruling_still_reaches_it(session, by):
    _project, _listing, report = _listed(session, by=by)
    (item,) = expiry.expire(session, apply=False).echoes
    assert item.report.source_id == report.id


def test_a_released_repeat_needs_the_ruling_it_came_from_on_the_row(session):
    """The page behind the ruling was read again and says something else: nothing here
    says the repeat was wrongly struck."""
    _project, listing, report = _listed(session)
    supersede(report, "investment_usd", by=expiry.BY_ECHO, reason="misread")
    lift_ruling(listing, "investment_usd")
    session.commit()
    assert expiry.expire(session, apply=False).released == []


def test_a_date_is_never_carried(session):
    project = _row(
        session,
        "Campus Dated",
        ("https://a.example/1", "expected_online", "2027-01-01", "Building A opens in 2027",
         dt.datetime(2025, 1, 1)),
        ("https://a.example/2", "expected_online", "2027-01-01", "the campus opens in 2027",
         dt.datetime(2025, 2, 1)),
    )  # fmt: skip
    _ruled(_source(project, "https://a.example/1"), "expected_online", "misread", "2026-11-01")
    session.commit()

    assert expiry.expire(session, apply=False).echoes == []


# --- "nobody has published one" ends when somebody does ------------------------------------

HERE = "the Englewood facility will cost that much"


@pytest.mark.parametrize(
    ("value", "url", "published", "quote", "reopens", "left"),
    [
        (662e6, "https://news.example/new", dt.datetime(2026, 11, 30), HERE, True,
         {662e6, 20e9}),
        # The programme's old total, printed again: weighed when the answer was recorded.
        (20e9, "https://news.example/again", dt.datetime(2026, 11, 30), HERE, False, {None}),
        # Published before the answer, and read after it.
        (662e6, "https://news.example/old", dt.datetime(2026, 9, 1), HERE, False, {None}),
        # A directory reports nothing of its own; its line still fills the gap.
        (662e6, "https://www.datacentermap.com/x", dt.datetime(2026, 11, 30), HERE, False,
         {662e6}),
        # The sentence names another place, or no place: the figure is a neighbour's.
        (662e6, "https://news.example/memphis", dt.datetime(2026, 11, 30),
         "a $662 million data center in Memphis", False, {662e6}),
    ],
)  # fmt: skip
def test_an_empty_answer_reopens_on_the_first_new_figure(
    session, value, url, published, quote, reopens, left
):
    project = _row(
        session,
        "Campus Empty",
        ("https://news.example/programme", "investment_usd", 20e9,
         "a $20 billion program across the state", dt.datetime(2026, 6, 1)),
        (url, "investment_usd", value, quote, published),
    )  # fmt: skip
    answer = _answer(session, project, "investment_usd", None, dt.datetime(2026, 11, 1))

    found = expiry.expire(session, apply=True)

    assert bool(found.answers) is reopens
    assert (answer.reopened_on is not None) is reopens
    # Unless it reopened, what the answer was weighed against is out, reprints included.
    assert project.investment_usd in left


def test_a_struck_figure_one_buildings_and_an_old_one_do_not_reopen_an_empty_answer(session):
    project = _row(
        session,
        "Campus Struck",
        ("https://a.example/1", "investment_usd", 69e9, "a $69 billion program",
         dt.datetime(2026, 11, 20)),
        ("https://a.example/2", "investment_usd", 69e9, "its $69 billion program in Englewood",
         dt.datetime(2026, 12, 20)),
        ("https://a.example/3", "investment_usd", 2e8, "a $200 million building in Englewood",
         dt.datetime(2026, 12, 20)),
        ("https://a.example/4", "investment_usd", 4e9, "in March it put Englewood at $4 billion",
         dt.datetime(2026, 12, 20)),
    )  # fmt: skip
    _ruled(_source(project, "https://a.example/1"), "investment_usd", "misread", "2026-11-21")
    _source(project, "https://a.example/2").fetched_at = dt.datetime(2026, 12, 20)
    part = _source(project, "https://a.example/3")
    part.claim_meta = json.dumps({"investment_usd": {"scope": "building"}})
    told = _source(project, "https://a.example/4")
    told.claim_meta = json.dumps({"investment_usd": {"as_of": "2026-03-01"}})
    answer = _answer(session, project, "investment_usd", None, dt.datetime(2026, 11, 1))
    found = expiry.expire(session, apply=True)
    assert found.answers == [] and answer.reopened_on is None
    assert [e.report.url for e in found.echoes] == ["https://a.example/2"], "and it is struck"


# --- a stop ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("papers", "reopens"),
    [
        (("https://one.example/a", "https://two.example/a"), True),
        (("https://one.example/a", "https://one.example/b"), False),  # one publisher, twice
        (("https://one.example/a", "https://www.datacentermap.com/x"), False),
    ],
)
def test_a_verified_stage_reopens_on_a_stop_two_publishers_report(session, papers, reopens):
    """Monarch, verified under construction, was paused six weeks later. No stop could reopen
    an answer, so each night put "construction" back and refused the judges who struck it."""
    project = _row(
        session,
        "Campus Stop",
        ("https://a.example/works", "phase", "construction", "construction is under way",
         dt.datetime(2026, 6, 1)),
        *((url, "phase", "paused", "the developer paused work", dt.datetime(2026, 12, 9))
          for url in papers),
    )  # fmt: skip
    answer = _answer(session, project, "phase", "construction", dt.datetime(2026, 11, 1),
                     source_url="https://a.example/works", quote="construction is under way")  # fmt: skip
    assert project.phase == "paused"
    found = expiry.expire(session, apply=True)
    assert bool(found.answers) is reopens and (answer.reopened_on is not None) is reopens
    assert project.phase == "paused"


# --- a reopening closes --------------------------------------------------------------------


def _raised(session, name):
    """$12 billion, verified, and then raised to $18 billion: the answer is reopened."""
    project = _row(
        session,
        name,
        ("https://a.example/old", "investment_usd", 12e9, "a $12 billion campus",
         dt.datetime(2026, 5, 1)),
        ("https://n.example/raise", "investment_usd", 18e9,
         "the developer raised its investment to $18 billion", dt.datetime(2026, 11, 20)),
    )  # fmt: skip
    _source(project, "https://a.example/old").source_type = "company_filing"
    answer = _answer(session, project, "investment_usd", "12000000000", dt.datetime(2026, 11, 1),
                     source_url="https://a.example/old", quote="a $12 billion campus")  # fmt: skip
    expiry.expire(session, apply=True)
    session.commit()
    assert answer.reopened_on is not None and project.investment_usd == 18e9
    return project, answer, _source(project, "https://n.example/raise")


@pytest.mark.parametrize(("latest", "closes"), [(25e9, False), (12e9, True)])
def test_a_report_restated_since_brings_the_answer_back_only_if_it_agrees(session, latest, closes):
    project, answer, raised = _raised(session, "Campus Restated")
    session.add(Source(project_id=project.id, url="https://n.example/latest",
                       source_type="trade_press", fetched_at=dt.datetime(2026, 12, 20),
                       published_at=dt.datetime(2026, 12, 20), fields="investment_usd",
                       claims=json.dumps({"investment_usd": latest}),
                       quotes=json.dumps({"investment_usd": f"the ${latest / 1e9:g} billion campus"})))  # fmt: skip
    supersede(raised, "investment_usd", by="model")
    session.commit()
    session.refresh(project)
    recompute_from_sources(session, project)
    assert project.investment_usd == latest
    found = expiry.expire(session, apply=True)
    assert bool(found.closed) is closes and (answer.reopened_on is None) is closes
    assert project.investment_usd == latest


@pytest.mark.parametrize("fate", ["read again", "deleted", "moved", "a directory"])
def test_a_reopening_closes_when_its_report_is_gone(session, fate, monkeypatch):
    from tracker import confidence

    project, answer, raised = _raised(session, "Campus Gone")
    if fate == "read again":
        raised.claims = json.dumps({"investment_usd": 12e9})
        raised.quotes = json.dumps({"investment_usd": "the $12 billion campus"})
    elif fate == "deleted":
        session.delete(raised)
    elif fate == "moved":
        other = _row(session, "Campus Other", ("https://z.example/z", "mw_planned", 5.0, "5 MW",
                                               None))  # fmt: skip
        raised.project_id = other.id
    else:
        was = confidence.is_tertiary
        monkeypatch.setattr(confidence, "is_tertiary", lambda s: "n.example" in s.url or was(s))
    session.commit()
    session.expire_all()
    recompute_from_sources(session, project)
    assert len(expiry.expire(session, apply=True).closed) == 1
    assert answer.reopened_on is None and project.investment_usd == 12e9
    old = _source(project, "https://a.example/old")
    assert ruling_of(old, "investment_usd") is None, "its own sentence is back in the merge"


def test_asked_about_one_campus_it_dates_no_others(session):
    one = _row(session, "Campus X", ("https://a.example/x", "mw_planned", 300.0, "300 MW", None))
    two = _row(session, "Campus Y", ("https://a.example/y", "mw_planned", 400.0, "400 MW", None))
    for project, value in ((one, "300"), (two, "400")):
        _answer(session, project, "mw_planned", value, dt.datetime(2026, 11, 1),
                source_url=project.sources[0].url, quote=f"{value} MW")  # fmt: skip
    assert expiry.expire(session, apply=True, project_ids=[one.id]).dated == 1
    assert "as_of" not in (two.sources[0].claim_meta or "")


def test_the_preview_lists_what_applying_does_and_writes_nothing(session, db_path):
    from typer.testing import CliRunner

    from tracker.cli import app

    _project, answer, raised = _raised(session, "Campus Preview")
    raised.claims = json.dumps({"investment_usd": 12e9})
    raised.quotes = json.dumps({"investment_usd": "the $12 billion campus"})
    session.commit()
    shown = CliRunner().invoke(app, ["--db", str(db_path), "--json", "logic", "expire"])
    assert shown.exit_code == 0, shown.output
    told = json.loads(shown.output)
    session.expire_all()
    assert not told["applied"] and answer.reopened_on is not None
    done = expiry.expire(session, apply=True).as_json()
    assert told == {"applied": False, **done} and done["answers_closed"]


def test_a_reopening_closes_when_its_report_is_struck(session):
    project = _row(
        session,
        "Campus Close",
        ("https://a.example/old", "investment_usd", 3e9, "a $3 billion campus",
         dt.datetime(2026, 3, 1)),
        ("https://a.example/new", "investment_usd", 5e9,
         "the developer raised its investment to $5 billion", dt.datetime(2026, 12, 2)),
    )  # fmt: skip
    answer = _answer(session, project, "investment_usd", "3000000000", dt.datetime(2026, 11, 1),
                     source_url="https://a.example/old", quote="a $3 billion campus")  # fmt: skip
    expiry.expire(session, apply=True)
    assert project.investment_usd == 5e9 and answer.reopened_on is not None
    assert expiry.expire(session, apply=True).closed == [], "the report stands"

    supersede(_source(project, "https://a.example/new"), "investment_usd", by="agent",
              reason="misread")  # fmt: skip
    (item,) = expiry.expire(session, apply=True).closed

    assert item.answer_id == answer.id
    assert answer.reopened_on is None and answer.reopened_by is None
    assert project.investment_usd == 3e9, "and its own citation is back in the merge"
    assert "answer_closed" in (project.notes or "")


# --- a judge cannot rule out a verified value ----------------------------------------------


@pytest.mark.parametrize("judge", ["model", "agent", "rule"])
def test_a_judge_cannot_rule_out_what_a_verified_answer_calls_right(session, judge):
    project, right, _repeat = _louisa(session)
    _answer(session, project, "investment_usd", "11000000000", dt.datetime(2026, 11, 2))

    assert not supersede(right, "investment_usd", by=judge)
    assert ruling_of(right, "investment_usd") is None, "the claim stands"
    tried = json.loads(right.rulings)["investment_usd"]
    assert (tried["by"], tried["overruled"]) == (judge, "superseded"), "and the attempt is kept"
    assert supersede(right, "investment_usd", by="operator"), "a person still can"


def test_a_judge_still_rules_on_a_value_the_answer_calls_wrong(session):
    project, wrong, _repeat = _louisa(session)
    _answer(session, project, "investment_usd", "3000000000", dt.datetime(2026, 11, 2))

    assert supersede(wrong, "investment_usd", by="model")


# --- answer claims are dated --------------------------------------------------------------


def test_an_answers_claim_is_dated_and_grows_stale_like_any_other(session):
    project = _row(
        session,
        "Campus K",
        ("https://a.example/wrong", "mw_planned", 900.0, "a 900 MW campus",
         dt.datetime(2026, 1, 1)),
    )  # fmt: skip
    _answer(
        session,
        project,
        "mw_planned",
        "300",
        dt.datetime(2026, 1, 15),
        source_url="https://key.example/page",
        quote="a 300 MW campus",
    )
    answer_apply.apply(session, answer_apply.plan(session))
    session.commit()
    cited = _source(project, "https://key.example/page")
    assert json.loads(cited.claim_meta)["mw_planned"]["as_of"] == "2026-01-15"
    assert project.mw_planned == 300.0

    # Over a year later a lighter, first-hand article reports another figure. The
    # answer's claim, dated, is stale beside it and no longer wins on weight alone.
    upsert_record(
        session,
        IngestRecord(
            project={"company": "Someone", "name": "Campus K", "city": "Englewood", "state": "CO"},
            sources=[
                SourceRecord(
                    url="https://news.example/2027",
                    source_type="general_media",
                    excerpt="excerpt",
                    claims={"mw_planned": 450.0},
                    quotes={"mw_planned": "a 450 MW campus"},
                    fetched_at=dt.datetime(2027, 6, 1),
                )
            ],
        ),
        route_to=project.id,
    )
    session.flush()
    _source(project, "https://news.example/2027").published_at = dt.datetime(2027, 6, 1)
    recompute_from_sources(session, project)
    assert project.mw_planned == 450.0


def test_an_undated_answer_claim_is_dated_by_expire(session):
    project = _row(
        session,
        "Campus T",
        ("https://key.example/page", "mw_planned", 300.0, "a 300 MW campus", None),
    )
    _answer(
        session,
        project,
        "mw_planned",
        "300",
        dt.datetime(2026, 10, 31),
        source_url="https://key.example/page",
        quote="a 300 MW campus",
    )

    assert expiry.date_answer_claims(session, apply=True) == 1
    meta = json.loads(_source(project, "https://key.example/page").claim_meta)
    assert meta["mw_planned"]["as_of"] == "2026-10-31"
    assert expiry.date_answer_claims(session, apply=True) == 0, "idempotent"
