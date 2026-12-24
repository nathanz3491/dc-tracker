"""Teach the judge (`tracker/judge.py`) from judged value changes. Needs a GPU, torch and peft.

    python scripts/train_judge.py score judge.jsonl.gz [more.jsonl.gz] --start reader
    python scripts/train_judge.py final judge.jsonl.gz [more.jsonl.gz] --start reader --save judge

The files come from `scripts/judge_data.py`. `score` teaches the model five times, each time
without a fifth of the campuses, and scores it on those: the only honest number for a new
night. It writes every held-out opinion to ``--out``, which `scripts/fit_swapcheck.py` joins
with the swap check. `final` teaches it on every campus and saves the adapter.

Campuses in the answer key are never taught on: their rows have been corrected towards the
key, and a model that has seen them recognises a corrected row. They are scored apart.

Each change is taught both ways round, the new value and the old one, and the answer read off
is the difference (`judge.leaning`). Nothing is generated: the model's next word after
``judge.ASK`` is "right" or "wrong", and only the odds between those two are used.

None of this is a dependency of the tracker; run it from an environment of its own.
"""

from __future__ import annotations

import argparse
import gzip
import json
import random
import time
from pathlib import Path

import numpy as np
import torch
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    get_cosine_schedule_with_warmup,
)

BASE = "Qwen/Qwen3.5-2B"
#: As in `tracker/judge.py`, which cannot be imported where only this file is copied.
ASK, YES, NO = "\n\nIs the new value right for this campus? The new value is", " right", " wrong"
#: Below `judge.CONTEXT`, which the server cuts a text to without a word.
LONGEST = 4000
#: Texts a step learns from, and how many tokens of them go through at once: 15 GB. Keeping
#: fewer activations and recomputing the rest is three times slower.
STEP, ROOM = 16, 3000
TARGETS = [
    "q_proj", "k_proj", "v_proj", "o_proj", "in_proj_qkv", "out_proj",
    "gate_proj", "up_proj", "down_proj",
]  # fmt: skip


def auc(labels, scores) -> float:
    labels, scores = np.asarray(labels, bool), np.asarray(scores, float)
    if labels.all() or not labels.any():
        return float("nan")
    above = scores[labels][:, None] - scores[~labels][None, :]
    return float(((above > 0) + 0.5 * (above == 0)).mean())


def together(some, texts: list[list[int]], room: int) -> list[list[int]]:
    """Texts of like length in batches that hold no more than `room` tokens, padding included."""
    out: list[list[int]] = []
    for i in sorted(some, key=lambda i: len(texts[i])):
        if out and len(texts[i]) * (len(out[-1]) + 1) <= room:
            out[-1].append(i)
        else:
            out.append([i])
    return out


