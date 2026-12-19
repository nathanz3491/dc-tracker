"""The check registry behind `tracker answers try`: what a rule would fix, lose and empty.

On 2026-11-11 a check that would have fixed 7 of the 13 wrong investment figures on
the answer key would also have emptied 86 of 628 stored investment figures, about half
of them right, and only a hand count said so. Every rule now arrives with both counts
and an estimate of how many of the values it touches are right. Each test pins one
promise: a check names the statements it should and no others; the counts are the
ones a person would reach by hand; the five checks `answers try` knew before keep
their numbers; a rule is typed and refused in words when it is wrong; and nothing is
written.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
from typer.testing import CliRunner

from tracker import check_registry
from tracker.check_registry import CHECKS, Rule, evaluate, parse_rule
from tracker.cli import app
from tracker.db import session_scope
from tracker.ingest.records import EventRecord, IngestRecord, SourceRecord
from tracker.models import AnswerKey, Project, Source
from tracker.upsert import recompute_from_sources, upsert_record

FETCHED = dt.datetime(2026, 11, 13)


def _cite(url, quote=None, *, source_type="trade_press", unconfirmed=(), fetched=FETCHED, **claims):
    """One citation claiming `claims`, each quoted by `quote` unless it is unconfirmed."""
    return SourceRecord(
        url=url,
        source_type=source_type,
        excerpt=(quote or "excerpt")[:200],
        claims=claims,
        quotes={name: quote for name in claims if quote and name not in unconfirmed},
        unconfirmed=frozenset(unconfirmed),
        unconfirmed_reasons=tuple((name, "no_quote") for name in unconfirmed),
        fetched_at=fetched,
        extractor="crawl:extract-v1@test",
    )


def _campus(session, name, *citations, company=None, state="CO", events=()):
    result = upsert_record(
        session,
        IngestRecord(
            project={
                "company": company or f"Owner of {name}",
                "name": name,
                "city": f"{name} Town",
                "state": state,
            },
            sources=list(citations),
            events=list(events),
        ),
    )
    session.flush()
    project = session.get(Project, result.project_id)
    assert project is not None, f"{name} was not created ({result.action})"
    recompute_from_sources(session, project)
    session.commit()
    return project


def _answer(session, project, value, field="investment_usd"):
    session.add(
        AnswerKey(project_id=project.id, field=field, value=value, status="verified", method="test")
    )
    session.commit()


def _scenario(session) -> dict[str, Project]:
    """Campuses covering every way a value can land, for the five first checks."""
    rows = {}
    rows["matador"] = _campus(
        session,
        "Matador",
        _cite("https://a.example/matador",
              "The full build-out could see a pricetag of $70 billion.", investment_usd=7e10),
    )  # fmt: skip
    _answer(session, rows["matador"], None)
    rows["filing"] = _campus(
        session,
        "Filing",
        _cite("https://a.example/filing", "The filing gives an estimated cost of $80 million.",
              investment_usd=8e7),
    )  # fmt: skip
    _answer(session, rows["filing"], "80000000")
    rows["unkeyed"] = _campus(
        session,
        "Unkeyed",
        _cite("https://a.example/unkeyed", "The project would cost $1 billion if completed.",
              investment_usd=1e9),
    )  # fmt: skip
    rows["twice"] = _campus(
        session,
        "Twice",
        _cite("https://a.example/twice-1", "The campus could cost $2 billion.", investment_usd=2e9),
        _cite("https://a.example/twice-2", "The $2 billion campus was approved on Tuesday.",
              investment_usd=2e9),
    )  # fmt: skip
    rows["fallback"] = _campus(
        session,
        "Fallback",
        _cite("https://a.example/fallback-1", "Costs could reach $3 billion at the campus.",
              investment_usd=3e9),
        _cite("https://b.example/fallback-2", "Phase one will cost $500 million.",
              source_type="general_media", investment_usd=5e8),
    )  # fmt: skip
    rows["unverified"] = _campus(
        session,
        "Unverified",
        _cite("https://a.example/unverified-1", "The campus may cost $4 billion.",
              investment_usd=4e9),
        _cite("https://a.example/unverified-2", None, unconfirmed=("investment_usd",),
              investment_usd=6e9),
    )  # fmt: skip
    rows["louisa"] = _campus(
        session,
        "Louisa",
        _cite("https://a.example/louisa",
              "Amazon will invest $11 billion in two data center campuses.", investment_usd=11e9),
    )  # fmt: skip
    _answer(session, rows["louisa"], "5000000000")
    rows["purchase"] = _campus(
        session,
        "Purchase",
        _cite("https://a.example/purchase",
              "Acme has agreed to acquire the 40-acre site for $58 million.", investment_usd=5.8e7),
    )  # fmt: skip
    _answer(session, rows["purchase"], None)
    rows["generation"] = _campus(
        session,
        "Juniper",
        _cite("https://a.example/juniper",
              "An 800 megawatt power plant will be built for the campus.", mw_planned=800.0),
    )  # fmt: skip
    return rows


def _ids(evaluation) -> set[int]:
    return {t.project_id for t in evaluation.touched}


def _rule_out(source: Source, field: str, reason: str, on: str) -> None:
    """A ruling on one citation's claim, made on `on`, as a person or the night writes it."""
    source.unconfirmed_reasons = json.dumps({field: reason})
    source.unconfirmed_fields = field
    source.rulings = json.dumps({field: {"on": on, "by": "model"}})


