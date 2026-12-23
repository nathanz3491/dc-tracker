"""Planned and running capacity that agree everywhere they are shown (2026-10-21).

The client saw Englewood at "18 MW planned, 6,750 MW running". The digest's
kilowatts-as-megawatts were unquoted, and since 2026-11-17 an unquoted figure never
sets a campus's capacity (`upsert.unsupported`); running capacity never exceeds
planned. Both are applied when a row is derived, and the drift check expects exactly
what they store.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from tracker.backfill import regate_scope
from tracker.ingest.crawl import capacity_basis, facility_figure
from tracker.ingest.records import IngestRecord, SourceRecord
from tracker.logic import check_collisions
from tracker.models import Project, Source
from tracker.upsert import (
    _Claim,
    contenders,
    rank_claims,
    recompute_from_sources,
    settle_capacity,
    upsert_record,
)

T0 = dt.datetime(2026, 5, 1, 12, 0, 0)


def _claim(value, *, confirmed=True, url="https://example.test/a", tertiary=False):
    return _Claim(value, 2, T0, "trade_press", url, confirmed=confirmed, tertiary=tertiary)


# --- running never exceeds planned ------------------------------------------------


def test_a_planned_figure_below_what_runs_gives_way_to_the_smallest_that_covers_it():
    """IREN Childress: 600 picked by weight, 650 running, 750 quoted beside it."""
    by_field = {
        "mw_planned": [_claim(600.0), _claim(750.0), _claim(1400.0), _claim(75.0)],
        "mw_built": [_claim(650.0)],
    }
    planned, built, notes = settle_capacity(600.0, 650.0, by_field)
    assert (planned, built) == (750.0, 650.0)
    assert notes == [
        "mw_planned 600 -> 750: below the 650 MW running, so it described a phase; "
        "the smallest stated figure covering what runs is used"
    ]


def test_with_nothing_covering_it_planned_is_what_runs():
    by_field = {"mw_planned": [_claim(20.0)], "mw_built": [_claim(152.0)]}
    assert settle_capacity(20.0, 152.0, by_field)[:2] == (152.0, 152.0)


def test_an_unquoted_running_figure_never_overrules_a_quoted_plan():
    by_field = {
        "mw_planned": [_claim(18.0)],
        "mw_built": [_claim(40.0, confirmed=False), _claim(12.0, confirmed=False)],
    }
    planned, built, notes = settle_capacity(18.0, 40.0, by_field)
    assert (planned, built) == (18.0, 12.0)
    assert "it rests on an unquoted report" in notes[0]
    assert settle_capacity(18.0, 40.0, {"mw_planned": [_claim(18.0)], "mw_built": []})[:2] == (
        18.0,
        None,
    )


def test_a_directory_running_figure_gives_way_to_a_first_hand_plan():
    """NVA05: 420 MW running from a directory page about the whole operator, against
    the 200 MW STACK's releases plan, with another campus's 420 on the operator's site."""
    by_field = {
        "mw_planned": [_claim(200.0), _claim(250.0), _claim(420.0, url="https://op.test/nva02")],
        "mw_built": [_claim(420.0, tertiary=True, url="https://directory.test/stack")],
    }
    planned, built, notes = settle_capacity(200.0, 420.0, by_field)
    assert (planned, built) == (200.0, None)
    assert notes == [
        "mw_built 420 -> empty: it rests on a directory's quote, and exceeds the 200 MW "
        "planned that a quoted first-hand source states, so it describes a bigger site"
    ]


def test_figures_equally_supported_mean_the_plan_described_a_phase():
    """Two directories, one planned and one running: the campus has what it runs."""
    by_field = {
        "mw_planned": [_claim(20.0, tertiary=True)],
        "mw_built": [_claim(152.0, tertiary=True)],
    }
    assert settle_capacity(20.0, 152.0, by_field)[:2] == (152.0, 152.0)


def test_a_plan_stated_as_a_minimum_is_not_contradicted_by_more_running():
    """Kuna: "a data center of more than 20 megawatts", and a directory's 152 MW."""
    floor = _Claim(20.0, 2, T0, "trade_press", "https://dck.test/kuna", floor=True)
    by_field = {
        "mw_planned": [floor, _claim(152.0, tertiary=True)],
        "mw_built": [_claim(152.0, tertiary=True)],
    }
    assert settle_capacity(20.0, 152.0, by_field)[:2] == (152.0, 152.0)


