"""The judge (`tracker/judge.py`): what it is shown, how it is asked, and what the nightly
check does with the answer or without one.

The text is held word for word: the model was taught on it, so a change that reads as harmless
here is a change to what it sees. Teach it again before changing `GOLDEN`.
"""

from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

import httpx
import pytest
import respx
from typer.testing import CliRunner

from tests.test_swapcheck import NIGHT, _began, _row, _waiting
from tracker import judge, swapcheck
from tracker.cli import app
from tracker.config import get_settings
from tracker.upsert import claims_by_field

ASKED = "http://127.0.0.1:11434/api/generate"
MODEL = "a-judge:1"


def _cited(url, value, quote, **more):
    held = {
        "id": 1, "url": url, "source_type": "trade_press", "claims": json.dumps({"mw_planned": value}),
        "quotes": json.dumps({"mw_planned": quote} if quote else {}), "claim_meta": None,
        "fields": "mw_planned", "fetched_at": dt.datetime(2026, 12, 20, 4), "published_at": None,
        "extractor": "crawl", "unconfirmed_fields": None, "unconfirmed_reasons": None,
        "rulings": None,
    }  # fmt: skip
    return SimpleNamespace(**held | more)


CAMPUS = SimpleNamespace(
    name="Dry Lake", company="Someone", city="Reno", county="Washoe County", state="NV",
    phase="construction", mw_planned=45.0, mw_built=None, investment_usd=1.25e9,
    expected_online="2027-01-01", first_announced=None, customer=None,
)  # fmt: skip
CITED = [
    _cited(
        "https://www.old.example/a", 300.0, "The campus will draw 300 megawatts at full build.",
        published_at=dt.datetime(2026, 3, 4), fetched_at=dt.datetime(2026, 3, 5),
    ),
    _cited(
        "https://new.example/b", 45.0, "The  first building,\nrated at 45 MW, opens in 2027.",
        published_at=dt.datetime(2026, 12, 19),
    ),
    _cited("https://third.example/c", 520.0, None, unconfirmed_fields="mw_planned"),
]  # fmt: skip
PAGES = {
    "https://new.example/b": "Dry Lake grows Reno. Work began in May. "
    "The first building, rated at 45 MW, opens in 2027. Two more follow."
}
GOLDEN = """\
CAMPUS Dry Lake | Someone | Reno, Washoe County, NV
ROW investment_usd=$1.25 billion, phase=construction, expected_online=2027-01-01
FIELD mw_planned (planned megawatts of the whole campus)
OLD VALUE 300 MW (1 publisher)
NEW VALUE 45 MW (1 publisher; night of 2026-12-20)
BEHIND THE NEW VALUE: The first building, rated at 45 MW, opens in 2027.
PAGE: Dry Lake grows Reno. Work began in May. The first building, rated at 45 MW, opens in \
2027. Two more follow. | Dry Lake grows Reno. Work began in May. [...] Two more follow.
BEHIND THE OLD VALUE: The campus will draw 300 megawatts at full build.
STATEMENTS ON FILE (3 in all):
- other 520 MW [set aside] | third.example (trade_press) published ? read 2026-12-20: no sentence
- NEW 45 MW | new.example (trade_press) published 2026-12-19 read 2026-12-20: The first \
building, rated at 45 MW, opens in 2027.
- OLD 300 MW | old.example (trade_press) published 2026-03-04 read 2026-03-05: The campus \
will draw 300 megawatts at full build."""


def _text(before, after):
    claims = claims_by_field(CITED)["mw_planned"]
    return judge.pack(CAMPUS, "mw_planned", before, after, claims, NIGHT, PAGES.get)


def test_the_text_is_the_one_the_model_was_taught_on():
    assert _text(300.0, 45.0) == GOLDEN
    assert judge.ASK == "\n\nIs the new value right for this campus? The new value is"
    assert (judge.YES, judge.NO) == (" right", " wrong")


