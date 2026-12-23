# The loop director

**Off by default since 2026-12-20**: every night runs the fixed schedule, and the
director runs only when `--mode auto` or `--mode director` asks for it. [Who chooses,
which night](#who-chooses-which-night) says why. A model reads each night after it ends
instead, and changes nothing: see [the morning analyst](morning-analyst.md).

Since 2026-11-05 the nightly loop's steps can be chosen by a model instead of by the
fixed schedule in `tracker/overnight.py`. This page says what the director may and may
not do, how a directed night runs, what is recorded about every night, and why each
rule is there. The code is the `tracker/night/` package and `Night` in
`tracker/overnight.py`.

## Why

The fixed schedule runs the same steps at the same sizes every night. It cannot move
effort to what is working that night. On 2026-11-04 round 1 spent 481 searches on rows
below T2 and gave seven of them a new fact; round 2 ran after the search cap with no
searches at all, only re-reading articles already attached, and gave eighteen rows a
fact. The news watch used 30% more searches than forecast and left the second enrich
round short. A director that sees each step's cost and result can react to that; a
fixed order cannot.

## The principle

The loop was already non-deterministic: enrich, logic, duplicates, audit and the
queue read are all model judgements. What was fixed was only the schedule. A director
moves non-determinism into that one layer, and that layer is the easiest to bound:

- **the model chooses** from a closed menu of steps (`tracker/night/steps.py`);
- **code decides** whether each choice is allowed (`tracker/night/referee.py`), runs
  it as the same tested `tracker` commands, and measures it
  (`tracker/night/record.py`);
- **nothing the model writes reaches a command line** except through a step's fields;
- **every limit is code**: the money ceiling, the search cap, the wall clock, the
  rounds, the snapshot before a merge, the lock, the night's frozen copy of the code —
  all unchanged.

The worst night a director can produce is the worst sequence of allowed steps.

## Who chooses, which night

**Since 2026-12-20 every night runs the fixed schedule, with no model** (`--mode fixed`,
the default). From 11-05 to 12-19 the director chose every other night's steps, and
the record of those six weeks is why it stopped:

- **It did not beat the fixed schedule.** Directed and fixed nights came out alike on
  values stored, rows below T2, findings and the answer key; the answer key moved -9
  over 16 directed nights and -16 over 17 fixed ones, a difference this noisy a
  measure cannot tell apart.
- **Its forecasts carried no information a table does not.** Over 724 steps its
  forecast of each step's result was off by 2.8 on average; the median of that step's
  last ten results, scaled to its size, was off by 2.8 too.
- **What it changed mid-night was mechanical.** On 12 of 16 directed nights it changed
  course on something it learned after 18:00, and almost every change reacted to a
  step costing more than estimated or chased that night's best yield, both of which
  code can do. One night (12-02) it read a wrong $15.3 billion off the accuracy line
  and steered the search agents away from portfolio totals; that reaction is the kind
  worth keeping, as a tested rule.
- **Its safety switch measured something else.** The hand-back at two answers lost net
  would have fired on 6 of 17 fixed nights as well: it counts the night's background
  churn, not the director's choices.
- **On 12-18 it never answered.** Both of its first replies spent the whole
  20,000-token output limit reasoning and came back empty, and the night fell back to
  the fixed schedule after three minutes.

`--mode auto` brings back the alternation by the date's day count, `--mode director`
forces a directed night, and `--replay data/runs/director-<night>.jsonl` runs a recorded
directed night's steps again without a model; everything below describes how those
nights run. Under `auto`, a bad directed night is always followed by a normal one.

On `auto`'s fixed nights the director still runs, in the background: at the same
check-in points it says what it would run instead and predicts the cost and result of
the next fixed steps. Nothing it says runs. Its predictions land on the steps' records,
which is how the forecast comparison above was made. A night started with `--mode
fixed`, the default, runs no model at all.

## A directed night

1. The frame, which the director cannot change: counts, the snapshot, the suspicion
   score. Round 1 always starts with the **news** (the director sets its searches,
   queue size and first looks, inside a floor of 400 searches), then the **rule
   reader**, then the **twin pass**, then the **free phase**. Every later round starts
   with the free phase. The frame is placed by the referee (`referee.frame`), the same
   steps at the same sizes as on a fixed night; see [the rule reader](#the-rule-reader).
2. **Check-ins.** One conversation for the whole night. The director is briefed once
   (`tracker/night/briefing.py`), then checks in at the start of each round and after
   every three of its steps. Each check-in tells it what ran, what it cost, what the
   counts did, and what is left of the limits. It answers with `submit_plan` (the
   steps for the rest of the round, replacing whatever has not run) or `stop_night`.
   Before answering it may call read-only lookups: one row, rows matching a filter, a
   step's price history, the night so far.
3. **The referee** reviews every plan. Its verdict — every clamp, refusal, move and
   added floor, in one sentence each — is the result of the `submit_plan` call, so the
   director reads it at its next turn, and it is printed in the log as `referee:` lines.
4. Each round ends with the settle and the counts, as on a fixed night; two rounds that
   lower nothing still end the night. After each directed round the **accuracy check**
   runs; a net loss of two answers hands the rest of the night to the fixed schedule.
   The check-in after it carries a `HAND-BACK:` line with that count, done by code.
5. **A stop** ends the night: nothing runs after it, not the fixed schedule either.
   While more than 15% of the search cap and an hour are left, the director's first
   `stop_night` in a check-in is answered with what a stop gives up and the hand-back
   count; a second one stands, a plan replaces it. On 2026-11-08 it stopped at 21:21
   with 361 searches and 401 minutes left, having read two values set back to a week
   ago as answers lost. None had been.
6. The morning report gains a section, **how the night was chosen**: who chose, each
   step's cost and result against what was predicted, the director's own spend, and
   the accuracy check.

## What the director may do

| May | May not |
| --- | --- |
| choose which steps run and their order, within the order rules | write to the database except through the steps |
| set each step's size and article budget, within its range | change a ceiling, a floor, a prompt, a model or the quote gate |
| split the searches between the news watch and enrich, above the news floor | run a command outside the menu |
| run a second, fresh enrich pass | run a third, or a second that is not fresh |
| name up to 40 rows, and the fields to look for, for an enrich step | name rows that merged away or were asked about today |
| name a finding code and rows for a logic step | lower effort on a step that rules on published values |
| raise effort anywhere; lower it on enrich (it searches for pages) | send an agent more than a 300-character note |
| stop the night, with a reason | see article text, titles or URLs |

## The referee's rules

- **The menu only.** Unknown steps and the frame's steps (the news, the rule reader,
  the twins, the free phase) are refused. The plan's schema does not offer the rule
  reader, and the referee refuses it if a plan names it anyway.
- **Once a night**: the news, the rule reader, the twins, the suspects, the survival
  re-read of last night's finds, reread, recheck. A frame step that has already run is
  not placed again. (A fixed night
  re-reads a second batch of suspects in round 2, and a night that falls back to the
  fixed schedule may too, up to what a fixed night runs.)
- **Ranges.** Every size and budget is clamped to its kind's range
  (`steps.KINDS`). An enrich step with no budget gets four articles a row, the fixed
  schedule's ratio.
- **Drift.** A kind's units over the night may not pass 1.5 times what a fixed night
  asks of it: the median over the record's fixed nights once there are three, the
  fixed schedule's sizes until then. One night's odd result cannot swing the plan.
- **Floors**, added to round 1 when the plan leaves a kind short: duplicates 20
  pairs, audit 30, risks 20, logic 60 findings, the suspects 25, the survival re-read
  20 values (the ranking of the search passes learns from it which finds hold;
  [logic](workflows/logic.md)), tranches 10, reread and recheck 180 each (their
  backlogs at the fixed pace until empty). A floor the
  night's options turned off is not added. A revised plan that drops a floor step gets
  it back. Logic and the suspects have floors since 2026-11-07: the first directed night
  ran six findings and no suspects, and open findings rose by 17 against 6 the fixed
  night before.
- **Enrich passes.** A second selecting pass of `pipeline` or `enrich` the same night
  is `--fresh`; there is no third. On 2026-09-24 to 09-29 a second pass over the same
  rows was 86% of the bill for one new fact.
- **Named rows** must exist and must not have been asked about today. At most 40 a
  step and six such steps a night. The attempt limit (`tracker/attempts.py`) is not a
  knob: a field tried twice with nothing found stays closed.
- **Effort.** Raised anywhere; lowered only on the enrich steps, whose agent looks for
  pages. Steps that rule on published values — audit, risks, tranches, logic and the
  suspects, duplicates, the news read, reread and recheck — never go below today's
  setting. On 2026-09-30 the audit at `low` replaced a campus's $600M with a statewide
  "$20 billion+ in Ohio".
- **Notes** are cut to 300 characters and reach only agent steps, at the end of the
  agent's task (`tracker/agent.py`, `_director_note`). The quote gate and the
  confidence floors are code, so a note can steer where an agent looks but never what
  counts as evidence.
- **Order** within a round: duplicates before every step that pays to read a row the
  duplicate pass may fold; logic and the suspects before the tranche review.
- **Size of a night**: at most 60 steps.

## The rule reader

Since 2026-11-10 round 1 reads, right after the news, the rules that apply to a place
rather than one campus — a state's permit pause, a town's ban, a grid operator's
large-load rule ([conditions](conditions.md)). The article reader drops an article
that names no campus, so after the 11-03 elections 72 articles about the vote went
unread, and the Texas governor-elect's moratorium reached 21 of 205 Texas projects.

- **What it reads.** The pages the news step saved in the last two days that a free
  word test passes (about 150 of ~700 a day), one judgement call each, at most
  `--conditions` (default 150, range 0–300; `0` skips it). Right after the news,
  because those are the pages it has just saved.
- **Why it is placed, not chosen.** It edits no campus's values, so the answer key
  and the counts the director is judged by cannot see it; a director weighing it
  against a step that moves a count would always cut it, and a rule nobody read is
  missing from every campus in its place. Its cost comes out of the same money ceiling,
  so the briefing lists it under **placed by the night** with its size and its price
  per page from the record, and the round-1 check-in says it runs before the
  director's steps.
- **The ceiling.** It is a paid step: the money ceiling is asked before it starts
  (`spend ceiling reached … before conditions`) and inside it, before each page
  starts.
- **Which campuses a rule reaches** is code (`tracker conditions match`): matched again
  in every free phase after `derive`, and once more after the last round, so a campus
  the night placed, merged or moved to another stage is matched by morning. Free;
  `--conditions 0` does not turn it off, since campuses keep moving under the rules
  already held.
- **Its result** is read in rules held: the step record carries the rules held and the
  campuses they reach before and after, and the morning report gives it one line after
  the news — pages read, rules kept (how many new), projects newly affected.

## When the director fails

Any of these ends the director's part of the night, and the fixed schedule runs the
rest — the fixed round's steps not yet run this round, then fixed rounds (no
once-a-night step twice, no third enrich pass):

