"""Fit the swap check's weights (`tracker/swapcheck.py`) on judged value changes.

    python scripts/fit_swapcheck.py judged.jsonl.gz [more.jsonl.gz]
    python scripts/fit_swapcheck.py judged.jsonl.gz --opinions opinions.json --judge TAG --write

The files are what `scripts/judge_data.py` writes: each judged change with the facts the check
sees, read from the nightly snapshot nearest after it, so nothing that was learned later can
leak into them. Campuses in the answer key are left out, because the key's own corrections
would teach the check to recognise a corrected row.

Two sets of weights come out, both on the question "which of the two values should the row
hold?". One uses the facts alone; it decides when the judge cannot be asked. The other adds
how much rather the judge would have the new value (`judge.leaning`), taken from
``--opinions``: what `scripts/train_judge.py score` wrote, where every campus was read by a
judge that had not been taught on it. ``TAG`` is the model's name on the Ollama server.

Prints, for each, the score on campuses held out in eight folds, with a 95% interval from
resampling campuses, and what holding below each cut would keep and put off among the changes
the check may hold. The cut sits just under even odds: a held value that was the better one is
mostly lost, not late, so it costs what a kept one gains. `--write` replaces
`tracker/seed/swapcheck.json`. No packages beyond the tracker's own: the regression is
thirty-odd columns and a few hundred rows.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import swapcheck

#: Hold when the new value is likelier the worse one, and by a little more than a hair: on
#: the verdicts of 2026-12-24 what fell between here and 0.5 came out level, and a hold that
#: gains nothing still keeps a fresh report from the reader.
CUT = 0.45
#: Ridge penalty. Chosen once, on the first batch of verdicts, before the second was read.
PENALTY = 12.0
FOLDS = 8
#: What the judge's opinion is called among the facts.
OPINION = "leaning"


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


def better(one: dict) -> str | None:
    """Which value the row should hold, "new" or "old", or None where nobody can say."""
    said = one.get("better")
    if said is None:
        said = {("right", "wrong"): "new", ("wrong", "right"): "old"}.get(
            (one["after_verdict"], one["before_verdict"])
        )
    return said if said in ("new", "old") else None


def _load(paths: list[Path], opinions: Path | None) -> list[dict]:
    """The usable changes, each with the judge's opinion where one was given."""
    rows = []
    for path in paths:
        with gzip.open(path, "rt", encoding="utf-8") as lines:
            rows += [json.loads(line) for line in lines]
    rows = [r for r in rows if r["facts"] and not r["key"] and better(r)]
    if opinions is not None:
        said = {
            (o["project_id"], o["field"], o["night"]): o["new"] - o["old"]
            for o in json.loads(opinions.read_text(encoding="utf-8"))
            if o["new"] is not None and o["old"] is not None
        }
        for r in rows:
            r[OPINION] = said[r["project_id"], r["field"], r["night"]]
    return rows


def _held_out(facts: list[dict], labels: list[int], groups: list[int]) -> list[float]:
    ids = sorted(set(groups))
    random.Random(0).shuffle(ids)
    fold = {pid: i % FOLDS for i, pid in enumerate(ids)}
    out = [0.0] * len(facts)
    for f in range(FOLDS):
        train = [i for i, g in enumerate(groups) if fold[g] != f]
        weights = fit([facts[i] for i in train], [labels[i] for i in train])
        for i, g in enumerate(groups):
            if fold[g] == f:
                out[i] = swapcheck.score(facts[i], weights)
    return out


def _resampled(groups: list[int], measure, times: int = 300) -> tuple[float, float]:
    """The 95% interval of `measure` over campuses drawn again with replacement."""
    by_group: dict[int, list[int]] = {}
    for i, g in enumerate(groups):
        by_group.setdefault(g, []).append(i)
    ids, draw = sorted(by_group), random.Random(1)
    got = sorted(
        measure([i for g in draw.choices(ids, k=len(ids)) for i in by_group[g]])
        for _ in range(times)
    )
    return got[int(0.025 * times)], got[int(0.975 * times) - 1]


def _study(name: str, rows: list[dict], facts: list[dict]) -> dict:
    """Fit one set of weights, print what it is worth on unseen campuses, and return it."""
    labels = [int(better(r) == "new") for r in rows]
    groups = [r["project_id"] for r in rows]
    seen = _held_out(facts, labels, groups)
    score = auc(labels, seen)
    low, high = _resampled(groups, lambda s: auc([labels[i] for i in s], [seen[i] for i in s]))
    can = [i for i, r in enumerate(rows) if r["can_hold"]]
    print(
        f"{name}: score on unseen campuses {score:.3f} ({low:.2f} to {high:.2f}); on the "
        f"{len(can)} it may hold {auc([labels[i] for i in can], [seen[i] for i in can]):.3f}"
    )

    def worth(some: list[int], cut: float) -> tuple[int, int]:
        held = [i for i in some if seen[i] < cut]
        kept = sum(1 - labels[i] for i in held)
        return kept, len(held) - kept

    for cut in (0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6):
        kept, lost = worth(can, cut)
        print(f"  hold below {cut:.2f}: keeps {kept} better values, puts off {lost}")
    may = set(can)
    net = _resampled(groups, lambda s: (w := worth([i for i in s if i in may], CUT))[0] - w[1])
    kept, lost = worth(can, CUT)
    print(f"  at {CUT}: {kept - lost:+d} on balance, 95% interval {net[0]:+d} to {net[1]:+d}")
    for field in sorted(swapcheck.HOLDS):
        some = [i for i in can if rows[i]["field"] == field]
        kept, lost = worth(some, CUT)
        old = sum(1 - labels[i] for i in some)
        print(
            f"    {field}: {len(some)}, the old one better in {old}; holds {kept + lost}, "
            f"keeps {kept}, puts off {lost}"
        )
    weights = fit(facts, labels)
    top = sorted(zip(weights["names"], weights["weights"], strict=True), key=lambda t: -abs(t[1]))
    print("  strongest: " + ", ".join(f"{n} {w:+.2f}" for n, w in top[:10]))
    return {
        "score": round(score, 3),
        "interval": [round(low, 3), round(high, 3)],
        "cut": CUT,
        **{
            k: ([round(v, 5) for v in vs] if k != "names" and isinstance(vs, list) else vs)
            for k, vs in weights.items()
        },
        "bias": round(weights["bias"], 5),
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--opinions", type=Path)
    parser.add_argument("--judge", metavar="TAG", help="the judge's name on the Ollama server")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    rows = _load(args.files, args.opinions)
    if len(rows) < 100:
        print(f"only {len(rows)} usable verdicts; not enough to fit on", file=sys.stderr)
        return 1
    new = sum(better(r) == "new" for r in rows)
    campuses = len({r["project_id"] for r in rows})
    print(
        f"{len(rows)} replacements ({new} better, {len(rows) - new} worse) on {campuses} campuses"
    )
    out = {
        "fitted": dt.date.today().isoformat(),
        "examples": len(rows),
        "campuses": campuses,
        **_study("the facts alone", rows, [r["facts"] for r in rows]),
    }
    if args.opinions is not None:
        said = [{**r["facts"], OPINION: r[OPINION]} for r in rows]
        out["judge"] = {"model": args.judge, **_study("with the judge", rows, said)}
    if args.write:
        if args.opinions is not None and not args.judge:
            print("say which model these opinions are from: --judge TAG", file=sys.stderr)
            return 1
        target = Path(__file__).resolve().parent.parent / "tracker" / "seed" / "swapcheck.json"
        target.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
