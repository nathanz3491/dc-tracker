"""Write judged value changes as the text the judge is taught on (`tracker/judge.py`).

    python scripts/judge_data.py verdicts.json --backups DIR --articles DIR --out judge.jsonl.gz
    python scripts/judge_data.py --list 2026-10-01 --backups DIR --out changes.json

`verdicts.json` is the file `scripts/fit_swapcheck.py` reads. Each change is taken from the
nightly snapshot nearest after it, so the text holds what the row and its citations said that
night and nothing read since: a page read again keeps its first date, and taken from today's
database a later correction passes for that night's evidence.

One line per change: ``text`` asks about the new value and ``back`` about the old one, with
``after`` and ``before`` the verdicts on each; ``facts`` are what the swap check sees, or null
where one side has no live claim; ``can_hold`` marks the changes it may hold; ``key`` marks
campuses in the answer key, which are left out of the teaching. ``--room 2`` writes longer
quotes, for a reader that is to give the verdicts.

``--list`` writes the replaced values themselves, every night from a date on, with no
verdicts: what there is to judge.

Runs where the snapshots are, reads them only, and writes nothing but its output.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import sqlite3
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from functools import partial
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import judge, snapshots, swapcheck

#: What `upsert.claims_by_field` reads of a citation. A snapshot from before a column was
#: added has none of it.
_CITATION = (
    "id", "project_id", "url", "source_type", "claims", "quotes", "claim_meta", "fields",
    "fetched_at", "published_at", "extractor", "unconfirmed_fields", "unconfirmed_reasons",
    "rulings",
)  # fmt: skip
_ROW = ("id", "dedup_key", "name", "company", "city", "county", "state", *swapcheck.FIELDS)


def _when(value: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(value.replace("T", " ")[:26]) if value else None


def _columns(db: sqlite3.Connection, table: str, wanted: tuple[str, ...]) -> list[str]:
    have = {r[1] for r in db.execute(f"pragma table_info({table})")}
    return [c for c in wanted if c in have]


def _rows(db: sqlite3.Connection) -> dict[int, SimpleNamespace]:
    columns = _columns(db, "project", _ROW)
    empty = dict.fromkeys(_ROW)
    return {
        r[0]: SimpleNamespace(**empty | dict(zip(columns, r, strict=True)))
        for r in db.execute(f"select {', '.join(columns)} from project")
    }


def _claims(db: sqlite3.Connection, project_id: int) -> dict[str, list[Any]]:
    """The campus's claims as the merge read them, without the answer key's own citation."""
    from tracker.upsert import claims_by_field

    columns = _columns(db, "source", _CITATION)
    cited = []
    for r in db.execute(
        f"select {', '.join(columns)} from source where project_id = ? and claims is not null",
        (project_id,),
    ):
        held = dict.fromkeys(_CITATION) | dict(zip(columns, r, strict=True))
        held["fetched_at"] = _when(held["fetched_at"])
        held["published_at"] = _when(held["published_at"])
        if held["extractor"] != "answer key":
            cited.append(SimpleNamespace(**held))
    return claims_by_field(cited)


def _open(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)


def _page(folder: Path, url: str) -> str | None:
    from tracker.ingest.fetch import cache_path

    path = cache_path(url, folder)
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None


def _may_hold(facts: dict[str, float] | None, name: str) -> bool:
    return bool(facts) and name in swapcheck.HOLDS and facts["new_first"] < swapcheck.ENOUGH


def _night(job: tuple[Path, list[dict]], articles: Path, room: float) -> list[dict]:
    """The texts of one night's changes, from the snapshot taken after it."""
    path, changes = job
    out = []
    with snapshots.opened(path) as file:
        db = _open(file)
        rows = _rows(db)
        for one in changes:
            project, name = rows.get(one["project_id"]), one["field"]
            if project is None:
                continue
            claims = _claims(db, project.id).get(name, [])
            before, after = one["before"], one["after"]
            night = dt.date.fromisoformat(one["night"])
            facts = None
            if swapcheck.replaces(name, before, after):
                facts = swapcheck.features(name, before, after, claims, night)
            write = partial(
                judge.pack,
                project,
                name,
                claims=claims,
                night=night,
                page=partial(_page, articles),
                room=room,
            )
            out.append(
                {
                    **{k: one[k] for k in ("project_id", "field", "night", "before", "after")},
                    "id": one.get("id"),
                    "kind": "filled" if before is None else "emptied" if after is None else "swap",
                    "text": write(before, after),
                    "back": write(after, before),
                    "facts": facts,
                    "can_hold": _may_hold(facts, name),
                    "after_verdict": one.get("after_verdict"),
                    "before_verdict": one.get("before_verdict"),
                    "better": one.get("better"),
                }
            )
        db.close()
    return out


