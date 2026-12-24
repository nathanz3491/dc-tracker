"""The check on replaced values (`tracker/swapcheck.py`, `tracker checks swaps`).

Each test is one promise: a replacement scored below the cut leaves the row with the value
it had and the new claim on its citation; a second publisher, a reading of the two or the old
report falling away lets it in; a hold touches nobody else's ruling and leaves no delay or
quality fault behind; a date told more finely and a tenant under another name are no
replacement; a verified answer's field is nobody else's business; and without weights
nothing is held.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from tracker import answer_apply, conflicts, expiry, export, facts, quality, swapcheck
from tracker.cli import app
from tracker.db import init_db, session_scope
from tracker.ingest.records import IngestRecord, SourceRecord
from tracker.models import AnswerKey, Event, IngestUrl, Project, Risk
from tracker.upsert import claims_by_field, contenders, recompute_from_sources, upsert_record

NIGHT = dt.date(2026, 12, 20)


def _weights(bias):
    return {"names": [], "mean": [], "scale": [], "weights": [], "bias": bias, "cut": 0.5}


@pytest.fixture
def doubts(monkeypatch):
    """A model that finds every replacement unlikely, and a draw that lets none through."""
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(-3.0))
    monkeypatch.setattr(swapcheck, "_drawn", lambda *_: False)


def _row(session, *claims, field="mw_planned", city="Reno"):
    """A row whose citations, read one after another, each claim a value for `field`."""
    result = None
    for i, (host, value) in enumerate(claims):
        result = upsert_record(
            session,
            IngestRecord(
                project={"company": "Someone", "name": "Campus", "city": city, "state": "NV"},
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


def _by(project, host):
    return next(s for s in project.sources if host in s.url)


def _waiting(project):
    return [s.url for s in project.sources if '"held"' in (s.rulings or "")]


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


def test_a_second_publisher_ends_the_wait_whatever_the_figure_scores(session, doubts):
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    session.commit()
    assert _waiting(project) == ["https://b.example/a"]

    _cite(session, project, "c.example", "mw_planned", 45.0)
    assert project.mw_planned == 45.0
    report = swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    assert [d.action for d in report.decisions] == ["kept"]
    assert project.mw_planned == 45.0 and _waiting(project) == []


@pytest.mark.parametrize(
    ("field", "before", "after"),
    [("phase", "permitting", "denied"), ("first_announced", "2026-02-01", "2025-03-01")],
)
def test_a_stage_and_an_announcement_date_are_scored_and_never_held(
    session, doubts, field, before, after
):
    """On the verdicts holding either put off more improvements than it kept right values."""
    project = _row(session, ("a.example", before), ("b.example", after), field=field)
    report = swapcheck.check(session, _began(project, **{field: before}), NIGHT, apply=True)
    assert [(d.field, d.action) for d in report.decisions] == [(field, "kept")]
    assert _waiting(project) == []


def _listing_then_report(session):
    """The agent struck a directory's 45 MW; a first-hand report then says 45 as well."""
    project = _row(session, ("a.example", 300.0), ("www.datacentermap.com", 45.0))
    listing = _by(project, "datacentermap")
    conflicts.supersede(listing, "mw_planned", by="agent", reason="misread")
    listing.rulings = json.dumps({"mw_planned": {"on": "2026-11-05", "by": "agent"}})
    recompute_from_sources(session, project)
    session.commit()
    _cite(session, project, "b.example", "mw_planned", 45.0)
    assert project.mw_planned == 45.0
    return project


def test_a_hold_leaves_other_peoples_rulings_as_they_were(session, doubts):
    """Written over as "swap check", the agent's ruling on a directory's line reached the
    first-hand report the hold was waiting for, and struck it as a repeat of the misreading."""
    project = _listing_then_report(session)
    report = swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    assert report.count("held") == 1 and _waiting(project) == ["https://b.example/a"]
    ruling = conflicts.ruling_of(_by(project, "datacentermap"), "mw_planned")
    assert (ruling.by, str(ruling.on)) == ("agent", "2026-11-05")

    _cite(session, project, "c.example", "mw_planned", 45.0)
    assert expiry.expire(session, apply=True).echoes == []
    assert conflicts.ruling_of(_by(project, "c.example"), "mw_planned") is None
    assert project.mw_planned == 45.0