- the model or the provider fails, or a check-in takes more than 15 minutes. A
  provider error is asked again after 30 seconds, then 1, 2 and 4 minutes, as long as
  the wait ends inside the check-in's 15 minutes; a missing key or an empty balance is
  not waited on. On 2026-11-07 OpenCode Go answered "at capacity; retry shortly" 224
  times, and the client's own retries, which give up within seconds, ended the
  background predictions at the first check-in;
- two invalid plans, or two prose answers, in one check-in;
- no plan after eight turns;
- its own ¥5 for the night is spent (ledger command `director`, inside the night's
  ceiling);
- the accuracy check finds two answers lost net.

The conversation is append-only, so the provider's prefix cache bills the repeated
part at about a fiftieth. Past 100,000 prompt tokens it is folded: the next check-in
starts a new conversation with the briefing and the night so far as a table.

## What it is told

The briefing is built by code: the limits and what is left; the steps the night places
itself, at their sizes and their measured price (their spend comes out of the same
ceiling); known conditions (an
empty DeepSeek balance, the Serper credit); the operator's note; the database (rows by
tier, rows below T2 by missing field, findings by kind and how many the agent can
repair, duplicate groups, the queue); the last nights; the price list; and a shortlist
of the 150 rows below T2 most worth effort. Row names come from articles, so they are
cut to 60 characters, kept to one line and set inside a `<data>` block.