def _list(pair: tuple[Path, Path]) -> list[dict]:
    """Every value replaced between two snapshots."""
    first, second = pair
    night = snapshots.taken(first).date()
    out = []
    with snapshots.opened(first) as a, snapshots.opened(second) as b:
        db = _open(b)
        old_db = _open(a)
        was, now = _rows(old_db), _rows(db)
        old_db.close()
        for pid, old in was.items():
            project = now.get(pid)
            if project is None or project.dedup_key != old.dedup_key:
                continue
            claims = None
            for name in swapcheck.FIELDS:
                before, after = getattr(old, name), getattr(project, name)
                if not swapcheck.replaces(name, before, after):
                    continue
                claims = claims if claims is not None else _claims(db, pid)
                facts = swapcheck.features(name, before, after, claims.get(name, []), night)
                out.append(
                    {
                        "project_id": pid,
                        "field": name,
                        "night": night.isoformat(),
                        "before": before,
                        "after": after,
                        "live": facts is not None,
                        "can_hold": _may_hold(facts, name),
                    }
                )
        db.close()
    return out


def _nightly(folder: Path) -> list[Path]:
    """One snapshot a night, the first: a loop started again the same evening took another."""
    first: dict[dt.date, Path] = {}
    for path in snapshots.nightly(folder):
        first.setdefault(snapshots.taken(path).date(), path)
    return [first[day] for day in sorted(first)]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("verdicts", type=Path, nargs="?")
    parser.add_argument("--list", metavar="DATE", help="write what there is to judge since DATE")
    parser.add_argument("--backups", type=Path, required=True)
    parser.add_argument("--articles", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--room", type=float, default=1.0)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args(argv)
    kept = _nightly(args.backups)
    db = _open(snapshots.find(kept[-1]))
    key = {r[0] for r in db.execute("select distinct project_id from answer_key")}
    db.close()

    with ProcessPoolExecutor(args.workers) if args.workers > 1 else nullcontext() as pool:
        each = pool.map if pool else map
        if args.list:
            since = dt.date.fromisoformat(args.list)
            pairs = [(a, b) for a, b in pairwise(kept) if snapshots.taken(a).date() >= since]
            found = [one for part in each(_list, pairs) for one in part]
            for one in found:
                one["key"] = one["project_id"] in key
            args.out.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
            print(f"{len(found)} replaced values, {sum(o['can_hold'] for o in found)} can be held")
            return 0
        judged = json.loads(args.verdicts.read_text(encoding="utf-8"))
        jobs: dict[Path, list[dict]] = defaultdict(list)
        missed = 0
        for one in judged:
            night = dt.date.fromisoformat(one["night"])
            later = next((p for p in kept if snapshots.taken(p).date() > night), None)
            if later is None:
                missed += 1
            else:
                jobs[later].append(one)
        work = partial(_night, articles=args.articles, room=args.room)
        found = [one for part in each(work, jobs.items()) for one in part]
    with gzip.open(args.out, "wt", encoding="utf-8") as out:
        for one in found:
            out.write(
                json.dumps(one | {"key": one["project_id"] in key}, ensure_ascii=False) + "\n"
            )
    print(
        f"{len(found)} changes written, {sum(o['can_hold'] for o in found)} of them can be held; "
        f"{missed} with no snapshot after them, {len(judged) - missed - len(found)} whose row is gone"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
