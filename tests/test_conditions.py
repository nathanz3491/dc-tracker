"""Rules that apply to a place: what is read, what is believed, what it reaches.

The load-bearing assertions are `test_a_statewide_rule_reaches_every_project_it_covers`
(the reason this exists: the Texas pledge reached 21 of 205 Texas projects, the ones a
story happened to name), `test_a_rule_whose_sentence_is_not_in_the_article_is_refused`
(the evidence rule) and `test_two_readings_of_one_rule_are_one_condition`.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import event, select

from tracker import conditions
from tracker.cli import app
from tracker.config import get_settings
from tracker.db import make_engine, session_scope
from tracker.llm import LLMError
from tracker.models import (
    Condition,
    ConditionRead,
    ConditionSource,
    Event,
    Exposure,
    IngestUrl,
    Project,
)

NOW = dt.datetime(2026, 11, 9, 12, 0)

TEXAS = (
    "Texas Governor-elect Gina Hinojosa said on Wednesday she wants a statewide pause on "
    "new data center permits until the legislature writes water and power rules. "
    "Hinojosa campaigned on freezing new data center construction across Texas. "
    "The governor's office said existing projects would not be affected."
)

PIQUA = (
    "In Piqua, Ohio, voters on Tuesday approved a ban on data centers over 25 megawatts. "
    "The charter amendment passed with 71% of the vote in the 2025 municipal cycle's "
    "successor election, and the city must now rewrite its zoning code."
)


def _rule(**kw) -> dict:
    base = {
        "title": "Texas pause on new data center permits",
        "kind": "pledge",
        "channel": "permitting",
        "scope": "state",
        "state": "TX",
        "applies_to": "new",
        "min_mw": None,
        "status": "pledged",
        "summary": "The governor-elect wants new data center permits paused.",
        "quotes": {
            "rule": "she wants a statewide pause on new data center permits until the "
            "legislature writes water and power rules",
            "status": "Hinojosa campaigned on freezing new data center construction across Texas.",
        },
        "same_as": None,
    }
    base.update(kw)
    return base


def _one(**kw) -> conditions.Rule:
    rules, bad = conditions.offered({"rules": [_rule(**kw)]})
    assert not bad, bad
    return rules[0]


def _page(url="https://news.example/tx", text=TEXAS, title="Texas governor-elect", days=0):
    return conditions.Page(url, title, NOW - dt.timedelta(days=days), text)


def _project(session, *, state="TX", city="Abilene", county="Taylor", phase="announced", mw=None):
    n = session.query(Project).count() + 1
    project = Project(
        name=f"Campus {n}",
        company="Acme",
        city=city,
        county=county,
        state=state,
        dedup_key=f"acme|{n}|{state}",
        phase=phase,
        mw_planned=mw,
        confidence=1,
    )
    session.add(project)
    session.flush()
    return project


# --- which pages are worth a call ---------------------------------------------


def test_a_page_stating_a_rule_is_read_and_a_campus_story_is_not():
    assert conditions.worth_reading(TEXAS + " The data center bill and the ballot measure.")
    campus = (
        "Acme broke ground on its 300 MW data center campus in Abilene on Monday, "
        "with the first building due in 2027."
    )
    assert not conditions.worth_reading(campus)


# --- what is believed ---------------------------------------------------------


def test_an_offered_rule_is_normalised_and_a_malformed_one_says_why():
    rules, bad = conditions.offered(
        {
            "rules": [
                _rule(state="Texas", status="In Force", kind="Executive Order"),
                _rule(title="no place", scope="county", county=None),
                _rule(title="no such status", status="rumoured"),
            ]
        }
    )
    assert [r.state for r in rules] == ["TX"]
    assert rules[0].status == "in_force" and rules[0].kind == "executive_order"
    assert rules[0].effect == "restricts", "an unclassed rule is taken to restrict"
    assert [t for t, _ in bad] == ["no place", "no such status"]


def test_a_rule_whose_sentence_is_not_in_the_article_is_refused():
    rule = _one(quotes={"rule": "Texas banned every new data center outright this week."})
    kept, refusal = conditions.gate(rule, TEXAS)
    assert not kept and "not in the article" in refusal


def test_the_articles_own_sentence_is_kept_not_the_models():
    rule = _one()
    kept, refusal = conditions.gate(rule, TEXAS)
    assert not refusal
    assert kept["rule"] in TEXAS and kept["rule"].endswith("power rules.")


def test_a_status_the_sentence_does_not_bear_out_is_refused():
    rule = _one(
        status="in_force",
        quotes={
            "rule": TEXAS.split(". ")[0],
            "status": "The governor's office said existing projects would not be affected.",
        },
    )
    _, refusal = conditions.gate(rule, TEXAS)
    assert "does not say it is in force" in refusal


def test_the_place_must_be_named_in_the_sentences_or_the_headline():
    text = "She wants a pause on new data center permits until rules are written."
    rule = _one(quotes={"rule": text, "status": text})
    _, refusal = conditions.gate(rule, text, title="Governor-elect's first week")
    assert "never names Texas" in refusal
    kept, refusal = conditions.gate(rule, text, title="Texas governor-elect's first week")
    assert kept and not refusal
    # Named elsewhere in the article: that sentence is kept as the place's.
    longer = "Voters in Texas elected a new governor on Tuesday. " + text
    kept, refusal = conditions.gate(rule, longer, title="Governor-elect's first week")
    assert not refusal and kept["place"] == "Voters in Texas elected a new governor on Tuesday."


def test_a_threshold_must_be_stated_and_a_year_does_not_count():
    rule = _one(
        title="Piqua ban",
        kind="ban",
        scope="place",
        state="OH",
        place="Piqua",
        status="passed",
        min_mw=25,
        quotes={"rule": PIQUA.split(". ")[0] + "."},
    )
    kept, refusal = conditions.gate(rule, PIQUA)
    assert kept and not refusal
    # "2025" in the article does not state a 20 MW threshold, nor does "25".
    no_number = _one(
        scope="place", state="OH", place="Piqua", status="passed", min_mw=20,
        quotes={"rule": PIQUA.split(". ")[0] + ".", "status": PIQUA.split(". ")[1] + "."},
    )  # fmt: skip
    _, refusal = conditions.gate(no_number, PIQUA)
    assert "20 MW threshold" in refusal


# --- one rule, however many articles ------------------------------------------


def test_two_readings_of_one_rule_are_one_condition(session):
    first, _ = conditions.attach(session, _one(), {"rule": "a"}, _page(days=2), now=NOW)
    second, new = conditions.attach(
        session, _one(title="Texas pause on data center permits", summary="Later."),
        {"rule": "b"}, _page(url="https://news.example/tx2"), now=NOW,
    )  # fmt: skip
    assert second.id == first.id and not new
    assert len(second.sources) == 2
    assert second.summary == "Later."


def test_two_rules_of_one_kind_in_one_town_stay_two(session):
    """Aurora, Colorado had a residential buffer and an airport district's by-right
    zoning in one week: same town, same kind, same need, different rules."""
    buffer, _ = conditions.attach(
        session,
        _one(title="Aurora, CO residential buffer for data centers", kind="zoning",
             scope="place", state="CO", place="Aurora", status="proposed"),
        {"rule": "a"}, _page(url="https://news.example/a1"), now=NOW,
    )  # fmt: skip
    airport, new = conditions.attach(
        session,
        _one(title="Aurora, CO Airport District use-by-right zoning", kind="zoning",
             scope="place", state="CO", place="Aurora", status="in_force", effect="eases"),
        {"rule": "b"}, _page(url="https://news.example/a2"), now=NOW,
    )  # fmt: skip
    assert new and airport.id != buffer.id
    assert airport.effect == "eases" and buffer.effect == "restricts"


def test_two_titles_of_one_moratorium_in_one_town_are_one_rule(session):
    """West Richland, WA, 2026-11-09: "interim moratorium" and "six-month moratorium on
    data center development" were filed as two rules; the town's name is not evidence
    either way, and is left out of the comparison."""
    town = {"kind": "moratorium", "scope": "place", "state": "WA", "place": "West Richland",
            "status": "proposed"}  # fmt: skip
    first, _ = conditions.attach(
        session, _one(title="West Richland, WA interim moratorium on data centers", **town),
        {"rule": "a"}, _page(url="https://news.example/w1"), now=NOW,
    )  # fmt: skip
    second, new = conditions.attach(
        session,
        _one(title="West Richland, WA six-month moratorium on data center development", **town),
        {"rule": "b"}, _page(url="https://news.example/w2"), now=NOW,
    )  # fmt: skip
    assert not new and second.id == first.id


def test_the_newest_article_sets_the_status(session):
    pledge, _ = conditions.attach(session, _one(), {"rule": "a"}, _page(days=5), now=NOW)
    order, _ = conditions.attach(
        session,
        _one(kind="pledge", status="in_force", same_as=pledge.id),
        {"rule": "b"},
        _page(url="https://news.example/order", days=1),
        now=NOW,
    )
    assert order.id == pledge.id and order.status == "in_force"
    # An older article read later does not set it back.
    late, _ = conditions.attach(
        session, _one(status="proposed"), {"rule": "c"},
        _page(url="https://news.example/old", days=30), now=NOW,
    )  # fmt: skip
    assert late.id == pledge.id and late.status == "in_force"
    assert late.first_reported == (NOW - dt.timedelta(days=30)).date()


def test_same_as_is_ignored_when_it_names_another_place(session):
    texas, _ = conditions.attach(session, _one(), {"rule": "a"}, _page(), now=NOW)
    ohio, new = conditions.attach(
        session,
        _one(title="Ohio pause", state="OH", same_as=texas.id),
        {"rule": "b"},
        _page(url="https://news.example/oh"),
        now=NOW,
    )
    assert new and ohio.id != texas.id


# --- which projects a rule reaches --------------------------------------------


def test_a_statewide_rule_reaches_every_project_it_covers(session):
    """The Texas pledge reached 21 of 205 Texas projects through articles that named
    them. A rule for new permits reaches every Texas project without one, and no
    project already permitted, running, or elsewhere."""
    waiting = [_project(session) for _ in range(3)]
    permitted = _project(session, phase="permitting")
    session.add(Event(project_id=permitted.id, event_type="permit_approved",
                      event_date=dt.date(2026, 9, 1), description="Approved."))  # fmt: skip
    running = _project(session, phase="operational")
    elsewhere = _project(session, state="OK", city="Tulsa", county="Tulsa")
    conditions.attach(session, _one(), {"rule": "a"}, _page(), now=NOW)

    got = conditions.rebuild(session, now=NOW)

    reached = set(session.scalars(select(Exposure.project_id)))
    assert reached == {p.id for p in waiting}
    assert not reached & {permitted.id, running.id, elsewhere.id}
    assert got.added == 3
    assert all(e.fit == "exact" for e in session.scalars(select(Exposure)))
    assert "no permit on record" in session.scalars(select(Exposure.why)).first()


def test_a_town_rule_is_likely_and_a_size_threshold_is_checked(session):
    big = _project(session, state="OH", city="Piqua", county="Miami", mw=300)
    small = _project(session, state="OH", city="Piqua", county="Miami", mw=10)
    unknown = _project(session, state="OH", city="Piqua", county="Miami")
    other_town = _project(session, state="OH", city="Troy", county="Miami", mw=300)
    conditions.attach(
        session,
        _one(title="Piqua ban", kind="ban", scope="place", state="OH", place="Piqua",
             status="passed", min_mw=25, applies_to="unbuilt"),
        {"rule": "a"}, _page(url="https://news.example/piqua", text=PIQUA), now=NOW,
    )  # fmt: skip
    conditions.rebuild(session, now=NOW)

    fits = {e.project_id: (e.fit, e.why) for e in session.scalars(select(Exposure))}
    assert set(fits) == {big.id, unknown.id}
    assert fits[big.id][0] == "likely" and "town limits not checked" in fits[big.id][1]
    assert "size unknown" in fits[unknown.id][1]
    assert small.id not in fits and other_town.id not in fits


def test_a_grid_region_rule_reaches_only_states_mostly_in_that_region(session):
    texas = _project(session)
    illinois = _project(session, state="IL", city="Chicago", county="Cook")
    conditions.attach(
        session,
        _one(title="ERCOT large-load rule", kind="grid_rule", channel="grid_capacity",
             scope="grid_region", state=None, region="Electric Reliability Council of Texas",
             status="in_force", applies_to="unbuilt"),
        {"rule": "a"}, _page(url="https://news.example/ercot"), now=NOW,
    )  # fmt: skip
    conditions.rebuild(session, now=NOW)
    fits = {e.project_id: e.fit for e in session.scalars(select(Exposure))}
    assert fits == {texas.id: "likely"}
    assert illinois.id not in fits


def test_a_rule_lifted_or_for_the_whole_industry_reaches_nobody(session):
    project = _project(session)
    texas, _ = conditions.attach(session, _one(), {"rule": "a"}, _page(days=3), now=NOW)
    conditions.attach(
        session,
        _one(title="Transformer tariff", kind="tariff", channel="equipment_supply",
             scope="input", state=None, input="large power transformers", status="in_force"),
        {"rule": "a"}, _page(url="https://news.example/tariff"), now=NOW,
    )  # fmt: skip
    conditions.rebuild(session, now=NOW)
    assert set(session.scalars(select(Exposure.project_id))) == {project.id}
    assert [c.title for c in conditions.market(session)] == ["Transformer tariff"]

    conditions.attach(
        session, _one(status="lifted", quotes={"rule": "x"}), {"rule": "x"},
        _page(url="https://news.example/lifted"), now=NOW,
    )  # fmt: skip
    got = conditions.rebuild(session, now=NOW)
    assert texas.status == "lifted"
    assert got.dropped == 1 and not session.scalars(select(Exposure)).all()


def test_a_bill_in_a_legislature_is_listed_and_a_towns_proposal_reaches(session):
    """Election week held 29 Ohio rules, mostly bills in committee, and each flagged
    every unbuilt Ohio project. A state's proposal is listed and reaches nobody; a
    town's is a vote coming on the place a campus is in."""
    ohio = _project(session, state="OH", city="Piqua", county="Miami", mw=300)
    conditions.attach(
        session,
        _one(title="Ohio HB 999 data center tax bill", kind="law", channel="financing",
             state="OH", status="proposed"),
        {"rule": "a"}, _page(url="https://news.example/oh-bill"), now=NOW,
    )  # fmt: skip
    town, _ = conditions.attach(
        session,
        _one(title="Piqua moratorium vote", kind="moratorium", scope="place", state="OH",
             place="Piqua", status="proposed", applies_to="unbuilt"),
        {"rule": "b"}, _page(url="https://news.example/piqua-vote"), now=NOW,
    )  # fmt: skip
    conditions.rebuild(session, now=NOW)
    assert [(e.condition_id, e.project_id) for e in session.scalars(select(Exposure))] == [
        (town.id, ohio.id)
    ]


