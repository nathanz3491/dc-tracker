"""Folding rows that turned out to be one campus.

The interesting cases are all about what must NOT be lost: a citation, a
milestone's provenance, or the disagreement between two sources.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import func, select

from tracker.merge import MergeError, merge_projects
from tracker.models import Event, Project, Risk, Source


def _project(session, name: str, company: str, **kwargs) -> Project:
    project = Project(
        name=name,
        company=company,
        state=kwargs.pop("state", "TX"),
        city=kwargs.pop("city", "Abilene"),
        dedup_key=f"{company.lower()}|city:abilene|TX",
        phase=kwargs.pop("phase", "construction"),
        confidence=kwargs.pop("confidence", 2),
        **kwargs,
    )
    session.add(project)
    session.flush()
    return project


def _source(session, project: Project, url: str, claims: str | None = None, **kwargs) -> Source:
    source = Source(
        project_id=project.id,
        url=url,
        source_type=kwargs.pop("source_type", "trade_press"),
        claims=claims,
        fields=kwargs.pop("fields", None),
        fetched_at=dt.datetime(2026, 1, 1),
    )
    session.add(source)
    session.flush()
    return source


def test_citations_move_and_the_duplicate_disappears(session):
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    _source(session, keep, "https://a.test/1")
    _source(session, dupe, "https://b.test/2")

    result = merge_projects(session, keep.id, [dupe.id])

    assert result.sources_moved == 1
    assert session.get(Project, dupe.id) is None
    assert {s.url for s in session.get(Project, keep.id).sources} == {
        "https://a.test/1",
        "https://b.test/2",
    }


def test_a_moved_citation_is_not_swept_away_by_the_cascade(session):
    """`Project.sources` cascades delete-orphan.

    Setting `project_id` by hand leaves the row in the duplicate's collection, so
    deleting the duplicate takes the citation with it. Observed on the first live
    run, where it then failed on a foreign key. Reassignment has to go through the
    relationship.
    """
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    _source(session, dupe, "https://only-copy.test/")

    merge_projects(session, keep.id, [dupe.id])

    assert session.scalar(select(func.count()).select_from(Source)) == 1, "the citation survived"


def test_the_same_citation_on_both_rows_is_not_duplicated(session):
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    _source(session, keep, "https://shared.test/")
    _source(session, dupe, "https://shared.test/")

    result = merge_projects(session, keep.id, [dupe.id])

    assert result.sources_discarded == 1
    assert session.scalar(select(func.count()).select_from(Source)) == 1


def test_a_milestone_keeps_its_provenance_when_its_citation_is_collapsed(session):
    """The duplicate's copy of a shared citation is deleted, so anything pointing
    at it must be repointed first — otherwise ON DELETE SET NULL quietly strips
    the evidence from a milestone."""
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    _source(session, keep, "https://shared.test/")
    dupe_source = _source(session, dupe, "https://shared.test/")
    session.add(
        Event(
            project_id=dupe.id,
            event_date=dt.date(2026, 3, 1),
            event_type="groundbreaking",
            description="broke ground",
            source_id=dupe_source.id,
        )
    )
    session.flush()

    merge_projects(session, keep.id, [dupe.id])

    event = session.scalar(select(Event))
    assert event.project_id == keep.id
    assert event.source_id is not None, "provenance survived the collapse"


def test_duplicate_milestones_collapse_rather_than_trip_the_constraint(session):
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    for project in (keep, dupe):
        session.add(
            Event(
                project_id=project.id,
                event_date=dt.date(2026, 3, 1),
                event_type="groundbreaking",
                description="broke ground",
            )
        )
    session.flush()

    result = merge_projects(session, keep.id, [dupe.id])

    assert result.events_discarded == 1
    assert session.scalar(select(func.count()).select_from(Event)) == 1


def test_obstacles_move_and_collapse_on_their_key(session):
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    session.add(Risk(project_id=keep.id, category="water", severity="watch", summary="a"))
    session.add(Risk(project_id=dupe.id, category="water", severity="material", summary="b"))
    session.add(Risk(project_id=dupe.id, category="permitting", severity="watch", summary="c"))
    session.flush()

    result = merge_projects(session, keep.id, [dupe.id])

    assert (result.risks_moved, result.risks_discarded) == (1, 1)
    assert {r.category for r in session.get(Project, keep.id).risks} == {"water", "permitting"}


def test_fields_are_recomputed_from_the_combined_citations(session):
    """The surviving row's values come from the merged evidence, not from itself.

    Which id an operator keeps must not decide the data — otherwise the merge is a
    judgement about capacity rather than about identity.
    """
    keep = _project(session, "Stargate Abilene", "Crusoe", mw_planned=None)
    dupe = _project(session, "Stargate", "Oracle", mw_planned=1200)
    _source(
        session,
        dupe,
        "https://filing.test/",
        claims='{"mw_planned": 1200}',
        fields="mw_planned",
        source_type="company_filing",
    )

    merge_projects(session, keep.id, [dupe.id])

    assert session.get(Project, keep.id).mw_planned == 1200


def test_merging_recovers_corroboration(session):
    """Four single-source rows become one row with four independent domains.

    A pleasant consequence rather than the goal: the duplicates were each capped
    below full confidence for having only one citation, and they were only ever
    one project.
    """
    keep = _project(session, "Stargate Abilene", "Crusoe")
    others = [_project(session, "Stargate", c) for c in ("Oracle", "OpenAI", "SoftBank")]
    claims = '{"mw_planned": 1200, "phase": "construction"}'
    for i, project in enumerate([keep, *others]):
        _source(
            session,
            project,
            f"https://outlet{i}.test/story",
            claims=claims,
            fields="mw_planned,phase",
        )

    merge_projects(session, keep.id, [p.id for p in others])

    survivor = session.get(Project, keep.id)
    assert len(survivor.sources) == 4
    assert survivor.confidence == 3


def test_the_merge_is_recorded_where_it_cannot_be_regenerated_away(session):
    """A later upsert rebuilds every `[tracker]` line wholesale.

    A merge is a one-off operator decision, so it is written as plain prose — the
    one class of note the notes rebuilder never touches.
    """
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")

    merge_projects(session, keep.id, [dupe.id])

    notes = session.get(Project, keep.id).notes or ""
    assert f"#{dupe.id}" in notes
    assert not notes.strip().startswith("[")


def test_refuses_a_merge_it_cannot_make_sense_of(session):
    keep = _project(session, "Stargate Abilene", "Crusoe")
    with pytest.raises(MergeError, match="does not exist"):
        merge_projects(session, 9999, [keep.id])
    with pytest.raises(MergeError, match="nothing to merge"):
        merge_projects(session, keep.id, [keep.id])
    with pytest.raises(MergeError, match="does not exist"):
        merge_projects(session, keep.id, [9999])


# --- The merge outlives the next crawl -------------------------------------------
#
# `upsert_record` matches on exact dedup_key, so before `project_alias` a merge
# lasted until the next crawl: an article written from the folded company's angle
# re-created the row the operator had just deleted.


def _crawl_key(company: str) -> str:
    from tracker.dedup import dedup_key

    return dedup_key(company, "Abilene", None, "TX")


def _arrives(session, company: str, url: str, *, force_new: bool = False):
    """One record landing the way a crawl delivers it."""
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.upsert import upsert_record

    project = {"company": company, "name": f"{company} Abilene", "city": "Abilene", "state": "TX"}
    record = IngestRecord(
        project=project,
        sources=[
            SourceRecord(
                url=url,
                source_type="trade_press",
                fetched_at=dt.datetime(2026, 2, 1),
                excerpt="A quote.",
                claims=dict(project),
            )
        ],
    )
    return upsert_record(session, record, force_new=force_new)


def test_a_merged_away_key_routes_the_next_crawl_to_the_survivor(session):
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    dupe.dedup_key = _crawl_key("Oracle")  # exactly what a crawl would derive
    session.flush()

    result = merge_projects(session, keep.id, [dupe.id])
    assert result.aliases_recorded == 1

    arrived = _arrives(session, "Oracle", "https://oracle.test/abilene")
    assert arrived.project_id == keep.id
    assert arrived.action != "insert"
    survivor = session.get(Project, keep.id)
    assert "https://oracle.test/abilene" in {s.url for s in survivor.sources}
    # FILL_ONLY identity: the routed record does not rewrite who the row is.
    assert survivor.company == "Crusoe"
    # And the routed record must not flag its own survivor as a duplicate.
    assert arrived.duplicate_of != keep.id


def test_an_alias_records_who_decided_the_merge(session):
    """The alias is the only trace of a folded row that survives its deletion.

    `decided_by` was never written, so it took the column's server default and
    every agent merge was filed as `operator` — while the survivor's own notes
    said `agent (0.91)` about the same fold. A regression set built from these
    rows would have scored a model's answers as a person's.
    """
    from tracker.models import ProjectAlias

    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    dupe.dedup_key = _crawl_key("Oracle")
    session.flush()

    merge_projects(session, keep.id, [dupe.id], by="agent (0.91)")

    alias = session.scalar(
        select(ProjectAlias).where(ProjectAlias.from_dedup_key == _crawl_key("Oracle"))
    )
    assert alias is not None and alias.decided_by == "agent (0.91)"


def test_flattening_a_chain_keeps_the_decider_of_the_judgement_it_follows(session):
    """Repointing is bookkeeping, not a second opinion.

    `oracle -> first` moves to `final` because `first` was folded, and that follows
    the model's judgement rather than replacing it. Overwriting `decided_by` here
    would credit a later merge with a decision it never made.
    """
    from tracker.models import ProjectAlias

    first = _project(session, "Stargate A", "Crusoe")
    folded = _project(session, "Stargate B", "Oracle")
    final = _project(session, "Stargate C", "Vantage")
    first.dedup_key = _crawl_key("Crusoe")
    folded.dedup_key = _crawl_key("Oracle")
    session.flush()

    merge_projects(session, first.id, [folded.id], by="model (0.87)")
    merge_projects(session, final.id, [first.id], by="operator")

    by_key = {alias.from_dedup_key: alias for alias in session.scalars(select(ProjectAlias)).all()}
    carried = by_key[_crawl_key("Oracle")]
    assert carried.to_project_id == final.id, "the chain must still be flat"
    assert carried.decided_by == "model (0.87)", "the model judged this key, not the operator"
    assert by_key[_crawl_key("Crusoe")].decided_by == "operator"


def test_re_recording_a_folded_key_takes_the_new_decision(session):
    """The other retarget, and it *is* a fresh judgement.

    A key folded once, re-created by a later crawl, and folded somewhere else is
    somebody deciding about that identity a second time.
    """
    from tracker.models import ProjectAlias

    first = _project(session, "Stargate A", "Crusoe")
    dupe = _project(session, "Stargate B", "Oracle")
    dupe.dedup_key = _crawl_key("Oracle")
    session.flush()
    merge_projects(session, first.id, [dupe.id], by="model (0.87)")

    again = _project(session, "Stargate B again", "Oracle")
    again.dedup_key = _crawl_key("Oracle")
    other = _project(session, "Stargate C", "Vantage")
    session.flush()
    merge_projects(session, other.id, [again.id], by="operator")

    alias = session.scalar(
        select(ProjectAlias).where(ProjectAlias.from_dedup_key == _crawl_key("Oracle"))
    )
    assert alias.to_project_id == other.id
    assert alias.decided_by == "operator"


def test_the_merge_command_still_records_a_person(session):
    """`tracker merge` is a person typing two ids, so the default must stay `operator`."""
    from tracker.models import ProjectAlias

    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    dupe.dedup_key = _crawl_key("Oracle")
    session.flush()

    merge_projects(session, keep.id, [dupe.id])

    alias = session.scalar(select(ProjectAlias))
    assert alias.decided_by == "operator"


def test_alias_chains_are_flattened_when_the_survivor_is_merged(session):
    from tracker.models import ProjectAlias

    first = _project(session, "Stargate A", "Crusoe")
    folded = _project(session, "Stargate B", "Oracle")
    final = _project(session, "Stargate C", "Vantage")
    first.dedup_key = _crawl_key("Crusoe")
    folded.dedup_key = _crawl_key("Oracle")
    session.flush()

    merge_projects(session, first.id, [folded.id])  # oracle -> first
    merge_projects(session, final.id, [first.id])  # crusoe -> final, oracle repointed

    targets = {
        alias.from_dedup_key: alias.to_project_id
        for alias in session.scalars(select(ProjectAlias)).all()
    }
    assert targets[_crawl_key("Oracle")] == final.id, "the chain must be flat, not a walk"
    assert targets[_crawl_key("Crusoe")] == final.id


def test_force_new_ignores_the_alias(session):
    """The operator's escape hatch: two genuinely separate campuses, one key."""
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    dupe.dedup_key = _crawl_key("Oracle")
    session.flush()
    merge_projects(session, keep.id, [dupe.id])

    arrived = _arrives(session, "Oracle", "https://oracle.test/second-campus", force_new=True)
    assert arrived.action == "insert"
    assert arrived.project_id != keep.id


