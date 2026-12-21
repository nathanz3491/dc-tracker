"""Read-only `tracker` commands for a model, run where they cannot change anything.

The morning analyst may run a short list of `tracker` commands, the way a person
would at a terminal, to answer a question its briefing does not. "Read-only" is not
enough of a promise on its own, and three facts found on 2026-12-19 shape how it is
kept:

* **A connection opened read-only can still write a file.** SQLite's `VACUUM INTO`
  writes its target from inside SQLite's C code, where Python's audit hooks see no
  file opened, and the tracker already runs it from a read-only connection
  (`db.vacuum_into`).
* **Not every socket is Python's.** The page fetcher's connections live in libcurl
  (`curl_cffi`) and a browser's in Playwright, outside the `socket.*` audit events.
* **The keys always load.** `Settings` reads the checkout's `.env` whatever the child
  process's environment says, so an empty environment does not take them away.

So a command never sees production. Each call runs on a copy of the database made
for this sandbox (`db.vacuum_into`), with a copy of the night's step records beside
it for `director steps` and `director prices`, in a child Python process whose working
directory is a fresh temporary directory, and which installs an audit hook before it
imports anything of the tracker's. The hook refuses: any socket, starting a process,
importing the libraries whose connections Python cannot see, writing or removing a
file outside the temporary directory, and opening any SQLite database outside it.
Keys may load, but nothing can reach the network to spend them.

What the hook cannot see is SQL a command runs itself, such as `VACUUM INTO` or
`ATTACH`. That is why the commands are a fixed list, each one read before it was
admitted, and why flags that make a command write are refused by name: the list is
the guard for what SQLite does in C, the hook for everything else. Output is clipped
and returned inside a `<data>` block: it holds article text, and the model must
treat it as data.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final

#: The commands a model may run, by their leading words. Each was read and writes
#: nothing to the database or the checkout: the free checks, the census, and the
#: views of one row, company, rule or verified answer. `answers try` reports what a
#: check would change and changes nothing (`--apply` is refused below).
ALLOWED: Final[tuple[tuple[str, ...], ...]] = (
    ("gaps",),
    ("logic", "check"),
    ("audit", "check"),
    ("answers", "show"),
    ("answers", "why"),
    ("answers", "try"),
    ("queue", "stats"),
    ("conditions", "show"),
    ("tranches", "show"),
    ("company", "show"),
    ("duplicates", "parked"),
    ("director", "steps"),
    ("director", "prices"),
)

#: Flags that make an allowed command write, refused wherever they appear.
WRITING_FLAGS: Final = frozenset(
    {"--apply", "--write", "--fix", "--yes", "--merge", "--restore", "--force", "--record"}
)

#: Seconds a command may run.
TIMEOUT_S: Final = 60
#: Characters of output handed back.
RESULT_CHARS: Final = 12_000

#: Libraries whose network connections Python's audit hooks cannot see.
BLOCKED_IMPORTS: Final = ("curl_cffi", "playwright", "websockets")

_ANSI: Final = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

#: Installed in the child before `tracker` is imported. Kept as source so the child
#: needs nothing from this module, which would import the tracker first.
GUARD: Final = r"""
import os, sys

ROOT = os.path.realpath(os.environ["TRACKER_SANDBOX_DIR"])
BLOCKED = tuple(os.environ.get("TRACKER_SANDBOX_BLOCKED", "").split(","))
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC


def _inside(path):
    try:
        real = os.path.realpath(os.fsdecode(os.fspath(path)))
    except Exception:
        return False
    return real == ROOT or real.startswith(ROOT + os.sep)


def _database(name):
    text = os.fsdecode(name) if not isinstance(name, str) else name
    if text.startswith("file:"):
        text = text[len("file:"):].split("?", 1)[0]
    return text


def _guard(event, args):
    if event == "import":
        top = (args[0] or "").split(".", 1)[0]
        if top in BLOCKED:
            raise ImportError(f"the sandbox does not load {top}: its connections bypass the guard")
    elif event.startswith("socket.") and event != "socket.gethostname":
        raise PermissionError("no network in the sandbox")
    elif event in ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn",
                   "os.spawn", "os.fork", "os.forkpty", "os.startfile", "pty.spawn"):
        raise PermissionError("no processes in the sandbox")
    elif event == "open":
        path, mode, flags = args
        if isinstance(path, int) or path is None:
            return
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and flags & WRITE_FLAGS
        )
        if writing and not _inside(path):
            raise PermissionError(f"the sandbox writes nowhere but its own directory: {path}")
    elif event in ("os.remove", "os.rename", "os.replace", "os.rmdir", "os.mkdir",
                   "os.truncate", "os.chmod", "os.chown", "os.link", "os.symlink",
                   "shutil.rmtree", "shutil.move", "shutil.copyfile", "shutil.copytree"):
        for path in args[:2]:
            if isinstance(path, (str, bytes, os.PathLike)) and not _inside(path):
                raise PermissionError(f"the sandbox changes nothing outside its directory: {path}")
    elif event == "sqlite3.connect":
        name = _database(args[0])
        if name not in (":memory:", "") and not _inside(name):
            raise PermissionError(f"the sandbox opens no database but its copy: {name}")