def test_the_model_that_settles_disputes_still_reads_the_two(session, doubts):
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    assert project.mw_planned == 300.0
    (dispute,) = conflicts.disputes(project)
    assert (dispute.field, {o.value for o in dispute.options}) == ("mw_planned", {300.0, 45.0})
    assert "45" in (project.notes or ""), "and the row's own notes still tell the disagreement"


def test_a_figure_the_night_itself_settled_is_not_put_back(session, doubts):
    """The model ruled out one citation of the old figure. A second, which it was not shown,
    still says it, and holding the new one would have let that one win."""
    project = _row(session, ("a.example", 300.0), ("d.example", 300.0), ("b.example", 45.0))
    conflicts.supersede(_by(project, "a.example"), "mw_planned", by="model")
    recompute_from_sources(session, project)
    session.commit()
    report = swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    assert [d.action for d in report.decisions] == ["kept"] and project.mw_planned == 45.0


def test_a_held_date_takes_its_delay_back(session, doubts):
    """The merge writes a slip as the article lands, for the timeline, the delay risk and the
    morning mail; the row does not hold the date it slipped to."""
    project = _row(session, ("a.example", "2027-06-01"), field="expected_online")
    _by(project, "a.example").published_at = dt.datetime(2026, 6, 1)
    session.add(Risk(project_id=project.id, category="transmission", severity="blocking", status="open",
                     summary="no substation"))  # fmt: skip
    session.add(IngestUrl(url="https://b.example/a", run_id="t", status="ok",
                          published_at=dt.datetime(2026, 12, 19)))  # fmt: skip
    session.commit()
    _cite(session, project, "b.example", "expected_online", "2028-06-01")
    slips = lambda: [e for e in session.query(Event) if e.event_type == "delayed"]  # noqa: E731
    assert len(slips()) == 1 and project.risks[0].delay_days == 366

    was = _began(project, expected_online=dt.date(2027, 6, 1))
    assert swapcheck.check(session, was, NIGHT, apply=True).count("held") == 1
    session.commit()
    assert str(project.expected_online) == "2027-06-01"
    assert slips() == [] and project.risks[0].delay_days is None


def test_a_hold_survives_the_folding_of_two_rows(session, doubts):
    """Both rows cite the page, and only the one folded away claims the figure, held."""
    from tracker.merge import merge_projects

    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    session.commit()
    other = upsert_record(
        session,
        IngestRecord(
            project={"company": "Another", "name": "Campus Two", "city": "Reno", "state": "NV"},
            sources=[
                SourceRecord(
                    url="https://b.example/a", source_type="trade_press", excerpt="e",
                    claims={"phase": "construction"}, quotes={"phase": "under construction"},
                    fetched_at=dt.datetime(2026, 12, 21),
                )
            ],
        ),
    )  # fmt: skip
    session.commit()
    merge_projects(session, other.project_id, [project.id])
    session.commit()
    keep = session.get(Project, other.project_id)
    session.refresh(keep)
    assert keep.mw_planned == 300.0 and _waiting(keep) == ["https://b.example/a"]


def test_a_verified_answer_that_is_the_held_figure_ends_the_wait(session, doubts):
    project = _row(
        session, ("a.example", "2027-06-01"), ("b.example", "2028-06-01"), field="expected_online"
    )
    was = _began(project, expected_online=dt.date(2027, 6, 1))
    swapcheck.check(session, was, NIGHT, apply=True)
    # Published after the answer was recorded, so the answer's own step leaves it standing.
    _by(project, "a.example").published_at = dt.datetime(2026, 12, 1)
    session.add(AnswerKey(project_id=project.id, field="expected_online", value="2028-06-01",
                          status="verified", method="test", source_url="https://b.example/a",
                          quote="it is 2028-06-01", recorded_at=dt.datetime(2026, 11, 15)))  # fmt: skip
    session.commit()
    assert str(project.expected_online) == "2027-06-01"
    swapcheck.check(session, _began(project), NIGHT, apply=True)
    answer_apply.hold(session, apply_=True)
    assert str(project.expected_online) == "2028-06-01" and _waiting(project) == []