def test_deleting_the_survivor_clears_its_aliases(session):
    from tracker.models import ProjectAlias

    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    dupe.dedup_key = _crawl_key("Oracle")
    session.flush()
    merge_projects(session, keep.id, [dupe.id])

    session.delete(session.get(Project, keep.id))
    session.flush()

    assert session.scalars(select(ProjectAlias)).all() == []


def test_the_folded_rows_decisions_are_carried_to_the_survivor(session):
    """Sources, milestones, obstacles and the identity all move. The record of what
    somebody *decided* about the campus used to be the one thing left behind.

    It matters beyond sentiment: `audit.settled_codes` reads that prose to know
    which questions have been answered, so dropping it silently re-opens every one
    of them — and `logic.record_decision` writes it unprefixed precisely so no
    later ingest can erase it.
    """
    from tracker import audit

    keep = _project(session, "Hyperion", "Meta")
    dupe = _project(session, "Hyperion Data Center", "Meta Platforms")
    audit.record(dupe, "campus_exceeds_worlds_largest", "left as it stands", by="operator")
    session.flush()

    merge_projects(session, keep.id, [dupe.id])

    assert "campus_exceeds_worlds_largest" in audit.settled_codes(keep)
    assert "carried from a merged row" in keep.notes, "an inherited decision says so"


