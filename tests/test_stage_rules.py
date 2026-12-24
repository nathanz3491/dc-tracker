"""How far a campus has got: the two ways a stage is not decided like a figure.

On 2026-12-24, 172 campuses read `announced` with a citation on file saying otherwise,
and 36 running ones read `construction`. A stage has no empty to fall back to, and it
moves one way (`docs/data-quality.md`, "A stage is not a figure").
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from tracker.gaps import DEFAULTED, UNCONFIRMED, basis
from tracker.logic import check_collisions, decision
from tracker.models import Project, Source
from tracker.upsert import DEFAULT_PHASE, FIELD_POLICY, claims_by_field, recompute_from_sources

#: Three directories, by `confidence.TERTIARY_DOMAINS`, and two that report.
DCMAP, EPOCH, SERVERS = "https://dcmap.us/a", "https://epoch.ai/a", "https://servercountry.org/a"
PAPER, PRESS = "https://paper.test/a", "https://press.test/a"
WORDS = {
    "announced": "Google said it will build a data center in Clarksville.",
    "permitting": "The planning commission approved the site plan for the data center.",
    "construction": "The data center is under construction.",
    "operational": "The data center is operational.",
    "cancelled": "Google has cancelled the data center.",
}


class Campus:
    """A row and the citations that give its stage."""

    def __init__(self, session):
        self.session = session
        self.row = Project(
            name="Clarksville",
            company="Google",
            city="Clarksville",
            state="TN",
            dedup_key="google|city:clarksville|TN",
            confidence=1,
        )
        session.add(self.row)
        session.flush()

    def cite(self, url, stage, *, published=None, why=None, **more):
        """One citation: its stage quoted, or `why` it could not be; `more` always quoted."""
        quoted = why is None
        claims = {"phase": stage, **more}
        self.session.add(
            Source(
                project_id=self.row.id,
                url=url,
                source_type="general_media",
                claims=json.dumps(claims),
                fields=",".join(sorted(claims if quoted else more)) or None,
                quotes=json.dumps(
                    ({"phase": WORDS[stage]} if quoted else {})
                    | {k: f"The campus has {v} MW running today." for k, v in more.items()}
                ),
                unconfirmed_fields=None if quoted else "phase",
                unconfirmed_reasons=None if quoted else json.dumps({"phase": why}),
                published_at=dt.datetime.fromisoformat(published) if published else None,
            )
        )
        self.session.flush()
        self.session.refresh(self.row)

    def stage(self):
        recompute_from_sources(self.session, self.row)
        return self.row.phase


@pytest.fixture
def campus(session):
    return Campus(session)


# --- a stage nobody could quote ------------------------------------------------------------


@pytest.mark.parametrize("why", ["quote_off_target", "no_quote", "quote_unverified"])
def test_an_unquoted_stage_beats_one_nobody_gave(campus, why):
    campus.cite(PAPER, "operational", why=why)
    assert campus.stage() == "operational"
    assert basis(campus.row, "phase") == UNCONFIRMED


def test_an_unquoted_stop_counts_too(campus):
    campus.cite(PAPER, "cancelled", why="quote_off_target")
    assert campus.stage() == "cancelled"


@pytest.mark.parametrize("quoted", [PAPER, DCMAP])
def test_any_quoted_stage_beats_an_unquoted_one(campus, quoted):
    """Hyperion (#10) once read `operational` for weeks on one unquoted post."""
    campus.cite(quoted, "construction")
    campus.cite(PRESS, "operational", why="quote_off_target")
    assert campus.stage() == "construction"


@pytest.mark.parametrize("ruled", ["misread", "superseded"])
def test_a_stage_ruled_out_does_not_come_back(campus, ruled):
    campus.cite(PAPER, "operational", why=ruled)
    assert campus.stage() == DEFAULT_PHASE


def test_a_stage_nobody_gave_says_so(campus):
    assert campus.stage() == DEFAULT_PHASE
    assert basis(campus.row, "phase") == DEFAULTED


# --- a directory's later stage -------------------------------------------------------------


def test_one_directory_alone_does_not_move_a_reported_stage(campus):
    """ "This facility has been commissioned", of a site awaiting its rezoning."""
    campus.cite(PAPER, "permitting")
    campus.cite(DCMAP, "operational")
    assert campus.stage() == "permitting"


def test_two_directories_do(campus):
    campus.cite(PAPER, "announced")
    campus.cite(DCMAP, "operational")
    campus.cite(EPOCH, "operational")
    assert campus.stage() == "operational"


def test_two_pages_of_one_directory_are_one(campus):
    campus.cite(PAPER, "announced")
    campus.cite(DCMAP, "operational")
    campus.cite(DCMAP + "/b", "operational")
    assert campus.stage() == "announced"


def test_two_directories_carry_a_campus_as_far_as_both_put_it(campus):
    """Potomac Church (#3748): five directories, one of them saying it runs."""
    campus.cite(PAPER, "permitting")
    campus.cite(DCMAP, "construction")
    campus.cite(EPOCH, "operational")
    assert campus.stage() == "construction"


def test_megawatts_running_bear_out_operational(campus):
    campus.cite(PAPER, "announced", mw_built=60)
    campus.cite(DCMAP, "operational")
    assert campus.stage() == "operational"


def test_megawatts_running_bear_out_nothing_else(campus):
    campus.cite(PAPER, "announced", mw_built=60)
    campus.cite(DCMAP, "construction")
    assert campus.stage() == "announced"


@pytest.mark.parametrize(
    ("reported", "stage"),
    [("2022-02-16", "operational"), ("2026-05-01", "announced"), (None, "announced")],
)
def test_reports_a_year_older_give_way_and_undated_ones_do_not(campus, reported, stage):
    campus.cite(PAPER, "announced", published=reported)
    campus.cite(DCMAP, "operational", published="2026-10-14")
    assert campus.stage() == stage


def test_one_recent_report_keeps_the_old_ones_company(campus):
    campus.cite(PAPER, "announced", published="2022-02-16")
    campus.cite(PRESS, "announced", published="2026-06-01")
    campus.cite(DCMAP, "operational", published="2026-10-14")
    assert campus.stage() == "announced"


def test_an_undated_report_may_be_the_newest(campus):
    campus.cite(PAPER, "announced", published="2022-02-16")
    campus.cite(PRESS, "announced")
    campus.cite(DCMAP, "operational", published="2026-10-14")
    assert campus.stage() == "announced"


def test_directories_that_say_no_more_than_the_reports_are_not_marked(campus):
    campus.cite(PAPER, "construction")
    campus.cite(DCMAP, "construction")
    campus.cite(EPOCH, "construction")
    claims = claims_by_field(list(campus.row.sources))["phase"]
    assert not any(c.borne_out for c in claims)


def test_no_directory_lifts_a_campus_a_report_calls_stopped(campus):
    campus.cite(PAPER, "cancelled", published="2022-02-16")
    campus.cite(DCMAP, "operational", published="2026-10-14")
    campus.cite(EPOCH, "operational", published="2026-10-14")
    assert campus.stage() == "cancelled"


def test_directories_do_not_stop_one_either(campus):
    campus.cite(PAPER, "construction", published="2022-02-16")
    campus.cite(DCMAP, "cancelled", published="2026-10-14")
    campus.cite(EPOCH, "cancelled", published="2026-10-14")
    assert campus.stage() == "construction"


def test_a_directory_ruled_out_or_unquoted_bears_nothing_out(campus):
    campus.cite(PAPER, "announced")
    campus.cite(DCMAP, "operational")
    campus.cite(EPOCH, "operational", why="misread")
    campus.cite(SERVERS, "operational", why="quote_off_target")
    assert campus.stage() == "announced"


# --- every reader tells the same story -----------------------------------------------------


def _running(campus):
    campus.cite(PAPER, "announced")
    campus.cite(PRESS, "construction")
    campus.cite(DCMAP, "operational")
    campus.cite(EPOCH, "operational")
    assert campus.stage() == "operational"


def test_the_fact_table_ranks_the_stage_as_the_citations_do(session, campus):
    from tracker import facts

    _running(campus)
    facts.rebuild(session, campus.row)
    rows = facts.Statements(campus.row).claims_by_field()["phase"]
    read = claims_by_field(list(campus.row.sources))["phase"]
    assert [(c.value, c.url, c.borne_out) for c in rows] == [
        (c.value, c.url, c.borne_out) for c in read
    ]
    assert {c.url for c in rows if c.borne_out} == {DCMAP, EPOCH}


def test_the_nightly_repair_sees_no_drift_and_says_why(campus):
    _running(campus)
    [found] = [c for c in check_collisions(campus.row) if c.field == "phase"]
    assert not found.stored_disagrees
    claims = claims_by_field(list(campus.row.sources))["phase"]
    winner = next(c for c in claims if c.value == "operational")
    rival = next(c for c in claims if c.value == "announced")
    code, why = decision(FIELD_POLICY["phase"], winner, rival, claims)
    assert code == "later stage"
    assert "bears it out" in why


def test_no_model_is_asked_what_the_rule_has_settled(campus):
    from tracker.conflicts import disputes

    _running(campus)
    [dispute] = [d for d in disputes(campus.row) if d.field == "phase"]
    assert {o.value for o in dispute.options} == {"announced", "construction"}
