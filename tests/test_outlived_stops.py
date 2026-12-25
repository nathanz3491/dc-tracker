"""A stopped campus restarts when dated milestones, told by two publishers, follow the stop.

DAMAC's Edgerton site (#3004) read `denied` on 2026-12-25 for a planning commission's vote
in June, over the city council's override of it, its site plan approval and its final plat.
430 Jones Road (#2970) went back and forth between `announced` and `permitting`, because
one recompute started from the reports and the other from the stage already stored.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from tracker import logic
from tracker.models import Event, Project, Source
from tracker.upsert import recompute_blocks, recompute_from_sources

STOP = dt.datetime(2026, 6, 9)
APPROVED = "The city council approved its site plan on July 16"


def _campus(session, *, stop="denied", stop_day=STOP, milestones=(), reports=(), blocks=None):
    """A campus one first-hand article calls stopped, with milestones told by other pages.

    `milestones` are (publisher, type, date, quote, unconfirmed); `reports` are
    (url, type, phase, published, quote).
    """
    project = Project(
        name="Heartland",
        company="DAMAC",
        city="Edgerton",
        state="KS",
        dedup_key="damac|city:edgerton|KS",
        phase=stop,
    )
    session.add(project)
    session.flush()

    def cite(url, kind, phase, published, quote, tranches=None):
        source = Source(
            project_id=project.id,
            url=url,
            source_type=kind,
            published_at=published,
            fields="phase" if phase else "name",
            claims=json.dumps({"phase": phase} if phase else {"name": "Heartland"}),
            quotes=json.dumps({"phase": quote} if phase else {}),
            blocks=json.dumps(tranches) if tranches else None,
        )
        session.add(source)
        session.flush()
        return source

    cite(
        "https://kshb.example/denied",
        "general_media",
        stop,
        stop_day,
        "Edgerton's planning commission denied the company's application",
        blocks,
    )
    for url, kind, phase, published, quote in reports:
        cite(url, kind, phase, published, quote)
    pages = {}
    for i, (publisher, kind, day, quote, unconfirmed) in enumerate(milestones):
        if publisher not in pages:
            pages[publisher] = cite(f"https://{publisher}/{i}", "general_media", None, None, "")
        session.add(
            Event(
                project_id=project.id,
                event_type=kind,
                event_date=day,
                description="a milestone",
                quote=quote,
                unconfirmed=unconfirmed,
                source_id=pages[publisher].id,
            )
        )
    session.flush()
    session.refresh(project)
    return project


def _approvals(*publishers, kind="permit_approved", day=dt.date(2026, 7, 16), quote=APPROVED):
    return [
        (name, kind, day + dt.timedelta(days=i), quote, None) for i, name in enumerate(publishers)
    ]


def test_two_publishers_milestones_after_the_stop_restart_the_campus(session):
    project = _campus(session, milestones=_approvals("indiatimes.example", "edgerton.example"))
    recompute_from_sources(session, project)
    assert project.phase == "permitting"


def test_ground_broken_after_the_stop_is_construction(session):
    """Amazon's Devlin park (#2582): "indefinitely shelved" was another of its sites."""
    project = _campus(
        session,
        stop="paused",
        milestones=[
            *_approvals("bisnow.example"),
            ("mpamag.example", "groundbreaking", dt.date(2026, 11, 1), "Construction began", None),
        ],
    )
    recompute_from_sources(session, project)
    assert project.phase == "construction"


def test_one_publisher_is_not_enough(session):
    """Farmington (#2445): after the hold only the city's page records a permit, to demolish
    what stood on the land."""
    project = _campus(session, milestones=_approvals("farmington.example", "farmington.example"))
    recompute_from_sources(session, project)
    assert project.phase == "denied"


@pytest.mark.parametrize(
    "changed",
    [
        {"day": dt.date(2026, 5, 1)},  # before the stop
        {"day": dt.date(2099, 1, 1)},  # not reached yet
        {"kind": "permit_filed"},  # asking is not getting
        {"kind": "energized"},  # power on is as often a construction feed
        {"quote": "The county approved a stop-work order"},
        {"quote": None},
    ],
)
def test_a_milestone_that_does_not_show_it_moving_restarts_nothing(session, changed):
    project = _campus(session, milestones=_approvals("a.example", "b.example", **changed))
    recompute_from_sources(session, project)
    assert project.phase == "denied"


