"""`tracker answers apply`: correcting what the answer key proves wrong, through the claims.

Each test is one promise: a wrong figure is corrected by citing the answer's sentence
and ruling out the claim that refuted it, and the correction survives a recompute;
a "no figure" answer empties the field by ruling its claims out; a value the key
already holds right is left alone; and the decision is written into the row's notes.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tracker import answer_apply
from tracker.ingest.records import IngestRecord, SourceRecord
from tracker.models import AnswerKey, Project, utcnow
from tracker.upsert import recompute_from_sources, upsert_record


def _cited(session, name, **claims_by_url):
    sources = [
        SourceRecord(
            url=url,
            source_type="trade_press",
            excerpt="excerpt",
            claims=dict(claims),
            quotes={k: f"the campus is {v}" for k, v in claims.items()},
            fetched_at=dt.datetime(2026, 1, 1),
        )
        for url, claims in claims_by_url.items()
    ]
    result = upsert_record(
        session,
        IngestRecord(
            project={"company": "Someone", "name": name, "city": "Englewood", "state": "CO"},
            sources=sources,
        ),
    )
    session.commit()
    return session.get(Project, result.project_id)


def _answer(session, project, field, value, **kw):
    session.add(
        AnswerKey(
            project_id=project.id, field=field, value=value, status="verified", method="test", **kw
        )
    )
    session.commit()


def test_a_wrong_figure_is_corrected_by_citing_the_answer_and_ruling_out_the_claim(session):
    project = _cited(session, "Campus A", **{"https://a.example/county": {"investment_usd": 11e9}})
    _answer(
        session,
        project,
        "investment_usd",
        "3000000000",
        source_url="https://b.example/release",
        quote="the campus will cost $3 billion",
    )

    fixes = answer_apply.plan(session)
    assert [(f.field, f.cite, len(f.refuted)) for f in fixes] == [("investment_usd", True, 1)]

    outcomes = answer_apply.apply(session, fixes)
    session.commit()

    assert outcomes[0].verdict == "right"
    assert project.investment_usd == 3e9
    recompute_from_sources(session, project)
    assert project.investment_usd == 3e9, "the correction is a claim, so it survives a recompute"
    assert "answer key" in (project.notes or "")
    assert answer_apply.plan(session) == [], "nothing left to correct"


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        (None, "agent_only"),
        (None, "superseded"),
        # Listed as quoted, as the agent's finds were until 2026-12-23.
        ("investment_usd", None),
        ("investment_usd", "superseded"),
    ],
)
def test_an_answer_counts_on_a_page_only_the_search_agent_had_cited(session, fields, why):
    """What the agent finds of investment is withheld until somebody confirms it. The
    answer that does is written onto the agent's citation, and has to count there, had the
    find been ruled out or not: the wrong figure goes either way, and the field stood empty."""
    from tracker.models import Source

    project = _cited(session, "Campus A", **{"https://a.example/county": {"investment_usd": 11e9}})
    release = "https://b.example/release"
    session.add(
        Source(
            project_id=project.id,
            url=release,
            source_type="trade_press",
            claims='{"investment_usd": 3000000000}',
            fields=fields,
            unconfirmed_fields="investment_usd" if why else None,
            unconfirmed_reasons=f'{{"investment_usd": "{why}"}}' if why else None,
            extractor="gapfill-agent-v1",
        )
    )
    session.commit()
    session.refresh(project)
    _answer(
        session,
        project,
        "investment_usd",
        "3000000000",
        source_url=release,
        quote="the campus will cost $3 billion",
    )

    outcomes = answer_apply.apply(session, answer_apply.plan(session))
    session.commit()
    assert outcomes[0].verdict == "right"
    recompute_from_sources(session, project)
    assert project.investment_usd == 3e9


def test_a_no_figure_answer_empties_the_field(session):
    project = _cited(session, "Campus B", **{"https://a.example/plant": {"mw_planned": 4500.0}})
    _answer(session, project, "mw_planned", None)

    outcomes = answer_apply.apply(session, answer_apply.plan(session))
    session.commit()

    assert outcomes[0].verdict == "right"
    assert project.mw_planned is None


def test_a_ruling_on_a_claim_the_key_holds_right_is_lifted(session):
    """The 2026-11-11 shape: the right figure stood ruled out from an earlier reading."""
    from tracker.conflicts import supersede
    from tracker.models import Source

    project = _cited(
        session,
        "Campus D",
        **{
            "https://a.example/old": {"mw_planned": 1500.0},
            "https://a.example/new": {"mw_planned": 1000.0},
        },
    )
    right = next(s for s in project.sources if s.url.endswith("/new"))
    supersede(right, "mw_planned", reason="misread", by="operator")
    session.commit()
    recompute_from_sources(session, project)
    assert project.mw_planned == 1500.0
    _answer(session, project, "mw_planned", "1000")

    (fix,) = answer_apply.plan(session)
    assert fix.lifted == [right.id] and len(fix.refuted) == 1
    (outcome,) = answer_apply.apply(session, [fix])
    session.commit()

    assert outcome.verdict == "right"
    assert project.mw_planned == 1000.0
    assert "mw_planned" not in (session.get(Source, right.id).unconfirmed_fields or "")
    assert "ruling(s) on right claim(s) lifted" in (project.notes or "")


def test_a_value_the_key_holds_right_is_left_alone(session):
    project = _cited(session, "Campus C", **{"https://a.example/x": {"mw_planned": 300.0}})
    _answer(session, project, "mw_planned", "300")

    assert answer_apply.plan(session) == []


def test_the_dry_run_writes_nothing(session, monkeypatch, db_path):
    from typer.testing import CliRunner

    from tracker.cli import app

    project = _cited(session, "Campus D", **{"https://a.example/y": {"investment_usd": 9e9}})
    _answer(
        session,
        project,
        "investment_usd",
        "1000000000",
        source_url="https://b.example/z",
        quote="a $1 billion campus",
    )
    monkeypatch.setattr("tracker.cli._shared._db_path", lambda: db_path)

    result = CliRunner().invoke(app, ["answers", "apply"])

    assert result.exit_code == 0, result.output
    assert "dry run" in result.output
    session.expire_all()
    assert session.get(Project, project.id).investment_usd == 9e9


def _priced_wrong(session) -> Project:
    """A campus holding a county's $11 billion, which the key says is $3 billion."""
    project = _cited(session, "Campus E", **{"https://a.example/county": {"investment_usd": 11e9}})
    _answer(
        session,
        project,
        "investment_usd",
        "3000000000",
        source_url="https://b.example/release",
        quote="the campus will cost $3 billion",
    )
    return project