# --- the five first checks count exactly as before -----------------------------------

#: What `answers try` gave for the scenario before the registry (commit c5805e3), per
#: check and field: fixed, lost and left wrong on the key, values held, and the rows
#: emptied and changed, in order. Measured by running that commit's code on it.
BEFORE = {
    ("hedge", "investment_usd"): (1, 1, 2, 8, ["matador", "filing", "unkeyed"],
                                  ["fallback", "unverified"]),
    ("hedge", "mw_planned"): (0, 0, 0, 1, [], []),
    ("wide", "investment_usd"): (0, 0, 3, 8, ["louisa"], []),
    ("wide", "mw_planned"): (0, 0, 0, 1, ["generation"], []),
    ("either", "investment_usd"): (1, 1, 2, 8, ["matador", "filing", "unkeyed", "louisa"],
                                   ["fallback", "unverified"]),
    ("either", "mw_planned"): (0, 0, 0, 1, ["generation"], []),
    ("kind", "investment_usd"): (1, 0, 2, 8, ["purchase"], []),
    ("kind", "mw_planned"): (0, 0, 0, 1, [], []),
    ("covers", "investment_usd"): (0, 0, 3, 8, ["louisa"], []),
    ("covers", "mw_planned"): (0, 0, 0, 1, ["generation"], []),
}  # fmt: skip


@pytest.mark.parametrize(("check", "field"), sorted(BEFORE))
def test_the_five_first_checks_count_exactly_as_before(engine, db_path, check, field):
    with session_scope(engine) as session:
        rows = _scenario(session)
    names = {p.id: key for key, p in rows.items()}
    args = ["--db", str(db_path), "--json", "answers", "try", check]
    if field != "investment_usd":
        args += ["--field", field]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    got = json.loads(result.stdout)

    fixed, lost, still_wrong, held, emptied, changed = BEFORE[(check, field)]
    assert (got["check"], got["field"], got["held"]) == (check, field, held)
    key = got["answer_key"]
    assert (key["fixed"], key["lost"], key["still_wrong"]) == (fixed, lost, still_wrong)
    assert [names[e["project_id"]] for e in got["emptied"]] == emptied
    assert [names[c["project_id"]] for c in got["changed"]] == changed
    for line in got["emptied"] + got["changed"]:
        project = rows[names[line["project_id"]]]
        assert float(line["value"]) == getattr(project, field)
        assert line["quote"] == next(s for s in project.sources).excerpt[:200]


def test_the_old_lines_still_read_as_they_did(engine, db_path):
    with session_scope(engine) as session:
        rows = _scenario(session)
    result = CliRunner().invoke(app, ["--db", str(db_path), "answers", "try", "hedge", "--list"])
    assert result.exit_code == 0, result.output
    lines = [line.rstrip() for line in result.stdout.splitlines()]
    assert lines[:2] == [
        "hedge on investment_usd: on the answer key it fixes 1 wrong, loses 1 right, "
        "leaves 2 wrong.",
        "Across the database it would empty 3 and change 2 of 8 stored values.",
    ]
    matador, fallback = rows["matador"], rows["fallback"]
    assert (
        f"  empty  #{matador.id} {int(matador.investment_usd)}  "
        "“The full build-out could see a pricetag of $70 billion.”"
    ) in lines
    assert (
        f"  change #{fallback.id} {int(fallback.investment_usd)}  "
        "“Costs could reach $3 billion at the campus.”"
    ) in lines