def test_generated_notes_are_not_carried(session):
    """Only prose. `[tracker]` lines are a function of the current claims and
    `[source:…]` lines belong to one ingest record — copying either onto the
    survivor would assert something about the wrong row's citations."""
    keep = _project(session, "Hyperion", "Meta")
    dupe = _project(session, "Hyperion Data Center", "Meta Platforms")
    dupe.notes = "[tracker] blocks total 14462 MW\n[source][abc123] extracted summary: x"
    session.flush()

    merge_projects(session, keep.id, [dupe.id])

    assert "14462" not in (keep.notes or "")
    assert "extracted summary" not in (keep.notes or "")


# --- a citation both rows hold ---------------------------------------------------
#
# The folded row's copy of a shared URL used to be deleted outright on the grounds
# that "its claims are already represented". On a copy of production, in 9 of the 25
# shared URLs across suspected pairs that copy held claims the kept copy did not —
# 13 fields that a merge would have dropped without a trace.


def test_a_shared_citation_keeps_what_only_the_folded_rows_copy_said(session):
    keep = _project(session, "Stargate Abilene", "Crusoe", mw_planned=1000)
    dupe = _project(session, "Stargate", "Oracle", investment_usd=15_000_000_000)
    kept = _source(
        session, keep, "https://shared.test/", claims='{"mw_planned": 1000}', fields="mw_planned"
    )
    kept.quotes = json.dumps({"mw_planned": "a 1,000 MW campus"})
    folded = _source(
        session,
        dupe,
        "https://shared.test/",
        claims='{"investment_usd": 15000000000, "mw_planned": 1000}',
        fields="mw_planned,investment_usd",
    )
    folded.quotes = json.dumps(
        {"mw_planned": "a 1,000 MW campus", "investment_usd": "a $15 billion build"}
    )
    session.flush()

    merge_projects(session, keep.id, [dupe.id])

    survivor = session.get(Project, keep.id)
    (citation,) = survivor.sources
    assert json.loads(citation.claims) == {"investment_usd": 15_000_000_000, "mw_planned": 1000}
    assert set(json.loads(citation.quotes)) == {"investment_usd", "mw_planned"}
    assert set(citation.fields.split(",")) == {"mw_planned", "investment_usd"}
    assert survivor.investment_usd == 15_000_000_000, "the recompute lost the figure"