def test_the_other_way_round_the_two_sides_change_places_and_nothing_else():
    there, back = _text(300.0, 45.0).splitlines(), _text(45.0, 300.0).splitlines()
    assert back[3:5] == ["OLD VALUE 45 MW (1 publisher)", there[3].replace("OLD", "NEW")[:-1]
                         + "; night of 2026-12-20)"]  # fmt: skip
    assert back[5] == there[7].replace("OLD", "NEW")
    assert [x[2:5] for x in back[-3:]] == ["oth", "OLD", "NEW"]


def test_no_text_outgrows_the_room_the_server_gives_it():
    """Cut without a word, the text would lose its question."""
    long = "The campus of 45 megawatts " + "and more words " * 400
    many = [
        _cited(
            f"https://s{i}.example/a", 45.0 if i % 2 else 300.0, f"{i} {long}",
            fetched_at=dt.datetime(2026, 1, 1) + dt.timedelta(days=i),
        )
        for i in range(60)
    ]  # fmt: skip
    claims = claims_by_field(many)["mw_planned"]
    text = judge.pack(CAMPUS, "mw_planned", 300.0, 45.0, claims, NIGHT, lambda _: long * 9)
    assert len(text) < 3 * judge.CONTEXT  # about four letters a token
    assert text.count("\n- NEW") == text.count("\n- OLD") == judge.SHOWN


# --- asking ----------------------------------------------------------------------------------


def _says(right, wrong, *others):
    words = [{"token": w, "logprob": v} for w, v in ((" right", right), (" wrong", wrong)) if v]
    words += [{"token": w, "logprob": v} for w, v in others]
    return httpx.Response(200, json={"response": " right", "logprobs": [{"top_logprobs": words}]})


@respx.mock
def test_the_answer_is_the_odds_between_two_words_with_nothing_generated():
    route = respx.post(ASKED).mock(return_value=_says(-0.2, -1.7, (" not", -6.0)))
    assert judge.odds("TEXT", MODEL) == pytest.approx(1.5)
    sent = json.loads(route.calls.last.request.content)
    assert sent["prompt"] == "TEXT" + judge.ASK and sent["raw"] is True
    assert (sent["model"], sent["options"]["num_predict"]) == (MODEL, 1)
    assert sent["options"]["num_ctx"] == judge.CONTEXT


@respx.mock
def test_a_word_it_all_but_rules_out_counts_as_the_least_likely_of_those_it_gave():
    respx.post(ASKED).mock(return_value=_says(-0.01, None, (" the", -9.0), (" a", -7.0)))
    assert judge.odds("TEXT", MODEL) == pytest.approx(8.99)


@respx.mock
def test_the_leaning_is_the_new_value_less_the_old():
    def answer(request):
        prompt = json.loads(request.content)["prompt"]
        return _says(-0.5, -1.5) if "NEW VALUE 45 MW" in prompt else _says(-0.1, -3.1)

    respx.post(ASKED).mock(side_effect=answer)
    claims = claims_by_field(CITED)["mw_planned"]
    got = judge.leaning(CAMPUS, "mw_planned", 300.0, 45.0, claims, NIGHT, MODEL, page=PAGES.get)
    assert got == pytest.approx(1.0 - 3.0)


@respx.mock
@pytest.mark.parametrize(
    "answer",
    [
        httpx.ConnectError("refused"),
        httpx.ReadTimeout("slow"),
        httpx.Response(404, json={"error": "model 'a-judge:1' not found"}),
        httpx.Response(500, text="out of memory"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"response": "x"}),
        httpx.Response(200, json={"logprobs": []}),
        httpx.Response(200, json={"logprobs": [{"top_logprobs": [{"token": "a", "logprob": -1}]}]}),
        _says(-2.0, -2.5, (" the", -0.5)),
    ],
    ids=[
        "down",
        "slow",
        "no model",
        "broken",
        "not json",
        "old server",
        "empty",
        "another model",
        "not taught",
    ],
)
def test_whatever_goes_wrong_is_one_kind_of_failure(answer):
    kind = {"side_effect": answer} if isinstance(answer, Exception) else {"return_value": answer}
    respx.post(ASKED).mock(**kind)
    with pytest.raises(judge.Unavailable):
        judge.odds("TEXT", MODEL)


