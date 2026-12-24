"""The nightly copies of the database: old ones compressed, none lost, every one readable.

A copy is 310 MB and there were about 147, with nothing that thinned them. Compressing one
is the only thing in this project that removes a backup, so most of these are about what
must not happen: a copy that does not match, a run cut short, a full disk, a file the loop
did not make, one still in use.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from tests.test_overnight import go, make
from tracker import answer_key, changes, losses, overnight, snapshots, training
from tracker.cli import app
from tracker.db import discover_migrations, init_db, open_db, session_scope, take_snapshot
from tracker.models import AnswerKey, Project, Source
from tracker.night import analyst, doubts, guard

NOW = dt.datetime(2026, 12, 24, 23, 30)
runner = CliRunner()


def _taken(folder: Path, *days_ago: int) -> list[Path]:
    """A stand-in snapshot for each age, oldest last given last."""
    made = []
    for days in days_ago:
        path = folder / snapshots.name_at(NOW - dt.timedelta(days=days))
        path.write_bytes(f"the database {days} days ago ".encode() * 500)
        made.append(path)
    return made


@pytest.fixture
def few(monkeypatch):
    """The rule on age alone: a folder of a few files, not the loop's fourteen newest."""
    monkeypatch.setattr(snapshots, "PLAIN_KEPT", 1)


# --- which, and how ----------------------------------------------------------------------


def test_a_snapshot_over_two_weeks_old_is_compressed_and_nothing_else_is(tmp_path, few):
    month, fortnight, recent, tonight = _taken(tmp_path, 30, 15, 13, 0)
    by_hand = tmp_path / "tracker.backup-before-purge-20260812.db"
    near_miss = tmp_path / "tracker.backup-overnight-20260812-180001.db.bak"
    by_hand.write_bytes(b"kept by a person")
    near_miss.write_bytes(b"not the loop's name")
    held = {p.name: p.read_bytes() for p in (month, fortnight, recent, tonight)}
    stamps = month.stat().st_mtime_ns

    [said] = snapshots.pack_old(tmp_path, NOW)

    assert said.startswith("compressed 2 snapshot(s) over 14 days old: ")
    left = {month.name + ".gz", fortnight.name + ".gz", recent.name, tonight.name}
    assert {p.name for p in tmp_path.iterdir()} == left | {by_hand.name, near_miss.name}
    for path in (month, fortnight):
        packed = path.with_name(path.name + ".gz")
        assert gzip.decompress(packed.read_bytes()) == held[path.name]
    assert month.with_name(month.name + ".gz").stat().st_mtime_ns == stamps, "its own date"
    assert snapshots.pack_old(tmp_path, NOW) == [], "and not a second time"


def test_the_newest_fourteen_stay_as_they_are_however_old(tmp_path):
    """After nights that did not run they reach further back than two weeks, and the
    morning analyst opens that many for each question it asks."""
    assert snapshots.PLAIN_KEPT >= analyst.SNAPSHOTS_SHOWN
    made = _taken(tmp_path, *range(60, 60 - snapshots.PLAIN_KEPT - 2, -1))
    snapshots.pack_old(tmp_path, NOW)
    assert [p.is_file() for p in made] == [False, False] + [True] * snapshots.PLAIN_KEPT


def test_a_copy_that_does_not_match_costs_nothing(tmp_path, few, monkeypatch):
    old, _new = _taken(tmp_path, 30, 0)
    held = old.read_bytes()
    real = gzip.open

    def short(path, *args, **kwargs):  # a disk that gives back less than it took
        stream = real(path, *args, **kwargs)
        stream.read(1)
        return stream

    monkeypatch.setattr(snapshots.gzip, "open", short)
    [said] = snapshots.pack_old(tmp_path, NOW)
    assert "does not match it" in said and said.startswith(f"left {old.name} as it is")
    assert old.read_bytes() == held
    assert [p.name for p in sorted(tmp_path.iterdir())] == [old.name, _new.name]


def test_a_run_cut_short_leaves_the_snapshot_and_the_next_does_it_again(tmp_path, few, monkeypatch):
    old, _new = _taken(tmp_path, 30, 0)
    held = old.read_bytes()

    def killed(*_args):
        raise overnight.Stopped(15)

    with monkeypatch.context() as m:
        m.setattr(snapshots.os, "fsync", killed)
        with pytest.raises(overnight.Stopped):
            snapshots.pack_old(tmp_path, NOW)
    assert old.read_bytes() == held and len(list(tmp_path.iterdir())) == 2, "nothing half done"

    # Killed between naming the copy and removing the original: both are there.
    snapshots.pack(old)
    old.write_bytes(held)
    assert snapshots.nightly(tmp_path)[0] == old, "listed once, as itself"
    snapshots.pack_old(tmp_path, NOW)
    assert not old.exists()
    with snapshots.opened(old) as plain:
        assert plain.read_bytes() == held