class Judge:
    """The base model with the starting adapters folded in and a fresh one to teach."""

    def __init__(self, start: list[str], seed: int, dropout: float) -> None:
        torch.manual_seed(seed)
        self.tok = AutoTokenizer.from_pretrained(BASE)
        self.yes, self.no = (self.tok(w)["input_ids"][0] for w in (YES, NO))
        self.pad = self.tok.convert_tokens_to_ids("<|im_end|>")
        model = AutoModelForCausalLM.from_pretrained(
            BASE, dtype=torch.bfloat16, attn_implementation="sdpa"
        ).cuda()
        for adapter in start:
            model = PeftModel.from_pretrained(model, adapter).merge_and_unload()
        model.config.use_cache = False
        self.model = get_peft_model(
            model,
            LoraConfig(
                r=16,
                lora_alpha=16,
                lora_dropout=dropout,
                task_type="CAUSAL_LM",
                target_modules=TARGETS,
            ),
        )
        self.weights = [p for p in self.model.parameters() if p.requires_grad]
        for p in self.weights:
            p.data = p.data.float()

    def read(self, texts: list[str]) -> list[list[int]]:
        """The tokens of each text with the question, joined first: split, the end of the text
        and the blank line after it are other tokens than the ones the server makes of them."""
        ids = self.tok([text + ASK for text in texts])["input_ids"]
        assert max(map(len, ids)) <= LONGEST, "a text outgrew the room the server gives it"
        return ids

    def last(self, batch: list[list[int]]) -> torch.Tensor:
        """What the model holds in mind after each text, before it says its next word."""
        width = max(map(len, batch))
        ids = torch.full((len(batch), width), self.pad)
        mask = torch.zeros((len(batch), width), dtype=torch.long)
        for row, one in enumerate(batch):
            ids[row, : len(one)] = torch.tensor(one)
            mask[row, : len(one)] = 1
        with torch.autocast("cuda", dtype=torch.bfloat16):
            hidden = self.model.base_model.model.model(
                input_ids=ids.cuda(), attention_mask=mask.cuda()
            ).last_hidden_state
        return hidden[torch.arange(len(batch)), torch.tensor([len(one) - 1 for one in batch])]

    def odds(self, last: torch.Tensor) -> torch.Tensor:
        """How much likelier "right" is than "wrong" as the next word, per text."""
        words = self.model.base_model.model.lm_head.weight[[self.yes, self.no]].float()
        scores = last.float() @ words.T
        return scores[:, 0] - scores[:, 1]

    def missed(self, last: torch.Tensor) -> torch.Tensor:
        """How far the next word is from being one of the two: minus the log of their chance.

        The odds alone leave the other words as likely as they were, and the server gives only
        the twenty likeliest: taught without this, the lesser of the two came out nineteenth.
        """
        head = self.model.base_model.model.lm_head
        words = head(last.to(head.weight.dtype)).float()
        return words.logsumexp(1) - words[:, [self.yes, self.no]].logsumexp(1)

    def teach(self, texts, labels, epochs: float, rate: float) -> float:
        steps = max(1, int(epochs * len(texts) / STEP))
        optimiser = torch.optim.AdamW(self.weights, lr=rate, weight_decay=0.01, fused=True)
        schedule = get_cosine_schedule_with_warmup(optimiser, max(1, steps // 10), steps)
        self.model.train()
        order, losses = [], []
        for _ in range(steps):
            if len(order) < STEP:
                order += random.sample(range(len(texts)), len(texts))
            some, order = order[:STEP], order[STEP:]
            for part in together(some, texts, ROOM):
                target = torch.tensor([labels[i] for i in part], dtype=torch.float32).cuda()
                last = self.last([texts[i] for i in part])
                loss = torch.nn.functional.binary_cross_entropy_with_logits(
                    self.odds(last), target * 0.9 + 0.05
                )
                ((loss + 0.1 * self.missed(last).mean()) * len(part) / STEP).backward()
                losses.append(loss.item())
            torch.nn.utils.clip_grad_norm_(self.weights, 1.0)
            optimiser.step()
            schedule.step()
            optimiser.zero_grad(set_to_none=True)
        return float(np.mean(losses[-100:]))

    @torch.no_grad()
    def ask(self, texts) -> np.ndarray:
        self.model.eval()
        out = np.zeros(len(texts))
        for part in together(range(len(texts)), texts, 5 * ROOM):
            out[part] = self.odds(self.last([texts[i] for i in part])).cpu().numpy()
        return out


def load(paths: list[Path]) -> list[dict]:
    rows = []
    for path in paths:
        with gzip.open(path, "rt", encoding="utf-8") as lines:
            rows += [json.loads(line) for line in lines]
    return rows


def lessons(rows: list[dict], both: bool) -> list[tuple[str, float]]:
    """Every text with a settled verdict on the value it asks about."""
    out = [(r["text"], float(r["after_verdict"] == "right")) for r in rows if known(r, "after")]
    if both:
        out += [
            (r["back"], float(r["before_verdict"] == "right")) for r in rows if known(r, "before")
        ]
    return out


def known(row: dict, side: str) -> bool:
    return row[f"{side}_verdict"] in ("right", "wrong")


def report(rows: list[dict], new: np.ndarray, old: np.ndarray) -> None:
    lean = new - old
    kinds = {
        k: [i for i, r in enumerate(rows) if r["kind"] == k] for k in ("filled", "swap", "emptied")
    }
    for name, some in {"all": list(range(len(rows))), **kinds}.items():
        some = [i for i in some if known(rows[i], "after")]
        right = [rows[i]["after_verdict"] == "right" for i in some]
        print(
            f"  {name:8s} n {len(some):4d}  new value right? asked once {auc(right, new[some]):.3f}, "
            f"both ways {auc(right, lean[some]):.3f}"
        )
    for name, wanted in (("both sides live", "facts"), ("can be held", "can_hold")):
        some = [
            i
            for i, r in enumerate(rows)
            if r[wanted] and {r["after_verdict"], r["before_verdict"]} == {"right", "wrong"}
        ]
        better = np.array([rows[i]["after_verdict"] == "right" for i in some])
        order = np.argsort(lean[some])
        cuts = []
        for share in (0.2, 0.3, 0.4, 0.5, 0.6):
            low = better[order[: round(share * len(some))]]
            cuts.append(f"{share:.0%} {int((~low).sum())}/{int(low.sum())}")
        print(
            f"  swaps, {name}: n {len(some)}, worse {int((~better).sum())}; better or worse? asked once "
            f"{auc(better, new[some]):.3f}, both ways {auc(better, lean[some]):.3f} | lowest part, "
            f"worse/better: {'  '.join(cuts)}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("what", choices=("score", "final"))
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--start", nargs="*", default=[], help="adapters to fold in first")
    parser.add_argument("--epochs", type=float, default=2.0)
    parser.add_argument("--rate", type=float, default=1e-4)
    parser.add_argument("--dropout", type=float, default=0.05)
    parser.add_argument("--one-way", action="store_true", help="teach the new value only")
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--only", type=int, nargs="*", help="run these folds only")
    parser.add_argument("--save", type=Path, default=Path("judge"))
    parser.add_argument("--out", type=Path, default=Path("opinions.json"))
    args = parser.parse_args()
    torch.set_num_threads(4)
    torch.backends.cuda.matmul.allow_tf32 = True
    random.seed(0)
    rows = load(args.files)
    began = time.time()

    def taught(some: list[dict], seed: int) -> Judge:
        judge = Judge(args.start, seed, args.dropout)
        pairs = lessons(some, not args.one_way)
        texts, labels = judge.read([t for t, _ in pairs]), [y for _, y in pairs]
        if seed == 0:
            print(
                f"  tokens a text: median {int(np.median([len(t) for t in texts]))}, longest {max(map(len, texts))}"
            )
        loss = judge.teach(texts, labels, args.epochs, args.rate)
        print(
            f"  {len(texts)} lessons, last loss {loss:.3f}, {time.time() - began:.0f}s", flush=True
        )
        return judge

    if args.what == "final":
        judge = taught([r for r in rows if not r["key"]], 0)
        judge.model.save_pretrained(args.save)
        print(f"saved {args.save}")
        return
    ids = sorted({r["project_id"] for r in rows if not r["key"]})
    random.shuffle(ids)
    fold = {pid: i % args.folds for i, pid in enumerate(ids)}
    new, old = np.full(len(rows), np.nan), np.full(len(rows), np.nan)
    keyed: list[tuple[np.ndarray, np.ndarray]] = []
    on_key = [i for i, r in enumerate(rows) if r["key"]]
    for f in args.only if args.only is not None else range(args.folds):
        judge = taught([r for r in rows if not r["key"] and fold[r["project_id"]] != f], f)
        here = [i for i, r in enumerate(rows) if not r["key"] and fold[r["project_id"]] == f]
        new[here] = judge.ask(judge.read([rows[i]["text"] for i in here]))
        old[here] = judge.ask(judge.read([rows[i]["back"] for i in here]))
        keyed.append(
            (
                judge.ask(judge.read([rows[i]["text"] for i in on_key])),
                judge.ask(judge.read([rows[i]["back"] for i in on_key])),
            )
        )
        some = [i for i in here if known(rows[i], "after")]
        right = [rows[i]["after_verdict"] == "right" for i in some]
        print(f"fold {f}: {auc(right, new[some]):.3f}, {time.time() - began:.0f}s", flush=True)
        del judge
        torch.cuda.empty_cache()
    seen = [i for i in range(len(rows)) if not np.isnan(new[i])]
    print("campuses it was not taught on:")
    report([rows[i] for i in seen], new[seen], old[seen])
    if on_key:
        new[on_key] = np.mean([a for a, _ in keyed], 0)
        old[on_key] = np.mean([b for _, b in keyed], 0)
        print("answer-key campuses, never taught on:")
        report([rows[i] for i in on_key], new[on_key], old[on_key])
    args.out.write_text(
        json.dumps(
            [
                {
                    **{k: r[k] for k in ("id", "project_id", "field", "night", "before", "after")},
                    "new": None if np.isnan(a) else round(float(a), 4),
                    "old": None if np.isnan(b) else round(float(b), 4),
                }
                for r, a, b in zip(rows, new, old, strict=True)
            ]
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