def test_a_candidates_promise_is_a_proposal_and_a_governor_elects_a_pledge(session):
    """The election-week replay kept "Pennsylvania candidate Chris Thomas pledge" as a
    pledge reaching every project in the state."""
    candidate, _ = conditions.attach(
        session,
        _one(title="Pennsylvania candidate Chris Thomas pledge to mandate own power",
             state="PA", status="pledged",
             summary="A candidate for governor promised data centers would bring their own power."),
        {"rule": "a"}, _page(url="https://news.example/pa"), now=NOW,
    )  # fmt: skip
    elected, _ = conditions.attach(
        session,
        _one(title="Texas governor-elect pledge of a data center moratorium"),
        {"rule": "b"}, _page(url="https://news.example/tx-elect"), now=NOW,
    )  # fmt: skip
    assert candidate.status == "proposed"
    assert elected.status == "pledged"


class _Grouper:
    """Answers the fold's question with fixed groups."""

    def __init__(self, same):
        self.same = same
        self.asked: list[str] = []

    def complete(self, *, system, user, max_tokens=None):
        self.asked.append(user)

        class R:
            text = json.dumps({"same": self.same})

        return R()


def test_readings_of_one_rule_filed_apart_are_folded_into_the_oldest(session):
    """Election week filed Texas's governor-elect moratorium four times."""
    _project(session)
    first, _ = conditions.attach(
        session, _one(title="Texas statewide moratorium (Hinojosa)"), {"rule": "a"},
        _page(url="https://news.example/1"), now=NOW,
    )  # fmt: skip
    second, _ = conditions.attach(
        session, _one(title="Governor-elect promise to halt construction", kind="moratorium"),
        {"rule": "b"}, _page(url="https://news.example/2"), now=NOW,
    )  # fmt: skip
    other, _ = conditions.attach(
        session, _one(title="Texas repeal of sales tax exemption", kind="tax"), {"rule": "c"},
        _page(url="https://news.example/3"), now=NOW,
    )  # fmt: skip
    conditions.rebuild(session, now=NOW)
    assert first.id != second.id

    got = conditions.fold(session, _Grouper([[1, 2]]), commit=False)

    assert (got.groups, got.merged) == (1, 1)
    held = session.scalars(select(Condition).order_by(Condition.id)).all()
    assert [c.id for c in held] == [first.id, other.id]
    assert sorted(s.url for s in held[0].sources) == [
        "https://news.example/1",
        "https://news.example/2",
    ]
    assert session.scalars(select(Exposure).where(Exposure.condition_id == second.id)).all() == []