sys.addaudithook(_guard)
"""

#: The child: the guard, then whatever follows (`tracker`'s CLI, or a test's code).
_RUN_TRACKER: Final = (
    "import runpy, sys\n"
    "sys.argv = ['tracker', *sys.argv[1:]]\n"
    "runpy.run_module('tracker', run_name='__main__', alter_sys=True)\n"
)


class Refused(ValueError):
    """A command the sandbox will not run, with the reason in plain words."""


def check(args: Sequence[str]) -> tuple[str, ...]:
    """The command as it will run, or :class:`Refused` with why not."""
    words = tuple(str(a) for a in args)
    if not words:
        raise Refused("name a command, for example: gaps")
    if not any(words[: len(head)] == head for head in ALLOWED):
        allowed = ", ".join(" ".join(h) for h in ALLOWED)
        raise Refused(f"`{' '.join(words[:2])}` is not on the list; allowed: {allowed}")
    for word in words:
        flag = word.split("=", 1)[0]
        if flag in WRITING_FLAGS:
            raise Refused(f"{flag} makes the command write; the sandbox runs nothing that writes")
    return words


def _environment(directory: Path, db: Path) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        # The night's ledger and ceiling are for paid calls; nothing here is paid.
        if not k.startswith("TRACKER_SPEND_") and not k.startswith("PYTHON")
    }
    env.update(
        {
            "TRACKER_DB": str(db),
            "TRACKER_SANDBOX_DIR": str(directory),
            "TRACKER_SANDBOX_BLOCKED": ",".join(BLOCKED_IMPORTS),
            # The same tracker code as the caller's, whichever checkout that is.
            "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
            # Compiled files would be written beside the source, outside the sandbox.
            "PYTHONDONTWRITEBYTECODE": "1",
            "NO_COLOR": "1",
            "TERM": "dumb",
            "COLUMNS": "120",
        }
    )
    return env


def run_python(
    code: str, directory: Path, db: Path, *args: str, timeout: float = TIMEOUT_S
) -> subprocess.CompletedProcess:
    """`code` in a child behind the guard, in `directory`, on the database copy `db`."""
    return subprocess.run(
        [sys.executable, "-c", GUARD + "\n" + code, *args],
        cwd=directory,
        env=_environment(directory, db),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


class Sandbox:
    """Read-only `tracker` commands on a copy of one database.

    The copy is made on the first command and kept until :meth:`refresh`; the night
    calls that between steps, when nothing is writing, so the copy is the database as
    it stands. :meth:`close` removes the directory.
    """

    def __init__(self, db: Path | str, *, timeout: float = TIMEOUT_S, limit: int = RESULT_CHARS):
        self.db = Path(db)
        self.timeout = timeout
        self.limit = limit
        self.directory: Path | None = None
        self.copy: Path | None = None

    def _ensure(self) -> tuple[Path, Path]:
        if self.directory is None or self.copy is None or not self.copy.is_file():
            from tracker.db import vacuum_into
            from tracker.night import record

            self.directory = Path(tempfile.mkdtemp(prefix="tracker-sandbox-"))
            self.copy = self.directory / "tracker.db"
            vacuum_into(self.db, self.copy)
            # `director steps` and `director prices` read `runs/` beside the database,
            # which in here is beside the copy: without the records they answer "no
            # steps recorded yet" and name a command that writes.
            steps = self.db.parent / "runs" / record.FILENAME
            if steps.is_file():
                (self.directory / "runs").mkdir()
                shutil.copyfile(steps, self.directory / "runs" / record.FILENAME)
        return self.directory, self.copy

    def refresh(self) -> None:
        """Drop the copy; the next command copies the database again."""
        self.close()

    def close(self) -> None:
        if self.directory is not None:
            shutil.rmtree(self.directory, ignore_errors=True)
        self.directory = self.copy = None

    def run(self, command: str | Sequence[str]) -> str:
        """The command's output inside a `<data>` block, or a sentence saying why not."""
        words = shlex.split(command) if isinstance(command, str) else list(command)
        try:
            args = check(words)
        except Refused as exc:
            return f"refused: {exc}"
        directory, copy = self._ensure()
        try:
            done = run_python(_RUN_TRACKER, directory, copy, *args, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return f"`tracker {' '.join(args)}` ran past {self.timeout:g} seconds and was stopped"
        text = _ANSI.sub("", (done.stdout or "") + (done.stderr or "")).strip()
        if len(text) > self.limit:
            text = text[: self.limit] + f"\n... ({len(text) - self.limit:,} more characters cut)"
        status = "" if done.returncode == 0 else f" (exit {done.returncode})"
        return f"`tracker {' '.join(args)}`{status}:\n<data>\n{text}\n</data>"


__all__ = [
    "ALLOWED",
    "BLOCKED_IMPORTS",
    "GUARD",
    "RESULT_CHARS",
    "TIMEOUT_S",
    "WRITING_FLAGS",
    "Refused",
    "Sandbox",
    "check",
    "run_python",
]
