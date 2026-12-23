"""The check on replaced values (`tracker/swapcheck.py`, `tracker checks swaps`).

Each test is one promise: a replacement scored below the cut leaves the row with the value
it had and the new claim on its citation; a second publisher, or the old report falling
away, lets it in; a date told more finely and a tenant under another name are no
replacement; a verified answer's field is nobody else's business; and without weights
nothing is held.
"""

from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

import pytest

from tracker import facts, swapcheck
from tracker.ingest.records import IngestRecord, SourceRecord
from tracker.models import AnswerKey, Project
from tracker.upsert import claims_by_field, recompute_from_sources, upsert_record

NIGHT = dt.date(2026, 12, 20)


def _weights(bias):
    return {"names": [], "mean": [], "scale": [], "weights": [], "bias": bias, "cut": 0.5}


@pytest.fixture
def doubts(monkeypatch):
    """A model that finds every replacement unlikely, and a draw that lets none through."""
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(-3.0))
    monkeypatch.setattr(swapcheck, "_drawn", lambda *_: False)


def _row(session, *claims, field="mw_planned"):
    """A row whose citations, read one after another, each claim a value for `field`."""
    result = None
    for i, (host, value) in enumerate(claims):
        result = upsert_record(
            session,
            IngestRecord(
                project={"company": "Someone", "name": "Campus", "city": "Reno", "state": "NV"},
                sources=[
                    SourceRecord(
                        url=f"https://{host}/a",
                        source_type="trade_press",
                        excerpt="excerpt",
                        claims={field: value},
                        quotes={field: f"the campus is {value}"},
                        fetched_at=dt.datetime(2026, 11, 1) + dt.timedelta(days=i),
                    )
                ],
            ),
        )
    session.commit()
    return session.get(Project, result.project_id)


def _began(project, **values):
    """The row as the night began, with some fields as they were."""
    from tracker.changes import _COLUMNS

    was = SimpleNamespace(**{c: getattr(project, c) for c in _COLUMNS})
    for name, value in values.items():
        setattr(was, name, value)
    return {project.id: was}


def _cite(session, project, host, field, value):
    upsert_record(
        session,
        IngestRecord(
            project={"company": "Someone", "name": "Campus", "city": "Reno", "state": "NV"},
            sources=[
                SourceRecord(
                    url=f"https://{host}/a", source_type="trade_press", excerpt="e",
                    claims={field: value}, quotes={field: f"it is {value}"},
                    fetched_at=dt.datetime(2026, 12, 21),
                )
            ],
        ),
        route_to=project.id,
    )  # fmt: skip
    session.commit()


def test_a_doubted_replacement_leaves_the_row_with_the_value_it_had(session, doubts):
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    assert project.mw_planned == 45.0, "the page read last had won"

    report = swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    session.commit()

    (decision,) = report.decisions
    assert (decision.action, decision.before, decision.after) == ("held", 300, 45)
    assert project.mw_planned == 300.0
    waiting = next(s for s in project.sources if "b.example" in s.url)
    assert json.loads(waiting.claims)["mw_planned"] == 45.0
    assert waiting.fields == "mw_planned" and waiting.unconfirmed_fields is None
    recompute_from_sources(session, project)
    assert project.mw_planned == 300.0, "and through every re-derive"
    (first, second) = claims_by_field(list(project.sources))["mw_planned"]
    assert (first.value, first.held, second.value, second.held) == (300.0, False, 45.0, True)
    told = facts.Statements(project).claims_by_field()["mw_planned"]
    assert [(c.value, c.held) for c in told] == [(300.0, False), (45.0, True)]


def test_a_dry_run_and_a_trusted_replacement_change_nothing(session, doubts, monkeypatch):
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    was = _began(project, mw_planned=300.0)
    assert swapcheck.check(session, was, NIGHT, apply=False).count("held") == 1
    assert project.mw_planned == 45.0

    monkeypatch.setattr(swapcheck, "model", lambda: _weights(3.0))
    assert swapcheck.check(session, was, NIGHT, apply=True).count("kept") == 1
    assert project.mw_planned == 45.0


def test_a_second_publisher_ends_the_wait(session, doubts, monkeypatch):
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    session.commit()

    _cite(session, project, "c.example", "mw_planned", 45.0)
    assert project.mw_planned == 45.0, "it is scored again with two behind it"
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(3.0))
    swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    assert not any("held" in (s.rulings or "") for s in project.sources), "and the hold is over"