def test_where_both_copies_disagree_the_survivors_stands_and_the_rival_is_named(session):
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    _source(
        session, keep, "https://shared.test/", claims='{"mw_planned": 1000}', fields="mw_planned"
    )
    _source(
        session, dupe, "https://shared.test/", claims='{"mw_planned": 1200}', fields="mw_planned"
    )

    merge_projects(session, keep.id, [dupe.id])

    survivor = session.get(Project, keep.id)
    assert json.loads(survivor.sources[0].claims) == {"mw_planned": 1000}
    assert "1200" in (survivor.notes or ""), "the folded copy's figure vanished without a word"


def _agent_found(session, project, claims: str) -> Source:
    """The search agent's citation of the shared article, as it was written until 12-23."""
    source = _source(session, project, "https://shared.test/", claims, fields="investment_usd")
    source.extractor = "gapfill-agent-v1"
    session.flush()
    return source


def test_a_figure_only_the_search_agent_found_does_not_become_the_value_in_a_merge(session):
    """It may not set investment, a rule kept by who wrote the citation. Folded into the
    kept row's copy of the article, its figure left that behind and became the campus's."""
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    _source(
        session, keep, "https://shared.test/", claims='{"mw_planned": 1000}', fields="mw_planned"
    )
    _agent_found(session, dupe, '{"investment_usd": 25000000000}')

    merge_projects(session, keep.id, [dupe.id])

    survivor = session.get(Project, keep.id)
    (citation,) = survivor.sources
    assert (survivor.mw_planned, survivor.investment_usd) == (1000, None)
    assert json.loads(citation.claims)["investment_usd"] == 25_000_000_000, "kept as evidence"
    assert json.loads(citation.unconfirmed_reasons) == {"investment_usd": "agent_only"}