def test_applying_the_key_first_keeps_what_the_row_held(session, db_path):
    from typer.testing import CliRunner

    from tracker import training
    from tracker.cli import app

    project = _priced_wrong(session)

    result = CliRunner().invoke(app, ["--db", str(db_path), "answers", "apply", "--apply"])

    assert result.exit_code == 0, result.output
    session.expire_all()
    assert session.get(Project, project.id).investment_usd == 3e9
    kept = training.frozen(db_path)[(project.id, "investment_usd")]
    assert kept["held"] == 11e9, "saved before the correction, not after"


def test_the_keys_labels_are_frozen_before_it_corrects_the_rows(session, db_path):
    """After a correction the row reads "right"; anything learning from the key must still
    be able to see it as it was."""
    from tracker import training

    project = _priced_wrong(session)

    assert training.freeze(session, db_path) == 1, "the answered field only"
    assert training.freeze(session, db_path) == 0, "a campus is frozen once"
    answer_apply.apply(session, answer_apply.plan(session))
    session.commit()

    live = training.rows(session, [project.id], db_path=db_path)
    assert next(e for e in live if e["field"] == "investment_usd")["answer"]["verdict"] == "right"
    kept = training.frozen(db_path)[(project.id, "investment_usd")]
    assert kept["answer"]["verdict"] == "wrong" and kept["held"] == 11e9