# --- each check names what it should -------------------------------------------------


def test_scope_words_read_the_clause_beside_the_figure_unless_asked_for_the_sentence(session):
    ohio = _campus(
        session,
        "Statewide Pledge",
        _cite("https://a.example/ohio",
              "The company's statewide investment of $20 billion will cover several sites.",
              investment_usd=2e10),
    )  # fmt: skip
    own = _campus(
        session,
        "Own Clause",
        _cite("https://a.example/own",
              "The $600 million campus will open in 2027. The state calls the programme its "
              "largest.", investment_usd=6e8),
    )  # fmt: skip
    plain = _campus(
        session,
        "Plain Campus",
        _cite("https://a.example/plain", "The $900 million campus was approved.",
              investment_usd=9e8),
    )  # fmt: skip

    assert _ids(evaluate(session, {"check": "scope_words"})) == {ohio.id}
    sentence = {"check": "scope_words", "params": {"where": "sentence"}}
    assert _ids(evaluate(session, sentence)) == {ohio.id, own.id}
    own_words = {"check": "scope_words", "params": {"words": "approved"}}
    assert _ids(evaluate(session, own_words)) == {plain.id}


def test_the_money_kinds_split_what_the_money_reader_refuses(session):
    bought = _campus(
        session,
        "Bought Site",
        _cite("https://a.example/bought",
              "Acme has agreed to acquire the 40-acre site for $58 million.",
              investment_usd=5.8e7),
    )  # fmt: skip
    loan = _campus(
        session,
        "Loan Site",
        _cite("https://a.example/loan",
              "DataBank secured $2.0 billion in construction financing for the campus.",
              investment_usd=2e9),
    )  # fmt: skip
    guess = _campus(
        session,
        "Guess Site",
        _cite("https://a.example/guess", "Epoch AI estimates the campus will cost $9 billion.",
              investment_usd=9e9),
    )  # fmt: skip
    own = _campus(
        session,
        "Own Estimate",
        _cite("https://a.example/own-estimate", "The developer's estimated cost is $900 million.",
              investment_usd=9e8),
    )  # fmt: skip
    land = _campus(
        session,
        "Land Site",
        _cite("https://a.example/land",
              "The $500 million campus sits on land the company bought in 2021.",
              investment_usd=5e8),
    )  # fmt: skip

    assert _ids(evaluate(session, {"check": "purchase"})) == {bought.id}
    assert _ids(evaluate(session, {"check": "financing"})) == {loan.id}
    assert _ids(evaluate(session, {"check": "estimate"})) == {guess.id}
    assert _ids(evaluate(session, {"check": "kind"})) == {bought.id, loan.id, guess.id}
    words = {"reading": "words"}
    assert _ids(evaluate(session, {"check": "purchase", "params": words})) == {bought.id, land.id}
    assert {guess.id, own.id} <= _ids(evaluate(session, {"check": "estimate", "params": words}))


def test_per_mw_weighs_the_investment_against_the_planned_capacity(session):
    programme = _campus(
        session,
        "Programme Share",
        _cite("https://a.example/programme", "The 100 MW campus is part of a $100 billion plan.",
              investment_usd=1e11, mw_planned=100.0),
    )  # fmt: skip
    normal = _campus(
        session,
        "Normal Build",
        _cite("https://a.example/normal", "The 100 MW campus will cost $1 billion.",
              investment_usd=1e9, mw_planned=100.0),
    )  # fmt: skip
    small = _campus(
        session,
        "Small Hall",
        _cite("https://a.example/small", "The 2 MW hall will cost $10 billion.",
              investment_usd=1e10, mw_planned=2.0),
    )  # fmt: skip

    assert _ids(evaluate(session, {"check": "per_mw"})) == {programme.id}
    tighter = {"check": "per_mw", "params": {"hi": "5m"}}
    assert _ids(evaluate(session, tighter)) == {programme.id, normal.id}
    assert _ids(evaluate(session, {"check": "per_mw", "params": {"min_mw": 1}})) == {
        programme.id,
        small.id,
    }
    on_capacity = {"check": "per_mw", "fields": ["mw_planned"]}
    assert _ids(evaluate(session, on_capacity)) == {programme.id}


