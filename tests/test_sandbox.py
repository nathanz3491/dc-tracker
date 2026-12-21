"""The sandbox the morning analyst runs `tracker` commands in (stage 4 of the rebuild).

Read-only is not a promise a connection flag can keep: on 2026-12-19 the review found
that SQLite's `VACUUM INTO` writes from a read-only connection, that the page
fetcher's sockets bypass Python's socket audit, and that the keys load from `.env`
whatever the environment says. So a command runs on a copy, in a child process behind
an audit hook, and only from a fixed list.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from tracker.night import sandbox


def _sum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- the list ----------------------------------------------------------------------------


def test_only_listed_commands_run():
    assert sandbox.check(["logic", "check"]) == ("logic", "check")
    assert sandbox.check(["answers", "why", "12", "mw_planned"])[:2] == ("answers", "why")
    for refused in (["enrich", "--select", "5"], ["logic", "resolve"], [], ["sync"]):
        with pytest.raises(sandbox.Refused):
            sandbox.check(refused)


def test_a_flag_that_writes_is_refused_on_a_listed_command():
    for flag in ("--apply", "--apply=1", "--write", "--yes"):
        with pytest.raises(sandbox.Refused, match="write"):
            sandbox.check(["answers", "try", "hedge", flag])


# --- the guard -----------------------------------------------------------------------------


@pytest.fixture
def cage(tmp_path):
    inside = tmp_path / "cage"
    inside.mkdir()
    db = inside / "tracker.db"
    sqlite3.connect(db).close()
    return inside, db


def _run(cage, code: str):
    inside, db = cage
    return sandbox.run_python(code, inside, db, timeout=60)


def test_the_guard_lets_a_command_write_inside_its_own_directory(cage):
    done = _run(cage, "open('scratch.txt', 'w').write('ok'); print('wrote')")
    assert done.returncode == 0 and "wrote" in done.stdout
    assert (cage[0] / "scratch.txt").read_text() == "ok"


def test_the_guard_refuses_a_write_outside_its_directory(cage, tmp_path):
    outside = tmp_path / "outside.txt"
    done = _run(cage, f"open({str(outside)!r}, 'w').write('x')")
    assert done.returncode != 0 and "writes nowhere but its own directory" in done.stderr
    assert not outside.exists()


def test_the_guard_refuses_the_network(cage):
    done = _run(cage, "import socket; socket.socket()")
    assert done.returncode != 0 and "no network" in done.stderr


def test_the_guard_refuses_a_process(cage):
    done = _run(cage, "import subprocess, sys; subprocess.run([sys.executable, '-c', 'pass'])")
    assert done.returncode != 0 and "no processes" in done.stderr


def test_the_guard_refuses_a_database_but_its_copy(cage, tmp_path):
    production = tmp_path / "production.db"
    sqlite3.connect(production).close()
    before = _sum(production)
    done = _run(cage, f"import sqlite3; sqlite3.connect({str(production)!r})")
    assert done.returncode != 0 and "opens no database but its copy" in done.stderr
    assert _sum(production) == before
    ok = _run(
        cage, "import sqlite3; sqlite3.connect('tracker.db').execute('select 1'); print('ok')"
    )
    assert ok.returncode == 0 and "ok" in ok.stdout


def test_the_guard_refuses_the_fetchers_whose_sockets_it_cannot_see(cage):
    done = _run(cage, "import curl_cffi")
    assert done.returncode != 0 and "does not load curl_cffi" in done.stderr


# --- a command, end to end ----------------------------------------------------------------


def test_a_listed_command_runs_on_a_copy_and_leaves_the_database_alone(tmp_path, migrated_copy):
    db = migrated_copy(tmp_path / "tracker.db")
    before = _sum(db)
    box = sandbox.Sandbox(db)
    try:
        out = box.run("queue stats")
        assert out.splitlines()[0] == "`tracker queue stats`:", "ran and exited cleanly"
        assert "<data>" in out and "</data>" in out
        assert box.copy is not None and box.copy != db and box.copy.is_file()
        assert box.run("enrich --select 3").startswith("refused:")
    finally:
        box.close()
    assert _sum(db) == before
    assert box.directory is None


def test_the_step_records_go_into_the_sandbox_beside_the_copy(tmp_path, migrated_copy):
    """`director steps` reads `runs/` beside the database. On the host on 2026-12-21
    it read the sandbox's empty one and told the model no step had ever been recorded."""
    from tracker.night import record

    db = migrated_copy(tmp_path / "data" / "tracker.db")
    steps = db.parent / "runs" / record.FILENAME
    step = record.StepRecord("20261221-180107", "fixed", 1, 0, "news", "fixed", 1350, "")
    record.append(steps, step)
    before = _sum(steps)
    box = sandbox.Sandbox(db)
    try:
        out = box.run("director steps")
        assert "20261221-180107: fixed, 1 step(s)" in out
        assert box.directory is not None and (box.directory / "runs" / record.FILENAME).is_file()
    finally:
        box.close()
    assert _sum(steps) == before
