"""The nightly loop: the shell that holds the lock, and the Python that runs the night.

`scripts/overnight.sh` keeps what the deployer has to see — the lock, `--status`, the
wait for a running deploy — and runs `tracker.overnight` as a child for everything
else. The shell parts are tested in a real bash, with the functions lifted out of the
script text, because the property that once failed there was not what a function
computed but whether calling it could kill its caller. The loop is tested in-process
with a stub in place of each `tracker` command, fake counts, a fake clock and a fake
spend tally.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import io
import os
import re
import shlex
import shutil
import subprocess
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

import httpx
import pytest
import respx

from tracker import overnight
from tracker.overnight import Counts, Log, Night, Options, SnapshotFailed, Spent

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "overnight.sh"


# --- the shell ----------------------------------------------------------------------


def _bash() -> str | None:
    """A bash that can actually run a command here, or None to skip.

    `shutil.which` alone is not enough on Windows, where it can find the WSL
    launcher on a machine with no distribution installed.
    """
    bash = shutil.which("bash")
    if bash is None:
        return None
    try:
        done = subprocess.run(
            [bash, "-c", "echo ok"], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return bash if done.stdout.strip() == "ok" else None


BASH = _bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="no working bash on this machine")


def _function(name: str) -> str:
    """One shell function's source, exactly as the script defines it."""
    text = SCRIPT.read_text(encoding="utf-8")
    found = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", text, flags=re.MULTILINE | re.DOTALL)
    assert found, f"{name} is not defined in {SCRIPT.name}"
    return found.group(0)


def _lock(tmp_path: Path, body: str) -> subprocess.CompletedProcess:
    """`body` with the script's lock functions defined, the lock under `tmp_path`."""
    script = (
        "set -euo pipefail\nLOCK=lock\n" + _function("lock_holder") + _function("take_lock") + body
    )
    return subprocess.run(
        [BASH, "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False
    )


@needs_bash
def test_a_lock_left_by_a_run_the_machine_killed_is_taken_over(tmp_path):
    """2026-10-16: a reset at 19:32 ended the run before its EXIT trap, and the lock it
    left refused every later night. A lock whose pid is not a live overnight run is
    stale, and the next run takes it over and says so."""
    (tmp_path / "lock").mkdir()
    (tmp_path / "lock" / "pid").write_text("999999\n")
    done = _lock(tmp_path, 'take_lock && echo "took $$" && cat lock/pid\n')
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert "stale lock" in lines[0]
    assert lines[1].startswith("took ")
    assert lines[2] == lines[1].removeprefix("took ")


@needs_bash
def test_a_lock_still_being_written_is_left_alone(tmp_path):
    """No pid yet means another run is between its `mkdir` and its `echo`."""
    (tmp_path / "lock").mkdir()
    done = _lock(tmp_path, "take_lock\n")
    assert done.returncode == 1
    assert "another overnight run holds" in done.stdout
    assert not (tmp_path / "lock" / "pid").exists()


@needs_bash
def test_a_live_run_keeps_its_lock(tmp_path):
    probe = subprocess.run(
        [BASH, "-c", "ps -p $$ -o command="], capture_output=True, text=True, check=False
    )
    if probe.returncode != 0 or not probe.stdout.strip():
        pytest.skip("this bash's ps cannot name a process (Git Bash)")
    (tmp_path / "overnight.sh").write_text("sleep 30\n")
    done = _lock(
        tmp_path,
        "bash ./overnight.sh & holder=$!\nmkdir lock && echo $holder > lock/pid\n"
        "take_lock; status=$?; kill $holder; exit $status\n",
    )
    assert done.returncode == 1
    assert "another overnight run holds" in done.stdout


def _deploy_wait(
    tmp_path: Path,
    busy: int,
    wait: int = 30,
    procs: tuple[str, ...] = ("/bin/zsh /srv/tracker/ops/poll.sh",),
) -> subprocess.CompletedProcess:
    """`wait_for_deploy` against a stand-in `pgrep -f` and a made-up process table.

    For its first `busy` questions the stand-in matches the pattern it is given, as an
    extended regex the way `pgrep -f` does, against the command lines in `procs`; after
    that the table is empty, as when the deployer has exited. `sleep` does nothing, so
    the bound is counted rather than waited out.
    """
    script = (
        "set -euo pipefail\n"
        f"DEPLOYER=/srv/tracker/ops/poll.sh\nDEPLOY_WAIT={wait}\nBUSY={busy}\n"
        f"PROCS=({' '.join(shlex.quote(p) for p in procs)})\n"
        "sleep() { :; }\n"
        "pgrep() {\n"
        '  [ "$1" = "-f" ] || return 2\n'
        '  [ "$BUSY" -gt 0 ] || return 1\n'
        "  BUSY=$((BUSY - 1))\n"
        "  local p\n"
        '  for p in "${PROCS[@]}"; do [[ $p =~ $2 ]] && return 0; done\n'
        "  return 1\n"
        "}\n"
        + _function("deploy_running")
        + _function("wait_for_deploy")
        + "wait_for_deploy\necho started\n"
    )
    return subprocess.run(
        [BASH, "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False
    )


@needs_bash
def test_a_night_that_starts_beside_a_deploy_waits_for_it_to_finish(tmp_path):
    """2026-10-19: two deploys landed while the night ran, so its later phases ran
    different code from its first. The deployer now holds a commit while the lock is
    live; a deploy that got past that check just before 18:01 is waited out here."""
    done = _deploy_wait(tmp_path, busy=3)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "the deployer is running; the night starts when it has finished",
        "the deployer finished after 10s",
        "started",
    ]


@needs_bash
def test_a_deployer_that_never_finishes_does_not_cost_the_night(tmp_path):
    done = _deploy_wait(tmp_path, busy=10**6, wait=30)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-2:] == [
        "the deployer is still running after 30s; starting anyway",
        "started",
    ]


@needs_bash
def test_with_no_deploy_under_way_the_night_starts_at_once(tmp_path):
    done = _deploy_wait(tmp_path, busy=0)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == ["started"]


@needs_bash
@pytest.mark.parametrize(
    ("command", "deploying"),
    [
        ("/bin/zsh /srv/tracker/ops/poll.sh", True),
        ("zsh /srv/tracker/ops/poll.sh", True),
        ("/bin/bash /srv/tracker/ops/poll.sh --verbose", True),
        # Found on the host: matched loosely, an ssh command that only quoted the
        # path read as a deploy, and so would an editor open on the file.
        ('zsh -c for i in 1 2; do pgrep -fl "/srv/tracker/ops/poll.sh"; done', False),
        ("vim /srv/tracker/ops/poll.sh", False),
        ("/bin/zsh /srv/tracker/ops/poll.sh.bak-preloopguard", False),
        ("/bin/bash /srv/tracker/repo/scripts/overnight.sh --hours 10", False),
    ],
)
def test_only_a_shell_running_the_poll_script_is_a_deploy(tmp_path, command, deploying):
    done = _deploy_wait(tmp_path, busy=1, procs=(command,))
    assert done.returncode == 0, done.stderr
    assert ("the deployer is running" in done.stdout) is deploying


def test_the_shell_holds_the_lock_and_runs_the_loop_as_its_child():
    """The deployer reads the lock's pid and looks for `overnight.sh` in that process's
    command line. An `exec` into Python would leave a pid whose command line names
    Python, and the deployer would deploy under a running night. The one `exec` is into
    this script again, from the night's copy: the same pid, still `overnight.sh`."""
    text = SCRIPT.read_text(encoding="utf-8")
    run = text.index('"$PY" -m tracker.overnight run --repo "$REPO" --allowance "$ALLOWANCE" "$@"')
    frozen = text.index('\nif [ -n "${OVERNIGHT_FROZEN:-}" ]; then\n  trap')
    check = text.index('"$PY" -m tracker.overnight check "$@" || exit 2')
    rotate = text.index('"$PY" -m tracker.overnight rotate "$LOG"')
    ledger = text.index("export TRACKER_SPEND_LEDGER=")
    allowance = text.index('"$PY" -m tracker.spend allowance "$(dirname "$LOG")"')
    tee = text.index('exec > >(tee -a "$LOG") 2>&1')
    lock = text.index("\ntake_lock || exit 1\n")
    trap = text.index("trap 'rm -rf \"$LOCK\"' EXIT", lock)
    wait = text.index("\nwait_for_deploy\n")
    freeze = text.index("\nif freeze_code; then\n")
    again = text.index('exec bash "$NIGHT_CODE/scripts/overnight.sh" "$@"')
    fallback = text.rindex('\nrun_night "$@" || exit $?')
    assert run < frozen < check < rotate < ledger < allowance < tee < lock
    assert lock < trap < wait < freeze < again < fallback
    assert not re.search(r"^\s*exec\s+\"?\$PY", text, re.M), "the loop must not replace the shell"
    assert re.search(r'^DEPLOYER="\$\(cd "\$REPO/\.\." && pwd\)/ops/poll\.sh"$', text, re.M)


def _git_repo(path: Path, files: dict[str, str]) -> str:
    """A git checkout at `path` holding `files`, committed; returns the commit."""
    path.mkdir(parents=True, exist_ok=True)

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=path, capture_output=True, text=True, check=True
        ).stdout.strip()

    git("init", "-q")
    # LF as written: on Windows `core.autocrlf` would hand bash a script with \r in it.
    git("config", "core.autocrlf", "false")
    git("config", "user.email", "night@example.test")
    git("config", "user.name", "night")
    for name, body in files.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8", newline="\n")
    git("add", "-A")
    git("commit", "-qm", "the night's code")
    return git("rev-parse", "HEAD")


needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="no git on this machine")