def test_a_page_that_was_never_stored_is_no_page():
    assert judge.stored_page("https://nowhere.example/x") is None


# --- in the nightly check --------------------------------------------------------------------


def _weights(alone, slope=1.0):
    """The facts alone say `alone`; with the judge, only its leaning counts."""
    empty = {"names": [], "mean": [], "scale": [], "weights": [], "cut": 0.5}
    read = {"names": ["leaning"], "mean": [0.0], "scale": [1.0], "weights": [slope], "bias": 0.0}
    return {
        **empty,
        "bias": alone,
        "fitted": "2026-12-24",
        "judge": {"model": MODEL, "cut": 0.5} | read,
    }


@pytest.fixture
def judged(monkeypatch):
    """The judge switched on, and what it is asked and says under the test's control."""
    asked, says = [], []

    def leaning(project, name, before, after, claims, night, model, **_):
        asked.append((name, before, after, model))
        if isinstance(says[-1], Exception):
            raise says[-1]
        return says[-1]

    monkeypatch.setenv("TRACKER_JUDGE", "true")
    get_settings.cache_clear()
    monkeypatch.setattr(judge, "leaning", leaning)
    monkeypatch.setattr(swapcheck, "_drawn", lambda *_: False)
    return SimpleNamespace(asked=asked, says=says)


def _check(session, project, **was):
    return swapcheck.check(session, _began(project, **was), NIGHT, apply=True)


def test_a_value_the_judge_doubts_waits_whatever_the_facts_say(session, judged, monkeypatch):
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(alone=3.0))
    judged.says.append(-2.0)
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    report = _check(session, project, mw_planned=300.0)
    assert judged.asked == [("mw_planned", 300, 45, MODEL)]
    (decision,) = report.decisions
    assert (decision.action, decision.leaning, report.judge) == ("held", -2.0, MODEL)
    assert project.mw_planned == 300.0 and _waiting(project) == ["https://b.example/a"]


def test_a_value_the_judge_prefers_stands_whatever_the_facts_say(session, judged, monkeypatch):
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(alone=-3.0))
    judged.says.append(2.0)
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    assert _check(session, project, mw_planned=300.0).count("kept") == 1
    assert project.mw_planned == 45.0


def test_without_an_answer_the_facts_decide_and_it_is_not_asked_again(session, judged, monkeypatch):
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(alone=-3.0))
    judged.says.append(judge.Unavailable("ConnectError: refused"))
    one = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    two = _row(session, ("c.example", 700.0), ("d.example", 95.0), city="Elko")
    was = _began(one, mw_planned=300.0) | _began(two, mw_planned=700.0)
    report = swapcheck.check(session, was, NIGHT, apply=True)
    assert len(judged.asked) == 1 and report.silent == "ConnectError: refused"
    assert [(d.action, d.leaning) for d in report.decisions] == [("held", None)] * 2


def test_the_database_is_not_locked_while_it_thinks(session, judged, monkeypatch):
    """The console waits five seconds for a write; the judge takes longer over a night."""
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(alone=3.0))
    locked = []

    def leaning(*_, **__):
        locked.append(session.connection().connection.driver_connection.in_transaction)
        return -2.0

    monkeypatch.setattr(judge, "leaning", leaning)
    one = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    two = _row(session, ("c.example", 700.0), ("d.example", 95.0), city="Elko")
    was = _began(one, mw_planned=300.0) | _began(two, mw_planned=700.0)
    assert swapcheck.check(session, was, NIGHT, apply=True).count("held") == 2
    assert locked == [False, False]


