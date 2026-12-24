# The judge

Each night about forty stored values give way to another figure read that day, and close to
half of those swaps make the row worse. The nightly check
([a replaced value can wait](data-quality.md#a-replaced-value-can-wait-for-a-second-report))
holds the doubtful ones. Until 2026-12-24 it went by what the row says of the two figures: how
many publishers, how recent, whether the figure shrank. It could not read. **The judge can.**
It is a small language model that reads the sentences behind both values and says which it
would rather have. It runs on the production host itself, free, and nothing leaves the machine.

Two modules: `tracker/judge.py` writes the text and asks, `tracker/swapcheck.py` decides.

Part of the [dc-tracker documentation](README.md).

---

## What it does each night

`tracker checks swaps`, at the end of the night, takes every investment, planned capacity or
online date that one publisher put in the place of another. For each it writes a page of text:
the campus and its other values, both figures with how many publishers stand behind them, the
sentence each came from with what stands around it in the article, and up to twelve other
statements on file. The judge reads it twice, once asked whether the new value is right and
once, with the sides exchanged, whether the old one is. **Its opinion is the difference.**
Asked once it partly answers how hard the campus is; the difference cancels that.

Nothing is generated. The model's next word after the question is "right" or "wrong", and the
odds it gives those two are the answer. The opinion then joins the facts in a small regression
(`tracker/seed/swapcheck.json`), and a new value likelier to be the worse of the two waits.

It is asked only where its answer could change something, about ten times a night and thirty on
a busy one, at under a second each, and before anything is written, so the database is never
locked while it thinks. It takes 4 GB of memory, 7 by the thirtieth answer, and gives it back
two minutes after the last.

**When it cannot be asked** — the Ollama server is down, the model is not there or is not the
one that was taught, an answer takes over two minutes — the check goes on by the facts alone,
with weights of their own. The night's log says so (*the judge (…) stopped after 3 and the
facts on the row decided the rest*), and as long as it is missing every morning's summary has a
line that starts **THE JUDGE:**. Nothing waits for it and nothing fails for it.
`TRACKER_JUDGE=false` in `.env` turns it off.

Every decision is a line in `data/runs/swaps.jsonl`, with the judge's opinion (`leaning`, in
log odds: above zero it prefers the new value) and which judge gave it.

## What it is worth

Measured on 448 judged replacements the check may hold, on 296 campuses the judge had not been
taught on. In 252 of them the old value was the better one.

| what decides | held | the better value kept | the better value put off |
|---|---|---|---|
| the check as it was until 12-24 | 290 | 182 | 108 |
| the facts alone, fitted again | 234 | 166 | 68 |
| **the facts and the judge** | 232 | **177** | **55** |

Three holds in four are now right, against five in eight. As a score, where 0.5 is a coin toss
and 1 is never wrong, that is 0.76 (0.72 to 0.80 on all replacements) against 0.71 for the
facts and 0.65 before. It helps most on online dates, 34 kept and 12 put off, where the facts
were close to guessing.

**The old check was worse than it was said to be.** It had been fitted to 261 verdicts, 80 of
them on changes it could hold, and seemed to be right in 37 holds of 51. On 364 it had never
seen it would have been right in 141 of 239. The same 364 with the judge: 142 of 190.

Asked only "is this new value right?", of any change, the judge scores 0.79, and 0.65 on the
campuses of the answer key, which are the largest and most written about: a campus with a long
and tangled record is harder to judge from one page.

## How it was taught

**By verdicts.** 1,923 of the loop's own changes were judged from the evidence on file by a
stronger model than the loop's: 1,528 drawn at random from the nights since 11-13, and the 395
replacements since 10-01 that the check could have held and nobody had judged. Those 395 were
each read by two readers who did not see each other's answer, with what was found about the
field later as hindsight, and a third settled the 113 where they differed on any point. The two
agreed on which value was better 90 times in 100, and said the opposite in 18 cases.

**From the night as it was.** The texts are written by the same code that writes them each
night (`judge.pack`), from the snapshot taken after each change, so they hold nothing that was
learned later. Campuses in the answer key are left out: their rows have been corrected towards
the key, and a model that has seen them recognises a corrected row.

**On a model that had read this tracker's pages.** The base is a public 2-billion-parameter
model (Qwen3.5-2B). It was first taught to read articles the way the paid reader does, from
23,780 past reads, and then to judge. Judging takes five minutes to teach on one graphics card.

**Scored on campuses it had not been taught on.** Five judges were taught, each without a fifth
of the campuses, and each scored on those. The one that runs was taught on all of them. Two
things flatter the numbers a little. The reading lessons did hold pages about campuses it was
later scored on; they carry no verdict, and without them an earlier judge scored 0.01 lower.
And the cut, a chance of 0.45, was set after seeing these results: at an even 0.5 the check
would keep 187 and put off 71.

## Teaching the next one

The judge knows only the mistakes the loop was making when it was taught. When there are a few
hundred new verdicts:

```bash
# 1. On the host: what there is to judge, and the judged changes as text.
python scripts/judge_data.py --list 2026-12-24 --backups <dir> --out changes.json
python scripts/judge_data.py verdicts.json --backups <dir> --articles <dir> --out new.jsonl.gz

# 2. On a machine with a graphics card, in an environment of its own (torch, peft).
python scripts/train_judge.py score old.jsonl.gz new.jsonl.gz --start reader --out opinions.json
python scripts/train_judge.py final old.jsonl.gz new.jsonl.gz --start reader --save judge
python scripts/judge_weights.py slim taught reader judge

# 3. On the host: base and adapter put together and given to Ollama under a new name. The base
#    is there already, in judge/base; `judge_weights.py squeeze` made it, once.
python scripts/judge_weights.py restore judge/base out taught
ollama create dc-judge:<date> -f out/Modelfile

# 4. Here: the check fitted to its opinions, which also names the judge it was fitted to.
python scripts/fit_swapcheck.py old.jsonl.gz new.jsonl.gz --opinions opinions.json \
    --judge dc-judge:<date> --write
```

**A judge and its weights go together.** The regression was fitted to one model's opinions, so
`swapcheck.json` names it, and a new judge comes under a new name with new weights in the same
commit. The old one stays on the server until the commit is live; then `ollama rm` it.

**Do not change the text.** `judge.pack` is what the model was taught to read. Another word,
another order, one more statement, and it reads something it has never seen. A test holds the
text word for word (`tests/test_judge.py`); when it has to change, teach the judge again.

## What it cannot do

- It is asked about investment, planned capacity and online dates that one publisher states.
  Two publishers are enough for any figure, whatever it thinks.
- It does not decide fills or emptied fields. The tenth of filled values it doubts most
  held 21 wrong ones and 13 right, the tenth of emptied fields 13 and 6: leaving a gap for one
  right value in three is no bargain.
- Stages are not held either. Of 74 it would have kept 11 better ones and put off 8, among them
  a denial, a cancellation and a pause. What sends a stage back is a rule's business
  ([data quality](data-quality.md), "A stage is not a figure").
- It is taught by a stronger model's verdicts, not by people's. Where that reader is wrong in
  a regular way, so is the judge. The spot check a person answers each morning
  ([data quality](data-quality.md)) is the measure that does not share its mistakes.
