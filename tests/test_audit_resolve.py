"""Settling an implausible figure, and how far down the ladder it has to go.

`tracker audit` was only ever half a tool: it reported the same 11,250 MW
colocation expansion on every run since it was written, because the only repair it
could offer was a sentence telling somebody to go and read an article.

The ladder is five rungs and each one runs only because the one above declined —
arithmetic, the operator, a model on the row, a web search, the model again. These
tests pin the *order*, because the order is the cost control: rungs one and two are
free, and a run that skipped to rung three would quietly spend a call on every
finding a label already answers.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from tracker import audit
from tracker import blocks as blocks_mod
from tracker.models import Project, Source


def _project(session, **kwargs) -> Project:
    defaults = {
        "name": "Campus",
        "company": "Someone",
        "state": "CO",
        "city": "Englewood",
        "dedup_key": f"k{kwargs.get('name', 'x')}",
        "phase": "construction",
        "confidence": 2,
    }
    defaults.update(kwargs)
    project = Project(**defaults)
    session.add(project)
    session.flush()
    return project


def _block(session, project, label, mw, status="planned"):
    from tracker.blocks import block_key
    from tracker.models import CapacityBlock

    key = block_key(label)
    session.add(
        CapacityBlock(
            project_id=project.id,
            label=label,
            block_key=key.value,
            generic=key.generic,
            mw=mw,
            status=status,
        )
    )
    session.flush()


def _out_of_scale(session, *, label: str, mw: float, campus: float = 18.0):
    """A project whose tranche is larger than the whole site, and its finding."""
    project = _project(session, name=f"Site {label}", mw_planned=campus)
    _block(session, project, label, mw)
    session.refresh(project)
    findings = [f for f in audit.check_project(project) if f.code == "block_out_of_scale"]
    assert findings, "fixture must produce the finding under test"
    return project, findings[0]


class _Model:
    """A reasoning model that answers with whatever it was constructed holding."""

    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def complete(self, *, system, user, max_tokens=None):
        self.prompts.append(user)
        reply = self.replies.pop(0) if self.replies else '{"key": "s", "confidence": 0}'

        class R:
            text = reply
            model = "test-model"

        return R()


# --- rung 1: the answers that are arithmetic ---------------------------------


def test_a_tranche_whose_label_states_its_own_capacity_is_settled_for_free(session):
    """The one shape where the right figure is written down beside the wrong one.

    "2.4 MW Lease" carrying 2400 on a 15 MW campus is 2.4 MW recorded in
    kilowatts. Nothing is being judged — the label says the number — so this rung
    costs nothing and needs no model.
    """
    project, finding = _out_of_scale(session, label="2.4 MW Lease", mw=2400.0, campus=15.0)
    got = audit.resolve_one(session, project, finding)

    assert got.stage == "arithmetic"
    assert got.acted
    # The figure stays visible and stops being counted. Asserting the label's 2.4 MW
    # *into* the row is what this used to do, and it could not survive a recompute:
    # the claim still said 2400, so the next `blocks.rebuild` restored it.
    assert project.blocks[0].mw == pytest.approx(2400.0)
    assert not blocks_mod.mw_is_confirmed(project.blocks[0])
    assert "thousand times" in got.reason


def test_a_tranche_the_label_does_not_explain_is_left_to_the_ladder(session):
    """No arithmetic without a stated figure to check the stored one against."""
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    assert audit.free_answer(project, finding) is None


# --- rung 2: the person at the keyboard --------------------------------------


def test_the_operator_is_asked_before_any_model_is(session):
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    model = _Model()
    got = audit.resolve_one(session, project, finding, extractor=model, ask=lambda *_: "u")

    assert got.stage == "operator"
    assert not blocks_mod.mw_is_confirmed(project.blocks[0])
    assert model.prompts == [], "the model must not be asked what a person answered"


def test_a_shrug_at_the_keyboard_hands_the_question_down(session):
    """Not knowing is the commonest honest answer and must cost one keystroke."""
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    model = _Model('{"key": "u", "confidence": 0.8, "reason": "no quote anywhere"}')
    got = audit.resolve_one(session, project, finding, extractor=model, ask=lambda *_: None)

    assert got.stage == "model"
    assert model.prompts, "the model was asked"


def test_a_skip_at_the_keyboard_stops_there(session):
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    model = _Model()
    got = audit.resolve_one(session, project, finding, extractor=model, ask=lambda *_: "s")

    assert not got.acted
    assert model.prompts == []


# --- rung 3: a model, and the things it may not do ---------------------------


def test_a_model_below_the_confidence_floor_changes_nothing(session):
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    model = _Model('{"key": "u", "confidence": 0.4, "reason": "probably"}')
    got = audit.resolve_one(session, project, finding, extractor=model)

    assert not got.acted
    assert "0.40" in got.note
    assert project.blocks[0].mw == 2250.0


def test_an_option_that_was_not_offered_is_refused(session):
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    model = _Model('{"key": "z", "confidence": 0.99, "reason": "trust me"}')
    got = audit.resolve_one(session, project, finding, extractor=model)

    assert not got.acted and "not offered" in got.note


def test_an_answer_with_no_reason_is_unusable(session):
    """The reason is stored on the project and read by people later."""
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    model = _Model('{"key": "u", "confidence": 0.9}')
    got = audit.resolve_one(session, project, finding, extractor=model)

    assert not got.acted and "no reason" in got.note


# --- rungs 4 and 5: going and looking ----------------------------------------


def test_needing_more_evidence_sends_the_question_to_the_web(session, monkeypatch):
    """ "The row does not contain the answer" is a useful reply, not a failure.

    It is the whole reason this is a ladder rather than one call — the alternative
    is forcing a guess out of a row that has nothing in it.
    """
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    searched = audit.Searched(
        queries=["q"],
        urls=["https://example.test/a"],
        passages=["FROM https://example.test/a\nThe Phase 1 expansion adds 2.25 MW."],
    )
    monkeypatch.setattr(audit, "find_online", lambda *a, **k: searched)

    model = _Model(
        '{"key": "m", "confidence": 0.2, "reason": "nothing here states it"}',
        '{"key": "u", "confidence": 0.9, "reason": "the article says 2.25 MW"}',
    )
    got = audit.resolve_one(session, project, finding, extractor=model)

    assert got.stage == "model-after-search"
    assert not blocks_mod.mw_is_confirmed(project.blocks[0]), "the figure stops counting"
    assert "2.25 MW" in model.prompts[1], "what the search found reaches the second call"


def test_a_search_that_finds_nothing_leaves_the_row_alone(session, monkeypatch):
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    monkeypatch.setattr(
        audit, "find_online", lambda *a, **k: audit.Searched(error="no usable search results")
    )
    model = _Model('{"key": "m", "confidence": 0.2, "reason": "not in the row"}')
    got = audit.resolve_one(session, project, finding, extractor=model)

    assert not got.acted
    assert "no usable search results" in got.note
    assert project.blocks[0].mw == 2250.0


def test_searching_is_skipped_when_it_is_turned_off(session, monkeypatch):
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    monkeypatch.setattr(audit, "find_online", lambda *a, **k: pytest.fail("must not search"))
    model = _Model('{"key": "m", "confidence": 0.2, "reason": "not in the row"}')

    assert not audit.resolve_one(
        session, project, finding, extractor=model, allow_search=False
    ).acted


# --- what the record says afterwards -----------------------------------------


def test_every_edit_names_who_made_it(session):
    """A row edited by a model and one edited by a person who read the sources are
    different things, and six months later the note is the only place that
    difference survives."""
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    model = _Model('{"key": "u", "confidence": 0.9, "reason": "nothing cites it"}')
    audit.resolve_one(session, project, finding, extractor=model)

    assert "model (0.90) resolved `block_out_of_scale`" in project.notes
    assert "operator resolved" not in project.notes


def test_a_settled_finding_is_remembered_across_runs(session):
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    audit.resolve_one(session, project, finding, ask=lambda *_: "d")
    assert "block_out_of_scale" in audit.settled_codes(project)


def test_a_reverted_repair_re_opens_the_question(session):
    """The defect that hid the worst row in the database behind its own repair.

    Every action here writes a project scalar or a block row, and both are caches
    that `recompute_from_sources` and `recompute_blocks` re-derive from the claim
    set. So an answered question can come undone — and answering by code alone then
    muzzles the detector on exactly the row where it was most recently right.

    Observed on Hyperion (#10): a model cleared `mw_planned` 13,620 as uncited,
    `blocks.reconcile` raised it back from the tranche sum, and
    `campus_exceeds_worlds_largest` was skipped from then on.
    """
    project = _project(session, name="Reverted", mw_planned=13620.0)
    finding = next(
        f for f in audit.check_project(project) if f.code == "campus_exceeds_worlds_largest"
    )
    audit.resolve_one(session, project, finding, ask=lambda *_: "c")

    assert project.mw_planned is None, "the action clears the figure"
    assert "campus_exceeds_worlds_largest" in audit.settled_codes(project)

    # Whatever put it back — a rollup, a recompute, a hand edit — the question is
    # open again, because the row no longer holds the value the decision recorded.
    project.mw_planned = 14462.0
    settled = audit.settled_codes(project)
    assert "campus_exceeds_worlds_largest" not in settled
    open_now = [f.code for f in audit.check_project(project) if f.code not in settled]
    assert "campus_exceeds_worlds_largest" in open_now


def _cited(session, name, campus, **claims_by_url):
    """A project whose figures come from real citations, written by the real path.

    The other fixtures here hand-build block rows, which is enough to make a finding
    fire. Durability is a different question — it is about what the *claims* say — so
    these tests need sources the merge engine will re-derive from.
    """
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.upsert import upsert_record

    sources = [
        SourceRecord(
            url=url,
            source_type="trade_press",
            excerpt="excerpt",
            claims=dict(claims),
            quotes={k: f"the campus draws {v}" for k, v in claims.items()},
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
    project = session.get(Project, result.project_id)
    assert project.mw_planned == campus, "fixture must merge to the figure under test"
    return project


def test_choosing_the_low_figure_survives_a_recompute(session):
    """**The test this whole change turns on.**

    Every action used to assign a project scalar, and a scalar is a cache: the next
    ingest, merge or `backfill derive` re-derived it from the claims and the repair
    was silently undone. Ruling the claim out is what makes the answer hold — and the
    only way to prove that is to run the recompute that used to revert it.
    """
    from tracker.upsert import recompute_from_sources

    project = _cited(
        session,
        "Portland 3",
        144_000.0,
        **{
            "https://a.test/low": {"mw_planned": 144.0},
            "https://b.test/high": {"mw_planned": 144_000.0},
        },
    )
    finding = next(f for f in audit.check_project(project) if f.code == "same_figure_two_units")
    audit.resolve_one(session, project, finding, ask=lambda *_: "l")
    assert project.mw_planned == 144.0

    recompute_from_sources(session, project)
    assert project.mw_planned == 144.0, "the repair must survive the thing that used to undo it"

    loser = next(s for s in project.sources if "high" in s.url)
    assert json.loads(loser.unconfirmed_reasons)["mw_planned"] == "superseded"
    # The claim is untouched: the article still said what it said.
    assert json.loads(loser.claims)["mw_planned"] == 144_000.0


def test_a_capacity_no_claim_supports_stays_empty(session):
    """Clearing has to mean empty, and used to mean "back in a moment".

    `resolve`'s 待确认 rule is conditional on a confirmed rival existing, so
    superseding the only claim left the figure winning as a last resort. Every
    clear-the-capacity answer was a no-op on a single-source row.
    """
    from tracker.upsert import recompute_from_sources

    project = _cited(
        session, "Englewood", 11_250.0, **{"https://a.test/only": {"mw_planned": 11_250.0}}
    )
    finding = next(
        f for f in audit.check_project(project) if f.code == "campus_exceeds_worlds_largest"
    )
    audit.resolve_one(session, project, finding, ask=lambda *_: "c")
    assert project.mw_planned is None

    recompute_from_sources(session, project)
    assert project.mw_planned is None


def test_a_kilowatt_campus_figure_is_ruled_out_rather_than_divided(session):
    """The decided trade, written where somebody will look for it.

    Dividing by 1000 was epistemically sound and durably impossible: the claim still
    said 36,000, so the corrected 36 had nowhere to live and every recompute restored
    the misread. Nothing states the corrected figure, and inventing a citation for it
    is the one thing the evidence model refuses — so the claim is ruled out, the field
    empties, and the row becomes a work item a re-read answers.
    """
    project = _cited(
        session, "Hillsboro", 36_000.0, **{"https://a.test/kw": {"mw_planned": 36_000.0}}
    )
    finding = next(
        f for f in audit.check_project(project) if f.code == "campus_exceeds_worlds_largest"
    )
    got = audit.resolve_one(session, project, finding, ask=lambda *_: "k")

    assert project.mw_planned is None
    assert "-> empty" in got.changed
    assert "backfill blocks" in got.changed, "the message has to name the real repair"
    assert json.loads(project.sources[0].claims)["mw_planned"] == 36_000.0


def test_a_repair_survives_a_re_read_of_the_same_article(session):
    """`DECIDED_REASONS` carries the mark, and this pins that audit's write is that kind.

    A re-crawl overwrites a source's claims wholesale. If the decision did not
    survive it, every repair would last exactly until the next crawl of that URL.
    """
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.upsert import upsert_record

    project = _cited(
        session,
        "Recrawled",
        144_000.0,
        **{
            "https://a.test/low": {"mw_planned": 144.0},
            "https://b.test/high": {"mw_planned": 144_000.0},
        },
    )
    finding = next(f for f in audit.check_project(project) if f.code == "same_figure_two_units")
    audit.resolve_one(session, project, finding, ask=lambda *_: "l")
    session.commit()

    upsert_record(
        session,
        IngestRecord(
            project={
                "company": "Someone",
                "name": "Recrawled",
                "city": "Englewood",
                "state": "CO",
            },
            sources=[
                SourceRecord(
                    url="https://b.test/high",
                    source_type="trade_press",
                    excerpt="excerpt",
                    claims={"mw_planned": 144_000.0},
                    quotes={"mw_planned": "the campus draws 144000"},
                    fetched_at=dt.datetime(2026, 2, 1),
                )
            ],
        ),
    )
    session.commit()
    assert project.mw_planned == 144.0, "a re-crawl must not undo the decision"


def test_an_early_capex_figure_gives_way_to_the_later_one(session):
    """`investment_below_build_cost` offered nothing while its remedy named the fix.

    Hyperion's shape: the superseded $10B wins on *crawl order*, because both sources
    are equally weighted and the tiebreak is when we happened to visit.
    """
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.upsert import upsert_record

    def _s(url, money, when):
        return SourceRecord(
            url=url,
            source_type="company_filing",
            excerpt="excerpt",
            claims={"mw_planned": 5_000.0, "investment_usd": money},
            quotes={"mw_planned": "5000 MW", "investment_usd": f"${money}"},
            fetched_at=when,
        )

    result = upsert_record(
        session,
        IngestRecord(
            project={"company": "Meta", "name": "Outgrown", "city": "Richland", "state": "LA"},
            sources=[
                _s("https://a.test/new", 50_000_000_000, dt.datetime(2026, 1, 1)),
                _s("https://b.test/old", 10_000_000_000, dt.datetime(2026, 1, 2)),
            ],
        ),
    )
    session.commit()
    project = session.get(Project, result.project_id)
    assert project.investment_usd == 10_000_000_000, "the stale figure wins on crawl order"

    finding = next(
        f for f in audit.check_project(project) if f.code == "investment_below_build_cost"
    )
    audit.resolve_one(session, project, finding, ask=lambda *_: "o")

    assert project.investment_usd == 50_000_000_000
    assert not [f for f in audit.check_project(project) if f.code == "investment_below_build_cost"]


def test_two_findings_on_one_project_do_not_crash_on_an_empty_field(session):
    """Four `TypeError`s lived here: `{was:g}` on a column already emptied.

    `cli` builds the whole pending list before applying anything, so the second
    finding on a row reached its formatter with a None in hand.
    """
    project = _cited(
        session,
        "Doubly wrong",
        11_250.0,
        **{"https://a.test/only": {"mw_planned": 11_250.0, "investment_usd": 2_000_000_000}},
    )
    pending = [
        f
        for f in audit.check_project(project)
        if f.code in {"usd_per_mw_out_of_band", "campus_exceeds_worlds_largest"}
    ]
    assert len(pending) == 2, "fixture must produce both findings"

    audit.apply_action(session, project, pending[0], "c")
    second = audit.apply_action(session, project, pending[1], "c")
    assert "empty -> empty" in second


def test_an_out_of_scale_tranche_stops_counting_and_stays_that_way(session):
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    audit.resolve_one(session, project, finding, ask=lambda *_: "u")

    block = project.blocks[0]
    assert block.mw == pytest.approx(2250.0), "the figure stays visible"
    assert not blocks_mod.mw_is_confirmed(block)
    assert blocks_mod.rollup(list(project.blocks)).mw_planned is None


def test_a_tranche_a_re_crawl_re_confirms_re_opens_the_question(session):
    """`source.blocks` has no `DECIDED_REASONS` carry, so this mark really can go.

    Left unchecked the code stayed settled forever, because a block decision names no
    Project column and `_EDIT` therefore never matched it — the same muzzling
    `settled_codes` exists to prevent, in the one place it still happened.
    """
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    audit.resolve_one(session, project, finding, ask=lambda *_: "u")
    assert "block_out_of_scale" in audit.settled_codes(project)

    project.blocks[0].unconfirmed_fields = None
    session.flush()
    assert "block_out_of_scale" not in audit.settled_codes(project)


def test_a_dismissal_survives_its_figure_moving_a_little(session):
    """A dismissal is a judgement, not an edit, so nothing can revert it.

    The counterpart to the test above, and the reason the check is not simply "does
    the finding still fire": an operator who has said the figure is right is
    entitled to stop being asked while the figure moves within `JUDGED_TOLERANCE`.
    """
    project = _project(session, name="Genuinely huge", mw_planned=9000.0)
    finding = next(
        f for f in audit.check_project(project) if f.code == "campus_exceeds_worlds_largest"
    )
    audit.resolve_one(session, project, finding, ask=lambda *_: "d")
    assert "campus_exceeds_worlds_largest" in audit.settled_codes(project)

    project.mw_planned = 9500.0
    assert "campus_exceeds_worlds_largest" in audit.settled_codes(project)


def test_a_dismissal_does_not_cover_a_different_figure(session):
    """Astra North (#404) was dismissed for $475M of land, and the check stayed silent
    when a $20M community fund replaced it. The judgement names its figures now."""
    project = _project(session, name="Genuinely huge", mw_planned=9000.0)
    finding = next(
        f for f in audit.check_project(project) if f.code == "campus_exceeds_worlds_largest"
    )
    audit.resolve_one(session, project, finding, ask=lambda *_: "d")
    assert "(judged on: 9000)" in project.notes

    project.mw_planned = 20000.0
    assert "campus_exceeds_worlds_largest" not in audit.settled_codes(project)


def test_a_dismissal_recorded_without_its_figures_is_asked_once_more(session):
    project = _project(session, name="Old answer", mw_planned=9000.0)
    audit.record(project, "campus_exceeds_worlds_largest", audit.DISMISSED, by="model")
    assert "campus_exceeds_worlds_largest" not in audit.settled_codes(project)

    finding = next(
        f for f in audit.check_project(project) if f.code == "campus_exceeds_worlds_largest"
    )
    audit.resolve_one(session, project, finding, ask=lambda *_: "d")
    assert "campus_exceeds_worlds_largest" in audit.settled_codes(project)


def test_a_code_carrying_a_digit_round_trips(session):
    """The regex used to be `[a-z_]+`, so such a code would never mark settled.

    No code contains a digit today, which is exactly why this was free to fix and
    would have been undetectable later — the failure is silent and only in the skip
    path.
    """
    project = _project(session, name="Digits")
    audit.record(project, "rule_42-b", "left as it stands", by="operator")
    assert "rule_42-b" in audit.settled_codes(project)


def test_dismissing_writes_nothing_but_the_decision(session):
    """Some projects genuinely are enormous. Saying so has to be an answer."""
    project = _project(session, name="Huge", mw_planned=9000.0)
    finding = next(
        f for f in audit.check_project(project) if f.code == "campus_exceeds_worlds_largest"
    )
    audit.resolve_one(session, project, finding, ask=lambda *_: "d")

    assert project.mw_planned == 9000.0
    assert "campus_exceeds_worlds_largest" in audit.settled_codes(project)


def test_with_no_model_and_no_keyboard_nothing_is_invented(session):
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    got = audit.resolve_one(session, project, finding)

    assert not got.acted
    assert "no model was configured" in got.note


# --- what the model is shown --------------------------------------------------


def test_the_evidence_block_shows_a_claim_with_no_quote_as_such(session):
    """The commonest thing that decides one of these is which figure is quoted."""
    project = _project(session, name="Englewood", mw_planned=11250.0)
    session.add(
        Source(
            project_id=project.id,
            url="https://example.test/a",
            source_type="trade_press",
            fetched_at=dt.datetime(2026, 1, 1),
            claims=json.dumps({"mw_planned": 11250.0}),
        )
    )
    session.flush()
    session.refresh(project)

    text = audit.evidence_block(project, audit.check_project(project)[0])
    assert "no quote" in text
    assert "11250" in text


def test_a_passage_is_kept_only_when_it_carries_a_figure_and_names_the_site(session):
    """Four fetched pages of industry prose would crowd out the sentence that matters."""
    project = _project(session, name="Englewood", company="Flexential", city="Englewood")
    article = (
        "The data center industry grew again this year.\n"
        "Flexential said the Englewood expansion will add 11.25 MW of capacity.\n"
        "Analysts expect more growth in the coming quarters and beyond.\n"
    )
    kept = audit.relevant_passage(article, project)

    assert "11.25 MW" in kept
    assert "Analysts expect" not in kept


# --- what a settlement changed ----------------------------------------------------


def test_an_edit_that_put_the_value_back_is_recognised_however_it_is_spelled():
    assert audit.left_as_it_was("mw_built 750 -> 750 (1 claim(s) superseded on citation(s) [1597])")
    assert audit.left_as_it_was("phase construction -> construction (1 claim(s) superseded)")
    assert audit.left_as_it_was("investment_usd 1,200,000,000 -> 1200000000 (kept)")
    assert not audit.left_as_it_was("investment_usd 4,000,000,000 -> empty (1 claim(s) superseded)")
    assert not audit.left_as_it_was("left as it stands — the figure was judged correct")


def test_the_summary_counts_a_settlement_by_what_it_did(monkeypatch):
    """A figure replaced, a figure judged right, and a citation struck while another
    states the same figure are three different outcomes. The third settles nothing —
    the finding stays open — and used to be counted as settled."""
    import io

    from rich.console import Console

    from tracker.cli import quality as cli_quality

    finding = audit.UnitFinding(1, "Campus", "investment_below_build_cost", "x", "y")
    resolutions = [
        audit.Resolution(finding, "model", "r", "investment_usd 4,000,000,000 -> empty (…)"),
        audit.Resolution(
            finding, "model", "d", "left as it stands — the figure was judged correct"
        ),
        audit.Resolution(finding, "model-after-search", "r", "investment_usd 1,000 -> 1,000 (…)"),
        audit.Resolution(finding),
    ]
    shown = io.StringIO()
    monkeypatch.setattr(cli_quality, "console", Console(file=shown, width=200))
    cli_quality._print_resolution_summary(resolutions, 0)

    text = shown.getvalue()
    assert "2 of 4 settled" in text
    assert "1 changed the row, 1 judged the figure right as it stands" in text
    assert "struck a citation and left the value as it was" in text
    assert "nobody could decide" in text


def test_a_ruling_that_changed_nothing_is_held_back_like_a_decline():
    """QTS Richmond 5 (#1193) was ruled six times on 2026-10-21, "mw_planned 1434 ->
    1434 (nothing left to rule against)" every round: the figure came from tranches,
    which no citation ruling reaches, so each ruling left the finding open and the
    next round paid for the same answer. It is remembered now, on the evidence shown."""
    _held_back_as = audit.held_back_as  # moved out of the CLI with the shared runner

    finding = audit.UnitFinding(1193, "Richmond 5", "giant_capacity_unconfirmed", "x", "y")
    stood = audit.Resolution(
        finding, "model", "r", "mw_planned 1434 -> 1434 (no claim; nothing left to rule against)"
    )
    assert _held_back_as(stood) == "ruling changed nothing"
    assert _held_back_as(audit.Resolution(finding, "model", declined=True)) == "declined"
    moved = audit.Resolution(finding, "model", "r", "mw_planned 1434 -> empty (…)")
    assert _held_back_as(moved) is None
    judged = audit.Resolution(
        finding, "model", "d", "left as it stands — the figure was judged correct"
    )
    assert _held_back_as(judged) is None


def test_a_failed_look_is_held_for_the_night_and_an_unusable_reply_is_one():
    """Deliberate change: a failed call or an unusable reply used to be held nowhere
    (or, for the reply, for a month as a decline). It is a failed look now, held for
    the night only, as in every other paid pass."""
    from tracker import declines
    from tracker.llm import LLMReply

    finding = audit.UnitFinding(1193, "Richmond 5", "giant_capacity_unconfirmed", "x", "y")
    assert audit.held_back_as(audit.Resolution(finding, failed=True)) == declines.ERROR

    class Garbled:
        def complete(self, *, system, user, max_tokens=None):
            return LLMReply(text="I would rather not say")

    verdict = audit.ask_context({}, "giant_capacity_unconfirmed", extractor=Garbled())
    assert verdict.failed and verdict.note == "unusable reply"


def test_resolve_all_commits_each_finding_and_goes_on_past_one_that_fails(session, monkeypatch):
    project, finding = _out_of_scale(session, label="Phase 1", mw=2250.0)
    other, other_finding = _out_of_scale(session, label="Phase 2", mw=3250.0)
    calls: list[int] = []

    def flaky(question, **kw):
        calls.append(question.finding.project_id)
        if len(calls) == 1:
            raise RuntimeError("socket closed")
        return audit.Asked(first=audit.Verdict("s", 0.9, "cannot tell", outcome="declined"))

    monkeypatch.setattr(audit, "ask_ladder", flaky)
    got = audit.resolve_all(
        session, [(project, finding), (other, other_finding)], extractor=object()
    )
    assert got.failed == 1
    assert [r.failed for r in got.results] == [True, False]
    assert got.results[1].declined
    from tracker.models import ModelDecline

    outcomes = {row.subject: row.outcome for row in session.query(ModelDecline)}
    assert sorted(outcomes.values()) == ["declined", "error"]