def _freeze(tmp_path: Path, night: Path) -> subprocess.CompletedProcess:
    script = (
        "set -euo pipefail\n"
        f"REPO={shlex.quote((tmp_path / 'repo').as_posix())}\n"
        f"NIGHT_CODE={shlex.quote(night.as_posix())}\n" + _function("freeze_code") + "freeze_code\n"
    )
    return subprocess.run(
        [BASH, "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False
    )


@needs_bash
@needs_git
def test_the_night_copies_the_commit_in_place_of_the_last_nights_copy(tmp_path):
    sha = _git_repo(
        tmp_path / "repo",
        {"scripts/overnight.sh": "echo copy\n", "tracker/__init__.py": "__version__ = '1'\n"},
    )
    (tmp_path / "repo" / "data").mkdir()
    (tmp_path / "repo" / "data" / "tracker.db").write_text("not code")
    (tmp_path / "repo" / "tracker" / "__init__.py").write_text("an edit nobody committed")
    night = tmp_path / "night"
    (night / "tracker").mkdir(parents=True)
    (night / "tracker" / "gone.py").write_text("last night's")

    done = _freeze(tmp_path, night)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == f"the night runs commit {sha[:8]}, copied to {night.as_posix()}"
    assert (night / "COMMIT").read_text().strip() == sha
    assert (night / "scripts" / "overnight.sh").is_file()
    assert (night / "tracker" / "__init__.py").read_text() == "__version__ = '1'\n", "the commit"
    assert not (night / "tracker" / "gone.py").exists(), "last night's copy is replaced"
    assert not (night / "data").exists(), "tracked files only: data stays in the checkout"


@needs_bash
@needs_git
def test_the_copy_refuses_a_folder_it_was_not_made_for(tmp_path):
    """It starts by deleting the folder, so only one named `night` is ever touched."""
    _git_repo(tmp_path / "repo", {"scripts/overnight.sh": "echo copy\n"})
    elsewhere = tmp_path / "backups"
    elsewhere.mkdir()
    (elsewhere / "keep.db").write_text("precious")
    done = _freeze(tmp_path, elsewhere)
    assert done.returncode == 1
    assert (elsewhere / "keep.db").read_text() == "precious"


#: Stands in for the venv's python: answers the shell's three calls, and in the night
#: reports what it was started with, then rewrites the checkout's copy of the script the
#: way a deploy would.
_NIGHT_PYTHON = """#!/usr/bin/env bash
case "$*" in
  *"tracker.overnight check"*) exit 0 ;;
  *"tracker.spend allowance"*) echo 12.5; exit 0 ;;
  *"tracker.overnight run"*)
    echo "run: ${*}"
    echo "frozen=${OVERNIGHT_FROZEN:-} home=${TRACKER_HOME:-} safe=${PYTHONSAFEPATH:-}"
    echo "pythonpath=${PYTHONPATH:-}"
    [ -d "$OVERNIGHT_REPO/data/runs/overnight.lock" ] && echo "lock pid $(cat "$OVERNIGHT_REPO/data/runs/overnight.lock/pid")"
    printf 'echo TAMPERED\\n' >> "$OVERNIGHT_REPO/scripts/overnight.sh"
    exit 0 ;;
esac
exit 3
"""


@needs_bash
@needs_git
def test_the_night_runs_from_its_copy_and_keeps_the_checkouts_data(tmp_path):
    """The night imports the copy and reads and writes the checkout, and a deploy that
    rewrites the checkout's script mid-night does not reach the night that is running."""
    repo = tmp_path / "repo"
    sha = _git_repo(
        repo, {"scripts/overnight.sh": SCRIPT.read_text(encoding="utf-8"), "pyproject.toml": ""}
    )
    python = repo / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(_NIGHT_PYTHON, encoding="utf-8", newline="\n")
    python.chmod(0o755)

    done = subprocess.run(
        [BASH, (repo / "scripts" / "overnight.sh").as_posix(), "--hours", "1"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={**os.environ, "PYTHONPATH": ""},
    )
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert f"the night runs commit {sha[:8]}, copied to " in out
    frozen = re.search(r"^frozen=(\S+) home=(\S+) safe=(\S*)$", out, re.M)
    assert frozen, out
    assert frozen.group(1).endswith("/night")
    assert frozen.group(2).endswith("/repo"), "data, .env and the lock stay in the checkout"
    assert frozen.group(3) == "1", "`python -m` must not put the checkout ahead of the copy"
    assert re.search(rf"^pythonpath={re.escape(frozen.group(1))}(:|$)", out, re.M)
    assert re.search(r"^lock pid \d+$", out, re.M), "the copy holds the checkout's lock"
    assert "--allowance 12.5" in out
    assert "TAMPERED" not in out, "the running night read its own copy of the script"
    assert not (repo / "data" / "runs" / "overnight.lock").exists(), "released at the end"
    assert (tmp_path / "night" / "COMMIT").read_text().strip() == sha
    assert "the night runs commit" in (repo / "data" / "runs" / "overnight.log").read_text()


def _night_repo(tmp_path: Path) -> Path:
    """A checkout holding the script and the stand-in python, and nothing to export."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "overnight.sh").write_text(
        SCRIPT.read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
    )
    python = repo / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    stand_in = _NIGHT_PYTHON.replace('"$OVERNIGHT_REPO', '"${OVERNIGHT_REPO:-.}').replace(
        '  *"tracker.spend allowance"*)',
        '  *"tracker.overnight rotate"*) echo "asked to rotate ${*: -1}"; exit 0 ;;\n'
        '  *"tracker.spend allowance"*)',
    )
    python.write_text(stand_in, encoding="utf-8", newline="\n")
    python.chmod(0o755)
    return repo


def _start(repo: Path, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(
        [BASH, (repo / "scripts" / "overnight.sh").as_posix(), "--hours", "1"],
        cwd=repo.parent,
        timeout=60,
        check=False,
        env={**os.environ, "GIT_CEILING_DIRECTORIES": repo.parent.as_posix()},
        **kwargs,
    )


@needs_bash
def test_under_launchd_the_night_is_written_once(tmp_path):
    """launchd keeps the job's stdout in a file of its own, and `tee` wrote the night to it
    and to the log: the same 107 MB twice by 2026-12-23. It now gets one line."""
    repo = _night_repo(tmp_path)
    launchd = tmp_path / "overnight.launchd.log"
    with launchd.open("wb") as out:
        done = _start(repo, stdout=out, stderr=subprocess.STDOUT)
    assert done.returncode == 0, launchd.read_text()
    log = (repo / "data" / "runs" / "overnight.log").read_text()
    assert "run: -m tracker.overnight run" in log and "the code could not be copied" in log
    [line] = launchd.read_text().splitlines()
    assert re.fullmatch(
        r"\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\] a night is starting; its log is .*", line
    )
    assert not line.split("] ")[1].startswith(overnight.STARTING), "no reader takes it for a night"


@needs_bash
def test_a_person_starting_a_night_sees_it_as_well(tmp_path):
    repo = _night_repo(tmp_path)
    done = _start(repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = (repo / "data" / "runs" / "overnight.log").read_bytes()
    assert b"run: -m tracker.overnight run" in done.stdout
    assert done.stdout.split() == log.split(), "shown and logged both"


@needs_bash
def test_past_months_leave_the_log_before_the_night_opens_it_and_never_under_one(tmp_path):
    repo = _night_repo(tmp_path)
    done = _start(repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = done.stdout.decode()
    assert re.search(r"^asked to rotate \S+/data/runs/overnight\.log$", out, re.M), out

    # Another night between taking its lock and writing its pid: its file is left alone.
    (repo / "data" / "runs" / "overnight.lock").mkdir()
    done = _start(repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = done.stdout.decode()
    assert done.returncode == 1 and "another overnight run holds" in out
    assert "asked to rotate" not in out


@needs_bash
def test_a_night_that_cannot_copy_its_code_still_runs(tmp_path):
    """No checkout to export from: the night runs from where it is, and says so."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "overnight.sh").write_text(
        SCRIPT.read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
    )
    python = repo / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(
        _NIGHT_PYTHON.replace('"$OVERNIGHT_REPO', '"${OVERNIGHT_REPO:-.}'),
        encoding="utf-8",
        newline="\n",
    )
    python.chmod(0o755)
    done = subprocess.run(
        [BASH, (repo / "scripts" / "overnight.sh").as_posix(), "--hours", "1"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={**os.environ, "GIT_CEILING_DIRECTORIES": tmp_path.as_posix()},
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "the code could not be copied" in done.stdout
    assert re.search(r"^frozen= home=", done.stdout, re.M), done.stdout


def test_the_shell_names_the_ledger_the_way_the_status_page_reads_it():
    text = SCRIPT.read_text(encoding="utf-8")
    assert (
        f"/{overnight.LEDGER_PREFIX}$(date '+{overnight.LEDGER_STAMP}'){overnight.LEDGER_SUFFIX}"
        in text
    )
    assert overnight.ledger_name(dt.datetime(2026, 10, 16, 18, 1, 1)) == (
        "overnight-20261016-180101.spend"
    )


def test_status_greps_for_what_the_loop_prints():
    text = SCRIPT.read_text(encoding="utf-8")
    assert f"grep -n '\\] {overnight.STARTING}'" in text
    assert f"grep -E '^\\[|^{overnight.ROUND_LINE}'" in text


# --- the log, a month to a file -------------------------------------------------------


def _logged(day: str, body: str = "") -> str:
    """One night as the log holds it, with what a phase printed between its own lines."""
    return (
        f"\n[{day} 18:01:07] overnight starting  (pid 1)\n    ceilings  10h\n"
        f"--- 18:05:00  news\n{body}[{day} 23:30:00] overnight complete — 329m, ¥27.00\n"
        "    the report after it\n"
    )


def test_past_months_move_out_of_the_log_whole(tmp_path):
    log = tmp_path / "overnight.log"
    october = _logged("2026-10-31") + "[2026-11-01 00:20:00] late, and still October's night\n"
    # A phase quoting a date, or the loop's own words, starts no night.
    november = _logged("2026-11-01", "[2026-12-25] a page's date\n  overnight starting\n")
    november += _logged("2026-11-30")
    december = _logged("2026-12-01") + _logged("2026-12-23")
    whole = "a line before the first night\n" + october + november + december
    log.write_text(whole, encoding="utf-8", newline="\n")

    moved = overnight.rotate_log(log, dt.date(2026, 12, 24))

    assert [p.name for p in moved] == ["overnight-202610.log", "overnight-202611.log"]
    text = [p.read_text(encoding="utf-8") for p in overnight.log_files(log)]
    assert "".join(text) == whole
    # To the blank line the loop prints before each night, which stays where it was.
    assert text[0].strip() == ("a line before the first night\n" + october).strip()
    assert [t.strip() for t in text[1:]] == [november.strip(), december.strip()]
    assert overnight.rotate_log(log, dt.date(2026, 12, 31)) == [], "nothing left to move"
    assert sorted(p.name for p in tmp_path.iterdir()) == [p.name for p in overnight.log_files(log)]


def test_the_first_night_of_a_month_leaves_an_empty_log(tmp_path):
    log = tmp_path / "overnight.log"
    log.write_text(_logged("2026-12-31"), encoding="utf-8", newline="\n")
    # A month that has a file already gains the nights it lacked, after its own.
    kept = tmp_path / "overnight-202612.log"
    kept.write_text(_logged("2026-12-01"), encoding="utf-8", newline="\n")
    overnight.rotate_log(log, dt.date(2027, 1, 1))
    assert log.read_bytes() == b""
    assert kept.read_text(encoding="utf-8") == _logged("2026-12-01") + _logged("2026-12-31")


def test_a_rotation_cut_short_leaves_the_log_as_it_was(tmp_path, monkeypatch):
    log = tmp_path / "overnight.log"
    whole = _logged("2026-11-30") + _logged("2026-12-01")
    log.write_text(whole, encoding="utf-8", newline="\n")

    def killed(*_args):
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(overnight.os, "replace", killed)
        with pytest.raises(KeyboardInterrupt):
            overnight.rotate_log(log, dt.date(2026, 12, 24))
    assert log.read_text(encoding="utf-8") == whole
    assert overnight.log_files(log) == [log], "nothing half moved is read"
    overnight.rotate_log(log, dt.date(2026, 12, 24))
    assert "".join(p.read_text(encoding="utf-8") for p in overnight.log_files(log)) == whole


@pytest.mark.parametrize("files_written", [0, 1, 2, 3])
def test_a_rotation_cut_short_is_finished_by_the_next_with_no_night_doubled(
    tmp_path, monkeypatch, files_written
):
    """Cut short after a month had its file and before the log lost those nights, the next
    rotation added the same nights to that file again. A night is logged in between, and
    the split gives its first lines to the night before it, so the two copies differ."""
    log = tmp_path / "overnight.log"
    kept = tmp_path / "overnight-202610.log"  # October had a file, without its last night
    kept.write_text(_logged("2026-10-30"), encoding="utf-8", newline="\n")
    whole = _logged("2026-10-31") + _logged("2026-11-30")
    log.write_text(whole, encoding="utf-8", newline="\n")
    real, left = os.replace, [files_written]

    def killed(*args):
        if not left[0]:
            raise KeyboardInterrupt
        left[0] -= 1
        real(*args)

    with monkeypatch.context() as m, contextlib.suppress(KeyboardInterrupt):
        m.setattr(overnight.os, "replace", killed)
        overnight.rotate_log(log, dt.date(2026, 12, 1))
    tonight = "tonight's allowance: ¥27\n" + _logged("2026-12-01")
    with log.open("a", encoding="utf-8", newline="\n") as out:
        out.write(tonight)
    overnight.rotate_log(log, dt.date(2026, 12, 2))
    files = overnight.log_files(log)
    assert [p.name for p in files] == [kept.name, "overnight-202611.log", log.name]
    text = "".join(p.read_text(encoding="utf-8") for p in files)
    # Every line once and in order, but for the blank one the loop prints before a night.
    said = [line for line in text.splitlines() if line]
    assert said == [ln for ln in (_logged("2026-10-30") + whole + tonight).splitlines() if ln]
    assert sorted(p.name for p in tmp_path.iterdir()) == [p.name for p in files]


def test_an_old_night_quoted_in_a_later_one_costs_neither(tmp_path):
    """A line that only looks like the opening of a night moved out long ago: what follows
    it goes to that month's file, beside the real night and never in its place."""
    log, kept = tmp_path / "overnight.log", tmp_path / "overnight-202611.log"
    november = _logged("2026-11-30")
    kept.write_text(november, encoding="utf-8", newline="\n")
    quoting = _logged("2026-12-05", november.splitlines()[1] + "\nso the note said\n")
    log.write_text(quoting, encoding="utf-8", newline="\n")
    overnight.rotate_log(log, dt.date(2027, 1, 1))
    text = "".join(p.read_text(encoding="utf-8") for p in overnight.log_files(log))
    assert sorted(text.splitlines()) == sorted((november + quoting).splitlines())


def test_rotating_an_absent_log_or_one_with_no_night_does_nothing(tmp_path, capsys):
    log = tmp_path / "overnight.log"
    assert overnight.rotate_log(log, dt.date(2026, 12, 24)) == [] and not log.exists()
    log.write_text("no night here\n")
    assert overnight.main(["rotate", str(log)]) == 0
    assert capsys.readouterr().out == "" and log.read_text() == "no night here\n"
    log.write_text(_logged("2026-09-01"), encoding="utf-8")
    assert overnight.main(["rotate", str(log)]) == 0
    assert "past months moved out of the log: overnight-202609.log" in capsys.readouterr().out


# --- the loop, driven by stubs ------------------------------------------------------

TZ = dt.timezone(dt.timedelta(hours=-4))
START = dt.datetime(2026, 10, 29, 18, 1, 0, tzinfo=TZ)


class Clock:
    def __init__(self, at: dt.datetime = START):
        self.now = at

    def __call__(self) -> dt.datetime:
        return self.now


class Stub:
    """Stands in for every `tracker` command: records it, and can act as it runs."""

    def __init__(self, clock: Clock, step: dt.timedelta, hook: Callable | None = None):
        self.calls: list[tuple[str, ...]] = []
        self.envs: list[dict[str, str]] = []
        self.heads: dict[tuple[str, ...], int | None] = {}
        self.clock = clock
        self.step = step
        self.hook = hook

    def __call__(self, args: Sequence[str], *, env, head=None) -> int:
        call = tuple(args)
        self.calls.append(call)
        self.envs.append(dict(env))
        self.heads[call] = head
        self.clock.now += self.step
        if self.hook:
            return self.hook(call)
        return 0


@dataclasses.dataclass
class Run:
    night: Night
    stub: Stub
    out: io.BytesIO
    status: int | None = None

    @property
    def text(self) -> str:
        return self.out.getvalue().decode("utf-8")


def make(
    tmp_path: Path,
    argv: Sequence[str] = (),
    *,
    counts: Iterable[tuple[int, int, int]] = ((10, 5, 100),),
    spent: Callable[[], Spent] | None = None,
    hook: Callable | None = None,
    step: dt.timedelta = dt.timedelta(minutes=1),
    snapshot: Callable[[], Path] | None = None,
) -> Run:
    """A night over stubs. `counts` are returned in order, the last one repeated."""
    clock = Clock()
    out = io.BytesIO()
    stub = Stub(clock, step, hook)
    series = [Counts(*c) for c in counts]

    def next_count() -> Counts:
        return series.pop(0) if len(series) > 1 else series[0]

    snap = tmp_path / "before.db"

    def take() -> Path:
        snap.write_bytes(b"")
        return snap

    night = Night(
        options=overnight.parse_options(["--repo", str(tmp_path), *argv]),
        log=Log(out, clock),
        runner=stub,
        counts=next_count,
        spent=spent or (lambda: Spent(0.0, 0)),
        snapshot=snapshot or take,
        clock=clock,
        ledger=tmp_path / "overnight-20261029-180100.spend",
        pid=4242,
    )
    return Run(night, stub, out)


def go(run: Run) -> Run:
    run.status = run.night.main()
    return run


TWIN_SINCE = "2026-10-26 22:01:00"
STARTED_UTC = "2026-10-29 22:01:00"

ROUND_ONE = [
    ("discover", "--no-show"),
    ("news", "--baselines", "300", "--max-queries", "1200"),
    ("ingest", "queue", "--new-first", "--limit", "1350", "--screen"),
    ("ingest", "geo"),
    # The rule reader, right after the news: it reads the pages the news just saved.
    ("conditions", "read", "--limit", "150"),
    (
        "duplicates", "resolve", "--merge", "--min-confidence", "0.85",
        "--created-since", TWIN_SINCE, "--limit", "60",
    ),
    ("backfill", "dates", "--apply", "--refetch", "--yes", "--limit", "150"),
    ("backfill", "scope", "--apply"),
    ("logic", "expire", "--apply"),
    ("backfill", "derive"),
    ("conditions", "match"),
    ("logic", "resolve", "--auto", "--apply"),
    ("duplicates", "resolve", "--merge", "--limit", "40", "--min-confidence", "0.85"),
    ("audit", "resolve", "--no-ask", "--limit", "60"),
    ("risks", "confirm", "--limit", "40"),
    ("logic", "resolve", "--limit", "60"),
    # Last night's search finds, a sample re-read to learn which held: round 1 only.
    ("logic", "resolve", "--survival", "20", "--limit", "20"),
    ("tranches", "review", "--limit", "20"),
    ("enrich", "--select", "45", "--pipeline", "--budget", "180"),
    ("enrich", "--select", "75", "--t2", "--target", "0", "--budget", "300"),
    ("ingest", "reread", "--cached-only", "--existing-only", "--half-for-gaps", "--limit", "180"),
    ("ingest", "recheck", "--cached-only", "--existing-only", "--limit", "180"),
    ("backfill", "derive"),
    ("clean", "--snapshot", "--since", "1"),
]  # fmt: skip

ROUND_TWO = [
    ("backfill", "dates", "--apply"),
    ("ingest", "geo"),
    ("backfill", "scope", "--apply"),
    ("logic", "expire", "--apply"),
    ("backfill", "derive"),
    ("conditions", "match"),
    ("logic", "resolve", "--auto", "--apply"),
    ("duplicates", "resolve", "--merge", "--limit", "40", "--min-confidence", "0.85"),
    ("audit", "resolve", "--no-ask", "--limit", "60"),
    ("risks", "confirm", "--limit", "40"),
    ("logic", "resolve", "--limit", "60"),
    ("tranches", "review", "--limit", "20"),
    ("enrich", "--select", "45", "--pipeline", "--budget", "180", "--fresh"),
    ("enrich", "--select", "75", "--t2", "--target", "0", "--budget", "300", "--fresh"),
    ("backfill", "derive"),
    ("clean", "--snapshot", "--since", "1"),
]


def _report(snap: Path) -> list[tuple[str, ...]]:
    return [
        # Listed, never put back: a newer reading may have dropped a value on purpose.
        ("losses", "--against", str(snap)),
        # The rules matched once more, to the campuses as the last round left them.
        ("conditions", "match"),
        ("clean",),
        ("logic", "check"),
        ("invariants", "--record"),
        ("duplicates",),
        ("duplicates", "mixed"),
        ("news", "report", "--since", STARTED_UTC),
        # Before the list of changes, so it shows what the rows hold by morning.
        ("checks", "swaps", "--against", str(snap), "--apply"),
        # What the page score set aside, what that may cost, and its step of the cut.
        ("queue", "score", "--nightly"),
        ("changes", "--against", str(snap)),
        # Fifteen of the changes drawn for a person to judge (`tracker.spotcheck`).
        ("checks", "draw", "--against", str(snap)),
    ]


def test_the_night_runs_every_phase_in_order_and_the_first_round_does_more(tmp_path):
    """The whole night, command by command: the news first, the rule reader right after
    it, then free (which matches the rules to campuses after derive), duplicates ahead
    of every phase that pays to read one row, audit, risks, logic, tranches, the two
    enrich passes (again in round 2, on rows round 1 did not ask about), reread and
    recheck in round 1 only, a settle per round, one last match, then the morning
    report. Identical to the shell's order except that round 1 no longer runs the
    Census lookup twice with nothing in between that adds a row, and the rules for a
    place (2026-11-10)."""
    run = go(
        make(
            tmp_path,
            ["--rounds", "2"],
            counts=[(10, 5, 100), (12, 6, 101), (11, 5, 99), (10, 5, 99)],
        )
    )
    assert run.status == 0
    assert run.stub.calls == ROUND_ONE + ROUND_TWO + _report(tmp_path / "before.db")
    assert run.stub.heads[("logic", "check")] == 12
    assert run.stub.heads[("duplicates",)] == 2
    assert run.stub.heads[("duplicates", "mixed")] == 2


def test_the_twin_lookback_is_days_before_the_start_in_utc(tmp_path):
    """The database's own clock is naive UTC; the host's is local."""
    run = go(make(tmp_path, ["--rounds", "1"]))
    twins = next(c for c in run.stub.calls if "--created-since" in c)
    assert twins[twins.index("--created-since") + 1] == TWIN_SINCE
    assert ("news", "report", "--since", STARTED_UTC) in run.stub.calls


def test_progress_is_measured_from_after_the_news(tmp_path):
    """On 2026-10-19 round 2 lowered all three counts and still read as no progress,
    because the minimums were taken before the news added rows by design."""
    run = go(
        make(
            tmp_path,
            ["--rounds", "1"],
            counts=[(10, 5, 100), (20, 8, 120), (15, 7, 110)],
        )
    )
    assert "    after news 20 finding(s), 8 duplicate group(s), 120 row(s) below T2\n" in run.text
    assert (
        "\n  round 1: findings 20 -> 15 (-5)  groups 8 -> 7 (-1)  below-T2 120 -> 110 (-10)\n"
        in run.text
    )
    assert "nothing below the night's lowest" not in run.text


def test_a_count_that_wobbles_back_down_is_not_progress(tmp_path):
    """The counts from 2026-09-29, round by round. Compared with the round before,
    every dip read as progress and the night ran seven rounds for nothing; against the
    night's lowest it stops after the third."""
    run = go(
        make(
            tmp_path,
            ["--discover", "0"],
            counts=[(334, 12, 525), (335, 12, 524), (334, 14, 527), (334, 12, 524), (335, 11, 528)],
        )
    )
    rounds = re.findall(r"^  round \d+: .*$", run.text, re.M)
    assert len(rounds) == 3
    assert rounds[1] == (
        "  round 2: findings 335 -> 334 (-1)  groups 12 -> 14 (+2)  below-T2 524 -> 527 (+3)"
    )
    stale = re.findall(r"^  nothing below the night's lowest .*$", run.text, re.M)
    assert stale == [
        "  nothing below the night's lowest (334 findings, 12 groups, 524 below T2): 1 of 2 stale rounds",
        "  nothing below the night's lowest (334 findings, 12 groups, 524 below T2): 2 of 2 stale rounds",
    ]
    assert "] 2 rounds with no reduction — this is the fixed point, stopping\n" in run.text


def test_a_round_with_no_change_prints_plus_zero(tmp_path):
    run = go(make(tmp_path, ["--discover", "0", "--rounds", "1"], counts=[(3, 2, 1)]))
    assert (
        "\n  round 1: findings 3 -> 3 (+0)  groups 2 -> 2 (+0)  below-T2 1 -> 1 (+0)\n" in run.text
    )


def test_the_hours_ceiling_is_checked_between_rounds(tmp_path):
    run = go(
        make(
            tmp_path,
            ["--hours", "1", "--discover", "0"],
            counts=[(50, 50, 50), (40, 40, 40), (30, 30, 30)],
            step=dt.timedelta(minutes=5),
        )
    )
    assert len(re.findall(r"^  round \d+:", run.text, re.M)) == 1
    assert "] wall-clock ceiling of 1h reached — stopping between rounds\n" in run.text
    assert "] overnight complete — " in run.text


def test_the_round_limit_ends_a_night_still_making_progress(tmp_path):
    run = go(
        make(
            tmp_path,
            ["--rounds", "3", "--discover", "0"],
            counts=[(50, 50, 50), (40, 40, 40), (30, 30, 30), (20, 20, 20)],
        )
    )
    assert len(re.findall(r"^  round \d+:", run.text, re.M)) == 3
    assert "fixed point" not in run.text and "everything settled" not in run.text
    assert "] round 3 of 3  (¥0.00, ~0 tokens, " in run.text


def test_a_night_with_nothing_left_stops_settled(tmp_path):
    run = go(make(tmp_path, ["--discover", "0"], counts=[(5, 1, 2), (0, 0, 0)]))
    assert len(re.findall(r"^  round \d+:", run.text, re.M)) == 1
    assert "] everything settled\n" in run.text


# Each paid phase, and the command that runs just before its ceiling check.
CEILINGS = [
    ("news", (), ("news", "--baselines", "300", "--max-queries", "1200"), ("ingest", "queue")),
    ("conditions", (), ("ingest", "geo"), ("conditions", "read")),
    ("duplicates", (), ("conditions", "read"), ("duplicates", "resolve")),
    ("duplicates", ("--discover", "0"), ("logic", "resolve", "--auto", "--apply"), ("duplicates",)),
    ("audit", ("--discover", "0"), ("duplicates", "resolve"), ("audit",)),
    ("risks", ("--discover", "0"), ("audit",), ("risks",)),
    ("logic", ("--discover", "0"), ("risks",), ("logic", "resolve", "--limit")),
    (
        "survival",
        ("--discover", "0"),
        ("logic", "resolve", "--limit"),
        ("logic", "resolve", "--survival"),
    ),
    ("tranches", ("--discover", "0"), ("logic", "resolve", "--survival"), ("tranches",)),
    ("pipeline", ("--discover", "0"), ("tranches",), ("enrich",)),
    ("enrich", ("--discover", "0"), ("enrich", "--select", "45"), ("enrich", "--select", "75")),
    ("reread", ("--discover", "0"), ("enrich", "--select", "75"), ("ingest", "reread")),
    ("recheck", ("--discover", "0"), ("ingest", "reread"), ("ingest", "recheck")),
]


@pytest.mark.parametrize(("before", "argv", "trigger", "gated"), CEILINGS)
def test_the_ceiling_is_checked_before_every_paid_phase(tmp_path, before, argv, trigger, gated):
    """The shell once promised a check "between phases" and made one per round, so a
    single round could overshoot by a round's worth of agent runs. A night stopped by
    the ceiling still settles once, and still writes its morning report."""
    over = {"now": False}

    def hook(call):
        if call[: len(trigger)] == trigger:
            over["now"] = True
        return 0

    run = go(
        make(
            tmp_path,
            ["--cny", "5", *argv],
            spent=lambda: Spent(5.0 if over["now"] else 1.0, 123),
            hook=hook,
        )
    )
    assert (
        f"] spend ceiling reached (¥5.00 of ¥5, ~123 of 9836065 tokens) before {before} — stopping\n"
        in run.text
    )
    started = run.stub.calls.index(next(c for c in run.stub.calls if c[: len(trigger)] == trigger))
    after = run.stub.calls[started + 1 :]
    assert not any(c[: len(gated)] == gated for c in after[:2]), "the gated phase ran"
    # One settle, after the ceiling, straight after the phase that crossed it.
    assert run.text.count("  settle — re-derive and score") == 1
    assert run.text.count("  settle — re-derive and score, after the ceiling\n") == 1
    assert after[:2] == [("backfill", "derive"), ("clean", "--snapshot", "--since", "1")]
    assert "] overnight complete — " in run.text


def test_the_token_ceiling_still_stops_the_night(tmp_path):
    """At the first paid step: without discovery, the rule reader."""
    run = go(
        make(tmp_path, ["--tokens", "1000", "--discover", "0"], spent=lambda: Spent(0.1, 1000))
    )
    assert (
        "spend ceiling reached (¥0.10 of ¥15, ~1000 of 1000 tokens) before conditions" in run.text
    )


def test_a_ceiling_reached_after_a_settled_round_settles_once_more(tmp_path):
    """Round 1 settles at its end; round 2 is stopped at its first paid phase, after its
    free phase re-derived rows, so it gets the one settle after the ceiling."""
    rounds = {"n": 0}

    def hook(call):
        if call == ("clean", "--snapshot", "--since", "1"):
            rounds["n"] += 1
        return 0

    run = go(
        make(
            tmp_path,
            ["--cny", "5", "--discover", "0"],
            counts=[(50, 50, 50), (40, 40, 40)],
            spent=lambda: Spent(9.0 if rounds["n"] else 0.0, 0),
            hook=hook,
        )
    )
    assert run.text.count("--- ") and run.text.count("  settle — re-derive and score\n") == 1
    assert run.text.count("  settle — re-derive and score, after the ceiling\n") == 1
    assert run.stub.calls.count(("clean", "--snapshot", "--since", "1")) == 2


def test_a_phase_that_fails_costs_that_phase_not_the_night(tmp_path):
    def hook(call):
        if call[0] == "audit":
            raise OSError("no such interpreter")
        return 1  # every other phase "fails" too

    run = go(make(tmp_path, ["--rounds", "1", "--discover", "0"], hook=hook))
    assert (
        "    could not run `tracker audit resolve --no-ask --limit 60`: no such interpreter\n"
        in run.text
    )
    assert ("risks", "confirm", "--limit", "40") in run.stub.calls
    assert "] overnight complete — " in run.text


def test_a_snapshot_that_fails_stops_the_night_before_anything_is_deleted(tmp_path):
    def broken() -> Path:
        raise SnapshotFailed("integrity_check said 'bad'")

    run = go(make(tmp_path, snapshot=broken))
    assert run.status == 1
    assert run.stub.calls == []
    assert (
        "] the snapshot failed (integrity_check said 'bad') — stopping before anything is deleted\n"
        in run.text
    )


def test_a_later_snapshot_that_fails_ends_the_rounds_but_not_the_report(tmp_path):
    taken = {"n": 0}

    def flaky() -> Path:
        taken["n"] += 1
        if taken["n"] > 1:
            raise SnapshotFailed("disk full")
        path = tmp_path / "before.db"
        path.write_bytes(b"")
        return path

    run = go(
        make(
            tmp_path,
            ["--discover", "0", "--backup-every", "2"],
            counts=[(50, 50, 50), (40, 40, 40), (30, 30, 30)],
            snapshot=flaky,
        )
    )
    assert len(re.findall(r"^  round \d+:", run.text, re.M)) == 2
    assert (
        "] the snapshot failed (disk full) — stopping before anything else is deleted\n" in run.text
    )
    assert ("changes", "--against", str(tmp_path / "before.db")) in run.stub.calls


def test_the_morning_report_prices_the_night_from_its_ledger(tmp_path):
    run = make(tmp_path, ["--rounds", "1", "--discover", "0"])
    run.night.ledger.write_text(
        "t\t1\tlogic resolve\tm\t9000\t1000\t8000\t1000\n"
        "t\t1\tlogic resolve\tm\t9000\t1000\t8000\t1000\n"
        "t\t2\trisks confirm\tm\t500\t100\t0\t0\n"
        "2026-09-26T12:00:00Z\t3\tenrich\tdeepseek-flash\t0\t1000000\t0\t0\textract\n",
        encoding="utf-8",
    )
    go(run)
    tail = run.text[run.text.index("] overnight complete — ") :].splitlines()
    assert tail[0].endswith("on models, ~1,020,600 tokens")
    lines = [line.split() for line in tail[1:4]]
    assert lines[0][0] == "enrich/extract" and "¥4.26" in lines[0]
    assert lines[1][:2] == ["logic", "resolve"] and "~20,000" in lines[1] and "89%" in lines[1]
    assert lines[2][:2] == ["risks", "confirm"] and "n/a" in lines[2]
    assert "] what the night changed\n" in run.text


def test_the_report_says_when_the_provider_reasoned_unasked():
    """¥4 a night went on it for a week before anybody compared the replies' lengths."""
    from tracker import spend

    line = "2026-12-17T12:00:00Z\t1\tingest queue\tdeepseek-flash\t0\t{}\t0\t0\t-{}\n"
    calls = [
        call
        for text in (
            line.format(6, "\toff"),
            line.format(1_000_000, "\tignored"),
            line.format(3_000, ""),
        )
        if (call := spend.parse(text)) is not None
    ]
    (said,) = [x for x in spend.report(calls) if "NOBODY ASKED FOR" in x]
    assert "1 of 2 call(s)" in said and "¥4.26" in said
    assert not [x for x in spend.report(calls[:1]) if "NOBODY" in x]


def test_with_no_snapshot_file_the_report_says_so(tmp_path):
    run = make(
        tmp_path, ["--rounds", "1", "--discover", "0"], snapshot=lambda: tmp_path / "gone.db"
    )
    go(run)
    assert "    no snapshot from before round 1 to compare against\n" in run.text
    assert not any(c[0] in {"changes", "losses"} for c in run.stub.calls)


# --- the ceiling and the tally --------------------------------------------------------


@pytest.mark.parametrize(
    ("cny", "allowance", "expected"),
    [
        (None, "16.09", ("16.09", "the month's allowance")),
        (None, "", ("15", "the fallback, as no allowance could be read")),
        (None, None, ("15", "the fallback, as no allowance could be read")),
        (
            None,
            "Traceback (most recent call last)",
            ("15", "the fallback, as no allowance could be read"),
        ),
        (None, "1.2.3", ("15", "the fallback, as no allowance could be read")),
        ("12", "16.09", ("12", "--cny")),
    ],
)
def test_the_money_ceiling_is_the_allowance_unless_named_and_15_when_unread(
    cny, allowance, expected
):
    o = Options(cny=cny, allowance=allowance)
    assert overnight.money_ceiling(o) == expected


def test_the_night_says_where_its_ceiling_came_from(tmp_path):
    run = go(make(tmp_path, ["--rounds", "1", "--discover", "0", "--allowance", ""]))
    assert (
        "    money     ¥15 tonight, from the fallback, as no allowance could be read\n" in run.text
    )
    assert all(env["TRACKER_SPEND_CEILING_CNY"] == "15" for env in run.stub.envs)


def test_a_night_that_has_spent_nothing_tallies_zero(tmp_path):
    """The regression that ran no phase for twenty-one nights: counting nothing must
    be zero, never an error."""
    assert overnight.ledger_spend(tmp_path / "none-yet.spend") == Spent(0.0, 0)
    assert overnight.ledger_spend(None) == Spent(0.0, 0)


def test_the_tally_is_prompt_plus_completion_across_every_call(tmp_path):
    ledger = tmp_path / "night.spend"
    ledger.write_text(
        "2026-09-24T10:00:00Z\t1\tlogic resolve\tdeepseek-flash\t1000\t200\t900\t100\n"
        "2026-09-24T10:01:00Z\t2\tduplicates resolve\tdeepseek-flash\t40\t2\t0\t40\n",
        encoding="utf-8",
    )
    assert overnight.ledger_spend(ledger).tokens == 1242


def test_the_money_ceiling_fires_on_the_bill_not_the_token_count(tmp_path):
    """The token ceiling mostly counted cached prompt, a fiftieth of the price. Two
    nights with the same token count can differ tenfold in money."""
    # A Saturday, so off-peak: a million cached prompt tokens is ¥0.02; a hundred
    # thousand reply tokens is ¥0.43 (OpenCode Go's $0.60 a million, at ¥7.1).
    cached = tmp_path / "cached.spend"
    cached.write_text(
        "2026-09-26T12:00:00Z\t1\tlogic resolve\tdeepseek-flash\t1000000\t0\t1000000\t0\n",
        encoding="utf-8",
    )
    reply = tmp_path / "reply.spend"
    reply.write_text(
        "2026-09-26T12:00:00Z\t1\tenrich\tdeepseek-flash\t0\t100000\t0\t0\textract\n",
        encoding="utf-8",
    )
    for ledger, over in ((cached, False), (reply, True)):
        run = make(tmp_path, ["--cny", "0.30", "--tokens", "999999999"])
        run.night.spent = lambda ledger=ledger: overnight.ledger_spend(ledger)
        assert run.night.over_ceiling()[0] is over


# --- options and the environment ------------------------------------------------------


def test_the_defaults_are_the_shells():
    o = overnight.parse_options([])
    assert dataclasses.replace(o, repo=Path(".")) == Options(repo=Path("."))
    assert (o.hours, o.rounds, o.dry_rounds) == (10, 20, 2)
    assert (o.findings, o.pairs, o.audit, o.risks, o.nest) == (60, 40, 60, 40, 20)
    assert (o.pipeline, o.pipeline_budget, o.enrich, o.enrich_budget, o.enrich_rounds) == (
        45, 180, 75, 300, 2,
    )  # fmt: skip
    assert (o.discover, o.screen, o.baselines, o.search_cap) == (1350, True, 300, 1700)
    assert (o.dates, o.reread, o.recheck, o.min_confidence) == (150, 180, 180, "0.85")
    assert o.conditions == 150
    assert o.survival == 20
    assert (o.merge, o.cny, o.tokens, o.backup_every) == (True, None, None, 5)
    assert (o.judgement_effort, o.extraction_effort, o.agent_effort) == ("high", None, None)
    assert o.local_judgement is False


def test_every_child_gets_the_nights_settings(tmp_path):
    run = go(make(tmp_path, ["--rounds", "1"]))
    expected = {
        "TRACKER_SPEND_LEDGER": str(tmp_path / "overnight-20261029-180100.spend"),
        "TRACKER_SPEND_CEILING_CNY": "15",
        # ¥15 at ¥0.61 a million is 24.6 million tokens; the cap sits 20% above.
        "TRACKER_SPEND_CEILING_TOKENS": "29508196",
        "TRACKER_SEARCH_CAP": "1700",
        "TRACKER_DEEPSEEK_JUDGEMENT_EFFORT": "high",
        # Ten hours after 18:01 in New York: no command waits for a provider past it.
        "TRACKER_NIGHT_ENDS_AT": "2026-10-30T08:01:00+00:00",
    }
    assert run.stub.envs and all(env == expected for env in run.stub.envs)


def test_the_token_ceiling_follows_the_money_unless_named(tmp_path):
    """2026-11-01 stopped at a fixed 25 million tokens with ¥16.06 of ¥43.18 spent."""
    from tracker.overnight import token_ceiling

    assert token_ceiling("43.18") == 84_944_262  # 20% above the ~70.8M ¥43.18 buys
    named = go(make(tmp_path, ["--rounds", "1", "--tokens", "1000000"]))
    assert {env["TRACKER_SPEND_CEILING_TOKENS"] for env in named.stub.envs} == {"1000000"}


def test_the_effort_and_provider_options_reach_every_child(tmp_path):
    run = go(
        make(
            tmp_path,
            [
                "--rounds", "1", "--cny", "9.5", "--tokens", "100000000", "--search-cap", "300",
                "--judgement-effort", "max", "--extraction-effort", "low",
                "--agent-effort", "low", "--local-judgement",
            ],
        )
    )  # fmt: skip
    env = run.stub.envs[0]
    assert env["TRACKER_SPEND_CEILING_CNY"] == "9.5"
    assert env["TRACKER_SPEND_CEILING_TOKENS"] == "100000000"
    assert env["TRACKER_SEARCH_CAP"] == "300"
    assert env["TRACKER_DEEPSEEK_JUDGEMENT_EFFORT"] == "max"
    assert env["TRACKER_DEEPSEEK_EXTRACTION_EFFORT"] == "low"
    assert env["TRACKER_DEEPSEEK_AGENT_EFFORT"] == "low"
    assert env["TRACKER_JUDGEMENT_PROVIDER"] == "ollama"
    # A search cap at or under the 500 the research keeps is the watch's whole cap.
    assert ("news", "--baselines", "300", "--max-queries", "300") in run.stub.calls
    assert "    judgement max effort, on the local model\n" in run.text
    assert "    agent     low effort\n" in run.text


def test_the_exported_names_are_the_settings_they_mean(monkeypatch, tmp_path):
    """The environment beats `.env` only under the name Settings actually reads."""
    from tracker.config import Settings

    for name, value in {
        "TRACKER_DEEPSEEK_AGENT_EFFORT": "low",
        "TRACKER_DEEPSEEK_JUDGEMENT_EFFORT": "max",
        "TRACKER_DEEPSEEK_EXTRACTION_EFFORT": "low",
        "TRACKER_JUDGEMENT_PROVIDER": "ollama",
        "TRACKER_SEARCH_CAP": "123",
        "TRACKER_SPEND_LEDGER": str(tmp_path / "x.spend"),
        "TRACKER_NIGHT_ENDS_AT": "2026-10-29T20:01:00+00:00",
    }.items():
        monkeypatch.setenv(name, value)
    s = Settings()
    assert s.deepseek_agent_effort == "low"
    assert s.deepseek_judgement_effort == "max"
    assert s.deepseek_extraction_effort == "low"
    assert s.judgement_provider == "ollama"
    assert s.search_cap == 123
    assert s.spend_ledger == tmp_path / "x.spend"
    assert s.night_ends_at == dt.datetime(2026, 10, 29, 20, 1, tzinfo=dt.UTC)


def test_no_merge_never_folds(tmp_path):
    run = go(make(tmp_path, ["--rounds", "1", "--no-merge"]))
    dupes = [c for c in run.stub.calls if c[:2] == ("duplicates", "resolve")]
    assert dupes == [
        ("duplicates", "resolve", "--created-since", TWIN_SINCE, "--limit", "60"),
        ("duplicates", "resolve", "--limit", "40"),
    ]
    assert "    merge=0  enrich=1  screen=1  min-confidence 0.85\n" in run.text


def test_discover_0_skips_the_news_and_places_rows_in_the_free_phase(tmp_path):
    """The rule reader has its own switch: it reads the pages saved over two days, so
    a night without discovery still has yesterday's."""
    run = go(make(tmp_path, ["--rounds", "1", "--discover", "0"]))
    firsts = {c[0] for c in run.stub.calls}
    assert "discover" not in firsts
    assert not any(c[:2] in {("ingest", "queue"), ("news", "--baselines")} for c in run.stub.calls)
    assert run.stub.calls[:3] == [
        ("conditions", "read", "--limit", "150"),
        ("backfill", "dates", "--apply", "--refetch", "--yes", "--limit", "150"),
        ("ingest", "geo"),
    ]
    assert "after news" not in run.text


def test_the_rule_reader_runs_once_a_night_right_after_the_news(tmp_path):
    """It reads the pages the news step has just saved; one that ran before the news,
    or again in a later round, would read only what the last reading already had."""
    run = go(
        make(
            tmp_path,
            ["--rounds", "3", "--conditions", "40"],
            counts=[(50, 50, 50), (40, 40, 40), (30, 30, 30), (20, 20, 20), (10, 10, 10)],
        )
    )
    reads = [i for i, c in enumerate(run.stub.calls) if c[:2] == ("conditions", "read")]
    assert len(reads) == 1, "once a night, however many rounds"
    (at,) = reads
    assert run.stub.calls[at] == ("conditions", "read", "--limit", "40")
    assert run.stub.calls[at - 1] == ("ingest", "geo"), "the news step's last command"
    assert run.stub.calls[at + 1][:3] == ("duplicates", "resolve", "--merge"), "then the twins"
    assert re.search(
        r"\n--- \d\d:\d\d:\d\d  conditions — rules that apply to a place, in up to 40 saved "
        r"page\(s\) the news read\n",
        run.text,
    )


def test_the_free_phase_matches_the_rules_every_round_and_once_more_after_the_last(tmp_path):
    """A campus the night placed, merged or moved to another stage is matched by morning:
    every free phase matches after derive, and the last round's own merges are matched
    after the rounds, before the report."""
    run = go(make(tmp_path, ["--rounds", "2"], counts=[(10, 5, 100), (12, 6, 101), (11, 5, 99)]))
    calls = run.stub.calls
    matches = [i for i, c in enumerate(calls) if c == ("conditions", "match")]
    assert len(matches) == 3
    for i in matches[:2]:
        assert calls[i - 1] == ("backfill", "derive")
        assert calls[i + 1] == ("logic", "resolve", "--auto", "--apply")
    losses = next(i for i, c in enumerate(calls) if c[0] == "losses")
    assert matches[2] == losses + 1
    assert "  match — which campuses each rule for a place reaches, as the night left them\n" in (
        run.text
    )


def test_conditions_0_skips_the_reading_but_not_the_matching(tmp_path):
    """The reading is paid and can be switched off; matching the rules already held is
    free, and campuses still move under them."""
    run = go(make(tmp_path, ["--rounds", "1", "--conditions", "0"]))
    assert not any(c[:2] == ("conditions", "read") for c in run.stub.calls)
    assert run.stub.calls.count(("conditions", "match")) == 2
    assert overnight.parse_options(["--conditions", "0"]).conditions == 0


def test_the_morning_report_says_what_the_rule_reader_did(tmp_path):
    """Pages read, rules kept and how many are new, and the campuses newly affected —
    counted from the database since the night began, in the database's clock."""
    from tracker.night.record import RulesTonight

    asked: list[dt.datetime] = []

    def counted(since):
        asked.append(since)
        return RulesTonight(pages=38, kept=4, new=1, projects=23)

    run = make(tmp_path, ["--rounds", "1"])
    run.night.rules_read = counted
    go(run)
    assert asked == [dt.datetime(2026, 10, 29, 22, 1)], "naive UTC, the database's own"
    assert (
        "] rules that apply to a place\n"
        "    rules     38 saved page(s) read: 4 rule(s) kept (1 new); 23 project(s) newly "
        "affected\n"
    ) in run.text
    report = run.text.index("] how the news came in")
    assert run.text.index("] rules that apply to a place") > report

    broken = make(tmp_path, ["--rounds", "1"])
    broken.night.rules_read = lambda _since: 1 / 0
    go(broken)
    assert "    rules     could not be counted: ZeroDivisionError" in broken.text
    assert "] overnight complete — " in broken.text


def test_enrich_0_skips_the_t2_pass_but_not_the_pipeline_pass(tmp_path):
    run = go(make(tmp_path, ["--rounds", "1", "--enrich", "0"]))
    enrich = [c for c in run.stub.calls if c[0] == "enrich"]
    assert enrich == [("enrich", "--select", "45", "--pipeline", "--budget", "180")]
    assert "    merge=1  enrich=0  screen=1  min-confidence 0.85\n" in run.text


def test_pipeline_dates_reread_and_recheck_can_each_be_turned_off(tmp_path):
    run = go(
        make(
            tmp_path,
            ["--rounds", "1", "--pipeline", "0", "--dates", "0", "--reread", "0", "--recheck", "0"],
        )
    )
    assert ("backfill", "dates", "--apply") in run.stub.calls
    assert not any(c[:2] in {("ingest", "reread"), ("ingest", "recheck")} for c in run.stub.calls)
    assert [c for c in run.stub.calls if c[0] == "enrich"] == [
        ("enrich", "--select", "75", "--t2", "--target", "0", "--budget", "300")
    ]


def test_no_screen_reads_the_queue_unscreened(tmp_path):
    run = go(make(tmp_path, ["--rounds", "1", "--no-screen"]))
    assert ("ingest", "queue", "--new-first", "--limit", "1350", "--no-screen") in run.stub.calls


def test_enrich_rounds_extends_both_enrich_passes(tmp_path):
    run = go(
        make(
            tmp_path,
            ["--rounds", "2", "--enrich-rounds", "2", "--discover", "0"],
            counts=[(50, 50, 50), (40, 40, 40), (30, 30, 30)],
        )
    )
    enrich = [c for c in run.stub.calls if c[0] == "enrich"]
    assert len(enrich) == 4
    # Round 2 goes on to rows round 1 did not ask about, rather than searching the
    # same pages again.
    assert ["--fresh" in c for c in enrich] == [False, False, True, True]
    assert sum(1 for c in run.stub.calls if c[:2] == ("ingest", "reread")) == 1


def test_enrich_stops_after_its_rounds(tmp_path):
    run = go(
        make(
            tmp_path,
            ["--rounds", "3", "--enrich-rounds", "1", "--discover", "0"],
            counts=[(50, 50, 50), (40, 40, 40), (30, 30, 30), (20, 20, 20)],
        )
    )
    assert sum(1 for c in run.stub.calls if c[0] == "enrich") == 2


@pytest.mark.parametrize(
    "argv",
    [
        ["--bogus"],
        ["--hours", "ten"],
        ["--judgement-effort", "medium"],
        ["--agent-effort", "extreme"],
        ["--cny", "lots"],
        ["--min-confidence", "-1"],
        ["--backup-every", "0"],
    ],
)
def test_a_bad_option_is_refused(argv):
    with pytest.raises(SystemExit) as stopped:
        overnight.parse_options(argv)
    assert stopped.value.code == 2


def test_check_parses_and_exits_and_run_without_a_verb_is_refused(capsys):
    assert overnight.main(["check", "--no-merge", "--agent-effort", "low"]) == 0
    assert overnight.main([]) == 2
    with pytest.raises(SystemExit) as stopped:
        overnight.main(["check", "--help"])
    assert stopped.value.code == 0
    assert "--agent-effort" in capsys.readouterr().out


# --- the log contract -------------------------------------------------------------


def _nights(run: Run):
    from tracker.webui import statussite

    return statussite.parse_nights(run.text.splitlines(True), tz=TZ)


def test_the_status_page_reads_a_settled_night(tmp_path):
    run = go(make(tmp_path, ["--discover", "0"], counts=[(5, 1, 2), (0, 0, 0)]))
    [night] = _nights(run)
    assert (night.outcome, night.stop) == ("complete", "settled")
    assert night.started_at == START
    assert night.minutes == int(re.search(r"overnight complete — (\d+)m", run.text)[1]) > 0


def test_the_status_page_reads_a_fixed_point(tmp_path):
    run = go(make(tmp_path, ["--discover", "0"], counts=[(5, 1, 2)]))
    [night] = _nights(run)
    assert (night.outcome, night.stop) == ("complete", "settled")
    assert "fixed point" in run.text


def test_the_status_page_reads_a_ceiling(tmp_path):
    run = go(make(tmp_path, ["--cny", "1"], spent=lambda: Spent(2.0, 0)))
    [night] = _nights(run)
    assert (night.outcome, night.stop) == ("complete", "spend_limit")


def test_the_status_page_reads_the_wall_clock(tmp_path):
    run = go(
        make(
            tmp_path,
            ["--hours", "1", "--discover", "0"],
            counts=[(50, 50, 50), (40, 40, 40)],
            step=dt.timedelta(minutes=10),
        )
    )
    [night] = _nights(run)
    assert (night.outcome, night.stop) == ("complete", "time_limit")


def test_the_status_page_reads_a_night_that_was_cut_off(tmp_path):
    def killed(call):
        if call[0] == "risks":
            raise KeyboardInterrupt  # the machine went down mid-phase
        return 0

    run = make(tmp_path, ["--discover", "0"], hook=killed)
    with pytest.raises(KeyboardInterrupt):
        go(run)
    [night] = _nights(run)
    assert night.outcome == "interrupted"
    assert night.minutes is not None and night.minutes > 0


def test_a_signal_stops_the_night_without_calling_it_complete(tmp_path):
    """A stop asked for by a signal is not a bug in the loop: it must get past the
    loop's own error handling, which would otherwise carry on to the report."""

    def stopped(call):
        if call[0] == "audit":
            overnight._stopped(15, None)
        return 0

    run = make(tmp_path, ["--discover", "0"], hook=stopped)
    with pytest.raises(overnight.Stopped) as caught:
        go(run)
    assert caught.value.signum == 15
    assert ("risks", "confirm", "--limit", "40") not in run.stub.calls
    assert "overnight complete" not in run.text


@needs_bash
def test_a_signal_to_the_shell_reaches_the_loop(tmp_path):
    """Run in the foreground, the loop would make bash hold a `kill` until the whole
    night had finished. The shell passes it on and waits for the loop to go."""
    stub = tmp_path / "loop.sh"
    stub.write_text(
        "trap 'echo \"loop got TERM\"; exit 143' TERM\n"
        "echo started\n"
        "touch ready\n"
        "for i in $(seq 1 300); do sleep 0.1; done\n"
        "echo 'ran to the end'\n",
        encoding="utf-8",
        newline="\n",
    )
    script = (
        "set -euo pipefail\nREPO=.\nALLOWANCE=\n"
        "PY=./loop-py\n"
        # `"$PY" -m tracker.overnight run …` runs the stub whatever it is given.
        "printf '#!/usr/bin/env bash\\nexec bash ./loop.sh\\n' > loop-py\nchmod +x loop-py\n"
        + _function("run_night")
        # Once the loop is up, and not a fixed second after the start: with twelve test
        # workers on the machine it took longer than that, and the signal came first.
        + "( until [ -e ready ]; do sleep 0.05; done; sleep 0.5; kill -TERM $$ ) &\n"
        + 'run_night --hours 1 || { status=$?; echo "night ended $status"; exit $status; }\n'
        + "echo 'night ended 0'\n"
    )
    done = subprocess.run(
        [BASH, "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False
    )
    lines = done.stdout.splitlines()
    assert lines == ["started", "loop got TERM", "night ended 143"], done.stderr
    assert done.returncode == 143


def test_the_line_shapes_are_the_shells(tmp_path):
    run = go(make(tmp_path, ["--rounds", "1", "--discover", "0"]))
    text = run.text
    assert text.startswith("\n[2026-10-29 18:01:00] overnight starting  (pid 4242)\n    repo      ")
    assert re.search(
        r"\n--- \d\d:\d\d:\d\d  free — dates, geo, scope, derive, conditions match, logic --auto\n",
        text,
    )
    assert re.search(
        r"\n\[2026-10-29 \d\d:\d\d:\d\d\] overnight complete — \d+m, ¥0\.00 on models", text
    )
    assert "    snapshot: " in text


@needs_bash
def test_status_lists_the_latest_night_the_loop_wrote(tmp_path):
    """`overnight.sh --status`, which stays in the shell, over a log the loop wrote."""
    if (ROOT / "data" / "runs" / "overnight.lock").exists():
        pytest.skip("a lock is held in this checkout")
    older = go(make(tmp_path, ["--discover", "0"], counts=[(5, 1, 2), (0, 0, 0)])).text
    newer = go(
        make(tmp_path, ["--discover", "0", "--rounds", "2"], counts=[(9, 9, 9), (8, 8, 8)])
    ).text
    log = tmp_path / "overnight.log"
    log.write_bytes((older + newer).encode("utf-8"))
    done = subprocess.run(
        [BASH, SCRIPT.as_posix(), "--status"],
        capture_output=True,
        timeout=60,
        check=False,
        env={**os.environ, "OVERNIGHT_LOG": log.as_posix()},
    )
    assert done.returncode == 0, done.stderr
    lines = done.stdout.decode("utf-8").splitlines()
    assert lines[0] == "not running"
    assert lines[1].endswith("] overnight starting  (pid 4242)")
    assert sum(1 for line in lines if line.startswith("  round ")) == 2
    assert lines[-1].startswith("[2026-10-29 ")
    assert sum(1 for line in lines if "] overnight complete — " in line) == 1


# --- the real pieces ---------------------------------------------------------------


def test_the_counts_open_the_configured_database(tmp_path, monkeypatch):
    """The shell's count read `data/tracker.db` whatever `TRACKER_DB` said, while its
    snapshot honoured it."""
    from tracker.config import get_settings
    from tracker.db import init_db

    db = tmp_path / "elsewhere.db"
    engine, _ = init_db(db)
    engine.dispose()
    monkeypatch.setenv("TRACKER_DB", str(db))
    get_settings.cache_clear()
    try:
        night = overnight.build(Options(repo=tmp_path), io.BytesIO())
        assert night.counts() == Counts(0, 0, 0)
        dest = night.snapshot()
        assert dest.parent == tmp_path / "data" / "backups"
        assert dest.name.startswith("tracker.backup-overnight-")
    finally:
        get_settings.cache_clear()


def test_the_snapshot_goes_beside_the_checkout_when_the_host_has_a_backups_folder(tmp_path):
    from tracker.db import init_db

    repo = tmp_path / "repo"
    repo.mkdir()
    (tmp_path / "backups").mkdir()
    db = tmp_path / "t.db"
    engine, _ = init_db(db)
    engine.dispose()
    dest = overnight.snapshot_db(db, repo, START)
    assert dest == tmp_path / "backups" / "tracker.backup-overnight-20261029-180100.db"
    assert dest.is_file()


def test_a_snapshot_of_an_empty_file_is_refused_and_removed(tmp_path):
    import sqlite3

    db = tmp_path / "t.db"
    sqlite3.connect(db).close()
    with pytest.raises(SnapshotFailed, match="none of project"):
        overnight.snapshot_db(db, tmp_path, START)
    assert list((tmp_path / "data" / "backups").iterdir()) == []


def test_a_phase_runs_as_its_own_process_and_a_report_keeps_its_head(tmp_path):
    out = io.BytesIO()
    log = Log(out, Clock())
    run = overnight.process_runner(log)
    status = run(["--help"], env={"PYTHONPATH": str(ROOT)}, head=2)
    assert status == 0
    assert len(out.getvalue().splitlines()) == 2
    assert run(["no-such-command"], env={"PYTHONPATH": str(ROOT)}, head=1) != 0


# --- the ledger itself -------------------------------------------------------------


@pytest.fixture
def keyed(monkeypatch, tmp_path):
    from tracker.config import get_settings

    monkeypatch.setenv("TRACKER_DEEPSEEK_API_KEY", "test-key-not-real")
    monkeypatch.setenv("TRACKER_SPEND_LEDGER", str(tmp_path / "night.spend"))
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


def _completion(content: str = "{}") -> dict:
    return {
        "model": "deepseek-flash",
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": 1200,
            "completion_tokens": 80,
            "prompt_cache_hit_tokens": 1000,
            "prompt_cache_miss_tokens": 200,
        },
    }


@respx.mock
def test_a_paid_call_appends_one_ledger_line(keyed, monkeypatch):
    from tracker.llm import DeepSeekExtractor

    monkeypatch.setattr("sys.argv", ["tracker", "risks", "confirm", "--limit", "40"])
    respx.post("https://api.deepseek.com/chat/completions").respond(200, json=_completion())
    DeepSeekExtractor(keyed).complete(system="s", user="u")

    lines = keyed.spend_ledger.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    _when, _pid, command, model, prompt, completion, hit, miss, stage, *switch = lines[0].split(
        "\t"
    )
    assert (command, model) == ("risks confirm", "deepseek-flash")
    assert (prompt, completion, hit, miss) == ("1200", "80", "1000", "200")
    assert stage == "-"
    assert switch == ["off"], "asked for without reasoning, and none came back"


@respx.mock
def test_a_stage_names_which_part_of_a_command_spent(keyed, monkeypatch):
    """`enrich` reads articles, settles disputes and runs an agent, and a ledger that
    only said "enrich" could not say which of the three cost ¥14."""
    from tracker.llm import DeepSeekExtractor, spend_stage

    monkeypatch.setattr("sys.argv", ["tracker", "enrich", "--select", "15"])
    respx.post("https://api.deepseek.com/chat/completions").respond(200, json=_completion())
    with spend_stage("settle"):
        DeepSeekExtractor(keyed).complete(system="s", user="u")
    DeepSeekExtractor(keyed).complete(system="s", user="u")

    stages = [line.split("\t")[8] for line in keyed.spend_ledger.read_text("utf-8").splitlines()]
    assert stages == ["settle", "-"]


@respx.mock
def test_a_refused_request_costs_nothing_and_writes_nothing(keyed):
    from tracker.llm import DeepSeekExtractor, LLMError

    respx.post("https://api.deepseek.com/chat/completions").respond(400, text="bad request")
    with pytest.raises(LLMError):
        DeepSeekExtractor(keyed).complete(system="s", user="u")
    assert not keyed.spend_ledger.exists()


def test_no_ledger_is_kept_unless_one_is_named(tmp_path, monkeypatch):
    from tracker.config import Settings
    from tracker.llm import record_spend

    monkeypatch.chdir(tmp_path)
    record_spend(Settings(spend_ledger=None), _completion(), "m")
    assert list(tmp_path.iterdir()) == []


def test_a_ledger_that_cannot_be_written_never_costs_the_answer(tmp_path):
    """The call is already paid for. Raising here would throw its answer away."""
    from tracker.config import Settings
    from tracker.llm import record_spend

    record_spend(Settings(spend_ledger=tmp_path / "missing-dir" / "x.spend"), _completion(), "m")


def test_the_command_column_names_the_subcommand_not_its_options(monkeypatch):
    from tracker.llm import _command

    monkeypatch.setattr("sys.argv", ["tracker", "duplicates", "resolve", "--merge"])
    assert _command() == "duplicates resolve"
    monkeypatch.setattr("sys.argv", ["tracker", "enrich", "--select", "15"])
    assert _command() == "enrich"
    monkeypatch.setattr("sys.argv", ["tracker"])
    assert _command() == "-"


def test_the_ledger_counts_agent_turns_too(keyed, monkeypatch):
    """`converse` is the agent loop's call and the most expensive one in the tool."""
    from tracker.llm import DeepSeekExtractor

    reply = {
        "model": "deepseek-flash",
        "choices": [{"message": {"content": "done"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 50_000, "completion_tokens": 900},
    }
    with respx.mock:
        respx.post("https://api.deepseek.com/chat/completions").mock(
            return_value=httpx.Response(200, json=reply)
        )
        DeepSeekExtractor(keyed).converse(system="s", messages=[], tools=[])
    line = keyed.spend_ledger.read_text(encoding="utf-8").strip().split("\t")
    assert line[4:6] == ["50000", "900"]


# --- directed nights --------------------------------------------------------------------
#
# Since 2026-11-05 a model may choose a night's steps (`tracker.night`). These pin how a
# directed night is put together around a scripted director: the frame it cannot touch,
# the referee between its plan and the commands, the check-ins, the floors, and every
# way it can fail without costing the night.

from tracker.night.director import DirectorFailed, Plan  # noqa: E402
from tracker.night.guard import GuardResult  # noqa: E402
from tracker.night.record import Metrics  # noqa: E402
from tracker.night.steps import Step  # noqa: E402

AUDIT_LINE = "2026-10-29T22:30:00Z\t1\taudit resolve\tdeepseek-v4-flash\t100\t5000\t0\t100\t-\n"


class Scripted:
    """A director that answers each check-in with the next scripted plan."""

    mode = "director"

    def __init__(self, *plans):
        self.plans = list(plans)
        self.messages: list[str] = []
        self.answers: list[str] = []

    def check_in(self, message, **_where):
        self.messages.append(message)
        item = self.plans.pop(0) if self.plans else Plan(steps=[], end_round=True, why="done")
        if isinstance(item, Exception):
            raise item
        return item

    def answer(self, text):
        self.answers.append(text)


def directed(tmp_path, *plans, argv=("--rounds", "1"), **kw) -> Run:
    run = make(tmp_path, argv, **kw)
    run.night.director = Scripted(*plans)
    run.night.record_path = tmp_path / "steps.jsonl"
    run.night.probe = lambda: Metrics(10, 5, 100, 500, 50)
    return run


def _kinds(run: Run) -> list[str]:
    return [r.kind for r in run.night.records]


def test_a_directed_night_runs_the_frame_then_the_directors_steps_inside_the_rules(tmp_path):
    first = Plan(
        steps=[
            Step("logic", size=10, effort="low", note="read the county minutes", origin="director"),
            Step("enrich", size=30, origin="director"),
            Step("rows", rows=(7, 9), fields=("expected_online",), origin="director"),
        ],
        news={"searches": 800, "queue": 900},
        why="fill the pipeline's dates",
    )
    floors_only = Plan(steps=[], why="the floors are enough")
    stop = Plan(stop=True, why="nothing left worth the money")
    run = go(directed(tmp_path, first, floors_only, stop))
    assert run.status == 0
    # The news, the rule reader, the twins and the free phase first, as on every night;
    # the duplicate floor moved ahead of what reads a row; the plan revised after three
    # steps (the named rows dropped, the floors kept, the logic floor topped up to 60);
    # then the stop, with the floors still run.
    assert _kinds(run) == [
        "news", "conditions", "twins", "free", "duplicates", "logic", "enrich",
        "audit", "risks", "logic", "survival", "tranches", "reread", "recheck",
    ]  # fmt: skip
    assert [r.origin for r in run.night.records][1:4] == ["frame"] * 3
    assert ("conditions", "read", "--limit", "150") in run.stub.calls
    assert ("logic", "resolve", "--limit", "50") in run.stub.calls
    assert ("news", "--baselines", "300", "--max-queries", "800") in run.stub.calls
    assert ("ingest", "queue", "--new-first", "--limit", "900", "--screen") in run.stub.calls
    logic = run.stub.calls.index(("logic", "resolve", "--limit", "10"))
    assert run.stub.envs[logic]["TRACKER_DEEPSEEK_AGENT_EFFORT"] == "high"
    assert run.stub.envs[logic]["TRACKER_DIRECTOR_NOTE"] == "read the county minutes"
    audit = run.stub.calls.index(("audit", "resolve", "--no-ask", "--limit", "30"))
    assert "TRACKER_DIRECTOR_NOTE" not in run.stub.envs[audit]
    assert (
        "enrich",
        "--select",
        "30",
        "--t2",
        "--target",
        "0",
        "--budget",
        "120",
    ) in run.stub.calls

    director = run.night.director
    assert len(director.messages) == 3
    assert "THIS ROUND STARTS WITH the news" in director.messages[0]
    assert (
        "the rule reader (up to 150 saved pages that may state a rule for a place, one model "
        "call each, from the same ceiling as your steps; it changes no campus's values), the "
        "twin pass, then the free phase. Then your steps."
    ) in director.messages[0]
    assert "RAN SINCE YOUR LAST CHECK-IN" in director.messages[2]
    assert "effort low raised to high" in director.answers[0]
    assert (
        "    referee: logic: effort low raised to high — it rules on published values\n" in run.text
    )
    assert "the director stopped the night: nothing left worth the money" in run.text
    assert "how the night was chosen" in run.text
    lines = (tmp_path / "steps.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 14


def test_both_readers_of_the_log_follow_a_directed_night(tmp_path):
    """The status page and `tracker loop` read what the loop prints: who chose, the
    referee's changes, the accuracy check, the hand-over and the director's stop."""
    from tracker import loopstatus

    run = directed(tmp_path, Plan(steps=[Step("audit", size=999)]), DirectorFailed("timeout"))
    run.night.guard = lambda _first: GuardResult(became_right=1, answers=33)
    go(run)
    [night] = _nights(run)
    assert night.chosen_by == "director, fell back" and night.outcome == "complete"
    [seen] = loopstatus.parse(line for line in run.text.splitlines(True) if loopstatus.wanted(line))
    assert seen.chosen_by == "director" and seen.fell_back == "timeout"
    assert any("clamped to 120" in change for change in seen.referee)
    assert [p.name for p in seen.rounds[0].phases][:4] == [
        "news", "conditions", "duplicates", "free"
    ]  # fmt: skip

    (tmp_path / "b").mkdir()
    stopped = go(directed(tmp_path / "b", Plan(stop=True, why="enough for tonight")))
    [night] = _nights(stopped)
    assert (night.chosen_by, night.stop) == ("director", "settled")
    [seen] = loopstatus.parse(
        line for line in stopped.text.splitlines(True) if loopstatus.wanted(line)
    )
    assert (seen.stop, seen.stop_why) == ("director stopped", "enough for tonight")


def test_a_director_that_fails_before_round_one_leaves_an_ordinary_fixed_night(tmp_path):
    run = go(
        directed(
            tmp_path,
            DirectorFailed("the model failed: 503"),
            argv=["--rounds", "2"],
            counts=[(10, 5, 100), (12, 6, 101), (11, 5, 99), (10, 5, 99)],
        )
    )
    assert run.stub.calls == ROUND_ONE + ROUND_TWO + _report(tmp_path / "before.db")
    assert (
        "the director failed (the model failed: 503) — the rest of the night runs the fixed schedule"
        in run.text
    )
    assert {r.origin for r in run.night.records} == {"fallback"}


def test_a_director_that_fails_mid_round_hands_the_rest_of_the_round_over(tmp_path):
    run = go(directed(tmp_path, Plan(steps=[Step("audit", size=30)]), DirectorFailed("timeout")))
    assert _kinds(run) == [
        "news", "conditions", "twins", "free", "duplicates", "audit", "risks",
        "logic", "survival", "tranches", "pipeline", "enrich", "reread", "recheck",
    ]  # fmt: skip
    # The fixed schedule takes the rest of the round without reading the rules again.
    assert [r.origin for r in run.night.records][7:] == ["fallback"] * 7
    assert sum(1 for c in run.stub.calls if c[:2] == ("conditions", "read")) == 1


def test_a_round_that_loses_answers_hands_the_night_back(tmp_path):
    run = directed(tmp_path, Plan(steps=[]), argv=["--rounds", "2"])
    run.night.guard = lambda _first: GuardResult(stopped_right=2, answers=33)
    go(run)
    assert "accuracy  answer key: 0 became right, 2 stopped being right (of 33)" in run.text
    assert "the answer key lost 2 answer(s) net" in run.text
    assert len(run.night.director.messages) == 3, "nothing asked of it after the loss"
    assert {r.origin for r in run.night.records if r.round == 2} == {"fallback"}


def test_the_director_is_told_which_step_moved_each_answer(tmp_path):
    """11-06: told only "1 stopped being right", it blamed the rulings and ran six
    logic findings all night. The news read had moved the answer."""
    from tracker.night.guard import Item

    def guard(_first):
        news = next(r for r in run.night.records if r.kind == "news")
        read = dt.datetime.fromisoformat(news.started).astimezone(dt.UTC).replace(tzinfo=None)
        found = GuardResult(stopped_right=1, answers=33)
        found.add(Item(142, "expected_online", "lost", "#142 expected_online: was right", read))
        found.add(Item(7, "mw_planned", "lost", "#7 mw_planned: was right"))
        return found

    run = directed(tmp_path, Plan(steps=[]), argv=["--rounds", "2"])
    run.night.guard = guard
    go(run)
    told = run.night.director.messages[-1]
    assert (
        "#142 expected_online: was right — read by the news step, round 1 "
        "(placed by the night; no director chooses it)"
    ) in told
    assert "#7 mw_planned: was right — no citation read tonight: a ruling, a merge" in told
    assert "      #142 expected_online: was right — read by the news step" in run.text


def test_the_director_is_told_the_hand_back_count_not_left_to_add_it_up(tmp_path):
    """11-08: it read two values set back to a week ago as answers lost and stopped the
    night with 361 searches left. The answer key had lost none."""
    run = directed(tmp_path, Plan(steps=[]), argv=["--rounds", "2"])
    run.night.guard = lambda _first: GuardResult(
        stopped_right=1, became_right=0, answers=229, flipped_back=2, week="snap"
    )
    go(run)
    told = run.night.director.messages[-1]
    assert "HAND-BACK: 1 answer(s) lost net of the 2 that hand the rest of the night" in told
    assert "values set back to a week ago and values with nothing behind them are for you" in told


def test_a_stop_with_much_of_the_night_left_is_put_to_the_director_once_more(tmp_path):
    run = directed(tmp_path)
    night = run.night
    night.guard_net = 0
    night.deadline = night.clock() + dt.timedelta(hours=7)
    question = night.stop_check()
    assert question is not None
    assert f"{night.options.search_cap} of {night.options.search_cap} searches" in question
    assert "nothing runs after a stop, not the fixed schedule either" in question
    assert "HAND-BACK: 0 answer(s) lost net" in question
    night.deadline = night.clock() + dt.timedelta(minutes=30)
    assert night.stop_check() is None, "with half an hour left a stop gives up little"


def test_on_a_fixed_night_the_director_only_predicts(tmp_path):
    predict = Plan(
        steps=[Step("audit", size=5)], predictions=[{"index": 0, "result": 3, "cny": 0.5}]
    )
    run = make(
        tmp_path, ["--rounds", "2"], counts=[(10, 5, 100), (12, 6, 101), (11, 5, 99), (10, 5, 99)]
    )
    run.night.shadow = Scripted(*[predict] * 20)
    run.night.shadow_used = True
    run.night.record_path = tmp_path / "steps.jsonl"
    go(run)
    assert run.stub.calls == ROUND_ONE + ROUND_TWO + _report(tmp_path / "before.db")
    assert run.night.records[0].expect == {"result": 3.0, "cny": 0.5}
    assert sum(1 for r in run.night.records if r.expect) == 8, "every third fixed step"
    assert "SHADOW NIGHT" in run.night.shadow.messages[0]
    assert "the director predicted in the background" in run.text


def test_background_predictions_that_fail_cost_nothing_but_themselves(tmp_path):
    run = make(tmp_path, ["--rounds", "1"])
    run.night.shadow = Scripted(DirectorFailed("no key"))
    go(run)
    assert run.stub.calls[: len(ROUND_ONE)] == ROUND_ONE
    assert "the director's background predictions stopped: no key" in run.text


def test_each_step_is_charged_what_the_ledger_gained_while_it_ran(tmp_path):
    def hook(call):
        if call[0] == "audit":
            with open(
                tmp_path / "overnight-20261029-180100.spend", "a", encoding="utf-8"
            ) as handle:
                handle.write(AUDIT_LINE)
        return 1 if call[0] == "risks" else 0

    run = make(tmp_path, ["--rounds", "1"], hook=hook)
    run.night.record_path = tmp_path / "steps.jsonl"
    go(run)
    by_kind = {r.kind: r for r in run.night.records}
    assert by_kind["audit"].cny > 0 and by_kind["logic"].cny == 0
    assert by_kind["risks"].failed and not by_kind["audit"].failed
    written = (tmp_path / "steps.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(written) == len(run.night.records)