def test_a_bare_directory_line_never_raises_a_plan():
    """Covering figures must carry a quote or come first-hand; otherwise what runs."""
    by_field = {
        "mw_planned": [_claim(600.0), _claim(5000.0, confirmed=False, tertiary=True)],
        "mw_built": [_claim(650.0)],
    }
    assert settle_capacity(600.0, 650.0, by_field)[:2] == (650.0, 650.0)


def test_agreeing_figures_are_untouched():
    assert settle_capacity(300.0, 120.0, {}) == (300.0, 120.0, [])
    assert settle_capacity(None, 120.0, {}) == (None, 120.0, [])


# --- applied where rows are derived, and expected by the drift check ----------------


def _record(url: str, claims: dict, unconfirmed=frozenset(), quotes=None):
    base = {"name": "Englewood", "company": "Flexential", "city": "Englewood", "state": "CO"}
    return IngestRecord(
        project={**base, "country": "US"},
        sources=[
            SourceRecord(
                url=url,
                source_type="trade_press",
                fetched_at=T0,
                excerpt="A.",
                claims={**base, **claims},
                unconfirmed=frozenset(unconfirmed),
                quotes=quotes or {},
            )
        ],
    )


def test_englewood_reads_its_quoted_capacity_and_nothing_running(session):
    pid = upsert_record(
        session,
        _record(
            "https://dcd.test/englewood",
            {"mw_planned": 18.0},
            quotes={"mw_planned": "The Englewood site will total 18 MW."},
        ),
    ).project_id
    upsert_record(
        session,
        _record(
            "https://digest.test/flexential",
            {"mw_planned": 11250.0, "mw_built": 6750.0},
            unconfirmed={"mw_planned", "mw_built"},
        ),
    )
    from tracker.models import Project

    project = session.get(Project, pid)
    recompute_from_sources(session, project)
    assert (project.mw_planned, project.mw_built) == (18.0, None)
    drift = [c for c in check_collisions(project) if c.stored_disagrees]
    assert drift == []


def test_a_raised_plan_is_what_the_drift_check_expects(session):
    pid = upsert_record(
        session,
        _record(
            "https://a.test/1",
            {"mw_planned": 600.0, "mw_built": 650.0},
            quotes={"mw_planned": "600 MW planned", "mw_built": "650 MW running"},
        ),
    ).project_id
    upsert_record(
        session,
        _record("https://b.test/2", {"mw_planned": 750.0}, quotes={"mw_planned": "750 MW"}),
    )
    from tracker.models import Project

    project = session.get(Project, pid)
    assert project.mw_planned >= project.mw_built
    assert [c for c in check_collisions(project) if c.stored_disagrees] == []


# --- one running figure on the page ----------------------------------------------


def _tranches(session, built=None):
    """A campus described once whole and again as the building inside it."""
    from tracker.ingest.records import BlockRecord

    claims = {"mw_planned": 1200.0}
    quotes = {"mw_planned": "The campus will total 1,200 MW."}
    if built is not None:
        claims["mw_built"] = built
        quotes["mw_built"] = f"About {built:g} MW is running today."
    base = {"name": "Abilene", "company": "Crusoe", "city": "Abilene", "state": "TX"}
    record = IngestRecord(
        project={**base, "country": "US"},
        sources=[
            SourceRecord(
                url="https://example.test/abilene",
                source_type="trade_press",
                fetched_at=T0,
                excerpt="A.",
                claims={**base, **claims},
                quotes=quotes,
                blocks=[
                    BlockRecord(
                        label="Abilene Campus",
                        mw=1200.0,
                        status="energized",
                        quotes={"mw": "the 1,200 MW Abilene campus is energized"},
                    ),
                    BlockRecord(
                        label="Building 1",
                        mw=200.0,
                        status="serving",
                        quotes={"mw": "Building 1, 200 MW, is serving"},
                    ),
                ],
            )
        ],
    )
    from tracker.models import Project

    return session.get(Project, upsert_record(session, record).project_id)


def test_the_tranche_headline_is_the_campus_running_figure(session):
    """Abilene: cards said 240 MW running, the headline "1,600 MW delivering"."""
    from tracker.export import _accounting_json

    project = _tranches(session, built=240.0)
    got = _accounting_json(project)
    assert got["delivering"] == 240.0
    # What the live tranches describe, kept for the note: the building nests inside the
    # campus-wide tranche (`blocks.structure`), so 1,200 MW once — it read 1,400.
    assert got["live_mw"] == 1200.0


def test_with_no_running_figure_the_live_tranches_count_up_to_the_campus(session):
    from tracker.export import _accounting_json

    project = _tranches(session)
    got = _accounting_json(project)
    assert got["delivering"] == 1200.0