def test_a_quoted_figure_survives_landing_on_the_search_agents_citation(session):
    """The other way round: the kept row's copy is the agent's, and the article reader's
    copy brings a figure it may set. Under the agent's name it would be withheld too."""
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle", investment_usd=15_000_000_000)
    _agent_found(session, keep, '{"investment_usd": 25000000000}')
    read = _source(
        session,
        dupe,
        "https://shared.test/",
        claims='{"investment_usd": 15000000000}',
        fields="investment_usd",
    )
    read.extractor = "crawl:extract-v1@f49e83e1:reader:httpx"
    session.flush()

    merge_projects(session, keep.id, [dupe.id])

    survivor = session.get(Project, keep.id)
    assert survivor.investment_usd == 15_000_000_000
    assert survivor.sources[0].extractor == read.extractor


@pytest.mark.parametrize("why", ["superseded", "misread", "purchase_price", "out_of_scale"])
@pytest.mark.parametrize("agents_copy_is_kept", [True, False])
@pytest.mark.parametrize("filed", [True, False])
def test_an_answered_figure_does_not_come_back_as_a_find_in_a_merge(
    session, why, agents_copy_is_kept, filed
):
    """One row holds the agent's copy of the article, the other the article reader's, its
    figure ruled out or refused. With the agent's copy on the kept row the ruling was lost,
    and the console offered the figure to a person to confirm."""
    from tracker import attempts
    from tracker.conflicts import DATED_FROM, note_ruling, ruling_of
    from tracker.upsert import DECIDED_REASONS, agent_finds
    from tracker.webui.dataset import _nulls

    rows = [
        _project(session, "Stargate Abilene", "Crusoe"),
        _project(session, "Stargate", "Oracle"),
    ]
    agents, readers = rows if agents_copy_is_kept else rows[::-1]
    found = _agent_found(session, agents, '{"investment_usd": 64000000}')
    if filed:  # as the agent files it since 12-23
        found.fields, found.unconfirmed_fields = None, "investment_usd"
        found.unconfirmed_reasons = '{"investment_usd": "agent_only"}'
    read = _source(session, readers, "https://shared.test/", '{"investment_usd": 64000000}')
    read.extractor = "crawl:extract-v1@f49e83e1:reader:httpx"
    read.quotes = json.dumps({"investment_usd": "paid $64 million for the land"})
    read.unconfirmed_fields = "investment_usd"
    read.unconfirmed_reasons = json.dumps({"investment_usd": why})
    ruled = why in DECIDED_REASONS
    if ruled:
        read.fields = "investment_usd"
        note_ruling(read, "investment_usd", by="operator")
    made = ruling_of(read, "investment_usd")
    for row in rows:
        for _ in range(2):
            attempts.record(row, ["investment_usd"])
    session.commit()

    merge_projects(session, rows[0].id, [rows[1].id])

    survivor = session.get(Project, rows[0].id)
    (citation,) = survivor.sources
    assert json.loads(citation.unconfirmed_reasons) == {"investment_usd": why}
    assert citation.extractor == read.extractor and survivor.investment_usd is None
    assert agent_finds(survivor, "investment_usd") == []
    assert _nulls(survivor)["investment_usd"]["status"] == "not_stated"
    # With when it was made and by whom: undated, a later report than the real day of the
    # ruling could not be told from an earlier one.
    assert ruling_of(citation, "investment_usd") == made
    assert not ruled or made.on > DATED_FROM


