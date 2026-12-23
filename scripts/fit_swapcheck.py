"""Fit the swap check's weights (`tracker/swapcheck.py`) on judged value changes.

    python scripts/fit_swapcheck.py verdicts.json [--db data/tracker.db] [--write]

`verdicts.json` is a list of judged changes, each
``{"project_id", "field", "night", "before", "after", "after_verdict", "before_verdict"}``
with verdicts right / wrong / unsure. The evidence is read from the database as it stood on
that night: citations first read later are left out, and a claim ruled out later counts as
the live claim it was. Campuses in the answer key are left out
too, because the key's own corrections would teach the check to recognise a corrected row.

**One thing it cannot undo**: a page read again keeps the date it was first read, so what a
later reading changed is taken for that night's evidence. It flatters the score a little.
The verdicts of 2026-12-23 score 0.71 this way, and 0.67 (0.60 to 0.73) with each night read
from the nearest snapshot taken after it.

Prints the score on campuses held out in eight folds, with a 95% interval from resampling
campuses, and what the check would have kept and put off by holding the lowest-scoring part
of what it can hold (`swapcheck.HOLDS`); `--write`
replaces `tracker/seed/swapcheck.json`. No packages beyond the tracker's own: the regression
is thirty-odd columns and a few hundred rows.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import random
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import swapcheck

#: The cut is the score below which this share of all swaps falls: past three in ten, each
#: further hold kept hardly more right values than it put off good ones.
HOLD = 0.30
#: Ridge penalty. Chosen once, on the first batch of verdicts, before the second was read.
PENALTY = 12.0
FOLDS = 8


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with pivoting."""
    n = len(b)
    m = [[*row, y] for row, y in zip(a, b, strict=True)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        for r in range(i + 1, n):
            f = m[r][i] / m[i][i]
            for c in range(i, n + 1):
                m[r][c] -= f * m[i][c]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (m[i][n] - sum(m[i][c] * x[c] for c in range(i + 1, n))) / m[i][i]
    return x


def fit(rows: list[dict[str, float]], labels: list[int]) -> dict:
    """Ridge logistic regression by Newton's method, on standardised columns."""
    names = sorted(rows[0])
    mean = [sum(r[k] for r in rows) / len(rows) for k in names]
    scale = [
        math.sqrt(sum((r[k] - m) ** 2 for r in rows) / len(rows)) or 1.0
        for k, m in zip(names, mean, strict=True)
    ]
    x = [[1.0, *((r[k] - m) / s for k, m, s in zip(names, mean, scale, strict=True))] for r in rows]
    size = len(names) + 1
    w = [0.0] * size
    for _ in range(25):
        p = [1 / (1 + math.exp(-sum(a * b for a, b in zip(row, w, strict=True)))) for row in x]
        grad = [
            sum((y - q) * row[j] for row, y, q in zip(x, labels, p, strict=True))
            - (PENALTY * w[j] if j else 0.0)
            for j in range(size)
        ]
        hess = [
            [
                sum(q * (1 - q) * row[i] * row[j] for row, q in zip(x, p, strict=True))
                + (PENALTY if i == j and i else 0.0)
                + (1e-9 if i == j else 0.0)
                for j in range(size)
            ]
            for i in range(size)
        ]
        step = _solve(hess, grad)
        w = [a + b for a, b in zip(w, step, strict=True)]
        if max(map(abs, step)) < 1e-6:
            break
    return {"names": names, "mean": mean, "scale": scale, "weights": w[1:], "bias": w[0]}


def auc(labels: list[int], scores: list[float]) -> float:
    pos = [s for s, y in zip(scores, labels, strict=True) if y]
    neg = [s for s, y in zip(scores, labels, strict=True) if not y]
    wins = sum((a > b) + 0.5 * (a == b) for a in pos for b in neg)
    return wins / max(1, len(pos) * len(neg))


#: What `upsert.claims_by_field` reads of a citation.
_READ = (
    "id", "url", "source_type", "claims", "quotes", "claim_meta", "fields", "fetched_at",
    "published_at", "extractor", "unconfirmed_fields", "unconfirmed_reasons",
)  # fmt: skip


def _that_night(source, name: str, night: dt.date) -> SimpleNamespace:
    """A citation without the ruling on `name` that was made after `night`."""
    from tracker.conflicts import ruling_of

    was = SimpleNamespace(**{column: getattr(source, column) for column in _READ}, rulings=None)
    ruling = ruling_of(source, name)
    if ruling is not None and ruling.on is not None and ruling.on > night:
        reasons = json.loads(source.unconfirmed_reasons or "{}")
        reasons.pop(name, None)
        was.unconfirmed_reasons = json.dumps(reasons) if reasons else None
        doubted = {f.strip() for f in (source.unconfirmed_fields or "").split(",") if f.strip()}
        if name in (source.fields or ""):
            doubted.discard(name)
        was.unconfirmed_fields = ",".join(sorted(doubted)) or None
    return was


def _examples(path: Path, db: Path) -> tuple[list[dict], list[int], list[int], list[str], int]:
    """Each usable verdict as (its facts, whether the new value was the right one, its
    campus, its field), as four lists, and how many had nothing left behind one side."""
    from tracker import answer_key
    from tracker.db import open_db, session_scope
    from tracker.models import Project
    from tracker.upsert import claims_by_field

    judged = json.loads(path.read_text(encoding="utf-8"))
    rows, labels, groups, fields, skipped = [], [], [], [], 0
    engine = open_db(db)
    try:
        with session_scope(engine, commit=False) as session:
            answered = {a.project_id for a in answer_key.answers(session, reopened=True)}
            for one in judged:
                verdicts = {one["after_verdict"], one["before_verdict"]}
                project = session.get(Project, one["project_id"])
                if verdicts != {"right", "wrong"} or project is None:
                    continue
                if project.id in answered:
                    continue
                if not swapcheck.replaces(one["field"], one["before"], one["after"]):
                    continue
                night = dt.date.fromisoformat(one["night"])
                # A night starts at 18:01 on its date and ends before the day does in UTC,
                # which is what `fetched_at` holds.
                cited = [
                    _that_night(s, one["field"], night)
                    for s in project.sources
                    if s.fetched_at.date() <= night and s.extractor != "answer key"
                ]
                claims = claims_by_field(cited).get(one["field"], [])
                facts = swapcheck.features(one["field"], one["before"], one["after"], claims, night)
                if facts is None:
                    skipped += 1
                    continue
                rows.append(facts)
                labels.append(int(one["after_verdict"] == "right"))
                groups.append(project.id)
                fields.append(one["field"])
    finally:
        engine.dispose()
    return rows, labels, groups, fields, skipped


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("verdicts", type=Path)
    parser.add_argument("--db", type=Path, default=Path("data/tracker.db"))
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    rows, labels, groups, fields, skipped = _examples(args.verdicts, args.db)
    if len(rows) < 100:
        print(f"only {len(rows)} usable verdicts; not enough to fit on", file=sys.stderr)
        return 1

    ids = sorted(set(groups))
    random.Random(0).shuffle(ids)
    fold = {pid: i % FOLDS for i, pid in enumerate(ids)}
    held_out = [0.0] * len(rows)
    for f in range(FOLDS):
        train = [i for i, g in enumerate(groups) if fold[g] != f]
        weights = fit([rows[i] for i in train], [labels[i] for i in train])
        for i, g in enumerate(groups):
            if fold[g] == f:
                held_out[i] = swapcheck.score(rows[i], weights)
    draw = random.Random(1)
    by_group: dict[int, list[int]] = {}
    for i, g in enumerate(groups):
        by_group.setdefault(g, []).append(i)
    spread = []
    for _ in range(300):
        some = [i for g in draw.choices(ids, k=len(ids)) for i in by_group[g]]
        spread.append(auc([labels[i] for i in some], [held_out[i] for i in some]))
    spread.sort()
    score = auc(labels, held_out)
    print(
        f"{len(rows)} swaps ({sum(labels)} better, {len(labels) - sum(labels)} worse) on "
        f"{len(ids)} campuses; {skipped} with nothing left behind one side\n"
        f"score on unseen campuses {score:.3f} ({spread[7]:.2f} to {spread[292]:.2f})"
    )
    order = sorted(range(len(rows)), key=lambda i: held_out[i])
    for share in (0.1, 0.2, 0.3, 0.4):
        low = order[: int(share * len(order))]
        kept = sum(1 - labels[i] for i in low)
        print(
            f"  the lowest {share:.0%}: {kept} right values given up for {len(low) - kept} better"
        )
    # From the scores on unseen campuses, which are less sure of themselves than the
    # fitted ones and are what a new night's changes will look like.
    cut = sorted(held_out)[int(HOLD * len(held_out))]
    can = [
        i
        for i, name in enumerate(fields)
        if name in swapcheck.HOLDS and rows[i]["new_first"] < swapcheck.ENOUGH
    ]
    holds = [i for i in can if held_out[i] < cut]
    kept = sum(1 - labels[i] for i in holds)
    print(
        f"what the check holds: {len(holds)} of the {len(can)} it can, which keeps {kept} right "
        f"value(s) and puts off {len(holds) - kept} better one(s)"
    )

    weights = fit(rows, labels)
    out = {
        "fitted": dt.date.today().isoformat(),
        "examples": len(rows),
        "campuses": len(ids),
        "score": round(score, 3),
        "interval": [round(spread[7], 3), round(spread[292], 3)],
        "cut": round(cut, 4),
        **{
            k: ([round(v, 5) for v in vs] if k != "names" and isinstance(vs, list) else vs)
            for k, vs in weights.items()
        },
        "bias": round(weights["bias"], 5),
    }
    print(f"  cut {out['cut']}: hold when the new figure's chance is below it")
    top = sorted(zip(weights["names"], weights["weights"], strict=True), key=lambda t: -abs(t[1]))
    print("  strongest: " + ", ".join(f"{n} {w:+.2f}" for n, w in top[:10]))
    if args.write:
        target = Path(__file__).resolve().parent.parent / "tracker" / "seed" / "swapcheck.json"
        target.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