def test_a_plan_only_the_tranches_supply_is_never_below_what_runs(session):
    """Flexential Plano (#26): no plan stated, 18 MW running quoted, and the two
    tranches read summing to 15 MW. It broke "running never exceeds planned" at
    every re-derive; a campus has at least what it runs."""
    from tracker import invariants
    from tracker.ingest.records import BlockRecord
    from tracker.models import Project

    base = {"name": "Plano", "company": "Flexential", "city": "Plano", "state": "TX"}
    record = IngestRecord(
        project={**base, "country": "US"},
        sources=[
            SourceRecord(
                url="https://example.test/plano",
                source_type="trade_press",
                fetched_at=T0,
                excerpt="A.",
                claims={**base, "mw_built": 18.0},
                quotes={"mw_built": "an 18 MW critical load capacity"},
                blocks=[
                    BlockRecord(
                        label="CoreWeave deployment",
                        mw=13.0,
                        status="planned",
                        quotes={"mw": "a 13-megawatt deployment"},
                    ),
                    BlockRecord(
                        label="first phase",
                        mw=2.0,
                        status="planned",
                        quotes={"mw": "a first phase of 2 MW"},
                    ),
                ],
            )
        ],
    )
    project = session.get(Project, upsert_record(session, record).project_id)
    assert (project.mw_planned, project.mw_built) == (18.0, 18.0)
    assert "a campus has at least what it runs" in (project.notes or "")
    assert list(invariants.campus_breaks(project, kind=invariants.HELD)) == []


# --- the site's power, not its computing load (2026-12-23) --------------------------------

#: One sentence, both figures: Applied Digital's Delta Forge 1.
BOTH = (
    "Applied Digital says Delta Forge 1 is designed for 430 MW of total utility power "
    "across two facilities, enabling up to 300 MW of critical IT load."
)


@pytest.mark.parametrize(
    ("quote", "value", "power"),
    [
        (BOTH, 300.0, 430.0),
        ("up to 1.8 gigawatts of utility capacity and over 1.2 GW of compute capacity", 1200.0,
         1800.0),
        ("1.5 gigawatts of gross power, or about 1.0 GW of leasable capacity.", 1000.0, 1500.0),
        ("1.5 GW of gross power, or approximately 1.0 GW of leasable power", 1000.0, 1500.0),
        # A figure in brackets is what the words inside them say.
        ("deliver 168MW of critical IT load (240MW gross) at a new campus", 168.0, 240.0),
        ("up to 285MW of leasable capacity (430MW gross capacity) across buildings", 285.0, 430.0),
        ("a 230MW utility capacity (200 MW critical IT) turnkey data center", 200.0, 230.0),
        ("When you have 36 megawatts total load, you back into 24 megawatts of IT power.", 24.0,
         36.0),
        ("provide over 257 megawatts of total utility and 180 megawatts of critical IT load",
         180.0, 257.0),
        # What a substation is rated for is not what the site draws.
        ("a 180MW substation delivering up to 120MW of critical IT power", 120.0, None),
        # The power itself is not moved again.
        (BOTH, 430.0, None),
        # More on top is not this site's power.
        ("Its planned critical IT capacity is 500 MW, while an additional 800 MW utility "
         "load study is underway.", 500.0, None),
        # Past any overhead: two plans, not one told twice.
        ("100 MW of critical IT load beside a 700 MW utility capacity plan.", 100.0, None),
        # One figure.
        ("The campus will offer 300 MW of critical IT load.", 300.0, None),
        (None, 300.0, None),
    ],
)  # fmt: skip
def test_a_sentence_giving_both_figures_gives_the_sites_power(quote, value, power):
    assert facility_figure(quote, value) == power


@pytest.mark.parametrize(
    ("quote", "is_not"),
    [
        ("The 300 MW campus can expand once it powers up its second substation", "it_load"),
        ("The 300 MW data center would give it capacity to serve three tenants", "it_load"),
        ("a 300 MW campus of 2.1 million gross square feet", "facility"),
        ("300 MW and 1.4 million gross leasable square feet of space", "facility"),
    ],
)
def test_words_that_only_look_like_a_kind_of_power_are_none(quote, is_not):
    assert capacity_basis(quote, 300.0) != is_not


@pytest.mark.parametrize(
    ("quote", "value"),
    [
        ("reached 102 megawatts (MW) of revenue-generating critical IT capacity", 102.0),
        ("currently offers 25,500 kW of critical power to data center customers", 25.5),
    ],
)
def test_a_unit_in_brackets_or_in_kilowatts_is_still_its_figure(quote, value):
    assert capacity_basis(quote, value) == "it_load"