def test_secondhand_names_a_directory_only_where_nothing_else_stands(session):
    listed = _campus(
        session,
        "Listed Campus",
        _cite("https://www.datacenterhawk.com/listing/1", "The 300 MW campus in the listing.",
              mw_planned=300.0),
    )  # fmt: skip
    reported = _campus(
        session,
        "Reported Campus",
        _cite("https://news.example/report", "The 200 MW campus was approved.",
              mw_planned=200.0),
    )  # fmt: skip
    both = _campus(
        session,
        "Both Campus",
        _cite("https://www.datacenterhawk.com/listing/2", "The 150 MW campus in the listing.",
              mw_planned=150.0),
        _cite("https://news.example/both", "The 150 MW campus was approved.", mw_planned=150.0),
    )  # fmt: skip

    rule = {"check": "secondhand", "fields": ["mw_planned"]}
    assert _ids(evaluate(session, rule)) == {listed.id}, "a report beside the listing stands"
    wider = {**rule, "params": {"domains": "https://www.news.example/"}}
    assert _ids(evaluate(session, wider)) == {listed.id, reported.id, both.id}


def test_a_repeat_of_a_figure_ruled_a_misreading_is_named(session):
    louisa = _campus(
        session,
        "Echo Campus",
        _cite("https://a.example/county",
              "AWS is planning an $11 billion investment to establish two data center campuses",
              investment_usd=11e9),
        _cite("https://a.example/repeat",
              "Louisa County is excited about AWS's $11 billion investment there",
              investment_usd=11e9),
    )  # fmt: skip
    ruled = next(s for s in louisa.sources if s.url.endswith("/county"))
    _rule_out(ruled, "investment_usd", "misread", "2026-11-01")
    session.commit()

    got = evaluate(session, {"check": "repeat_ruled_out"})
    assert [(t.project_id, t.lands) for t in got.touched] == [(louisa.id, "empty")]
    superseded_only = {"check": "repeat_ruled_out", "params": {"reasons": "superseded"}}
    assert _ids(evaluate(session, superseded_only)) == set()

    _rule_out(ruled, "investment_usd", "misread", "2026-11-20")  # after the repeat was read
    session.commit()
    assert _ids(evaluate(session, {"check": "repeat_ruled_out"})) == set()
    anytime = {"check": "repeat_ruled_out", "params": {"after_ruling": False}}
    assert _ids(evaluate(session, anytime)) == {louisa.id}


def test_kilowatts_names_a_capacity_far_above_the_campus_s_other_figures(session):
    englewood = _campus(
        session,
        "Englewood Expansion",
        _cite("https://a.example/eng-1", "The 11 MW campus opened in 2020.", mw_planned=11.0),
        _cite("https://a.example/eng-2", "The campus now runs 6,750 MW.", mw_built=6750.0),
    )  # fmt: skip
    hall = _campus(
        session,
        "Big Campus",
        _cite("https://a.example/big-1", "The 1,000 MW campus is planned.", mw_planned=1000.0),
        SourceRecord(
            url="https://a.example/big-2",
            source_type="trade_press",
            excerpt="Building A is 5 MW.",
            claims={"mw_planned": 5.0},
            quotes={"mw_planned": "Building A is 5 MW."},
            claim_meta={"mw_planned": {"scope": "building"}},
            fetched_at=FETCHED,
        ),
    )  # fmt: skip
    lone = _campus(
        session,
        "Lone Giant",
        _cite("https://a.example/lone", "The campus will be 9,000 MW.", mw_planned=9000.0),
    )  # fmt: skip

    got = evaluate(session, {"check": "kilowatts"})
    assert _ids(got) == {englewood.id}
    assert [t.field for t in got.touched] == ["mw_built"]
    assert hall.mw_planned == 1000.0, "one building's figure is not the campus's"
    ceiling = {"check": "kilowatts", "params": {"ceiling": "8k"}}
    assert _ids(evaluate(session, ceiling)) == {englewood.id, lone.id}