def test_a_disk_with_no_room_for_both_stops_it(tmp_path, few, monkeypatch):
    old, older = _taken(tmp_path, 30, 31)
    _taken(tmp_path, 0)
    room = SimpleNamespace(free=old.stat().st_size - 1)
    monkeypatch.setattr(snapshots.shutil, "disk_usage", lambda _folder: room)
    [said] = snapshots.pack_old(tmp_path, NOW)
    assert said.startswith(f"stopped at {older.name}: the disk has no room")
    assert old.is_file() and older.is_file()


def test_a_snapshot_with_changes_beside_it_is_left(tmp_path, few):
    """Somebody opened it for writing: the file alone is no longer the whole of it."""
    old, _new = _taken(tmp_path, 30, 0)
    old.with_name(old.name + "-wal").write_bytes(b"not folded in")
    [said] = snapshots.pack_old(tmp_path, NOW)
    assert "has changes beside it" in said and old.is_file()


# --- every reader, by the name it was taken under ------------------------------------------


@pytest.fixture
def night(tmp_path, migrated_copy):
    """A database, and its snapshot from a month ago with other figures in it."""
    db = migrated_copy(tmp_path / "data" / "tracker.db")
    url = "https://news.example/abilene"
    with session_scope(open_db(db, readonly=False)) as session:
        project = Project(
            name="Abilene", company="Crusoe", state="TX", city="Abilene", phase="construction",
            dedup_key="crusoe|city:abilene|TX", confidence=2, mw_planned=100.0, investment_usd=10**9,
        )  # fmt: skip
        session.add(project)
        session.flush()
        source = Source(
            project_id=project.id, url=url, source_type="trade_press", fields="investment_usd",
            claims=json.dumps({"investment_usd": 10**9}),
            quotes=json.dumps({"investment_usd": "a $1 billion campus"}),
        )  # fmt: skip
        session.add(source)
        session.add(
            AnswerKey(project_id=project.id, field="mw_planned", value="100", status="verified", method="t")
        )  # fmt: skip
        pid = project.id
    folder = tmp_path / "backups"
    folder.mkdir()
    snapshot = folder / snapshots.name_at(NOW - dt.timedelta(days=30))
    assert take_snapshot(db, snapshot) == []
    with session_scope(open_db(db, readonly=False)) as session:
        project = session.get(Project, pid)
        project.mw_planned, project.investment_usd = 900.0, None
        source = session.query(Source).one()
        source.claims, source.quotes, source.fields = "{}", None, ""
    return SimpleNamespace(db=db, folder=folder, snapshot=snapshot, pid=pid)


def _read_by_all(night) -> dict[str, object]:
    """What each reader of a snapshot makes of the one from a month ago."""
    path, pid = night.snapshot, night.pid
    with session_scope(open_db(night.db), commit=False) as session:
        lost, _todo = losses.find(path, session, article=lambda _url: None)
        return {
            "changes": [(c.field, c.before, c.after) for c in changes.diff(path, session).values],
            "losses": [(loss.field, loss.outcome) for loss in lost.losses],
            "answers": answer_key.snapshot_rows(path)[pid]["mw_planned"],
            "moved": [(m.was, m.now) for m in answer_key.compare(session, answer_key.snapshot_rows(path))],
            "guard": guard.check(night.db, path, path).as_json(),
            "analyst": analyst.snapshot_value(path, pid, "mw_planned"),
            "review": analyst._accuracy(night.db, path, NOW.astimezone()).summary(),
            "doubts": [c.as_json() for c in doubts.changed(night.db, path, night=NOW.date())],
            "history": training.history(night.folder, {pid})[(pid, "mw_planned")],
        }  # fmt: skip


def test_every_reader_reads_a_compressed_snapshot_as_it_read_the_plain_one(night, few):
    plain = _read_by_all(night)
    assert ("mw_planned", 100, 900) in plain["changes"], "the fixture has something to find"
    assert plain["moved"] == [("right", "wrong")] and plain["losses"]
    assert "1 stopped being right" in plain["review"] and plain["doubts"]

    _taken(night.folder, 0)
    snapshots.pack_old(night.folder, NOW)
    assert not night.snapshot.exists() and snapshots.find(night.snapshot).suffix == ".gz"
    packed = _read_by_all(night)
    assert packed == plain


def test_the_commands_take_a_snapshot_by_its_old_name(night, few):
    _taken(night.folder, 0)
    snapshots.pack_old(night.folder, NOW)
    commands = (["changes"], ["losses"], ["answers"], ["director", "guard"], ["checks", "swaps"])
    for command in commands:
        done = runner.invoke(
            app, ["--db", str(night.db), *command, "--against", str(night.snapshot)]
        )
        assert done.exit_code == 0, (command, done.output)
    gone = night.folder / "tracker.backup-overnight-20200101-000000.db"
    done = runner.invoke(app, ["--db", str(night.db), "changes", "--against", str(gone)])
    assert done.exit_code != 0 and "no snapshot at" in done.output


