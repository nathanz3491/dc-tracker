# The page score

Fetching a page is free; having a model read it is not. About half the new pages the
night reads name no campus at all — 46% of the 3,522 first read from 2026-12-15 to 12-22 —
and their text was already on disk when they were paid for. So before a new page is put to
the model, a word model fitted on what past reads gave says how promising its text looks,
and the least promising share is **set aside unread, for free**. The night then learns what
that costs by reading a few of them anyway, and moves the share itself.

It is one module, `tracker/ingest/pagescore.py`, and one command, `tracker queue score`.

Part of the [dc-tracker documentation](README.md).

---

## What it looks at

Which words and pairs of words the headline and the first 500 words of the text hold, and
which site the page is on. Two logistic regressions weigh them — one asks "does this name no
campus?", the other "will this add something?" — and the second less the first is the score.
**Adding something** means the page opened a campus, or is the only statement behind a stored
figure. Numpy does all of it; a fit takes under a minute, and the first, with its back-test,
about four.

The score is a **rank**: the share of the last weeks' news pages that looked less promising.
A page that scores 12 looked worse than 88 in 100. The cut is a share of pages for the same
reason, so "12 of 100, under the cut of 21" can be read by a person, and a new model does
not change what the cut means.

## What it may never set aside

| A page | Why |
| --- | --- |
| somebody named: `ingest crawl --url`, `--urls`, `tracker point` | they asked for it |
| read before, by any command: `reread`, `recheck`, a refresh, a page a campus cites | when to read one again has its own rules |
| from a government site or the SEC | the sources worth most |
| queued about a campus that is late by the record | a delay flag waits on what it says |
| tried as the weekly check of a publisher that refuses us | reading it is the check |
| found for an operator we hold no rows for (`prospect`) | the rule for a new campus, below, cannot see that operator |
| queued again by hand after being set aside | somebody asked for it |

Two rules keep a page however low it scores:

* **It names the campus it was read for.** A search pass reads pages for one campus. Of the
  396 it read in five weeks that scored under 25, the 254 that named that campus's company
  with its town, county or name added something six times; the 142 that did not, never.
* **It may be about a campus nobody holds**: near the top, within a few lines of each
  other, it names a developer the database holds, a place where it holds no row of that
  developer ("Boca Chica, Texas", "Lyon County"), and a data center. Over five weeks this
  kept 394 of the 2,603 news pages under a cut of 30, and 10 of the 26 useful ones. It cannot
  see a developer the database has never heard of.

**The [rule reader](conditions.md) still reads a page set aside.** A county's ban names no
campus, which is just what this looks for: of the 1,503 news pages a cut of 20 would have set
aside in five weeks, 244 stated a rule for a place, 58 of them the first page of one.

**One copy of a story is judged for all of them**, as one copy is read for all of them. Of the
1,613 pages a cut of 22 sets aside in those weeks, 719 were the kept copy of a story found at
other addresses too, 2,298 in all, and those stay aside with it.

## How it learns what skipping costs