def test_a_lifted_ruling_does_not_make_the_agents_figure_the_campuses(session):
    """A ruled-out claim keeps its place among the quoted ones, and lifted it is live again.
    Not one the agent alone vouches for, on a citation that no longer says who wrote it."""
    from tracker.conflicts import lift_ruling
    from tracker.upsert import agent_finds, recompute_from_sources

    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    read = _source(session, keep, "https://shared.test/", '{"mw_planned": 1000}')
    read.fields, read.extractor = "mw_planned", "crawl:extract-v1@f49e83e1:reader:httpx"
    found = _agent_found(session, dupe, '{"investment_usd": 25000000000}')
    found.unconfirmed_fields = "investment_usd"
    found.unconfirmed_reasons = '{"investment_usd": "superseded"}'
    session.flush()
    merge_projects(session, keep.id, [dupe.id])
    (citation,) = session.get(Project, keep.id).sources
    assert citation.extractor == read.extractor

    assert lift_ruling(citation, "investment_usd")
    recompute_from_sources(session, keep)
    assert (keep.mw_planned, keep.investment_usd) == (1000, None)
    assert agent_finds(keep, "investment_usd") == []


@pytest.mark.parametrize(
    ("value", "refused", "theirs_too"),
    [
        (25_000_000_000, None, True),
        (25_000_000_000, "misread", True),
        (25_000_000_000, "no_quote", False),
        (10_000_000_000, None, False),
    ],
)
def test_a_ruled_out_find_the_article_reader_quotes_too_is_not_the_agents_alone(
    session, value, refused, theirs_too
):
    """The kept row's copy is the agent's, ruled out; the other is the article reader's. The
    ruling is about the figure, so it stands. Lifted, the figure counts if the reader quoted
    it too, and not if the reader had no sentence for it or quoted another."""
    from tracker.conflicts import lift_ruling, note_ruling, ruling_of
    from tracker.upsert import recompute_from_sources

    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    found = _agent_found(session, keep, '{"investment_usd": 25000000000}')
    found.unconfirmed_fields = "investment_usd"
    found.unconfirmed_reasons = '{"investment_usd": "superseded"}'
    note_ruling(found, "investment_usd", by="operator")
    made = ruling_of(found, "investment_usd")
    read = _source(session, dupe, "https://shared.test/", json.dumps({"investment_usd": value}))
    read.extractor = "crawl:extract-v1@f49e83e1:reader:httpx"
    read.fields = None if refused == "no_quote" else "investment_usd"
    read.quotes = json.dumps({"investment_usd": "the reader's own sentence"})
    if refused:
        read.unconfirmed_fields = "investment_usd"
        read.unconfirmed_reasons = json.dumps({"investment_usd": refused})
    session.flush()

    merge_projects(session, keep.id, [dupe.id])
    (citation,) = session.get(Project, keep.id).sources
    assert ruling_of(citation, "investment_usd") == made and keep.investment_usd is None
    assert ("the reader's own" in (citation.quotes or "")) is theirs_too
    assert ("agent_only" in (citation.claim_meta or "")) is not theirs_too

    assert lift_ruling(citation, "investment_usd")
    recompute_from_sources(session, keep)
    assert keep.investment_usd == (25_000_000_000 if theirs_too else None)


