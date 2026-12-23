"""The nightly copies of the database: what they are called, how old ones are kept, and how
any of them is read.

The loop copies the whole database each night before anything may be deleted
(`overnight.snapshot_db`). A copy was 310 MB on 2026-12-23 and grows 5 MB a day, there
were about 147 of them, and nothing ever thinned them. None is deleted here either: each
is the only record of what the database held that night. **Two weeks after it was taken a
snapshot is compressed**, 310 MB to 72, at the end of a night (:func:`pack_old`).

**The original goes only once the copy is proved.** The compressed file is written under
another name, read back whole, and compared with what was read from the original by size
and by SHA-256; only then does it take its name and the original leave. A run killed at any
point leaves the original as it was, or both files, and the next night does it again.

**Only what the loop made.** A file is touched when its name is exactly one the loop gives,
so a copy somebody took by hand before a risky step stays as they left it. Nor is anything
younger than two weeks, or among the newest fourteen whatever their age: the accuracy check
reads the one a week old, and the morning analyst up to fourteen for each question it asks.

**Every reader opens a snapshot through :func:`opened`**, by the name it was taken under. A
compressed one is unpacked to a temporary file for as long as it is read, so
`tracker changes --against` works on any night there has been.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import os
import re
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Final

_PREFIX: Final = "tracker.backup-overnight-"
_STAMP: Final = "%Y%m%d-%H%M%S"
_NAME: Final = re.compile(rf"^{re.escape(_PREFIX)}(\d{{8}}-\d{{6}})\.db(?:\.gz)?$")
_PACKED: Final = ".gz"

#: A snapshot younger than this is never compressed.
PLAIN_FOR: Final = dt.timedelta(days=14)

#: Nor are this many of the newest, however old: after nights that did not run, the
#: fourteen the analyst reads (`analyst.SNAPSHOTS_SHOWN`) reach further back.
PLAIN_KEPT: Final = 14

_BLOCK: Final = 1 << 20


class PackError(RuntimeError):
    """The compressed copy does not hold what the snapshot holds. The snapshot was kept."""


def name_at(at: dt.datetime) -> str:
    """What the loop calls the snapshot it takes at `at`, in this machine's time."""
    return f"{_PREFIX}{at:{_STAMP}}.db"


def taken(path: Path) -> dt.datetime | None:
    """When a snapshot of the loop's was taken, by its name; None for any other file."""
    found = _NAME.match(path.name)
    try:
        return dt.datetime.strptime(found[1], _STAMP) if found else None
    except ValueError:
        return None


def nightly(directory: Path) -> list[Path]:
    """The loop's snapshots in `directory`, oldest first, compressed or not.

    One that is there both ways, because its compression was cut short, is listed once,
    as itself.
    """
    found: dict[dt.datetime, Path] = {}
    for path in sorted(Path(directory).glob(f"{_PREFIX}*")):  # `x.db` before `x.db.gz`
        at = taken(path)
        if at is not None:
            found.setdefault(at, path)
    return [found[at] for at in sorted(found)]


def find(path: Path) -> Path | None:
    """The file that holds the snapshot called `path` now, or None when nothing does."""
    path = Path(path)
    return next((p for p in (path, path.with_name(path.name + _PACKED)) if p.is_file()), None)


@contextmanager
def opened(path: Path) -> Iterator[Path]:
    """The snapshot called `path` as a file SQLite can open, for the length of the block."""
    found = find(path)
    if found is None:
        raise FileNotFoundError(f"no snapshot at {path}")
    if found.suffix != _PACKED:
        yield found
        return
    with tempfile.TemporaryDirectory(prefix="tracker-snapshot-") as folder:
        plain = Path(folder) / found.name.removesuffix(_PACKED)
        with gzip.open(found) as packed, plain.open("wb") as out:
            shutil.copyfileobj(packed, out, _BLOCK)
        yield plain


def _digest(stream: BinaryIO, out: BinaryIO | None = None) -> tuple[int, bytes]:
    """The size and SHA-256 of all of `stream`, copied to `out` on the way."""
    size, digest = 0, hashlib.sha256()
    while block := stream.read(_BLOCK):
        size += len(block)
        digest.update(block)
        if out is not None:
            out.write(block)
    return size, digest.digest()


def pack(path: Path) -> Path:
    """Compress one snapshot beside itself, prove the copy, and only then remove it."""
    packed = path.with_name(path.name + _PACKED)
    part = packed.with_name(packed.name + ".part")
    try:
        with path.open("rb") as plain, part.open("wb") as raw:
            with gzip.GzipFile(filename=path.name, mode="wb", compresslevel=6, fileobj=raw) as out:
                held = _digest(plain, out)
            raw.flush()
            os.fsync(raw.fileno())
        with gzip.open(part) as copy:
            back = _digest(copy)
        if back != held or held[0] != path.stat().st_size:
            raise PackError(f"the compressed copy of {path.name} does not match it")
        # Its own date, so a listing by date still reads in the order they were taken.
        shutil.copystat(path, part)
        os.replace(part, packed)
        path.unlink()
    finally:
        part.unlink(missing_ok=True)
    return packed


def pack_old(directory: Path, now: dt.datetime) -> list[str]:
    """Compress every snapshot of the loop's that is due. What it did, for the log.

    Stops where the disk could not hold a snapshot beside its compressed copy: the
    original is 310 MB that a full disk would take from the database being served.
    """
    due = [
        path
        for path in nightly(directory)[:-PLAIN_KEPT]
        if path.suffix != _PACKED and now.replace(tzinfo=None) - taken(path) > PLAIN_FOR
    ]
    said: list[str] = []
    done = before = after = 0
    for path in due:
        size = path.stat().st_size
        if shutil.disk_usage(directory).free < size:
            said.append(
                f"stopped at {path.name}: the disk has no room for it and its compressed copy"
            )
            break
        wal = path.with_name(path.name + "-wal")
        if wal.is_file() and wal.stat().st_size:
            said.append(f"left {path.name} as it is: it has changes beside it, in {wal.name}")
            continue
        try:
            packed = pack(path)
        except (OSError, PackError) as exc:
            said.append(f"left {path.name} as it is: {exc}")
            continue
        done, before, after = done + 1, before + size, after + packed.stat().st_size
    if done:
        said.insert(
            0,
            f"compressed {done} snapshot(s) over {PLAIN_FOR.days} days old: "
            f"{before / 1e9:.2f} GB to {after / 1e9:.2f} GB",
        )
    return said


__all__ = [
    "PLAIN_FOR",
    "PLAIN_KEPT",
    "PackError",
    "find",
    "name_at",
    "nightly",
    "opened",
    "pack",
    "pack_old",
    "taken",
]