def test_a_held_newer_article_is_no_quality_fault(session, doubts):
    """`no_inversions` finds a newer report passed over by the accident of crawl order, which
    no command could clear for a figure that waits."""
    project = _row(session, ("b.example", 45.0), ("a.example", 300.0))
    for host, day in (("a.example", dt.date(2026, 11, 1)), ("b.example", dt.date(2026, 12, 19))):
        when = dt.datetime.combine(day, dt.time())
        _by(project, host).published_at = when
        session.add(IngestUrl(url=f"https://{host}/a", run_id="t", status="ok", published_at=when))
    session.commit()
    assert [i.passed_over for i in quality.recency_inversions(session)] == [45.0]
    recompute_from_sources(session, project)
    swapcheck._mark(_by(project, "b.example"), "mw_planned", 45.0, 300.0, 0.2)
    session.commit()
    assert quality.recency_inversions(session) == []


def test_the_page_and_the_file_say_which_claim_waits_and_why(session, doubts):
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    swapcheck.check(session, _began(project, mw_planned=300.0), NIGHT, apply=True)
    session.commit()
    told = export.claims_for(session, project.id)["mw_planned"]
    assert [(c["value"], c["waiting"], c["is_winner"]) for c in told["claims"]] == [
        (300.0, False, True),
        (45.0, True, False),
    ]
    assert told["decided_by"] == "second report"
    assert "until a second publisher says the same" in told["why"]


def test_every_policy_passes_over_a_held_claim_and_a_dispute_does_not(session, doubts):
    """The order alone is enough where the strongest claim wins. Running megawatts take the
    largest of all that take part, so a held one has to be left out of the contest."""
    project = _row(session, ("a.example", 300.0), ("b.example", 450.0))
    swapcheck._mark(_by(project, "b.example"), "mw_planned", 450.0, 300.0, 0.2)
    claims = claims_by_field(list(project.sources))["mw_planned"]
    assert [c.value for c in contenders(claims)] == [300.0]
    assert [c.value for c in contenders(claims, waiting=True)] == [300.0, 450.0]
    assert [c.value for c in contenders(claims[1:])] == [450.0], "and the last one left counts"


def test_the_command_saves_the_holds_and_logs_them(tmp_path, monkeypatch):
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(-3.0))
    monkeypatch.setattr(swapcheck, "_drawn", lambda *_: False)
    path = tmp_path / "tracker.db"
    snapshot = tmp_path / "tracker.backup-overnight-20261220-180123.db"
    engine, _ = init_db(path)
    with session_scope(engine) as s:
        _row(s, ("a.example", 300.0))
    engine.dispose()
    with sqlite3.connect(path) as con:
        con.execute("VACUUM INTO ?", (str(snapshot),))
    engine, _ = init_db(path)
    with session_scope(engine) as s:
        _cite(s, s.query(Project).one(), "b.example", "mw_planned", 45.0)
    engine.dispose()

    args = ["--db", str(path), "checks", "swaps", "--against", str(snapshot)]
    dry = CliRunner().invoke(app, args, env={"COLUMNS": "200"})
    assert dry.exit_code == 0 and "1 would be held" in dry.output, dry.output
    assert not (tmp_path / "runs").exists()

    done = CliRunner().invoke(app, [*args, "--apply"], env={"COLUMNS": "200"})
    assert done.exit_code == 0 and "1 held for a second report" in done.output, done.output
    line = json.loads((tmp_path / "runs" / swapcheck.LOG).read_text(encoding="utf-8"))
    assert (line["night"], line["action"], line["let_through"]) == ("2026-12-20", "held", 0.1)
    engine, _ = init_db(path)
    with session_scope(engine, commit=False) as s:
        assert s.query(Project).one().mw_planned == 300.0
    engine.dispose()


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
    session.query(AnswerKey).one().reopened_on = dt.date(2026, 12, 1)
    session.commit()
    assert check(mw_planned=300.0).passed_over == 1, "or did, until a report of a change"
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