def test_the_same_figure_on_another_campus_of_the_company_is_named(session):
    first = _campus(
        session,
        "Pledge North",
        _cite("https://a.example/north", "Big Co will invest $20 billion in the state.",
              investment_usd=2e10),
        company="Big Co", state="OH",
    )  # fmt: skip
    second = _campus(
        session,
        "Pledge South",
        _cite("https://a.example/south", "Big Co will invest $20 billion in the state.",
              investment_usd=2e10),
        company="Big Co", state="OH",
    )  # fmt: skip
    other = _campus(
        session,
        "Neighbour Campus",
        _cite("https://a.example/neighbour", "The campus will cost $20 billion.",
              investment_usd=2e10),
        company="Small Co", state="OH",
    )  # fmt: skip
    _campus(
        session,
        "Pledge West",
        _cite("https://a.example/west", "The campus will cost $1 billion.", investment_usd=1e9),
        company="Big Co", state="TX",
    )  # fmt: skip

    assert _ids(evaluate(session, {"check": "same_figure_elsewhere"})) == {first.id, second.id}
    in_state = {"check": "same_figure_elsewhere", "params": {"within": "state"}}
    assert _ids(evaluate(session, in_state)) == {first.id, second.id, other.id}


def test_a_first_announced_date_after_a_milestone_on_the_row_is_named(session):
    listed = _campus(
        session,
        "Listing Date",
        _cite("https://a.example/listing", "First reported June 2025.",
              first_announced="2025-06-01"),
        events=[EventRecord(dt.date(2024, 3, 1), "groundbreaking", "Broke ground",
                            source_url="https://a.example/listing",
                            quote="The company broke ground in March 2024.")],
    )  # fmt: skip
    _campus(
        session,
        "Fine Date",
        _cite("https://a.example/fine", "Announced in May 2025.", first_announced="2025-05-01"),
        events=[EventRecord(dt.date(2025, 6, 1), "groundbreaking", "Broke ground",
                            source_url="https://a.example/fine",
                            quote="The company broke ground in June 2025.")],
    )  # fmt: skip

    assert _ids(evaluate(session, {"check": "date_after_events"})) == {listed.id}
    generous = {"check": "date_after_events", "params": {"slack_days": 500}}
    assert _ids(evaluate(session, generous)) == set()


# --- what the counts say --------------------------------------------------------------


def test_hold_counts_as_empty_while_it_waits_and_flag_changes_nothing(session):
    _scenario(session)
    empty, hold, flag = (
        evaluate(session, {"check": "hedge", "action": action}).fields["investment_usd"]
        for action in ("empty", "hold", "flag")
    )
    assert (hold.fixed, hold.lost, len(hold.emptied), len(hold.changed)) == (
        empty.fixed,
        empty.lost,
        len(empty.emptied),
        len(empty.changed),
    )
    assert (flag.fixed, flag.lost, flag.emptied, flag.changed) == (0, 0, [], [])
    assert len(flag.touched) == len(empty.touched) == 5
    assert flag.keyed == {"wrong": 1, "right": 1}, "the guess the key empties, the filing it keeps"
    assert flag.still_wrong == 3


def test_the_estimate_stretches_the_share_right_on_the_key_over_all_it_touches(session):
    from tracker import answer_key

    _scenario(session)
    got = evaluate(session, {"check": "hedge"})
    found = got.estimate
    # Five touched; two on the key: the guess (wrong, the key says empty), the filing (right).
    assert (found["touched"], found["answers"], found["right_answers"]) == (5, 2, 1)
    assert found["right"] == pytest.approx(2.5) and found["share"] == pytest.approx(0.5)
    low, high = answer_key.wilson(1, 2)
    assert (found["low"], found["high"]) == pytest.approx((5 * low, 5 * high))
    assert "estimate" in found["note"]

    nothing_keyed = evaluate(session, {"check": "wide", "fields": ["mw_planned"]}).estimate
    assert nothing_keyed["right"] is None and nothing_keyed["touched_without_answers"] == 1

    both = evaluate(session, {"check": "either", "fields": ["investment_usd", "mw_planned"]})
    assert both.estimate["touched"] == 6 and both.estimate["touched_without_answers"] == 1
    assert both.estimate["share"] is None, "fields right at different rates are not pooled"