@pytest.mark.parametrize("agents_copy_is_kept", [True, False])
@pytest.mark.parametrize(
    ("why", "stands"), [("purchase_price", "agent_only"), ("misread", "misread")]
)
def test_only_a_ruling_costs_the_agents_find_of_another_figure(
    session, agents_copy_is_kept, why, stands
):
    """What was paid for the land is no answer to what the campus costs, so the find is the
    evidence worth keeping. A ruling guards the next reading of the page and is never lost."""
    rows = [
        _project(session, "Stargate Abilene", "Crusoe"),
        _project(session, "Stargate", "Oracle"),
    ]
    agents, readers = rows if agents_copy_is_kept else rows[::-1]
    _agent_found(session, agents, '{"investment_usd": 2500000000}')
    read = _source(session, readers, "https://shared.test/", '{"investment_usd": 30000000}')
    read.unconfirmed_fields = "investment_usd"
    read.unconfirmed_reasons = json.dumps({"investment_usd": why})
    session.flush()

    merge_projects(session, rows[0].id, [rows[1].id])

    survivor = session.get(Project, rows[0].id)
    (citation,) = survivor.sources
    assert json.loads(citation.unconfirmed_reasons) == {"investment_usd": stands}
    held = 2500000000 if stands == "agent_only" else 30000000
    assert json.loads(citation.claims) == {"investment_usd": held}
    assert survivor.investment_usd is None


def test_between_two_unquoted_readings_of_the_article_readers_the_first_stands(session):
    """Only a find of the search agent's is weighed against what it meets. The article
    reader's own two readings keep the rule they had: the kept row's stands."""
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    for row, why in ((keep, "no_quote"), (dupe, "purchase_price")):
        read = _source(session, row, "https://shared.test/", '{"investment_usd": 64000000}')
        read.unconfirmed_fields = "investment_usd"
        read.unconfirmed_reasons = json.dumps({"investment_usd": why})
    session.flush()

    merge_projects(session, keep.id, [dupe.id])
    (citation,) = session.get(Project, keep.id).sources
    assert json.loads(citation.unconfirmed_reasons) == {"investment_usd": "no_quote"}