def test_it_is_not_asked_where_its_answer_could_change_nothing(session, judged, monkeypatch):
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(alone=-3.0))
    judged.says.append(-9.0)
    stage = _row(session, ("a.example", "announced"), ("b.example", "construction"), field="phase")
    backed = _row(
        session, ("c.example", 300.0), ("d.example", 45.0), ("e.example", 45.0), city="Elko"
    )
    was = _began(stage, phase="announced") | _began(backed, mw_planned=300.0)
    report = swapcheck.check(session, was, NIGHT, apply=True)
    assert judged.asked == [] and [d.action for d in report.decisions] == ["kept", "kept"]


def test_switched_off_it_is_never_asked(session, judged, monkeypatch):
    monkeypatch.setenv("TRACKER_JUDGE", "false")
    get_settings.cache_clear()
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(alone=-3.0))
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    report = _check(session, project, mw_planned=300.0)
    assert judged.asked == [] and report.judge == "" and report.count("held") == 1


def test_the_log_and_the_command_say_what_the_judge_had_to_do_with_it(
    session, judged, monkeypatch, tmp_path
):
    monkeypatch.setattr(swapcheck, "model", lambda: _weights(alone=3.0))
    judged.says.append(-2.0)
    project = _row(session, ("a.example", 300.0), ("b.example", 45.0))
    report = _check(session, project, mw_planned=300.0)
    swapcheck.write_log(tmp_path, report, NIGHT)
    line = json.loads((tmp_path / swapcheck.LOG).read_text(encoding="utf-8"))
    assert (line["leaning"], line["judge"]) == (-2.0, MODEL)

    def shown(report):
        monkeypatch.setattr(swapcheck, "check", lambda *_, **__: report)
        old = tmp_path / "tracker.backup-overnight-20261220-180123.db"
        old.touch()
        monkeypatch.setattr("tracker.changes._snapshot_rows", lambda _: {})
        db = session.get_bind().url.database
        args = ["--db", db, "checks", "swaps", "--against", str(old)]
        return CliRunner().invoke(app, args, env={"COLUMNS": "200"}).output

    assert f"1 of them read by the judge ({MODEL})" in shown(report)
    report.silent = "HTTP 404: no such model"
    out = shown(report)
    assert "stopped after 1" in out and "HTTP 404: no such model" in out


@respx.mock
def test_a_judge_that_is_not_there_is_said_every_morning(monkeypatch, tmp_path):
    from tests.test_overnight import go, make

    monkeypatch.setattr(swapcheck, "model", lambda: _weights(alone=0.0))
    show = respx.post("http://127.0.0.1:11434/api/show")
    assert judge.missing() == "", "switched off, nobody misses it"
    monkeypatch.setenv("TRACKER_JUDGE", "true")
    get_settings.cache_clear()
    show.mock(return_value=httpx.Response(200, json={}))
    assert judge.missing() == ""
    show.mock(side_effect=httpx.ConnectError("refused"))
    assert judge.missing() == "its server does not answer (ConnectError)"
    show.mock(side_effect=None, return_value=httpx.Response(404, json={"error": "not found"}))
    assert judge.missing() == f"its server has no {MODEL}"

    for said, line in ((judge.missing, True), (lambda: "", False), (lambda: 1 / 0, False)):
        run = make(tmp_path)
        run.night.unjudged = said
        go(run)
        assert "how the news came in" in run.text, "a line that fails costs the report nothing"
        assert (f"THE JUDGE: its server has no {MODEL}" in run.text) is line


def test_the_packaged_weights_know_the_judge_they_were_fitted_to():
    weights = swapcheck.model()
    read = weights["judge"]
    assert sorted([*weights["names"], "leaning"]) == read["names"]
    assert read["model"].startswith("dc-judge:")
    facts = dict.fromkeys(weights["names"], 0.0)
    assert swapcheck.score(facts | {"leaning": 4.0}, read) > swapcheck.score(
        facts | {"leaning": -4.0}, read
    )
