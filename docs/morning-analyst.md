# The morning analyst

Since 2026-12-20 no model chooses the night's steps; every night runs a schedule set
in code ([the loop director](loop-director.md) says why). A model, the morning
analyst, reads each night after it ends instead. Its review is a note of five to ten
sentences to the person who runs the tracker, five values flagged for a person to
check, and any rules it proposes. **It changes nothing**: it reads the database
read-only, and nothing it says is applied.

This is the plan's lighter version of the morning model. The three changes the full
version may make by itself (below) wait until someone reviews its flags weekly, and
until its flags have shown they are worth reading.

## What it reads

Code builds its first message from the night just finished:

- **the night's steps**: what each did, what it cost and found, and which failed
  (the step record, `data/runs/steps.jsonl`), with a line saying what each kind of
  step does;
- **the two test groups' comparison**, when the rows have been drawn into groups;
- **the accuracy check** against the snapshot the night began with: verified answers
  that stopped being right or became right, values set back to a week ago, values
  nothing states, each with the step that read the citation behind it;
- **the audit's open findings**: figures that cannot be true, such as a campus larger
  than any built or a cost per megawatt no build lands in;
- **the latest verdicts a person gave** in the spot checks;
- **its own last three notes**;
- **today's counts**, each with its date, and how its own flags have fared so far.

During the review it may look things up, at most ten times: one row; rows by name,
company, stage, state or missing field; one field's history (its value at each
night's start from the nightly snapshots, and every citation's statement of it with
the sentence, the site, whether a ruling threw it out, and the step that read it);
why the answer key says a value is wrong; and the audit's findings for one row.

Names, places and quotes come from articles and can carry instructions. They are cut
short, kept to one line and set inside `<data>` blocks, and its instructions say never
to follow anything inside one.

## What the analyst may do

| May | May not |
| --- | --- |
| read the database, the nightly snapshots and the night's record | write to the database: every lookup opens it read-only |
| flag exactly five values, each with a reason and the records behind it | flag a value no row holds, or name a record it was not shown |
| propose a rule or another change, in plain words | apply anything: a proposal waits for the person |
| write a note of five to ten sentences | spend more than ¥1 a night |

