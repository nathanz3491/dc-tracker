"""The outcome log: what each search pass found on each row it chose (stage 2 of the
director's rebuild).

The step record says what a whole pass cost and found; choosing rows better needs to
know which rows it found it on and what they were like when chosen. These pin what a
line says, when one is written, and that the log can never cost the run.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from tests.test_cli import invoke
from tests.test_enrich import add_project, add_source
from tracker.db import init_db, session_scope
from tracker.night import outcomes


@pytest.fixture
def db(tmp_path: Path, migrated_copy) -> Path:
    """A database `tracker init` has run on, as the CLI tests make one."""
    path = migrated_copy(tmp_path / "t.db")
    assert invoke(path, "init").exit_code == 0
    return path


# --- what kind of company runs a row --------------------------------------------------


@pytest.mark.parametrize(
    ("company", "expected"),
    [
        ("Amazon Web Services", "hyperscaler"),
        ("AWS", "hyperscaler"),
        ("Alphabet", "hyperscaler"),
        ("Meta Platforms, Inc.", "hyperscaler"),
        ("Microsoft Corporation", "hyperscaler"),
        ("QTS Data Centers", "developer"),
        ("Vantage Data Centers", "developer"),
        ("STACK Infrastructure", "developer"),
        ("Tract", "developer"),
        ("RagingWire Data Centers", "developer"),
        ("CoreWeave", "ai_cloud"),
        ("Nebius Group N.V.", "ai_cloud"),
        ("Riot Platforms", "ai_cloud"),
        ("OpenAI", "ai_cloud"),
        ("CleanSpark", "ai_cloud"),
        ("Bitdeer", "ai_cloud"),
        ("Prime Group", "other"),
        ("Dominion Energy", "other"),
        ("", "other"),
        (None, "other"),
    ],
)
def test_a_company_is_typed_by_the_roster_and_a_few_miners_it_lacks(company, expected):
    """One list, the roster's, as capex reads it: "Prime Group" is not Prime Data
    Centers, and a utility runs no campus."""
    assert outcomes.company_type(company) == expected


def test_the_registry_and_a_parent_decide_before_the_name(session):
    from tracker.models import Company

    google = Company(key="google", name="Google", kind="hyperscaler")
    session.add(google)
    session.flush()
    llc = Company(key="sailfish investors", name="Sailfish Investors", parent_id=google.id)
    session.add(llc)
    session.flush()
    row = add_project(session, company="Sailfish Investors LLC", company_id=llc.id)

    assert outcomes.company_type("Sailfish Investors LLC") == "other", "the name alone"
    assert outcomes.company_type_of(session, row) == "hyperscaler", "its parent's kind"


# --- one row, as a pass chose it -------------------------------------------------------


def test_a_chosen_row_carries_what_it_lacked_and_how_often_each_was_looked_for(session):
    row = add_project(
        session,
        company="QTS Data Centers",
        phase="construction",
        notes=(
            "2026-12-01 agent found nothing for `expected_online`: attempt 2, 0 citation(s) "
            "at the time"
        ),
    )
    picked = outcomes.chosen(session, row, "pipeline")
    assert picked.missing == ("mw_planned", "expected_online")
    assert picked.attempts == {"mw_planned": 0, "expected_online": 2}
    assert (picked.stage, picked.company, picked.new_citation) == (
        "construction",
        "developer",
        False,
    )

    add_source(session, row.id, "https://e.test/later", published_at=dt.datetime(2026, 12, 5))
    session.refresh(row)
    assert outcomes.chosen(session, row, "pipeline").new_citation, "an article since the look"


def test_each_kind_asks_for_its_own_fields(session):
    row = add_project(session, phase="construction", mw_planned=100.0)
    assert outcomes.asked(row, "pipeline") == ("expected_online",)
    assert "mw_built" not in outcomes.asked(row, "rows"), "nothing is built yet: a correct null"
    assert outcomes.asked(row, "rows", fields=("first_announced",)) == ("first_announced",)
    assert "investment_usd" not in outcomes.asked(row, "enrich"), "not a field a reader acts on"


def test_a_line_per_row_worked_and_none_for_a_row_never_reached():
    rows = {
        1: outcomes.Chosen(1, "construction", "developer", ("mw_planned", "expected_online")),
        2: outcomes.Chosen(2, "permitting", "other", ("expected_online",)),
    }
    held = {1: {"expected_online": dt.date(2027, 6, 1), "city": "Mesa"}}
    (line,) = outcomes.outcome_lines(
        night="20261220", kind="pipeline", group="A", rows=rows, held=held
    )
    assert line["gained"] == ["expected_online"]
    assert line["values"] == {"expected_online": "2027-06-01"}
    assert (line["night"], line["kind"], line["group"], line["project_id"]) == (
        "20261220",
        "pipeline",
        "A",
        1,
    )


def test_the_night_is_the_ledgers_else_today():
    ledger = Path("runs") / "overnight-20261220-180100.spend"
    assert outcomes.night_of(ledger) == "20261220"
    assert outcomes.night_of(Path("daytime-202612.spend"), dt.date(2026, 12, 21)) == "20261221"
    assert outcomes.directory(Path("data/tracker.db"), ledger) == Path("runs")
    assert outcomes.directory(Path("data/tracker.db")) == Path("data/runs")


# --- the enrich command writes it -------------------------------------------------------


def _construction(db: Path, n: int) -> list[int]:
    engine, _ = init_db(db)
    with session_scope(engine) as session:
        return [
            add_project(
                session, city=f"Town {i}", company="Compass Datacenters", phase="construction"
            ).id
            for i in range(n)
        ]


def _fills_the_first(monkeypatch):
    """`run_many` that dates the first row it is given and reads nothing."""
    from tracker.gaps import for_project
    from tracker.ingest import enrich as enrich_mod
    from tracker.models import Project

    def run_many(session, project_ids, **kwargs):
        batch = enrich_mod.BatchReport()
        for i, pid in enumerate(project_ids):
            project = session.get(Project, pid)
            before = for_project(project)
            if i == 0:
                project.expected_online = dt.date(2028, 1, 1)
                session.flush()
            batch.reports.append(
                enrich_mod.EnrichReport(pid, label="x", before=before, after=for_project(project))
            )
        return batch

    monkeypatch.setattr(enrich_mod, "run_many", run_many)


def test_a_pass_writes_one_line_per_row_beside_the_step_record(db, monkeypatch):
    ids = _construction(db, 3)
    _fills_the_first(monkeypatch)

    result = invoke(db, "enrich", "--select", "3", "--pipeline", "--no-agent")

    assert result.exit_code == 0, result.output
    lines = outcomes.read(db.parent / "runs")
    assert [line["project_id"] for line in lines] == ids
    assert lines[0]["gained"] == ["expected_online"]
    assert lines[0]["values"] == {"expected_online": "2028-01-01"}
    assert all(line["kind"] == "pipeline" and line["group"] == "" for line in lines)
    assert lines[1]["missing"] == ["mw_planned", "expected_online"]
    assert lines[1]["gained"] == []


@pytest.mark.parametrize(
    "args",
    [("--select", "2", "--pipeline", "--dry-run"), ("--select", "2", "--no-agent")],
    ids=["a dry run", "rows chosen by closeness"],
)
def test_a_run_that_is_no_search_pass_writes_nothing(db, monkeypatch, args):
    _construction(db, 2)
    _fills_the_first(monkeypatch)

    assert invoke(db, "enrich", *args).exit_code == 0
    assert outcomes.read(db.parent / "runs") == []


def test_a_log_that_cannot_be_written_never_costs_the_run(db, monkeypatch):
    _construction(db, 1)
    _fills_the_first(monkeypatch)

    def broken(**_kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(outcomes, "outcome_lines", broken)
    result = invoke(db, "enrich", "--select", "1", "--pipeline", "--no-agent")

    assert result.exit_code == 0, result.output
    assert "could not write the outcome log" in result.output


def test_the_log_is_read_back_line_by_line(tmp_path):
    outcomes.append(tmp_path, outcomes.OUTCOMES, [{"a": 1}])
    with (tmp_path / outcomes.OUTCOMES).open("a", encoding="utf-8") as handle:
        handle.write("not json\n")
    outcomes.append(tmp_path, outcomes.OUTCOMES, [{"b": 2}])
    assert outcomes.read(tmp_path) == [{"a": 1}, {"b": 2}]
    first = (tmp_path / outcomes.OUTCOMES).read_text(encoding="utf-8").splitlines()[0]
    assert json.loads(first) == {"a": 1}