SOCORRO = {"kind": "moratorium", "scope": "county", "state": "NM", "county": "Socorro",
           "status": "in_force", "title": "Socorro County, NM one-year data center moratorium"}  # fmt: skip


def test_one_rule_labelled_with_two_needs_is_put_to_the_model_as_one_place(session):
    """2026-12-09: about 150 rules were a second copy of another, the first article
    calling a county moratorium a permit problem and the next local opposition. The
    code's title test keeps different needs apart; the model sees both."""
    permits, _ = conditions.attach(
        session, _one(channel="permitting", **SOCORRO), {"rule": "a"},
        _page(url="https://news.example/s1"), now=NOW,
    )  # fmt: skip
    opposition, new = conditions.attach(
        session, _one(channel="community_opposition", **SOCORRO), {"rule": "b"},
        _page(url="https://news.example/s2"), now=NOW,
    )  # fmt: skip
    assert new and opposition.id != permits.id

    grouper = _Grouper([[1, 2]])
    got = conditions.fold(session, grouper, commit=False)

    assert len(grouper.asked) == 1
    assert "permitting" in grouper.asked[0] and "community_opposition" in grouper.asked[0]
    assert (got.groups, got.merged) == (1, 1)
    assert [c.id for c in session.scalars(select(Condition))] == [permits.id]