def test_a_night_is_found_by_its_snapshot_whichever_form_it_is_in(tmp_path, few):
    folder = tmp_path / "backups"
    db = tmp_path / "repo" / "data" / "tracker.db"
    folder.mkdir()
    db.parent.mkdir(parents=True)
    old, _new = _taken(folder, 30, 0)
    began = f"{NOW - dt.timedelta(days=30, minutes=2):%Y%m%d-%H%M%S}"
    assert analyst.first_snapshot(db, began) == old
    week = guard.week_old(folder, NOW - dt.timedelta(days=23))
    snapshots.pack_old(folder, NOW)
    packed = old.with_name(old.name + ".gz")
    assert analyst.first_snapshot(db, began) == packed
    assert (week, guard.week_old(folder, NOW - dt.timedelta(days=23))) == (old, packed)
    assert training.snapshot_nights(folder)[0] == ("2026-11-24", packed)


def test_an_unpacked_copy_lasts_as_long_as_it_is_read(tmp_path):
    [old] = _taken(tmp_path, 30)
    held = old.read_bytes()
    packed = snapshots.pack(old)
    for name in (old, packed):
        with snapshots.opened(name) as plain:
            assert plain.read_bytes() == held and plain.name == old.name
        assert not plain.exists()
    packed.unlink()
    with pytest.raises(FileNotFoundError, match="no snapshot at"), snapshots.opened(old):
        pass


def test_a_snapshot_from_before_a_migration_can_still_be_scored(tmp_path, migrated_copy):
    """`tracker answers --against` opened a snapshot as the live database is opened, and so
    refused every one taken before the newest migration, the night after each migration."""
    before = tmp_path / "before.db"
    engine, _ = init_db(before, migrations=discover_migrations()[:-1])
    engine.dispose()
    con = sqlite3.connect(before)
    con.execute(
        "INSERT INTO project (id, name, company, city, state, dedup_key, mw_planned, expected_online)"
        " VALUES (7, 'n', 'c', 'x', 'TX', 'k', 300, '2027-06-01')"
    )
    con.commit()
    con.close()
    held = answer_key.snapshot_rows(before)[7]
    assert held["mw_planned"][0] == 300 and held["expected_online"][0] == dt.date(2027, 6, 1)
    db = migrated_copy(tmp_path / "now.db")
    for command in (["answers"], ["director", "guard"], ["checks", "swaps"]):
        done = runner.invoke(app, ["--db", str(db), *command, "--against", str(before)])
        assert done.exit_code == 0, (command, done.output)


# --- when -----------------------------------------------------------------------------------


def test_the_night_compresses_last_and_a_failure_costs_it_nothing(tmp_path):
    run = make(tmp_path)
    asked: list[Path] = []
    order: list[int] = []

    def pack(folder: Path) -> list[str]:
        asked.append(folder)
        order.append(len(run.stub.calls))
        return ["compressed 1 snapshot(s) over 14 days old: 0.31 GB to 0.07 GB"]

    run.night.pack = pack
    go(run)
    assert run.status == 0 and asked == [tmp_path], "the folder tonight's own went to"
    assert order == [len(run.stub.calls)], "after every command that could read one"
    tail = run.text.split("overnight complete", 1)[1]
    assert "] old snapshots\n    compressed 1 snapshot(s)" in tail

    for answer, said in ((lambda _f: 1 / 0, "could not be tidied"), (lambda _f: [], None)):
        run = make(tmp_path)
        run.night.pack = answer
        go(run)
        assert run.status == 0 and (said in run.text if said else "old snapshots" not in run.text)


def test_a_night_with_no_snapshot_of_its_own_compresses_nothing(tmp_path):
    def fails() -> Path:
        raise overnight.SnapshotFailed("disk full")

    run = make(tmp_path, snapshot=fails)
    run.night.pack = lambda _folder: pytest.fail("compressed without tonight's own")
    go(run)
    assert run.status == 1


def test_the_real_night_compresses_at_the_lowest_priority(tmp_path, monkeypatch, few):
    import io

    old, _new = _taken(tmp_path, 400, 0)
    given: list[int] = []
    monkeypatch.setattr(overnight.os, "nice", given.append, raising=False)
    night = overnight.build(overnight.Options(repo=tmp_path), io.BytesIO())
    said = night.pack(tmp_path)
    assert given == [19] and said[0].startswith("compressed 1 snapshot(s)")
    assert not old.exists() and shutil.disk_usage(tmp_path).free