# --- every night, on what was already published (`hold`) ----------------------------------

RECORDED = dt.datetime(2026, 11, 1)


def _by(project, part):
    return next(s for s in project.sources if part in s.url)


def _dated(project, url, day):
    source = next(s for s in project.sources if s.url == url)
    source.published_at = day
    return source


def _tomorrow():
    """Later than anything a test does: a fixed date is only so until it has passed, and
    then the answer's own citation, stamped with the clock, is the newer one."""
    return utcnow() + dt.timedelta(days=1)


def _again(session, project, url, claims):
    """One page read, for the first time or once more, after everything else."""
    upsert_record(
        session,
        IngestRecord(
            project={"company": "Someone", "name": project.name, "city": "Englewood",
                     "state": "CO"},
            sources=[
                SourceRecord(url=url, source_type="trade_press", excerpt="e", claims=claims,
                             quotes={k: f"the campus is {v}" for k, v in claims.items()},
                             fetched_at=_tomorrow()),
            ],
        ),
        route_to=project.id,
    )  # fmt: skip
    session.commit()


def test_the_nightly_hold_strikes_only_what_the_answer_was_weighed_against(session):
    """The objection that kept `apply` from running nightly: a report published since may
    be a real change, and must never be ruled out as a misreading."""
    from tracker.conflicts import ruling_of

    project = _cited(
        session,
        "Campus H",
        **{
            "https://a.example/old": {"mw_planned": 900.0},
            "https://a.example/undated": {"mw_planned": 850.0},
            "https://a.example/since": {"mw_planned": 1200.0},
        },
    )
    old = _dated(project, "https://a.example/old", dt.datetime(2026, 5, 1))
    undated = next(s for s in project.sources if s.url.endswith("/undated"))  # read 2026-01-01
    since = _dated(project, "https://a.example/since", dt.datetime(2026, 12, 1))
    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url="https://b.example/plan", quote="a 300 MW campus")  # fmt: skip

    (outcome,) = answer_apply.hold(session, apply_=True)

    assert sorted(outcome.fix.refuted) == sorted([old.id, undated.id])
    assert ruling_of(since, "mw_planned") is None, "the later report stays in the merge"
    assert any(s.url == "https://b.example/plan" for s in project.sources), "beside the answer"
    assert answer_apply.plan(session, nightly=True) == [], "and there is nothing left to do"


@pytest.mark.parametrize(
    ("field", "old", "later", "quote", "answer", "struck"),
    [
        ("mw_planned", 900.0, 900.0, "the 900 MW campus", "300", True),
        ("investment_usd", 20e9, 20e9, "part of a $20 billion program", None, True),
        # A figure nobody had given then may be news.
        ("mw_planned", 900.0, 1200.0, "a 1,200 MW campus", "300", False),
        # It says the figure changed.
        ("mw_planned", 900.0, 900.0, "expanded the campus from 300 MW to 900 MW", "300", False),
        # A stage said again may have come true.
        ("phase", "construction", "construction", "is under construction", "permitting", False),
    ],
)
def test_a_later_page_printing_an_old_figure_again_is_struck_with_it(
    session, field, old, later, quote, answer, struck
):
    import json

    from tracker.conflicts import ruling_of

    project = _cited(
        session,
        "Campus E",
        **{"https://a.example/old": {field: old}, "https://a.example/later": {field: later}},
    )
    _dated(project, "https://a.example/old", dt.datetime(2026, 5, 1))
    again = _dated(project, "https://a.example/later", dt.datetime(2026, 12, 1))
    again.quotes = json.dumps({field: quote})
    _answer(session, project, field, answer, recorded_at=RECORDED,
            source_url="https://b.example/answer" if answer else None,
            quote="the answer's sentence" if answer else None)  # fmt: skip

    answer_apply.hold(session, apply_=True)

    assert (ruling_of(again, field) is not None) is struck