def test_a_dry_fold_lists_its_merges_and_changes_nothing(session):
    for n, channel in enumerate(("permitting", "community_opposition")):
        conditions.attach(
            session, _one(channel=channel, **SOCORRO), {"rule": "a"},
            _page(url=f"https://news.example/d{n}"), now=NOW,
        )  # fmt: skip
    held = [c.id for c in session.scalars(select(Condition).order_by(Condition.id))]

    got = conditions.fold(session, _Grouper([[1, 2]]), dry_run=True)

    assert got.merged == 1
    assert got.merges == [((held[0], SOCORRO["title"]), [(held[1], SOCORRO["title"])], "")]
    assert [c.id for c in session.scalars(select(Condition).order_by(Condition.id))] == held
    session.rollback()
    assert session.scalars(select(Condition)).all() == [], "nor does it commit what it was handed"


def test_bill_numbers_are_read_in_every_spelling():
    ids = conditions.measure_ids
    assert ids("Georgia House Bill 1063 minimum billing") == ids("Georgia HB 1063") == {"HB1063"}
    assert ids("South Carolina H.5286 moratorium") == {"H5286"}
    assert ids("Colorado HB 26-1030 tax exemption") == ids("Colorado HB1030 bill") == {"HB1030"}
    assert ids("Virginia HB153/SB94 noise assessment") == {"HB153", "SB94"}
    assert ids("Kentucky Executive Order 2026-494") == {"EO494"}
    assert ids("Socorro County, NM one-year data center moratorium") == set()