def test_a_forecast_restarts_nothing(session):
    told = [(*m[:4], "forecast") for m in _approvals("a.example", "b.example")]
    project = _campus(session, milestones=told)
    recompute_from_sources(session, project)
    assert project.phase == "denied"


def test_an_undated_report_of_the_stop_could_be_the_newest(session):
    project = _campus(session, stop_day=None, milestones=_approvals("a.example", "b.example"))
    recompute_from_sources(session, project)
    assert project.phase == "denied"


def test_a_stop_reported_again_after_the_milestones_stands(session):
    project = _campus(
        session,
        milestones=_approvals("a.example", "b.example"),
        reports=[
            (
                "https://news.example/again",
                "general_media",
                "denied",
                dt.datetime(2026, 9, 1),
                "The council denied it",
            )
        ],
    )
    recompute_from_sources(session, project)
    assert project.phase == "denied"


def test_the_stage_it_had_reached_before_the_stop_does_not_come_back(session):
    project = _campus(
        session,
        stop="paused",
        milestones=_approvals("a.example", "b.example"),
        reports=[
            (
                "https://news.example/before",
                "trade_press",
                "construction",
                dt.datetime(2024, 3, 1),
                "Construction is under way",
            )
        ],
    )
    recompute_from_sources(session, project)
    assert project.phase == "permitting"


def test_a_building_only_planned_does_not_restart_a_stopped_campus(session):
    """#2970: an article on the moratorium that stopped it named its data center."""
    project = _campus(session)
    session.add(
        Source(
            project_id=project.id,
            url="https://paper.example/moratorium",
            source_type="general_media",
            published_at=dt.datetime(2026, 9, 22),
            fields="name",
            claims=json.dumps({"name": "Heartland"}),
            blocks=json.dumps([{"label": "Jones Road data center", "status": "planned"}]),
        )
    )
    session.flush()
    session.refresh(project)
    recompute_from_sources(session, project)
    assert [b.status for b in project.blocks] == ["planned"]
    assert project.phase == "denied"


def test_the_rebuild_at_startup_stores_what_the_recompute_stored(session):
    """A tranche lifts the stopped campus to permitting; the ground it broke before the stop
    must not then lift it again because the next rebuild starts from the raised stage."""
    project = _campus(
        session,
        stop="paused",
        milestones=[
            ("a.example", "groundbreaking", dt.date(2024, 1, 1), "Crews broke ground", None)
        ],
    )
    session.add(
        Source(
            project_id=project.id,
            url="https://paper.example/hall",
            source_type="general_media",
            published_at=dt.datetime(2026, 9, 22),
            fields="name",
            claims=json.dumps({"name": "Heartland"}),
            blocks=json.dumps([{"label": "Heartland Hall", "status": "permitting"}]),
        )
    )
    session.flush()
    session.refresh(project)
    recompute_from_sources(session, project)
    assert project.phase == "permitting"
    recompute_blocks(session)
    assert project.phase == "permitting"


def test_a_row_with_no_citations_keeps_its_stage_at_startup(session):
    project = Project(
        name="Bare",
        company="Example",
        city="Edgerton",
        state="KS",
        dedup_key="example|bare",
        phase="construction",
    )
    session.add(project)
    session.flush()
    recompute_blocks(session)
    assert project.phase == "construction"


def test_the_nightly_check_expects_what_the_recompute_stored(session):
    project = _campus(
        session,
        milestones=_approvals("a.example", "b.example"),
        reports=[
            (
                "https://news.example/after",
                "general_media",
                "permitting",
                dt.datetime(2026, 8, 1),
                "It awaits its final plat",
            )
        ],
    )
    recompute_from_sources(session, project)
    assert project.phase == "permitting"
    assert not [c for c in logic.check_collisions(project) if c.stored_disagrees]
