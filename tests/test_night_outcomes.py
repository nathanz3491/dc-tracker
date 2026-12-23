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
    assert (picked.lacks, picked.looked) == (3, True), "its first-announced date is missing too"
    assert not outcomes.chosen(session, add_project(session, city="Mesa"), "pipeline").looked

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
        1: outcomes.Chosen(
            1, "construction", "developer", ("mw_planned", "expected_online"), lacks=3, looked=True
        ),
        2: outcomes.Chosen(2, "permitting", "other", ("expected_online",)),
    }
    held = {1: {"expected_online": dt.date(2027, 6, 1), "city": "Mesa"}}
    (line,) = outcomes.outcome_lines(
        night="20261220", kind="pipeline", group="A", rows=rows, held=held
    )
    assert line["gained"] == ["expected_online"]
    assert (line["lacks"], line["looked"]) == (3, True)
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


# --- whether a find held ------------------------------------------------------------------


def _found(night: str, group: str, pid: int, **values) -> dict:
    return {
        "night": night,
        "kind": "enrich",
        "group": group,
        "project_id": pid,
        "gained": list(values),
        "values": values,
    }


def test_the_sample_is_last_nights_finds_split_between_the_groups():
    lines = [
        _found("20261219", "A", 1, mw_planned=10.0),  # an older night: never drawn
        *[_found("20261220", "A", pid, mw_planned=float(pid)) for pid in range(10, 16)],
        *[_found("20261220", "B", pid, expected_online="2027-01-01") for pid in range(20, 26)],
        _found("20261220", "", 30, mw_planned=5.0),  # a row named by hand that night
        _found("20261220", "B", 40, city="Mesa"),  # no ruling reaches a city
    ]
    drawn = outcomes.sample(lines, [], tonight="20261221", n=4)

    assert [f.group for f in drawn] == ["A", "A", "B", "B"]
    assert {f.night for f in drawn} == {"20261220"}
    assert drawn == outcomes.sample(lines, [], tonight="20261221", n=4), "a night draws once"
    assert drawn != outcomes.sample(lines, [], tonight="20261222", n=4)

    judged = [
        {"gained_night": f.night, "project_id": f.project_id, "field": f.field} for f in drawn
    ]
    again = outcomes.sample(lines, judged, tonight="20261221", n=4)
    assert not {f.key() for f in again} & {f.key() for f in drawn}, "nothing judged twice"


def test_a_night_before_the_groups_samples_all_its_finds():
    lines = [_found("20261218", "", pid, mw_planned=1.0) for pid in range(5)]
    assert len(outcomes.sample(lines, [], tonight="20261219", n=3)) == 3
    assert outcomes.sample(lines, [], tonight="20261218", n=3) == [], "only an earlier night"


def _rows_with_finds(db: Path) -> dict[str, int]:
    """Three rows a search pass filled the night of 2020-01-01: two still hold the value
    it found, with a citation stating it; the third has been emptied since."""
    from tracker.models import Source

    engine, _ = init_db(db)
    with session_scope(engine) as session:
        ids = {}
        for name, mw in (("ruled", 300.0), ("kept", 400.0), ("emptied", None)):
            row = add_project(session, city=name.title(), phase="construction", mw_planned=mw)
            if mw is not None:
                session.add(
                    Source(
                        project_id=row.id,
                        url=f"https://e.test/{name}",
                        source_type="trade_press",
                        claims=json.dumps({"mw_planned": mw}),
                        quotes=json.dumps({"mw_planned": f"a {mw:.0f} MW campus"}),
                        fields="mw_planned",
                    )
                )
            ids[name] = row.id
    lines = [
        _found("20200101", "A", ids["ruled"], mw_planned=300.0),
        _found("20200101", "A", ids["kept"], mw_planned=400.0),
        _found("20200101", "B", ids["emptied"], mw_planned=50.0),
    ]
    outcomes.append(db.parent / "runs", outcomes.OUTCOMES, lines)
    return ids


def test_the_agent_rereads_last_nights_finds_and_files_which_held(db, monkeypatch):
    from tracker import triage

    ids = _rows_with_finds(db)

    def decide(session, project, task, **_kw):
        if project.id == ids["ruled"]:
            project.mw_planned = None
            return triage.Outcome(verdict="ruled", changes=["mw_planned 300 -> -"], confidence=0.9)
        return triage.Outcome(verdict="left", ended="leave_alone", note="the sources state it")

    monkeypatch.setattr("tracker.llm.agent_extractor", lambda settings: object())
    monkeypatch.setattr("tracker.triage.investigate", lambda task, **kw: task)
    monkeypatch.setattr("tracker.triage.conclude", decide)

    result = invoke(db, "logic", "resolve", "--survival", "4", "--limit", "4")

    assert result.exit_code == 0, result.output
    filed = {
        line["project_id"]: (line["verdict"], line["how"])
        for line in outcomes.read(db.parent / "runs", outcomes.SURVIVAL)
    }
    assert filed == {
        ids["emptied"]: ("ruled out", "emptied since"),
        ids["ruled"]: ("ruled out", "ruled out on re-reading"),
        ids["kept"]: ("held", "kept: the sources state it"),
    }
    assert "of 2 value(s) put to the agent: 1 held, 1 ruled out, 0 not decided" in result.output


def test_a_reread_names_the_citations_that_state_the_value(session):
    """So the agent starts from them: 28 re-reads in ten nights ended without finding the
    citation behind the figure in a long list."""
    row = add_project(session, phase="construction", mw_planned=300.0)
    for name, mw, ruled in (
        ("states", 300, None),
        ("other", 500, None),
        ("struck", 300, "misread"),
    ):
        source = add_source(session, row.id, f"https://e.test/{name}")
        source.claims = json.dumps({"mw_planned": mw})
        source.unconfirmed_reasons = json.dumps({"mw_planned": ruled} if ruled else {})
    session.refresh(row)
    states = next(s for s in row.sources if s.url.endswith("states"))

    find = outcomes.Find("20261223", "enrich", "A", row.id, "mw_planned", 300.0)
    finding = outcomes.reread_finding(session, find)

    assert f"The citation(s) stating it: {states.id} — " in finding.summary
    assert "field=mw_planned" in finding.summary and finding.code == "survival_mw_planned"


@pytest.mark.parametrize(
    "args",
    [
        ("--values", "12:name"),
        ("--values", "x:mw_planned"),
        ("--survival", "4", "--values", "1:mw_planned"),
        ("--survival", "4", "--auto"),
    ],
)
def test_a_reread_asked_for_wrongly_is_refused(db, args):
    result = invoke(db, "logic", "resolve", *args)
    assert result.exit_code == 2, result.output