def _held(session, **kw) -> Condition:
    condition, _ = conditions.attach(
        session, _one(**kw), {"rule": "a"},
        _page(url=f"https://news.example/{kw['title']}"), now=NOW,
    )  # fmt: skip
    return condition


def test_what_no_reason_can_merge_is_kept_apart(session):
    """The first dry run over every place, 2026-12-10, merged each of these."""
    town = {"scope": "place", "state": "CT", "place": "Trumbull", "status": "in_force"}
    pause = _held(session, title="Trumbull, CT two-year moratorium", kind="moratorium", **town)
    ban = _held(session, title="Trumbull, CT ban on data centers", kind="ban", **town)
    assert "lasting" in conditions.kept_apart(pause, ban)

    state = {"scope": "state", "state": "NH", "status": "proposed", "kind": "law"}
    hb = _held(session, title="New Hampshire HB 1265 one-year moratorium", **state)
    sb = _held(session, title="New Hampshire SB 300 moratorium through 2027", **state)
    assert "different measures" in conditions.kept_apart(hb, sb)

    pa = {"scope": "state", "state": "PA", "status": "proposed", "kind": "tax"}
    end = _held(session, title="Pennsylvania end to the data center tax break", **pa)
    keep = _held(session, title="Pennsylvania 100 percent tax exemption", effect="eases", **pa)
    assert "eases" in conditions.kept_apart(end, keep)

    # One bill under two spellings, and one moratorium under two needs, still merge.
    ga = {"scope": "state", "state": "GA", "status": "proposed", "kind": "law"}
    one = _held(session, title="Georgia HB 1063 ratepayer protection", **ga)
    two = _held(session, title="Georgia House Bill 1063 minimum billing", channel="financing", **ga)
    assert conditions.kept_apart(one, two) == ""


def test_the_fold_reads_reasons_and_the_checks_overrule_it(session):
    town = {"scope": "place", "state": "CT", "place": "Trumbull", "status": "in_force"}
    pause = _held(session, title="Trumbull, CT two-year moratorium", kind="moratorium", **town)
    again = _held(session, title="Trumbull, CT 24-month pause", kind="moratorium",
                  channel="community_opposition", **town)  # fmt: skip
    ban = _held(session, title="Trumbull, CT ban on data centers", kind="ban", **town)
    held = {c.id: c for c in (pause, again, ban)}
    rows = sorted(held)

    got = conditions.fold(
        session,
        _Grouper([{"lines": [1, 2, 3], "why": "all the town's data center pause"}]),
        commit=False,
    )

    assert got.merges == [
        ((pause.id, pause.title), [(again.id, again.title)], "all the town's data center pause")
    ]
    assert [(k, o) for k, o, _ in got.refused] == [(pause.id, ban.id)]
    assert sorted(c.id for c in session.scalars(select(Condition))) == [rows[0], rows[2]]