def test_two_spellings_of_one_url_are_one_shared_citation(session):
    """Otherwise the survivor cites the article twice, as 19 rows already did."""
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    _source(
        session, keep, "https://news.test/story", claims='{"mw_planned": 1000}', fields="mw_planned"
    )
    _source(
        session,
        dupe,
        "http://www.news.test/story/",
        claims='{"phase": "construction"}',
        fields="phase",
    )

    result = merge_projects(session, keep.id, [dupe.id])

    assert result.sources_discarded == 1
    (citation,) = session.get(Project, keep.id).sources
    assert json.loads(citation.claims) == {"mw_planned": 1000, "phase": "construction"}


def _groundbreaking(project, **evidence) -> Event:
    return Event(
        project_id=project.id,
        event_date=dt.date(2026, 3, 1),
        event_type="groundbreaking",
        description="broke ground",
        **evidence,
    )


QUOTED = "Crews broke ground on the Abilene site on March 1."


def test_a_quoted_milestone_is_not_traded_for_an_unquoted_one(session):
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    session.add(_groundbreaking(keep, unconfirmed="no_quote"))
    session.add(_groundbreaking(dupe, quote=QUOTED))
    session.flush()

    merge_projects(session, keep.id, [dupe.id])

    (event,) = session.scalars(select(Event)).all()
    assert event.project_id == keep.id
    assert event.quote == QUOTED
    assert event.unconfirmed is None


def test_a_quoted_milestone_on_the_survivor_is_kept(session):
    """The control: the survivor's own verified sentence is not replaced by a
    folded copy that has none."""
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    session.add(_groundbreaking(keep, quote=QUOTED))
    session.add(_groundbreaking(dupe, unconfirmed="no_quote"))
    session.flush()

    merge_projects(session, keep.id, [dupe.id])

    (event,) = session.scalars(select(Event)).all()
    assert event.quote == QUOTED
    assert event.unconfirmed is None


def test_a_quoted_obstacle_is_not_traded_for_an_unquoted_one(session):
    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    session.add(
        Risk(
            project_id=keep.id,
            category="water",
            severity="watch",
            summary="a",
            unconfirmed="no_quote",
        )
    )
    quote = "Residents objected to the water draw."
    session.add(
        Risk(
            project_id=dupe.id,
            category="water",
            severity="material",
            summary="b",
            quote=quote,
        )
    )
    session.flush()

    merge_projects(session, keep.id, [dupe.id])

    (risk,) = session.scalars(select(Risk)).all()
    assert risk.quote == quote
    assert risk.unconfirmed is None


def test_rulings_on_how_tranches_nest_move_to_the_survivor(session):
    """A model's or a person's ruling is a decision about the campus, not the row."""
    from tracker.models import BlockNesting

    keep = _project(session, "Stargate Abilene", "Crusoe")
    dupe = _project(session, "Stargate", "Oracle")
    _source(session, keep, "https://a.test/1")
    _source(session, dupe, "https://b.test/2")
    session.add_all(
        [
            BlockNesting(project_id=keep.id, block_key="campus", relation="separate"),
            BlockNesting(project_id=dupe.id, block_key="campus", relation="elsewhere"),
            BlockNesting(
                project_id=dupe.id,
                block_key="building-1",
                relation="part_of",
                target_key="campus",
                decided_by="model",
                confidence=0.8,
            ),
        ]
    )
    session.flush()
    _ = dupe.nesting  # loaded, so the delete-orphan cascade could reach it

    merge_projects(session, keep.id, [dupe.id])

    rows = session.scalars(select(BlockNesting).order_by(BlockNesting.block_key)).all()
    assert [(r.project_id, r.block_key, r.relation) for r in rows] == [
        (keep.id, "building-1", "part_of"),
        (keep.id, "campus", "separate"),
    ]