@pytest.mark.parametrize("page", ["https://a.example/right", "https://b.example/plan"])
def test_the_nightly_hold_leaves_a_persons_ruling_alone(session, page):
    """Struck by a person: neither lifted, nor written over by citing the answer's sentence
    again, on that page or on another."""
    from tracker.conflicts import ruling_of, supersede

    project = _cited(session, "Campus P", **{"https://a.example/right": {"mw_planned": 300.0}})
    source = _dated(project, "https://a.example/right", dt.datetime(2026, 5, 1))
    supersede(source, "mw_planned", by="operator", reason="misread")
    recompute_from_sources(session, project)
    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url=page, quote="a 300 MW campus")  # fmt: skip
    assert answer_apply.hold(session, apply_=True) == []
    assert ruling_of(source, "mw_planned").by == "operator" and project.mw_planned is None


def _unquoted(source, name):
    import json

    source.fields = None
    source.unconfirmed_fields = name
    source.unconfirmed_reasons = json.dumps({name: "no_quote"})


def test_a_claim_the_merge_leaves_out_neither_vouches_for_an_answer_nor_is_struck(session):
    from tracker.conflicts import ruling_of

    project = _cited(
        session,
        "Campus U",
        **{
            "https://a.example/wrong": {"mw_planned": 900.0},
            "https://a.example/agrees": {"mw_planned": 300.0},
            "https://a.example/loose": {"mw_planned": 850.0},
        },
    )
    _unquoted(_by(project, "/agrees"), "mw_planned")
    _unquoted(_by(project, "/loose"), "mw_planned")
    recompute_from_sources(session, project)
    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url="https://b.example/plan", quote="a 300 MW campus")  # fmt: skip

    (outcome,) = answer_apply.hold(session, apply_=True)

    assert outcome.fix.cite, "the claim that agrees has no sentence, so it holds nothing"
    assert project.mw_planned == 300.0
    assert outcome.fix.refuted == [_by(project, "/wrong").id]
    assert ruling_of(_by(project, "/loose"), "mw_planned") is None, "its own reason is kept"


def test_a_stage_the_answer_is_past_is_not_struck(session):
    project = _cited(
        session,
        "Campus V",
        **{
            "https://a.example/first": {"phase": "announced"},
            "https://a.example/stop": {"phase": "cancelled"},
        },
    )
    _answer(session, project, "phase", "construction", recorded_at=RECORDED,
            source_url="https://b.example/works", quote="construction is under way")  # fmt: skip
    (outcome,) = answer_apply.hold(session, apply_=True)
    assert project.phase == "construction"
    assert outcome.fix.refuted == [_by(project, "/stop").id]


def test_the_answers_own_page_was_known_whenever_it_joined_the_row(session):
    """36 of the 121 answers' pages were first cited when the answer was applied."""
    project = _cited(
        session,
        "Campus K",
        **{
            "https://a.example/right": {"mw_planned": 300.0},
            "https://b.example/plan": {"mw_planned": 900.0},
        },
    )
    _by(project, "b.example").fetched_at = dt.datetime(2026, 12, 1)
    session.commit()
    recompute_from_sources(session, project)
    assert project.mw_planned == 900.0
    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url="https://b.example/plan", quote="a 300 MW campus")  # fmt: skip
    (outcome,) = answer_apply.hold(session, apply_=True)
    assert outcome.fix.refuted == [_by(project, "b.example").id] and not outcome.fix.cite
    assert project.mw_planned == 300.0


def test_a_reprint_is_struck_however_long_ago_the_figure_was(session):
    """What was struck on an earlier night still says what a later page repeats."""
    from tracker.conflicts import ruling_of

    project = _cited(session, "Campus N", **{"https://a.example/old": {"mw_planned": 900.0}})
    _dated(project, "https://a.example/old", dt.datetime(2026, 5, 1))
    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url="https://b.example/plan", quote="a 300 MW campus")  # fmt: skip
    answer_apply.hold(session, apply_=True)
    _again(session, project, "https://a.example/again", {"mw_planned": 900.0})
    again = _dated(project, "https://a.example/again", _tomorrow())
    recompute_from_sources(session, project)
    answer_apply.hold(session, apply_=True)
    assert ruling_of(again, "mw_planned") is not None and project.mw_planned == 300.0