def test_a_sample_names_row_field_value_and_sentence_the_same_way_each_time(session):
    _scenario(session)
    one = evaluate(session, {"check": "hedge"}, sample=3)
    again = evaluate(session, {"check": "hedge"}, sample=3)
    assert len(one.sample) == 3
    assert [t.as_json() for t in one.sample] == [t.as_json() for t in again.sample]
    touched = {t.project_id for t in one.touched}
    for t in one.sample:
        assert t.project_id in touched and t.field == "investment_usd"
        assert t.value and 0 < len(t.quote) <= 200 and t.lands in ("empty", "other")
    assert evaluate(session, {"check": "hedge"}, sample=0).sample == []
    assert len(evaluate(session, {"check": "hedge"}, sample=50).sample) == 5


# --- a rule --------------------------------------------------------------------------


def test_a_rule_is_typed_and_a_wrong_one_is_refused_in_words():
    rule = parse_rule(
        {"check": "per_mw", "params": {"hi": "50m", "min_mw": "10"}, "action": "flag"}
    )
    assert rule.params == {"lo": 300_000.0, "hi": 50_000_000.0, "min_mw": 10.0}
    assert (rule.action, rule.fields, rule.label) == (
        "flag",
        ("investment_usd",),
        "per_mw (hi=50,000,000, min_mw=10)",
    )
    assert parse_rule('{"check": "kilowatts"}').fields == ("mw_planned", "mw_built")
    repeat = parse_rule({"check": "repeat_ruled_out", "params": {"after_ruling": "no"}})
    assert repeat.params["after_ruling"] is False
    assert parse_rule(Rule("hedge")) == Rule("hedge", {}, "empty", ("investment_usd",))
    # The first five run on any field a claim owns, as they always did.
    assert parse_rule({"check": "kind", "fields": ["mw_planned"]}).fields == ("mw_planned",)

    for bad, said in [
        ({"check": "nonsense"}, "no check 'nonsense'"),
        ({"check": "per_mw", "params": {"ceiling": 1}}, "per_mw has no setting ceiling"),
        ({"check": "per_mw", "params": {"hi": "lots"}}, "hi is a number"),
        ({"check": "date_after_events", "params": {"slack_days": 1.5}}, "whole number"),
        ({"check": "same_figure_elsewhere", "params": {"within": "galaxy"}}, "within is one of"),
        ({"check": "hedge", "action": "delete"}, "no action 'delete'"),
        ({"check": "kilowatts", "fields": ["investment_usd"]}, "does not apply to"),
        ({"check": "hedge", "when": "now"}, "a rule has no when"),
        ("not json", "not JSON"),
    ]:
        with pytest.raises(ValueError, match=said):
            parse_rule(bad)


def test_every_check_has_a_plain_line_and_typed_defaults():
    for check in CHECKS.values():
        assert check.description.endswith(".") and len(check.description) < 200, check.name
        assert set(check.default_fields) <= set(check.fields)
        for p in check.params:
            assert p.coerce(p.default) == p.default, f"{check.name}.{p.name}"
            assert p.help


