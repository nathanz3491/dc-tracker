"""A campus can have several customers, so a second one does not replace the first.

Nebius's Vineland site went from Microsoft to Nebius and back seven times between 2026-11-01
and 12-24, once for nearly every article about a lawsuit, while some thirty publishers named
Microsoft. The customer is now the company most publishers name; the rest stay listed.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from tracker import capex, conflicts, logic, parties
from tracker.dedup import customer_key, is_undisclosed, one_company
from tracker.facts import Statements
from tracker.models import Project, ProjectParty, Source
from tracker.upsert import claims_by_field, recompute_from_sources


def _campus(session, *named, company="Nscale", stored=None):
    """A campus and one citation per (customer, publisher, year-month, source type)."""
    project = Project(
        name="Ward County",
        company=company,
        county="Ward",
        state="TX",
        dedup_key="nscale|county:ward|TX",
        customer=stored,
        mw_planned=240.0,
    )
    session.add(project)
    session.flush()
    for i, (customer, publisher, month, *kind) in enumerate(named):
        year, _, mon = month.partition("-")
        session.add(
            Source(
                project_id=project.id,
                url=f"https://{publisher}/{i}",
                source_type=kind[0] if kind else "general_media",
                published_at=dt.datetime(int(year), int(mon), 1) if month else None,
                fields="customer",
                claims=json.dumps({"customer": customer}),
                quotes=json.dumps({"customer": f"The site is leased to {customer}."}),
            )
        )
    session.flush()
    session.refresh(project)
    return project


def _customer(session, project):
    recompute_from_sources(session, project)
    return project.customer


def test_a_newer_article_does_not_replace_the_customer_more_publishers_name(session):
    project = _campus(
        session,
        ("Microsoft", "a.example", "2026-07"),
        ("Microsoft", "b.example", "2026-08"),
        ("Figure", "c.example", "2026-12"),
    )
    assert _customer(session, project) == "Microsoft"


def test_nor_does_a_heavier_source(session):
    """Riot's and TeraWulf's filings each name a party to the lease the press does not."""
    project = _campus(
        session,
        ("Fluidstack", "a.example", "2026-07"),
        ("Fluidstack", "b.example", "2026-08"),
        ("Google", "sec.example", "2026-08", "company_filing"),
    )
    assert _customer(session, project) == "Fluidstack"


def test_a_publisher_has_one_vote_however_many_articles_it_runs(session):
    project = _campus(
        session,
        ("Microsoft", "a.example", "2026-07"),
        ("Microsoft", "b.example", "2026-07"),
        *[("Figure", "c.example", f"2026-{m:02d}") for m in range(8, 12)],
    )
    assert _customer(session, project) == "Microsoft"


def test_on_equal_votes_the_first_reported_stays(session):
    project = _campus(
        session, ("Anthropic", "a.example", "2026-05"), ("Google", "b.example", "2026-12")
    )
    assert _customer(session, project) == "Anthropic"


def test_unless_nobody_has_named_it_for_over_a_year(session):
    project = _campus(
        session,
        ("Sabre", "a.example", "2017-09", "company_filing"),
        ("Lambda", "b.example", "2025-05"),
    )
    assert _customer(session, project) == "Lambda"


def test_a_named_company_comes_before_a_description(session):
    """Polaris Forge 2 (#136): eight publishers and Oracle, under a filing that names nobody."""
    project = _campus(
        session,
        ("U.S.-based investment-grade hyperscaler", "sec.example", "2026-07", "company_filing"),
        ("Oracle", "a.example", "2026-06"),
    )
    assert _customer(session, project) == "Oracle"


def test_the_campuss_own_operator_is_not_its_customer_when_another_is_named(session):
    project = _campus(
        session,
        ("Nscale", "a.example", "2026-06"),
        ("Nscale", "b.example", "2026-07"),
        ("Microsoft", "c.example", "2026-08"),
    )
    assert _customer(session, project) == "Microsoft"


def test_an_operator_named_alone_stays_the_customer(session):
    project = _campus(session, ("Nscale", "a.example", "2026-06"))
    assert _customer(session, project) == "Nscale"


def test_a_tenant_that_has_left_gives_way(session):
    project = _campus(
        session,
        ("Cyxtera", "a.example", "2026-01"),
        ("Cyxtera", "b.example", "2026-02"),
        ("Lambda", "c.example", "2026-08"),
    )
    recompute_from_sources(session, project)
    assert project.customer == "Cyxtera"
    parties.end_role(session, project, "Cyxtera", "customer", reason="lease rejected", by="nathan")
    assert _customer(session, project) == "Lambda"


def test_two_spellings_of_one_company_vote_together(session):
    project = _campus(
        session,
        ("Anthropic", "a.example", "2026-05"),
        ("Anthropic, PBC", "b.example", "2026-06"),
        ("Anthropic", "c.example", "2026-07"),
        ("Google", "d.example", "2026-01"),
        ("Google", "e.example", "2026-02"),
    )
    assert _customer(session, project) == "Anthropic"


def test_the_page_lists_the_claims_in_the_order_the_merge_used(session):
    project = _campus(
        session,
        ("Nscale", "a.example", "2026-12"),
        ("Microsoft", "b.example", "2026-07"),
        ("Microsoft", "c.example", "2026-08"),
        ("Figure", "d.example", "2026-12"),
    )
    recompute_from_sources(session, project)
    merged = claims_by_field(list(project.sources))["customer"]
    shown = Statements(project).claims_by_field()["customer"]
    assert [c.url for c in shown] == [c.url for c in merged]
    assert [c.value for c in merged] == ["Microsoft", "Microsoft", "Figure", "Nscale"]


@pytest.mark.parametrize(
    ("rival", "why"),
    [
        (("Figure", "c.example", "2026-12"), "more publishers"),
        (("Nscale", "c.example", "2026-12"), "operator"),
        (("a global cloud company", "c.example", "2026-12"), "unnamed"),
    ],
)
def test_the_page_says_why_this_customer_was_kept(session, rival, why):
    project = _campus(
        session, ("Microsoft", "a.example", "2026-07"), ("Microsoft", "b.example", "2026-08"), rival
    )
    recompute_from_sources(session, project)
    (found,) = [c for c in logic.check_collisions(project) if c.field == "customer"]
    assert (found.winner, found.decided_by, found.stored_disagrees) == ("Microsoft", why, False)
    assert "same credibility" not in found.why and "source URL" not in found.why


def test_two_customers_are_not_put_to_a_model_to_choose_between(session):
    """It struck out the other as superseded, 134 times, with nothing saying it had left."""
    project = _campus(
        session, ("Microsoft", "a.example", "2026-07"), ("Figure", "b.example", "2026-12")
    )
    assert conflicts.disputes(project) == []


def test_an_older_article_naming_the_customer_is_not_a_crawl_order_fault(session):
    """`clean` failed four complete campuses for it on 2026-12-25, with no remedy to offer."""
    from tracker.quality import recency_inversions

    project = _campus(
        session,
        ("Microsoft", "a.example", "2026-07"),
        ("Microsoft", "b.example", "2026-08"),
        ("Figure", "c.example", "2026-12"),
    )
    recompute_from_sources(session, project)
    assert recency_inversions(session) == []


# --- every customer stays listed --------------------------------------------------------


def _party(session, project, name):
    session.add(
        ProjectParty(
            project_id=project.id, name=name, party_key=parties.party_key(name), role="customer"
        )
    )
    session.flush()
    session.refresh(project)


def test_the_campuss_own_customer_is_listed_with_the_others_and_first(session):
    """Colossus (#2) listed Cursor, Google and xAI, and not Anthropic."""
    project = _campus(session, stored="Anthropic")
    _party(session, project, "Cursor")
    _party(session, project, "Google")
    assert [n for _, n in capex.shared_buyers(project)] == ["Anthropic", "Cursor", "Google"]
    assert capex.attribute(project)[0] == capex.UNATTRIBUTED


def test_a_longer_spelling_is_not_a_second_buyer(session):
    project = _campus(session, stored="Fluidstack")
    _party(session, project, "Fluidstack USA II Inc.")
    assert capex.shared_buyers(project) == []
    assert customer_key(capex.attribute(project)[0]).startswith("fluidstack")


def test_a_campus_with_no_confirmed_buyer_still_reads_its_stored_one(session):
    project = _campus(session, stored="Google")
    assert parties.named_buyers(project.parties, "Google") == []
    assert capex.attribute(project)[:2] == ("Google", "google")


# --- names ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "US-based AI cloud provider",
        "California-based neocloud provider",
        "a tech leader based in the San Francisco Bay area",
        "a pharmaceutical company",
        "premier global cloud services provider",
        "high-performance computing client",
        "leading AI company",
        "hyperscale tenant",
        "the Customer",
        "Neocloud",
    ],
)
def test_a_description_names_nobody(name):
    assert is_undisclosed(name)


@pytest.mark.parametrize(
    "name",
    [
        "Global AI",
        "Vultr (The Constant Company, LLC)",
        "The Jackson Laboratory",
        "Los Alamos National Laboratory",
        "Defense Advanced Research Projects Agency",
        "Crusoe Cloud",
        "Nscale Global Holdings",
        "Downing Cloud LLC",
        "Atlas Cloud AI",
    ],
)
def test_a_company_with_a_plain_name_is_still_named(name):
    assert not is_undisclosed(name)


def test_only_a_longer_form_of_one_name_is_the_same_company():
    keys = ["oracle", "oracle cloud", "oracle and openai", "core42", "core42 fluidstack"]
    folded = one_company([*keys, "fluidstack", "meta", "metalab"])
    assert folded["oracle cloud"] == "oracle"
    for apart in ("oracle and openai", "core42 fluidstack", "metalab"):
        assert folded[apart] == apart
    assert customer_key("Blue Sky AI Inc") == customer_key("BluSky AI Inc.")
    assert customer_key("Georgia Institute of Technology") == customer_key("Georgia Tech")