def test_a_held_claim_is_a_last_resort_and_never_an_empty_field(session, doubts):
    from tracker.conflicts import supersede

    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    old = next(s for s in project.sources if "a.example" in s.url)
    supersede(old, "mw_planned", by="operator")
    recompute_from_sources(session, project)
    assert project.mw_planned == 45.0


def test_a_hold_is_about_the_figure_and_not_the_page(session, doubts):
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    _cite(session, project, "b.example", "mw_planned", 400.0)
    assert project.mw_planned == 400.0, "read again, the page says something else"


def test_one_in_ten_goes_through_to_be_judged_later(session, doubts, monkeypatch, tmp_path):
    monkeypatch.setattr(swapcheck, "_drawn", lambda *_: True)
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    report = swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    assert report.count("explored") == 1 and project.mw_planned == 45.0
    swapcheck.write_log(tmp_path, report, NIGHT)
    line = json.loads((tmp_path / swapcheck.LOG).read_text(encoding="utf-8"))
    assert (line["action"], line["let_through"], line["after"]) == ("explored", 0.1, 45)

    monkeypatch.undo()
    drawn = [swapcheck._drawn(i, "mw_planned", 45) for i in range(4000)]
    assert 0.08 < sum(drawn) / len(drawn) < 0.12
    assert drawn == [swapcheck._drawn(i, "mw_planned", 45) for i in range(4000)]


def test_what_it_leaves_alone(session, doubts):
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    check = lambda **was: swapcheck.check(session, _began(project, **was), NIGHT, apply=True)  # noqa: E731
    assert check(mw_planned=None).decisions == [], "a fill"
    assert check(mw_planned=900.0).passed_over == 1, "nothing is left behind the old value"
    session.add(AnswerKey(project_id=project.id, field="mw_planned", value="45",
                          status="verified", method="test"))  # fmt: skip
    session.commit()
    assert check(mw_planned=300.0).passed_over == 1, "a verified answer covers the field"
    assert project.mw_planned == 45.0


def test_a_hold_that_does_not_bring_the_old_value_back_is_undone(session, doubts):
    """A third report wins instead of the old one: nothing is gained by holding."""
    project = _row(session, ("a.example", 300.0), ("c.example", 700.0), ("b.example", 45.0))
    report = swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    assert report.count("stuck") == 1
    assert project.mw_planned == 45.0
    assert not any("held" in (s.rulings or "") for s in project.sources)


@pytest.mark.parametrize(
    ("field", "before", "after", "replaces"),
    [
        ("mw_planned", 100.0, 103.0, False),
        ("mw_planned", 100.0, 150.0, True),
        ("first_announced", "2025-02-01", "2025-02-26", False),
        ("first_announced", "2025-01-01", "2025-07-14", False),
        ("first_announced", "2025-07-14", "2025-01-01", False),
        ("first_announced", "2025-02-01", "2025-03-01", True),
        ("expected_online", "2027-01-01", "2028-01-01", True),
        ("customer", "AWS", "Amazon Web Services", False),
        ("customer", "AWS", "Oracle", True),
        ("phase", None, "construction", False),
    ],
)
def test_the_same_thing_told_again_is_no_replacement(field, before, after, replaces):
    assert swapcheck.replaces(field, before, after) is replaces


def test_without_weights_nothing_is_held_and_the_command_says_why(session, monkeypatch):
    monkeypatch.setattr("tracker.config.seed_path", lambda name: __import__("pathlib").Path("no"))
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    report = swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    assert report.decisions == [] and "nothing held" in report.note
    assert project.mw_planned == 45.0


def test_the_packaged_weights_score_what_the_check_measures(session):
    weights = swapcheck.model()
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    claims = claims_by_field(list(project.sources))["mw_planned"]
    alone = swapcheck.features("mw_planned", 300.0, 45.0, claims, NIGHT)
    assert sorted(alone) == weights["names"]
    assert 0.0 < weights["cut"] < 0.6

    for host in ("c.example", "d.example", "e.example"):
        _cite(session, project, host, "mw_planned", 45.0)
    claims = claims_by_field(list(project.sources))["mw_planned"]
    backed = swapcheck.features("mw_planned", 300.0, 45.0, claims, NIGHT)
    assert swapcheck.score(backed, weights) > swapcheck.score(alone, weights) + 0.05
