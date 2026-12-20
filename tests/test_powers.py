"""The morning analyst's three powers, and the bounds that hold them (stage 4).

A change nobody looks at is a change nobody can catch: on the night record from
11-17 to 12-19, 5 of about 495 values drawn for a person to judge were judged. So
nothing the analyst changes applies unless a person has said they review weekly,
every change expires in three nights unless confirmed, and code reverts one that is
not working.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tracker.night import powers
from tracker.night.record import StepRecord

DAY = dt.date(2026, 12, 21)


def test_nothing_applies_until_a_person_reviews_weekly(tmp_path):
    powers.propose(tmp_path, "segment", {"action": "exclude", "stage": "announced"},
                   reason="announced rows rarely publish numbers", records=["s1"], today=DAY)  # fmt: skip
    assert powers.active(tmp_path, DAY) == []
    powers.set_review(tmp_path, True, DAY)
    (live,) = powers.active(tmp_path, DAY)
    assert live.params == {"action": "exclude", "stage": "announced"}


@pytest.mark.parametrize(
    ("kind", "params", "why"),
    [
        ("merge", {}, "may change"),
        ("segment", {"action": "exclude"}, "at least one"),
        ("segment", {"action": "exclude", "field": "investment_usd"}, "a reader acts on"),
        ("segment", {"action": "drop", "stage": "announced"}, "exclude"),
        ("upkeep", {"kind": "enrich", "size": 10}, "upkeep steps are"),
        ("upkeep", {"kind": "logic", "size": 500}, "between 60 and 90"),
        ("note", {"note": "7"}, "library"),
    ],
)
def test_a_change_outside_the_bounds_is_refused(tmp_path, kind, params, why):
    with pytest.raises(powers.Refused, match=why):
        powers.propose(tmp_path, kind, params, reason="r", records=[], today=DAY)


def test_a_note_is_chosen_from_the_library_never_written(tmp_path):
    number = powers.add_note(tmp_path, "Look for the county's rezoning minutes.")
    powers.set_review(tmp_path, True, DAY)
    powers.propose(tmp_path, "note", {"note": number}, reason="r", records=[], today=DAY)
    assert powers.note_for_group_a(powers.active(tmp_path, DAY), tmp_path) == (
        "Look for the county's rezoning minutes."
    )


def test_a_change_expires_unless_confirmed_and_resubmitting_does_not_extend_it(tmp_path):
    powers.set_review(tmp_path, True, DAY)
    first = powers.propose(tmp_path, "upkeep", {"kind": "logic", "size": 80}, reason="r",
                           records=[], today=DAY)  # fmt: skip
    again = powers.propose(tmp_path, "upkeep", {"kind": "logic", "size": 80}, reason="r",
                           records=[], today=DAY + dt.timedelta(days=2))  # fmt: skip
    assert again.id == first.id and again.made == first.made
    later = DAY + dt.timedelta(days=powers.LIFETIME_NIGHTS)
    assert powers.active(tmp_path, later) == []
    powers.confirm(tmp_path, first.id)
    assert [c.id for c in powers.active(tmp_path, later)] == [first.id]
    assert powers.upkeep_sizes(powers.active(tmp_path, later)) == {"logic": 80}


def test_a_segment_moves_rows_in_group_as_search_order(tmp_path):
    powers.set_review(tmp_path, True, DAY)
    powers.propose(tmp_path, "segment", {"action": "exclude", "stage": "announced"},
                   reason="r", records=[], today=DAY)  # fmt: skip
    powers.propose(tmp_path, "segment", {"action": "boost", "field": "expected_online"},
                   reason="r", records=[], today=DAY)  # fmt: skip
    live = powers.active(tmp_path, DAY)
    assert powers.segment_score({"stage": "announced", "missing": ["mw_planned"]}, live) is None
    built = {"stage": "construction", "missing": ["expected_online"]}
    assert powers.segment_score(built, live) == 2.0
    assert powers.segment_score({"stage": "construction", "missing": ["city"]}, live) == 1.0


def test_a_segment_reaches_the_search_pass_as_text_it_reads_back():
    """The night hands a segment to `enrich --segment` as text; read back, it is the same
    segment, held to the same bounds as a proposal."""
    params = powers.segment({"action": "boost", "state": "TX", "stage": "construction"})
    text = powers.segment_text(params)
    assert text == "boost:stage=construction,state=TX"
    assert powers.parse_segment(text) == params
    assert powers.segment_score({"stage": "construction", "state": "TX"}, [params]) == 2.0
    for bad in ("raise:stage=construction", "boost:", "boost:colour=red", "boost:state=Texas"):
        with pytest.raises(powers.Refused):
            powers.parse_segment(bad)


def _night(night: str, group: str, cny: float, found: int) -> StepRecord:
    return StepRecord(
        night=night, mode="fixed", round=1, index=1, kind="enrich", origin="fixed", size=37,
        started="", cny=cny, group=group, before={"acton": 0}, after={"acton": found},
    )  # fmt: skip


def test_a_segment_that_leaves_group_a_behind_is_reverted_by_itself(tmp_path):
    powers.set_review(tmp_path, True, DAY)
    change = powers.propose(tmp_path, "segment", {"action": "boost", "state": "TX"},
                            reason="r", records=[], today=DAY)  # fmt: skip
    nights = [f"2026122{d}-180100" for d in (1, 2, 3)]
    behind = [_night(n, "A", 2.0, 4) for n in nights] + [_night(n, "B", 2.0, 8) for n in nights]
    (line,) = powers.auto_revert(tmp_path, behind, DAY + dt.timedelta(days=2))
    assert line.startswith(f"reverted {change.id} segment") and "per yuan" in line
    assert powers.active(tmp_path, DAY + dt.timedelta(days=2)) == []


def test_a_change_stands_down_when_a_step_it_shapes_lost_an_answer(tmp_path):
    powers.set_review(tmp_path, True, DAY)
    upkeep = powers.propose(tmp_path, "upkeep", {"kind": "audit", "size": 80}, reason="r",
                            records=[], today=DAY)  # fmt: skip
    segment = powers.propose(tmp_path, "segment", {"action": "boost", "state": "TX"},
                             reason="r", records=[], today=DAY)  # fmt: skip
    powers.confirm(tmp_path, upkeep.id)
    lines = powers.auto_revert(tmp_path, [], DAY, lost=[("audit", "", 7)])
    assert lines == [
        f"reverted {upkeep.id} upkeep: an answer was lost on #7, read by a step this change shapes"
    ]
    assert [c.id for c in powers.active(tmp_path, DAY)] == [segment.id], (
        "a group B loss moves nothing else"
    )


# --- in the night --------------------------------------------------------------------------


def test_the_night_runs_the_analysts_changes_only_on_group_a(tmp_path):
    from tests.test_overnight import go, make
    from tracker.night import groups
    from tracker.night.steps import NOTE_ENV

    started = dt.date(2026, 10, 29)  # the stub night's date
    powers.set_review(tmp_path, True, started)
    number = powers.add_note(tmp_path, "Look for the county's rezoning minutes.")
    powers.propose(tmp_path, "note", {"note": number}, reason="r", records=[], today=started)
    powers.propose(tmp_path, "upkeep", {"kind": "logic", "size": 80}, reason="r", records=[],
                   today=started)  # fmt: skip
    run = make(tmp_path)
    run.night.record_path = tmp_path / "steps.jsonl"
    # Drawn nine days before: group A's passes are ranked, so the note reaches them.
    run.night.draw = groups.Draw(salt="s", drawn="2026-10-20")
    go(run)
    assert ("logic", "resolve", "--limit", "80") in run.stub.calls
    noted = {
        call[call.index("--group") + 1]: env.get(NOTE_ENV)
        for call, env in zip(run.stub.calls, run.stub.envs, strict=True)
        if "--pipeline" in call
    }
    assert noted == {"A": "Look for the county's rezoning minutes.", "B": None}
    assert "the morning analyst's changes in force: 2" in run.text


def test_without_weekly_review_the_night_runs_none_of_them(tmp_path):
    from tests.test_overnight import go, make

    started = dt.date(2026, 10, 29)
    powers.propose(tmp_path, "upkeep", {"kind": "logic", "size": 80}, reason="r", records=[],
                   today=started)  # fmt: skip
    run = make(tmp_path)
    run.night.record_path = tmp_path / "steps.jsonl"
    go(run)
    assert ("logic", "resolve", "--limit", "80") not in run.stub.calls
    assert ("logic", "resolve", "--limit", "60") in run.stub.calls