class _SlowGrouper(_Grouper):
    """Merges each place's first two rules, taking longest over the places asked first."""

    def __init__(self, *, fails=(), on_ask=lambda n: None):
        super().__init__([[1, 2]])
        self.out = self.most = 0
        self.lock = threading.Lock()
        self.fails, self.on_ask = fails, on_ask

    def complete(self, *, system, user, max_tokens=None):
        with self.lock:
            self.out += 1
            self.most = max(self.most, self.out)
            nth = len(self.asked)
            reply = super().complete(system=system, user=user, max_tokens=max_tokens)
        self.on_ask(nth)
        time.sleep(0.03 / (1 + nth))
        with self.lock:
            self.out -= 1
        if any(place in user for place in self.fails):
            raise LLMError("the provider gave up")
        return reply


def _towns(session, n: int) -> list[str]:
    """`n` Ohio towns, each with one moratorium filed twice."""
    towns = [f"Town{chr(65 + i)}" for i in range(n)]
    for town in towns:
        for channel in ("permitting", "community_opposition"):
            _held(session, title=f"{town}, OH moratorium ({channel})", kind="moratorium",
                  scope="place", state="OH", place=town, status="in_force", channel=channel)  # fmt: skip
    session.commit()
    return towns


def test_places_compared_side_by_side_end_as_one_at_a_time_did(tmp_path, migrated_copy):
    """92 questions one after another took 33 minutes on 2026-12-23. Each place is a list
    of its own, so which answer comes back first must change nothing."""
    left, groupers = {}, {}
    main = threading.get_ident()
    for workers in (1, 6):
        engine = make_engine(migrated_copy(tmp_path / f"w{workers}" / "tracker.db"))
        threads: set[int] = set()
        event.listen(
            engine, "before_cursor_execute", lambda *a, t=threads: t.add(threading.get_ident())
        )
        groupers[workers] = _SlowGrouper()
        with session_scope(engine) as session:
            _towns(session, 9)
            got = conditions.fold(session, groupers[workers], workers=workers)
        with session_scope(engine, commit=False) as session:
            held = [(c.id, c.title, len(c.sources)) for c in session.scalars(select(Condition))]
        left[workers] = (got, held)
        assert threads == {main}, "a place's rules are read and merged on one thread"
        engine.dispose()
    assert left[6] == left[1]
    assert left[1][0].asked == left[1][0].merged == 9 and len(left[1][1]) == 9
    assert [kept[1][:5] for kept, _, _ in left[6][0].merges] == [f"Town{c}" for c in "ABCDEFGHI"]
    assert groupers[1].most == 1 and 2 <= groupers[6].most <= 6


def test_a_place_without_an_answer_keeps_its_rules_and_the_rest_are_compared(session, caplog):
    _towns(session, 5)
    _held(session, title="Lone, OH ban", kind="ban", scope="place", state="OH", place="Lone",
          status="in_force")  # fmt: skip
    got = conditions.fold(session, _SlowGrouper(fails=("TownB",)), workers=6)
    assert (got.asked, got.merged) == (4, 4), "nor is a place with one rule asked about"
    assert "place|OH:townb: the provider gave up" in caplog.text
    left = [c.place for c in session.scalars(select(Condition).order_by(Condition.id))]
    assert left == ["TownA", "TownB", "TownB", "TownC", "TownD", "TownE", "Lone"]


def test_the_nights_money_is_asked_before_each_place(session, tmp_path, monkeypatch):
    """Those already out when it runs out are paid for, so they are kept."""
    ledger = tmp_path / "night.spend"
    ledger.write_text("", encoding="utf-8")
    monkeypatch.setenv("TRACKER_SPEND_LEDGER", str(ledger))
    monkeypatch.setenv("TRACKER_SPEND_CEILING_CNY", "1")
    get_settings.cache_clear()
    _towns(session, 9)

    def spend_it_all(nth):
        line = "2026-12-23T12:00:00Z\t1\tconditions\tdeepseek-flash\t0\t9000000\t0\t0\n"
        ledger.write_text(line, encoding="utf-8")

    grouper = _SlowGrouper(on_ask=spend_it_all)
    got = conditions.fold(session, grouper, workers=3)
    assert got.ceiling and len(grouper.asked) <= 3
    assert got.merged == len(grouper.asked) >= 1, "what was out is merged"


@pytest.mark.parametrize("command", ["read", "fold"])
def test_the_commands_compare_as_many_places_at_once_as_the_model_allows(
    command, engine, db_path, monkeypatch
):
    """`conditions read` is the one the night runs; `conditions fold` is the same by hand."""
    from typer.testing import CliRunner

    from tracker import judged

    monkeypatch.setenv("TRACKER_LLM_CONCURRENCY", "6")
    get_settings.cache_clear()
    monkeypatch.setattr("tracker.llm.judgement_extractor", lambda *a, **k: _Grouper([]))
    monkeypatch.setattr(conditions, "pages", lambda *a, **k: ([_page()], 1))
    monkeypatch.setattr(conditions, "read", lambda *a, **k: judged.Run())
    asked = []

    def fold(session, extractor, *, workers=1, **kw):
        asked.append(workers)
        return conditions.Folded()

    monkeypatch.setattr(conditions, "fold", fold)
    done = CliRunner().invoke(app, ["--db", str(db_path), "conditions", command])
    assert done.exit_code == 0, done.output
    assert asked == [6]