Skipping has a blind spot: a page nobody read cannot say it was worth reading. So **one page
in twenty under the cut is read anyway**, chosen by a hash of its address, so a run repeated
chooses the same ones. Every decision is a line of `data/runs/page-score.jsonl`: the page's
hash (its text's file name in the article cache), the score, the cut, what was done, the
chance the page had of being read, the rule that kept it, and — once the night is over and
the duplicate passes have folded what was not new — what the read gave. A page a search
brings back on a later night is judged again, because that search may be for a campus it
names, but set aside again it adds no line: it is one page saved, not two. Of the 128 pages a
cut of 22 sets aside from five weeks of search passes, 40 were tried again on a later night.

When the night ends:

1. **The loss is estimated.** Among the low-scoring pages that were read, what share added
   something? Each counts by one over its chance of being read, so a sampled page stands for
   twenty. That share, times the pages set aside, over all the pages that added something, is
   the share of useful pages the cut costs, given with an interval the truth lies in four
   times in five.
2. **The cut moves one step.** Down two points when the interval's upper end passes 2%; up
   one when the next step would still be under it; otherwise it stays. Never under 5 or
   over 35.
3. **Once a week a new model is fitted** on the newest 12,000 reads before the last seven
   nights, and compared with the one in use on those seven, which neither has seen. It
   replaces it only when it does at least as well; either way the next fit is a week off.

**Why the nights before it count too.** One in twenty is two or three reads a night, and one
low-scoring page in 200 is useful, so a few weeks of them cannot tell a 1% loss from a 5% one,
and the rule assumes the worst. Simulated on them alone, the cut is at its floor within nine
nights, stays there for two months, and is back at 20 only after 74 to 103 nights. So the
first model opens the log with a **back-test**: the four weeks before it, each scored by a
model fitted on the weeks before that, when every page was read. Each night's evidence counts
by how many low-scoring pages it really read, about fifty then and three now, and fades by
half every 120 days. The back-test also sets the cut the first night starts from.

## What the night prints

At the end of the morning report, after how the news came in:

```
page score: 56 of 421 new page(s) set aside unread, about ¥0.38 saved; 4 more under the cut read as the one in twenty, 19 kept by a rule
page score: the cut of 21% is estimated to lose 1.0% of the useful pages (0.6% to 1.8%, from 1,690 low-scoring pages read)
page score: it stays for tomorrow: 22% might lose over 2%
```

The first night has no model yet: every page is read, and the report ends by fitting one and
saying where the cut starts. Pages are set aside from the second night on.

`tracker queue score` shows the same with the last seven nights and the pages set aside
that came nearest to being read, for a person to look over.

## Switching it off, and putting pages back

```bash
TRACKER_PAGE_SCORE=false        # in .env: every page is read, in the old order
tracker queue score --undo      # queue every page it set aside, to be read whatever it scores
tracker queue score --train     # fit a model now, instead of waiting for the week
```

Without numpy (the host's `head` extra), without a model or with a broken file, every page
is read as before and one line in the log says so. The model is `data/models/page-score.npz`,
with the date, the reads it learned from and its scores inside; the cut is
`data/models/page-score-cut.json`. Deleting both starts again from a new back-test. Nothing
is deleted by setting a page aside: its queue row says `skipped` with its score, never
"read", and its text stays in the cache.

## The order of the queue

The same model fitted on the headline and address alone, which are known before a page is
fetched, orders `ingest queue --new-first` **inside** the classes it already had (the recent
news, then what was looked for, then unheard-of campuses). It costs nothing when it is wrong,
and matters when the money runs out part-way: over five weeks the first half of a night's news
reads held 72% of the useful pages with the best headline first, 43% with the newest first.

## What it was measured to do

Each of five weeks (2026-11-15 to 12-22, 36 nights, 9,242 new news pages, 742 useful),
scored by a model fitted before it, with the rule for a new campus applied:

| Cut | Set aside a night | Empty reads avoided | Useful pages lost | New campuses lost |
| --- | --- | --- | --- | --- |
| 10 | 20 | 14% | 1 (0.1%) | none of 371 |
| 15 | 31 | 21% | 2 (0.3%) | 1 |
| 20 | 42 | 28% | 5 (0.7%) | 2 |
| 25 | 51 | 34% | 11 (1.5%) | 4 |
| 30 | 61 | 40% | 16 (2.2%) | 7 |

The search passes add little: a page they find usually names its campus, so at a cut of 25
four a night are set aside, and none of 332 useful ones was lost.

**On a wider mix of news it does as well.** From 11-18 to 12-23 most of what the news watch
found was a Google link nobody could open, so the model learned from fewer sites than it will
meet once those links lead to their pages. The nearest thing to that is the watch's finds of
10-19 to 11-11, when its links were real. The model fitted on the reads to 12-22 had learned
from none of them: at a cut of 22 it sets aside 15% of those 7,973 pages, 89 of every 100 of
them empty, and loses 9 of the 819 useful ones (1.1%), 7 of 446 new campuses.

**What "useful" leaves out.** At a cut of 20, 93 of every 100 pages set aside named no campus.
The other seven, about three a night, named one already held and changed no figure: each would
have been a second source for a value another page already gives. That is 3% of such pages, and
the estimate the cut moves by does not count it.

Then the whole of it, forward in time, by the code as it runs: on a copy of the database
every page first read from 2026-12-08 on was made unread and given back on its night, with a
first model fitted the night before, its own sample, log and cut, and a refit every seventh
night on what it still saw.

| | A night, 12-15 to 12-22 | 12-08 to 12-22 |
| --- | --- | --- |
| New pages judged | 424 | 479 |
| Set aside | 56 (21% of the news pages, 3% of the search passes') | 63 |
| Empty reads avoided | 28% | 25% |
| Useful pages lost | 1 of 261 | 6 of 621 (1.0%) |
| New campuses lost | none of 44 | 2 of 189 |
| Saved, at each night's own prices | ¥0.45 | ¥0.39 |

The saving is the news read's price: about ¥0.30 on a night the provider honours "no
reasoning" (¥0.0045 a page) and ¥0.51 on one it does not (¥0.0100). It grows with the number of
news pages that can be fetched. The nights' own estimates of the loss ended at 1.0% to 1.2%,
against the 1.0% really lost.

**Where it starts depends on the four weeks before it.** Launched on 11-22, when the first of
those weeks was scored by a model that had never seen a page of the news watch (it began on
10-18), it starts at 9 and is at 11 to 12 a month later: 18 to 21 pages set aside a night over
those 31 nights, ¥0.08 to ¥0.18, and one or two of 988 useful pages lost. Fitted on the reads to
12-22, it starts at 22.

## What was tried and left out

* **A neural reader.** A 150-million-parameter model fine-tuned on the same pages scored 0.88
  at finding the empty ones and 0.82 at the useful ones, against 0.87 and 0.78. Not worth a
  graphics card's upkeep.
* **More text.** 1,100 words of each page did no better than 500.
* **A third regression for "opens a campus".** It ranked new campuses under the cut no
  better than chance: what makes them news is the place and the name, not the wording.
* **Reasoning for the pages that score high.** The provider ignored the switch that turns
  reasoning off on six nights (12-16 to 12-21) and honoured it on the ones around them, which
  is as good as an experiment. On the top quarter of the news watch's pages, reasoning left
  1.61 statements a page against 1.55 without (a difference between −0.41 and +0.44, nights
  resampled) and 0.21 new ones against 0.28 (−0.18 to +0.04), at two to three times the
  price: 85 statements a yuan against 268, and 13 against 54 on the lower half. Over all pages
  it named fewer campuses, 38% against 47%. So the news read asks for none at any score.

## Limits

* It judges by words. A useful sentence deep in a dull page, or a campus named in passing by
  somebody unknown, looks like nothing to it; the sample is how that would be noticed.
* It notices a change in weeks, not nights. A year of nights drawn from the five weeks above
  held the cut at 23 to 26 and lost about 1%. The same year with one low-scoring page in 25
  suddenly useful had the cut five points lower after 7 to 26 nights, but lost 7.6% of the
  useful pages in the first month and 4.6% in the second. The weekly refit, which learns from
  the sampled pages too, was not in that simulation.
* A page set aside is news lost until somebody puts it back.