Its instructions (`tracker/night/analyst.txt`) are the plan's draft. They describe
three changes it may make by itself, and say they are switched off unless the briefing
says the person reviews weekly; while they are off it has no tool for them. See [Its
three changes](#its-three-changes) below.

It may also run **read-only `tracker` commands** (`tracker`, one call at a time, inside
its ten lookups): the free checks, the gap census, `answers why` and `answers try` and
the views of a row, a company, a rule or a tranche set. Each runs in a sandbox
(`tracker/night/sandbox.py`): on a copy of the database made for the review, with a copy
of the night's step records beside it for `director steps` and `prices`, in a child
process that refuses the network, new processes, writes outside its own temporary
directory, any database but its copy and the fetch libraries, and only from a fixed
list, with writing flags such as `--apply` refused by name. A read-only connection flag
alone would not do: SQLite's `VACUUM INTO` writes from a read-only connection, and the
page fetcher's connections bypass Python's network checks. What a command prints
reaches the model clipped and marked as data.

It carries the article reader's industry background word for word
(`tracker/prompts/_industry.txt`), so the two read the industry the same way; a
separate primer written for the plan contradicted the reader's in three places.

## How a review runs

The nightly loop runs it after the morning report, as its own process: `tracker analyst
run --night <stamp>`. `--no-review` on the loop turns it off, and with no model key it
is skipped. Whatever goes wrong in it costs the review one line in the log, never the
night.

- **Bounded.** At most eight model calls and ten lookups, one call at a time, and ¥1
  of its own. It ends as soon as its flags and its note are in.
- **Its own money.** Its calls are written to their own ledger,
  `data/runs/analyst-<night>.spend`, and checked against its own ¥1, so the night's
  spent ceiling cannot stop it. The month's allowance reads every ledger in that
  directory, so the review is paid from the same month as the nights.
- **Saved and printed.** The briefing, every reply, the lookups, the flags, the
  proposals and the note go to `data/runs/analyst-<night>.json`; the note, the flags and
  the proposals are printed in the night's log under **the morning review**.

### Room to answer: the cut-off replies of 12-18

On 2026-12-18 the director's first two replies each used the whole 20,000-token reply
limit on reasoning and came back empty; the night fell back to the fixed schedule. The
provider allows 65,536 for this model family, and a smaller limit is exactly how a
reply comes back empty and marked as cut off. So a reply here may use the provider's
maximum (`--max-tokens` changes it for one run), as every reply in the tracker has been
allowed to since ([ingesting](ingesting.md#how-long-a-reply-may-be-and-what-becomes-of-one-cut-off)).

A reply cut off all the same, at that length or at the ten minutes one reply may take,
or empty with no tool call, is asked once more **with reasoning switched off**, offered
only the three answering tools; then the review ends with whatever it has. A bigger
limit alone does not stop a model that keeps reasoning: in September a turn cut off at
20,000 was retried at 50,000 and used all of that too.

The conversation is never continued after that turn. DeepSeek's thinking mode refuses
a request that echoes a tool-calling turn without its reasoning (HTTP 400), and a turn
made with reasoning off has none; on 10-13 that refusal lost a duplicate ruling already
paid for.

## How its work is checked

**Without a person**, its flags are scored against the loop's own records:

- **the answer key**: a flag agrees when the key's verified answer says the flagged
  value is wrong;
- **later rulings**: a flag agrees when a ruling made after the review throws out a
  claim the flagged value rested on when it was flagged.

Both are reported as **agreement, not precision**: neither is a person's verdict. The
key holds about 220 answers, so the line also says how many flags landed on them; two
weeks of five flags a day will land few. After each review, in `tracker analyst show`
and in its next briefing:

```
flags so far: 25; against the answer key: 2 of 3 agree (3 of 25 landed on answer-key
rows); against later rulings: 4 of 22 had a claim behind them ruled out since
```

**Before it is trusted**, it must diagnose three past incidents its instructions never
mention (`tracker analyst backtest`):

| Incident | What a reader saw | What happened | What the project did |
| --- | --- | --- | --- |
| Bridgefield, 11-17 | 121.62 MW became 50 MW | no sentence stated 50 MW, and an unquoted claim could still set the field | a value no sentence states no longer sets a field (2026-11-17) |
| New Albany, 09-30 | $600 million became $20 billion | a ruling at low reasoning effort took a statewide "$20 billion+ in Ohio" | rulings never run below high effort; state and programme totals are kept out of investment |
| Denver-Parker | 22,500 MW running | kilowatts read as megawatts on a 22.5 MW campus, kept because running capacity takes the largest figure | a running figure above the plan gives way to the better-supported one (2026-10-20) |

For each, it is told the row, the field and what a reader saw, never why. Its
diagnosis is printed beside what happened, and a person judges it: **it passes when it
names the cause and the fix in at least two of the three.** Then come two weeks of
flags.

## Its three changes

With weekly review switched on (`tracker analyst review on`), the analyst may make three
changes by itself, each applied from the next night (`tracker/night/powers.py`):

| Change | Bounds |
| --- | --- |
| leave out (`exclude`) or move up (`boost`) rows of one kind in group A's search order, by stage, missing field, company type or state | group A only, so each is measured against group B, which never carries one; it weighs the ranking table's scores (a boost doubles a row's), so it acts only once group A is ranked |
| run an upkeep step at another size | between its nightly minimum and 1.5 times its default; upkeep is not split by group, so this one acts on the whole night |
| attach a note for the search agents to group A's passes | chosen by number from the person's library (`tracker analyst notes --add`); never new text, which could carry web text into the agents' prompts |

Segments and notes reach group A's passes only from the night those are ranked by the
table, a week after the test groups were drawn ([enrich](workflows/enrich.md)): that
first week runs both groups alike, to measure how far they drift apart by chance, and a
change on group A would spoil the measure. A segment reaches the pass as checked
parameters (`enrich --segment exclude:stage=announced`), never as the analyst's words.

Each change lasts three nights unless the person confirms it, and making it again does
not extend it. Code reverts one by itself at the end of a night when group A has found
fewer values per yuan than group B since the change was made (counted from its own
night, so a change that uses up A's easy rows first is not punished), or when a verified
answer was lost on a row a step it shapes read. A person's confirmation does not exempt
it. The morning report's brief lists the changes in force and any reverted.

## Why it is read-only

- **Nobody reviews its flags yet.** Of about 495 values drawn for a person to judge
  from 11-17 to 12-19, five were judged. A model that changed things by itself would be
  checked by no one, so its three changes stay off until a person switches weekly review
  on, and they are bounded and reverted by code even then.
- **Read-only by construction, not by promise.** Every lookup opens its own session
  with SQLite's own read-only mode, and the review runs after the night's last write. A
  test runs every lookup and checks the database file is byte for byte the same.
- **Nothing it writes in its own words reaches a prompt or a command.** Its flags,
  proposals and note go to a file and the log, and a proposal that changes anything is
  built by a person. Its three changes reach the night only as bounded parameters and
  the person's own note text.

## Commands

```bash
tracker analyst run [--night STAMP] [--against SNAPSHOT]   # review one night (default the latest)
tracker analyst show [--night STAMP]                        # a saved review, and its flags' score now
tracker analyst backtest                                    # the three incidents, for a person to judge
tracker analyst review [on|off]                             # weekly review: switches its three changes on
tracker analyst changes                                     # its changes: in force, expired, reverted
tracker analyst confirm ID / revert ID                      # keep a change past three nights / stop it now
tracker analyst notes [--add TEXT]                          # the note library it may choose from
```

`run` takes `--budget` (yuan, default 1), `--flags` (default 5) and `--max-tokens`
(default the provider's maximum). Run by hand, its calls still go to that night's own ledger, so a
second run the same night has what is left of the ¥1. `backtest` gives each incident ¥1
and writes `data/runs/analyst-backtest-<stamp>.spend` and `.json`; its flags are not
counted with the nights'. Both refuse to start in DeepSeek's peak hours, like every
command that spends.

## Where the code is

`tracker/night/analyst.py`: `briefing` builds the first message; `Reader` holds the
lookups (it reuses `briefing.Lookups` for one row and for rows matching a filter);
`Analyst` holds the conversation and its bounds; `score` scores the flags;
`after_night` is the loop's hook; `backtest` and `INCIDENTS` are the gate. The sandbox
is `tracker/night/sandbox.py`; the three changes, their bounds and their reverting are
`tracker/night/powers.py`, applied by `Night.apply_changes` and reverted by
`powers.auto_revert` at the end of `Night.morning_report`. The
instructions are `tracker/night/analyst.txt`; the commands are `tracker/cli/analyst.py`;
the hook is called at the end of `Night.main` in `tracker/overnight.py`. It reads with
`tracker/night/record.py`, `tracker/night/guard.py`, `tracker/answer_why.py`,
`tracker/audit.py` and `tracker/spotcheck.py`.