The system prompt (`tracker/night/director.txt`) states the goal in order — make
nothing worse, read today's news, find values on rows below T2, answer findings,
settle duplicates — and that a field marked "searched, nothing found" is not a value
found. The menu and the lessons of past nights are appended from code
(`steps.manual`, `briefing.lessons`).

## The operator's note

```bash
tracker director note "tonight, duplicates first"   # set
tracker director note                                # show
tracker director note --clear                        # clear
```

Read into the briefing at the start of the night and cleared after a directed night.
It steers within the rules; it cannot lift a ceiling or a floor.

## What every night records

`data/runs/steps.jsonl`, one line per step on every night, fixed or directed:

- **cost**, sliced from the night's spend ledger by byte offset (the ledger is
  append-only and steps run one at a time, so the lines a step's commands wrote are
  exactly its own);
- **time**, and the **exit status** of each command — a crash is not a finding of
  nothing, and the director is told the difference;
- **counts before and after**: findings, duplicate groups, rows below T2, stored
  values, rows, and the rules for a place held and the campuses they reach. A step's
  **result** is the change in its kind's count, signed so that more is better;
- the **prediction**, when there was one;
- for a search pass, the **test group** it ran on and whether it took its rows in the
  ranking table's order (`policy: ranked`, group A's passes; [enrich](workflows/enrich.md));