def test_a_night_notes_what_it_moved_and_says_it_once(session):
    project = _cited(session, "Campus M", **{"https://a.example/page": {"mw_planned": 900.0}})
    page = _dated(project, "https://a.example/page", dt.datetime(2026, 5, 1))
    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url="https://a.example/page", quote="a 300 MW campus")  # fmt: skip
    noted = lambda: (project.notes or "").count("answer_key_corrected")  # noqa: E731
    for _night in range(3):
        answer_apply.hold(session, apply_=True)
        assert project.mw_planned == 300.0 and noted() == 1
        _again(session, project, page.url, {"mw_planned": 900.0})  # the page is read again
        assert project.mw_planned == 900.0


def test_a_night_that_moved_nothing_has_nothing_to_tell(session):
    """A later report holds the row whatever is struck: 18 of 36 notes said "700 -> 700"."""
    other = _cited(session, "Campus M", **{"https://a.example/x": {"mw_planned": 900.0},
                                           "https://a.example/y": {"mw_planned": 700.0}})  # fmt: skip
    _dated(other, "https://a.example/x", dt.datetime(2026, 5, 1))
    _dated(other, "https://a.example/y", dt.datetime(2026, 12, 1))
    recompute_from_sources(session, other)
    assert other.mw_planned == 700.0
    _answer(session, other, "mw_planned", None, recorded_at=RECORDED)
    (outcome,) = answer_apply.hold(session, [other.id], apply_=True)
    assert (outcome.before, outcome.after) == (700.0, 700.0)
    assert "answer_key_corrected" not in (other.notes or "")


def test_the_sentence_is_cited_only_when_nothing_right_stands_and_a_lift_is_recorded(session):
    import json

    from tracker.conflicts import ruling_of, supersede

    project = _cited(
        session,
        "Campus L",
        **{
            "https://a.example/right": {"mw_planned": 300.0},
            "https://a.example/wrong": {"mw_planned": 900.0},
        },
    )
    right = _by(project, "/right")
    supersede(right, "mw_planned", by="agent", reason="misread")
    recompute_from_sources(session, project)
    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url="https://b.example/plan", quote="a 300 MW campus")  # fmt: skip
    (outcome,) = answer_apply.hold(session, apply_=True)
    assert outcome.fix.lifted == [right.id] and not outcome.fix.cite
    assert not any("b.example" in s.url for s in project.sources)
    assert ruling_of(right, "mw_planned") is None and project.mw_planned == 300.0
    entry = json.loads(right.rulings)["mw_planned"]
    assert (entry["by"], entry["overruled"]) == ("agent", "misread")


@pytest.mark.parametrize("column", ["claims", "quotes", "claim_meta", "unconfirmed_reasons",
                                    "rulings"])  # fmt: skip
@pytest.mark.parametrize("junk", ["null", "[]", "{bad"])
def test_one_malformed_column_does_not_stop_the_night(session, column, junk):
    from tracker import expiry

    project = _cited(
        session,
        "Campus J",
        **{
            "https://a.example/old": {"mw_planned": 900.0},
            "https://a.example/odd": {"mw_planned": 900.0},
        },
    )
    setattr(_by(project, "/odd"), column, junk)
    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url="https://b.example/plan", quote="a 300 MW campus")  # fmt: skip
    expiry.expire(session, apply=True)
    assert project.mw_planned == 300.0


def test_the_nightly_hold_leaves_an_answer_over_a_year_old_to_the_merge(session):
    other = _cited(session, "Campus Q", **{"https://a.example/q": {"mw_planned": 900.0}})
    _answer(session, other, "mw_planned", "300", recorded_at=dt.datetime(2025, 1, 1),
            source_url="https://b.example/q", quote="a 300 MW campus")  # fmt: skip
    assert answer_apply.plan(session, [other.id], nightly=True) == [], "over a year old"
    assert answer_apply.plan(session, [other.id]) != [], "by hand it still can"