def test_a_town_spelled_city_of_is_the_town_and_a_town_of_is_not():
    key = conditions._town_key
    assert key("City of Northville") == key("Northville") == "northville"
    assert key("Delhi Charter Township") == key("Delhi Township")
    assert key("Town of Beloit") != key("Beloit")
    # A county and a town of one name are two places.
    county = conditions.match_key("county", "permitting", state="CA", county="Los Angeles")
    town = conditions.match_key("place", "permitting", state="CA", place="Los Angeles")
    assert conditions.place_of(county) != conditions.place_of(town)


def test_rekey_writes_a_key_stored_under_an_old_spelling(session):
    northville, _ = conditions.attach(
        session,
        _one(title="Northville, MI one-year data center moratorium", kind="moratorium",
             scope="place", state="MI", place="City of Northville", status="in_force"),
        {"rule": "a"}, _page(url="https://news.example/n1"), now=NOW,
    )  # fmt: skip
    northville.match_key = "place|MI:city of northville|permitting"
    session.flush()

    assert conditions.rekey(session) == 1
    assert northville.match_key == "place|MI:northville|permitting"
    assert conditions.rekey(session) == 0


def test_a_state_named_by_abbreviation_or_after_a_town_is_found():
    assert conditions.states_named("The Menasha, Wis., council voted.") == {"WI"}
    assert conditions.states_named("Charleston, W.Va., is next.") == {"WV"}
    assert conditions.states_named("Menasha, WI approved a pause.") == {"WI"}
    assert conditions.states_named("Smith, ZZ voted; the plan is OK.") == set()


def test_the_reader_sees_the_articles_own_town_first_and_few_national_rules(session):
    """The 40 rules shown were newest first across a state's own and 170 national,
    input and grid ones: the rule an article was about was on the list 44 times in
    154. Its own town comes first now, and unplaced rules are capped."""
    piqua, _ = conditions.attach(
        session,
        _one(title="Piqua ban", kind="ban", scope="place", state="OH", place="Piqua",
             status="passed"),
        {"rule": "a"}, _page(url="https://news.example/p", days=60), now=NOW,
    )  # fmt: skip
    ohio, _ = conditions.attach(
        session, _one(title="Ohio HB 999 data center tax bill", kind="law", state="OH",
                      channel="financing", status="proposed"),
        {"rule": "b"}, _page(url="https://news.example/o", days=30), now=NOW,
    )  # fmt: skip
    words = [
        "Alpha",
        "Bravo",
        "Charlie",
        "Delta",
        "Echo",
        "Foxtrot",
        "Golf",
        "Hotel",
        "India",
        "Juliet",
        "Kilo",
        "Lima",
    ]
    for n, word in enumerate(words):
        conditions.attach(
            session, _one(title=word, kind="law", scope="national", state=None,
                          status="proposed"),
            {"rule": "c"}, _page(url=f"https://news.example/us{n}"), now=NOW,
        )  # fmt: skip

    known = conditions.known_rules(session, PIQUA)

    assert [k.id for k in known[:2]] == [piqua.id, ohio.id]
    assert len(known) == 2 + conditions.UNPLACED_SHOWN


def test_first_seen_survives_a_rebuild(session):
    _project(session)
    conditions.attach(session, _one(), {"rule": "a"}, _page(), now=NOW)
    conditions.rebuild(session, now=NOW)
    later = NOW + dt.timedelta(days=3)
    got = conditions.rebuild(session, now=later)
    assert got.kept == 1 and got.added == 0
    assert session.scalars(select(Exposure.first_seen)).one() == NOW


# --- reading, end to end ------------------------------------------------------


class _Model:
    def __init__(self, *replies: dict):
        self.replies = [json.dumps(r) for r in replies]
        self.prompts: list[str] = []

    def complete(self, *, system, user, max_tokens=None):
        self.prompts.append(user)
        text = self.replies.pop(0) if self.replies else '{"rules": []}'

        class R:
            pass

        r = R()
        r.text, r.model, r.prompt_tokens, r.completion_tokens = text, "test", 10, 10
        return r