- the code version.

`data/runs/director-<night>.jsonl` holds what a night's director was told and decided:
the briefing, every check-in, lookups, replies, plans, the referee's verdicts, every
step as it ran, fallbacks.

```bash
tracker director steps [--night STAMP]   # one night's steps, cost and result
tracker director prices                  # the price list the director is briefed with
tracker director plan [--night STAMP]    # a night's check-ins, plans and verdicts
tracker director guard --against SNAP    # the accuracy check, by hand
tracker director backfill --write        # cost and time for nights before the record
```

## Watching it

`tracker loop` (on the host) says who is choosing tonight's steps, whether the director
handed them back and why, what the director has spent of its ¥5, the referee's changes,
the latest accuracy check, and a step-by-step table — each step's cost, searches, time
and result beside the prediction, failed steps marked. Once the morning report is
written it adds the line on rules for a place. Its history says who chose each
past night. `tracker --json loop` carries the same, with the steps as records. The
public status page treats a night the director stopped as finished, and its JSON says
who chose each night.

## The accuracy check

`tracker/night/guard.py`, read-only and free. Against the snapshot taken before round 1:

- **the answer key**: verified answers the night turned right, and those it turned from
  right to anything else;
- **flip-backs**: values set back to what a snapshot about a week old held, undoing a
  change some night in between made — one of the two changes was wrong, and nothing
  here says which. Each says which way it went: "filled again with …", "emptied again
  …", or "back to … after …";
- **values with nothing behind them**: set tonight, stated by no citation, obstacle or
  tranche.

Counts can be bought with wrong values: a figure with a real quote from the wrong
campus fills a field as well as the right one. This is what a director's success is
weighed against, not the counts alone.

**Only the answer key counts toward a hand-back.** Flip-backs and values with nothing
behind them are for a reader to look into, not losses: a field filled again with what
it held a week ago is as often a correction as a damage.

**Why a figure a ruling threw out can come back, and why that is left alone.** A ruling
marks one citation's claim; a new article stating the same figure is a new claim, and
the merge takes it. That is how #1581's 1.4 GW returned on 2026-11-07, from an article
listing it in passing, after a ruling had cleared it. On production on 2026-11-08, 250
fields held a figure a ruling had thrown out on another citation of the same row. Of
the 43 with a verified answer the figure was right in 23 and wrong in 20; clearing
them would have made 10 right and lost the 23. A rule keeping a ruled-out figure out
would lose more answers than it gains, so a returned figure is left to the next ruling.

**Every item names the step that moved it.** The check records when the page behind each
moved value was read; the night matches that time to the step running then, and says so —
"read by the news step, round 1 (placed by the night; no director chooses it)" — or that
no citation was read tonight, so a ruling, a merge or a re-derive moved it. The director
reads these lines at each check-in and the morning report prints them on every night. On
2026-11-06, the first directed night, the director was told only "1 stopped being right",
blamed the rulings, and ran six logic findings all night; the news read had moved the
answer.

It goes by when the page was **last read**, and only when what the page says about the
field is new since the night began (since 2026-12-24). It used to go by the first
download, which a page read again from its saved copy keeps: of the ten answers that
stopped being right between 12-16 and 12-23 it could put two to a step, and this puts all
ten. The second half matters because a search pass visits every citation of the rows it
works and most are found unchanged; without it the pass would be blamed for what a ruling
did to those rows.

**A search pass that loses an answer is paused for the rest of the night**, in both test
groups (`Night.watch_accuracy`), on the same attribution. A field the key says to leave
empty does not count: such an answer holds only until a source states the field, and
nothing reopens it when one does, so a filled one may be the key out of date rather than
the fill wrong. It is still counted and listed.