def test_the_command_takes_a_rule_as_options_or_as_json_and_answers_the_same(engine, db_path):
    with session_scope(engine) as session:
        _scenario(session)
    runner = CliRunner()
    base = ["--db", str(db_path), "--json", "answers", "try"]
    by_options = runner.invoke(
        app, [*base, "hedge", "--action", "hold", "--field", "investment_usd", "--sample", "2"]
    )
    rule = {"check": "hedge", "action": "hold", "fields": ["investment_usd"]}
    by_json = runner.invoke(app, [*base, "--rule", json.dumps(rule), "--sample", "2"])
    assert by_options.exit_code == 0, by_options.output
    assert by_json.exit_code == 0, by_json.output
    got = json.loads(by_options.stdout)
    assert got == json.loads(by_json.stdout)
    assert got["rule"] == {**rule, "params": {}}
    assert (got["touched"], len(got["sample"])) == (5, 2)
    assert got["estimate"]["right"] == pytest.approx(2.5)
    assert got["answer_key"]["touched"] == {"right": 1, "imprecise": 0, "wrong": 1}
    counts = got["by_field"]["investment_usd"]
    assert (counts["touched"], counts["emptied"], counts["changed"], counts["flagged"]) == (
        5,
        3,
        2,
        0,
    )
    assert {"project_id", "field", "value", "quote", "lands", "key"} <= set(got["sample"][0])

    per_mw = runner.invoke(app, [*base, "per_mw", "--param", "hi=1m", "--param", "lo=1k"])
    assert per_mw.exit_code == 0, per_mw.output
    assert json.loads(per_mw.stdout)["rule"]["params"] == {"lo": 1e3, "hi": 1e6, "min_mw": 5.0}

    for args in (
        [],
        ["hedge", "--rule", json.dumps(rule)],
        ["--rule", json.dumps(rule), "--param", "x=1"],
        ["hedge", "--param", "nokey"],
        ["per_mw", "--param", "ceiling=1"],
        ["--rule", "{not json"],
        ["hedge", "--action", "delete"],
    ):
        refused = runner.invoke(app, ["--db", str(db_path), "answers", "try", *args])
        assert refused.exit_code != 0, args


def test_the_text_says_what_hold_and_flag_do_and_how_sure_the_estimate_is(engine, db_path):
    with session_scope(engine) as session:
        _scenario(session)
    runner = CliRunner()

    def text(*args):
        result = runner.invoke(app, ["--db", str(db_path), "answers", "try", *args])
        assert result.exit_code == 0, result.output
        return " ".join(result.stdout.split())

    held = text("hedge", "--action", "hold")
    assert "held for a ruling" in held and "5 of 8 stored values would wait" in held
    assert "about 2 of the 5 are right" in held or "about 3 of the 5 are right" in held
    assert "an estimate from 2 answers, not a count" in held
    flagged = text("hedge", "--action", "flag")
    assert "it changes nothing. It flags 5 of 8 stored values" in flagged
    assert "The one value it touches is not on the answer key" in text(
        "wide", "--field", "mw_planned"
    )


def test_list_alone_prints_every_check_with_its_settings(engine, db_path):
    runner = CliRunner()
    shown = runner.invoke(app, ["--db", str(db_path), "answers", "try", "--list"])
    assert shown.exit_code == 0, shown.output
    for check in CHECKS.values():
        assert check.name in shown.stdout and check.description[:40] in shown.stdout
        for p in check.params:
            assert f"--param {p.name}=" in shown.stdout
    for action in check_registry.ACTIONS:
        assert action in shown.stdout

    described = runner.invoke(app, ["--db", str(db_path), "--json", "answers", "try", "--list"])
    got = json.loads(described.stdout)
    assert [c["name"] for c in got["checks"]] == list(CHECKS)
    assert set(got["actions"]) == {"empty", "hold", "flag"}
    per_mw = next(c for c in got["checks"] if c["name"] == "per_mw")
    assert {p["name"]: p["default"] for p in per_mw["params"]} == {
        "lo": 300_000.0,
        "hi": 60_000_000.0,
        "min_mw": 5.0,
    }


# --- nothing is written --------------------------------------------------------------


def test_trying_every_check_writes_nothing(engine, db_path, logical_snapshot):
    with session_scope(engine) as session:
        rows = _scenario(session)
        louisa = rows["louisa"]
        _rule_out(next(iter(louisa.sources)), "investment_usd", "misread", "2026-11-01")
    before = logical_snapshot(db_path)

    runner = CliRunner()
    for name in CHECKS:
        for action in check_registry.ACTIONS:
            rule = json.dumps({"check": name, "action": action})
            result = runner.invoke(app, ["--db", str(db_path), "answers", "try", "--rule", rule])
            assert result.exit_code == 0, (name, action, result.output)
    result = runner.invoke(
        app, ["--db", str(db_path), "--json", "answers", "try", "either", "--list"]
    )
    assert result.exit_code == 0, result.output
    assert logical_snapshot(db_path) == before

    with session_scope(engine, commit=False) as session:
        for name in CHECKS:
            evaluate(session, {"check": name, "action": "hold"})
        assert not (session.new or session.dirty or session.deleted)