def _saved(session, cache: Path, url: str, text: str, *, status="no_project") -> None:
    from tracker.ingest.fetch import cache_path

    path = cache_path(url, cache)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    session.add(
        IngestUrl(url=url, run_id="t", status=status, title="Texas governor-elect",
                  last_tried_at=NOW, first_seen_at=NOW)
    )  # fmt: skip
    session.flush()


def test_a_saved_page_is_read_once_and_its_rule_kept(session, tmp_path):
    cache = tmp_path / "articles"
    body = TEXAS + " The data center bill, the ballot and the moratorium."
    _saved(session, cache, "https://news.example/tx", body)
    _project(session)
    model = _Model({"rules": [_rule()]})

    items, looked = conditions.pages(session, since=NOW - dt.timedelta(days=1), cache_dir=cache)
    assert [p.url for p in items] == ["https://news.example/tx"] and looked == 1
    run = conditions.read(session, items, extractor=model, now=NOW)

    [result] = run.results
    assert result.kept and result.kept[0][3] is True
    held = session.scalars(select(Condition)).one()
    assert held.status == "pledged" and held.state == "TX"
    assert session.scalars(select(ConditionSource)).one().url == "https://news.example/tx"
    assert session.get(ConditionRead, "https://news.example/tx").found == 1

    again, _ = conditions.pages(session, since=NOW - dt.timedelta(days=1), cache_dir=cache)
    assert again == [], "a page read under this prompt is not paid for again"


def test_the_pages_behind_a_status_are_read_again_whenever_read(session, tmp_path):
    """ "Pledged" took in losing candidates' promises until the prompt said otherwise;
    the pages behind every pledged rule are read again, however old."""
    cache = tmp_path / "articles"
    _saved(session, cache, "https://news.example/tx", "Texas. No rule words here.")
    conditions.attach(session, _one(), {"rule": "a"}, _page(), now=NOW)
    session.add(ConditionRead(url="https://news.example/tx", stamp=conditions.STAMP, read_at=NOW))
    session.flush()
    far = NOW + dt.timedelta(days=30)
    items, _ = conditions.pages(session, since=far, cache_dir=cache, again=True, behind="pledged")
    assert [p.url for p in items] == ["https://news.example/tx"]
    assert conditions.pages(session, since=far, cache_dir=cache, behind="in_force")[0] == []


def test_until_bounds_the_pages_to_a_past_day(session, tmp_path):
    cache = tmp_path / "articles"
    body = TEXAS + " The data center bill, the ballot and the moratorium."
    _saved(session, cache, "https://news.example/tx", body)
    since = NOW - dt.timedelta(days=1)
    assert conditions.pages(session, since=since, until=NOW, cache_dir=cache)[0] == []
    later = NOW + dt.timedelta(hours=1)
    assert len(conditions.pages(session, since=since, until=later, cache_dir=cache)[0]) == 1


def test_the_model_is_shown_the_rules_held_for_the_states_named(session, tmp_path):
    held, _ = conditions.attach(session, _one(), {"rule": "a"}, _page(), now=NOW)
    model = _Model({"rules": []})
    conditions.read(session, [_page(url="https://news.example/x")], extractor=model, now=NOW)
    assert f"#{held.id} [TX, state, permitting, pledged, restricts]" in model.prompts[0]


def test_a_refused_rule_is_counted_and_not_stored(session):
    model = _Model({"rules": [_rule(quotes={"rule": "Texas outlawed data centers."})]})
    run = conditions.read(session, [_page()], extractor=model, now=NOW)
    [result] = run.results
    assert not result.kept and result.refused
    assert session.scalars(select(Condition)).all() == []
    assert session.get(ConditionRead, "https://news.example/tx").refused == 1


def test_a_dry_run_writes_nothing(session):
    model = _Model({"rules": [_rule()]})
    run = conditions.read(session, [_page()], extractor=model, commit=False, now=NOW)
    assert run.results[0].kept
    assert session.scalars(select(Condition)).all() == []
    assert session.scalars(select(ConditionRead)).all() == []


# --- the command --------------------------------------------------------------


def test_the_listing_and_show_read_the_held_rules(engine, db_path):
    from typer.testing import CliRunner

    from tracker.db import session_scope

    with session_scope(engine) as session:
        _project(session)
        conditions.attach(session, _one(), {"rule": "a"}, _page(), now=NOW)
        conditions.rebuild(session, now=NOW)
    runner = CliRunner()
    listed = runner.invoke(app, ["--db", str(db_path), "--json", "conditions"])
    assert listed.exit_code == 0, listed.output
    [row] = json.loads(listed.stdout)
    assert row["title"] == "Texas pause on new data center permits" and row["projects"] == 1
    shown = runner.invoke(
        app, ["--db", str(db_path), "--json", "conditions", "show", str(row["id"])]
    )
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.stdout)["exposures"][0]["fit"] == "exact"
