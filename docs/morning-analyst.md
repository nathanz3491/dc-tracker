# The morning analyst

Since 2026-12-20 no model chooses the night's steps; every night runs a schedule set
in code ([the loop director](loop-director.md) says why). A model, the morning
analyst, reads each night after it ends instead. Its review is a note of five to ten
sentences to the person who runs the tracker, five values that look wrong and that no
list shows yet, and any rules it proposes. **It changes nothing**: it reads the database
read-only, and nothing it says is applied.

This is the plan's lighter version of the morning model. The three changes the full
version may make by itself (below) wait until someone reviews its flags weekly, and
until its flags have shown they are worth reading.

## Its flags are finds

On its first two nights, 12-22 and 12-23, all ten flags came off the two lists in its
briefing: the accuracy check's items and the audit's findings, which code had already
found and a person already had. Four were values the answer key marked wrong, one a stage
the accuracy check had listed, three were open questions of the audit's, and two were
values that had just been put right. It was not that the model could not do better: asked
about three past incidents, it named the cause and the fix of each ([below](#how-its-work-is-checked)).
It was never shown the night's own changes, about a hundred values, and **of 1,370 such
changes judged since 11-12, 522 were wrong**. So, since 2026-12-25:

1. **Code lists what the night changed and no list holds** (`doubts.changed`): every value
   on the fields a reader acts on that differs from the night's first snapshot, without
   those the accuracy check, the audit or the answer key holds, and without a date told
   again more finely. Each comes with the page the judge reads ([the judge](judge.md)): both
   values, the sentence behind each with what stands around it in the article, and the
   other statements on file.
2. **A model reads each once**, ten to a call, and says how likely the new value is to be
   wrong, 0 to 100, and why (`doubts.read`, instructions in `tracker/night/doubts.txt`). It
   may use 60% of the review's ¥1, at about ¥0.008 a change. That is 75 to 95 changes: on a
   busier night the replaced values are read first, then the emptied, then the filled, and
   the rest are listed as not read. The judge then gives its opinion of each, for nothing,
   and has a quarter of the say (`doubts.weigh`); when it cannot be asked the reading stands
   alone.
3. **The analyst is given the likeliest wrong first**, twelve with their evidence and
   eighteen more in a line each. It looks up what it doubts and picks its five.
4. **A flag on a listed value is refused**, with the list named. A value the night emptied
   may be flagged: a good value lost is as wrong as a bad one gained.

**What the reading is worth.** Tried on 833 changes of 30 past nights, each judged since by
a stronger reader, taking the five likeliest wrong of each night:

| who picks | really wrong | of the picks judged |
| --- | ---: | ---: |
| chance | 36% | 274 of 768 |
| the judge alone | 62% | 84 of 135 |
| the reading alone | 74% | 101 of 137 |
| **the reading, with the judge at a quarter** | **81%** | 107 of 132 |

The nights were read in two halves with the instructions left alone between them: the reading
was right 77% of the time in the first and 70% in the second. Two things flatter it. The list of
what goes wrong in its instructions was drawn from all the judged changes, the second half's
among them, and the judge's quarter was chosen after seeing both halves (it helped in each).
These were lists of about 28 changes; a real night's has 70 to 100, so its five picks
have more to choose from.

**The whole review, replayed** on copies of the database as it stood after 12-22 and 12-23:
ten flags, none of them on a list, ¥0.67 for both. Read by hand against their sources, nine
were wrong values: Microsoft's West Des Moines, open since 2012, set to "announced"; two
projects' 1.6 GW stored on one; a second hall's date given to a campus already running;
three tenants overwritten when a second one was reported. The tenth was an online date the
merge clears on purpose when a campus is denied, and such dates are no longer listed.

## What it reads

Code builds its first message from the night just finished:

- **the night's changes no list holds**, as above;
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
- **its own last three notes**, and what it has proposed before, which it is not to send
  again;
- **today's counts**, each with its date, and how its own flags have fared so far.

During the review it may look things up, at most ten times (a question the answer key has
no answer to is not counted; on the first two nights those were 11 of 20): one row; rows by name,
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
| flag exactly five values, each with a reason and the records behind it | flag a value a list already holds, one no row holds and the night did not empty, or name a record it was not shown |
| propose a rule or another change, in plain words, naming the check that comes nearest to it: code runs `answers try` on it and prints what it would fix, lose and empty | apply anything: a proposal waits for the person |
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

- **Bounded.** At most eight model calls and ten lookups, one call at a time, and ¥1 of
  its own, the reading of the night's changes before it (four calls at once) included. It
  ends as soon as its flags and its note are in.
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

**Without a person**, its flags are compared with what the loop does next: how many of the
flagged values a later night replaced, emptied or put back, beside the same share of the
other changes it was given those nights and did not flag. A flag says something only when
flagged values change more often than the rest. That is agreement, not precision: it is
the loop's own later work, not a person's verdict. `tracker analyst show` and its next
briefing print it:

```
flags so far: 25 on values no list held; the loop has since changed 9 of 25 (36%) of them,
against 41 of 410 (10%) of the other changes of those nights
```

(The figures are an example.) **The score before this one was circular.** It compared flags
with the answer key and said "4 of 4 agree" after two nights: the analyst had looked those
four answers up before it flagged them, and the "2 of 8 ruled out since" were the key's own
nightly corrections. Values the key holds can no longer be flagged, and the ten flags of
those nights are not counted.

**Before it is trusted**, it must diagnose three past incidents its instructions never
mention (`tracker analyst backtest`):

| Incident | What a reader saw | What happened | What the project did |
| --- | --- | --- | --- |
| Bridgefield, 11-17 | 121.62 MW became 50 MW | no sentence stated 50 MW, and an unquoted claim could still set the field | a value no sentence states no longer sets a field (2026-11-17) |
| New Albany, 09-30 | $600 million became $20 billion | a ruling at low reasoning effort took a statewide "$20 billion+ in Ohio" | rulings never run below high effort; state and programme totals are kept out of investment |
| Denver-Parker | 22,500 MW running | kilowatts read as megawatts on a 22.5 MW campus, kept because running capacity takes the largest figure | a running figure above the plan gives way to the better-supported one (2026-10-20) |

For each, it is told the row, the field and what a reader saw, never why. Its
diagnosis is printed beside what happened, and a person judges it: **it passes when it
names the cause and the fix in at least two of the three.** First run on 2026-12-24, for
¥0.20, it named both in all three.

## Its three changes

With weekly review switched on (`tracker analyst review on`), the analyst may make three
changes by itself, each applied from the next night (`tracker/night/powers.py`):

| Change | Bounds |
| --- | --- |
| leave out (`exclude`) or move up (`boost`) rows of one kind in group A's search order, by stage, missing field, company type or state | group A only, so each is measured against group B, which never carries one; it weighs the ranking table's scores (a boost doubles a row's) |
| run an upkeep step at another size | between its nightly minimum and 1.5 times its default; upkeep is not split by group, so this one acts on the whole night |
| attach a note for the search agents to group A's passes | chosen by number from the person's library (`tracker analyst notes --add`); never new text, which could carry web text into the agents' prompts |

Segments and notes reach only group A's passes, which take their rows in the ranking
table's order ([enrich](workflows/enrich.md)). A segment reaches the pass as checked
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

`tracker/night/doubts.py` lists the night's changes and has them read.
`tracker/night/analyst.py`: `known_values` gathers what a list already holds; `briefing`
builds the first message; `Reader` holds the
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