def test_reading_a_page_files_the_power_and_labels_it():
    from tracker.ingest import crawl
    from tracker.ingest.fetch import FetchResult
    from tracker.llm import LLMReply
    from tracker.prompts import load_prompt

    reply = {
        "projects": [
            {
                "name": "Delta Forge 1", "company": "Applied Digital", "city": "Harwood",
                "state": "ND", "mw_planned": 300,
                "evidence": [{"field": "mw_planned", "quote": BOTH}],
            }
        ]
    }  # fmt: skip
    page = FetchResult("https://news.example/delta", True, BOTH, 200)
    answer = LLMReply("", "stop", 1, 1, "fake-model")
    (record,) = crawl.build_records(page, reply, prompt=load_prompt("extract-v1"), reply=answer)
    source = record.sources[0]
    assert source.claims["mw_planned"] == 430.0
    assert source.claim_meta["mw_planned"]["basis"] == "facility"


def _stated(value, quote, day):
    return _Claim(value, 2, day, "trade_press", f"https://x.test/{value}", quote=quote)


def _planned(*claims):
    ranked = rank_claims({"mw_planned": list(claims)})["mw_planned"]
    return [c.value for c in contenders(ranked)]


def test_the_sites_power_beats_a_later_report_of_its_computing_load():
    """Whichever page was read last used to win, so a campus went from one to the other."""
    load = _stated(300.0, "300 MW of critical IT load", dt.datetime(2026, 12, 1))
    power = _stated(430.0, "430 MW of total utility power", dt.datetime(2026, 5, 1))
    assert capacity_basis(load.quote, load.value) == "it_load"
    assert capacity_basis(power.quote, power.value) == "facility"
    assert _planned(load, power) == [430.0]


def test_the_power_takes_the_place_of_the_load_and_not_the_next_in_line():
    """The load was the newest, the power the oldest, and a plain 50 MW came between them."""
    load = _stated(300.0, "300 MW of critical IT load", dt.datetime(2026, 12, 1))
    plain = _stated(50.0, "a 50 MW data center", dt.datetime(2026, 9, 1))
    power = _stated(430.0, "430 MW of total utility power", dt.datetime(2026, 5, 1))
    assert _planned(load, plain, power) == [430.0, 50.0]
    # Where the load would not have won, nothing takes its place.
    newest = _stated(500.0, "a 500 MW campus", dt.datetime(2026, 12, 20))
    assert _planned(load, newest, power)[0] == 500.0


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        # A smaller figure is not the power of a site that computes more.
        (50.0, "50 MW of total utility power"),
        # Bigger, and nothing says it is the site's: eBay's "30 kW per rack" read as MW.
        (200.0, "a 200 MW data center"),
    ],
)
def test_only_a_figure_called_the_sites_power_beats_its_computing_load(value, quote):
    load = _stated(165.0, "165 MW of critical IT load", dt.datetime(2026, 5, 1))
    later = _stated(value, quote, dt.datetime(2026, 12, 1))
    assert _planned(load, later) == [value, 165.0], "left to the ordinary order"
    assert _planned(load) == [165.0], "the only figure stands"


def test_the_nightly_free_step_moves_a_stored_load_to_the_power(session):
    project = Project(
        name="Delta Forge 1", company="Applied Digital", city="Harwood", state="ND",
        dedup_key="applied digital|city:harwood|ND", phase="construction",
    )  # fmt: skip
    session.add(project)
    session.flush()

    def cite(name, reasons=None):
        source = Source(
            project_id=project.id, url=f"https://a.example/{name}", source_type="trade_press",
            fetched_at=T0, claims=json.dumps({"mw_planned": 300.0}), fields="mw_planned",
            quotes=json.dumps({"mw_planned": BOTH}),
            claim_meta=json.dumps({"mw_planned": {"basis": "it_load"}}),
            unconfirmed_reasons=json.dumps(reasons) if reasons else None,
        )  # fmt: skip
        session.add(source)
        return source

    standing, ruled = cite("news"), cite("ruled", {"mw_planned": "misread"})
    session.commit()

    assert regate_scope(session, apply=True).power_taken == 1
    recompute_from_sources(session, project)

    assert json.loads(standing.claims)["mw_planned"] == 430.0
    assert json.loads(ruled.claims)["mw_planned"] == 300.0, "a ruling keeps the value it was on"
    assert project.mw_planned == 430.0
    assert project.mw_planned_basis == "facility", "not shown as the computing load"
    assert regate_scope(session, apply=True).power_taken == 0