def test_an_answer_takes_its_field_back_on_a_page_the_row_already_cites(session):
    """A re-read of the answer's own page read another figure out of it. Only that field
    is written, and what the page was read to say is kept beside it."""
    import json

    project = _cited(
        session,
        "Campus W",
        **{"https://a.example/page": {"mw_planned": 900.0, "investment_usd": 5e9}},
    )
    source = _dated(project, "https://a.example/page", dt.datetime(2026, 5, 1))
    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url="https://a.example/page", quote="a 300 MW campus")  # fmt: skip

    (outcome,) = answer_apply.hold(session, apply_=True)

    assert outcome.verdict == "right" and project.mw_planned == 300.0
    assert project.investment_usd == 5e9
    assert json.loads(source.quotes)["mw_planned"] == "a 300 MW campus"
    entry = json.loads(source.rulings)["mw_planned"]
    assert entry["wrote"] and entry["was"]["claim"] == 900.0


# --- the loop's own readings (`tracker.unaided`) ------------------------------------------


def test_the_own_score_takes_the_keys_corrections_back(session, db_path):
    """Three corrections, one of each kind, all taken back in a copy; the file is untouched."""
    from tracker import answer_key, unaided
    from tracker.conflicts import supersede

    project = _cited(
        session,
        "Campus O",
        **{
            "https://a.example/page": {"mw_planned": 900.0, "investment_usd": 4e9},
            "https://a.example/right": {"investment_usd": 3e9},
        },
    )
    page = _dated(project, "https://a.example/page", dt.datetime(2026, 6, 1))
    right = _dated(project, "https://a.example/right", dt.datetime(2026, 5, 1))
    supersede(right, "investment_usd", by="operator", reason="superseded")
    recompute_from_sources(session, project)
    assert (project.mw_planned, project.investment_usd) == (900.0, 4e9)
    # It wrote its sentence over a reading, ruled a claim out, and stopped a judge.
    from tracker.conflicts import lift_ruling

    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url="https://a.example/page", quote="a 300 MW campus")  # fmt: skip
    _answer(session, project, "investment_usd", "3000000000", recorded_at=RECORDED)
    lift_ruling(right, "investment_usd")
    assert not supersede(right, "investment_usd", by="model")
    answer_apply.hold(session, apply_=True)
    session.commit()
    assert (project.mw_planned, project.investment_usd) == (300.0, 3e9)
    assert answer_key.score(session).total.outcomes["right"] == 2

    own = unaided.rows(db_path, answer_key.answers(session))

    assert own[project.id]["mw_planned"][0] == 900.0
    assert own[project.id]["investment_usd"][0] == 4e9
    assert unaided.score(session, db_path).total.outcomes["right"] == 0
    session.refresh(page)
    assert project.mw_planned == 300.0, "the database itself is as it was"


def test_a_judges_attempt_on_the_keys_claim_keeps_what_the_page_was_read_to_say(session, db_path):
    """The key wrote its sentence over a reading a model had struck. A judge tries to strike
    the key's: refused, and the reading, its ruling and whose it was are all still there."""
    from tracker import answer_key, unaided
    from tracker.conflicts import ruling_of, supersede

    project = _cited(session, "Campus Z", **{"https://a.example/page": {"mw_planned": 900.0}})
    page = _dated(project, "https://a.example/page", dt.datetime(2026, 5, 1))
    supersede(page, "mw_planned", by="model")
    recompute_from_sources(session, project)
    _answer(session, project, "mw_planned", "300", recorded_at=RECORDED,
            source_url="https://a.example/page", quote="a 300 MW campus")  # fmt: skip
    answer_apply.hold(session, apply_=True)
    assert project.mw_planned == 300.0
    assert not supersede(page, "mw_planned", by="agent", reason="misread")
    session.commit()

    unaided.take_back(project, answer_key.answers(session)[0])
    ruling = ruling_of(page, "mw_planned")
    assert '"mw_planned": 900.0' in page.claims
    assert (ruling.by, ruling.reason) == ("model", "superseded")
