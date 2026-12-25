# Data quality: contradictions, units and provenance

The checks that ask whether a number can be true at all, what each stored value actually rests on, and why crawl order is not publication order.

Part of the [dc-tracker documentation](README.md).

---

## Numbers that cannot be true

```bash
tracker audit                # every project
tracker audit check 72 25    # only these
tracker audit resolve        # settle what it found
```

Free, read-only, no LLM. Run it after every sync or backfill; an empty result is
the point. (The ids moved onto `check` when `resolve` arrived: a command group
cannot take a variable number of positional arguments *and* dispatch a
subcommand — `tracker audit resolve` would parse "resolve" as a project id.)

**Why this is not `logic check`.** That command asks whether a row's fields
contradict *each other*, and it cannot help here, because each of these rows was
perfectly self-consistent around a figure wrong by three orders of magnitude.
Project 72 read *Flexential, Englewood expansion, 11,250 MW* — larger than any
campus planned anywhere, for a colocation operator whose entire portfolio is under
500 MW. Nothing contradicted it, so nothing flagged it, and it sat as the largest
number in the database feeding an 8.7-million-H200 estimate and every national
total. **A unit error does not look like a lie. It looks like a big number.**

Six checks, each leaning on a stated piece of physics or economics rather than a
threshold somebody picked:

| check | what it means |
|---|---|
| `same_figure_two_units` | two sources ~1000× or ~100× apart — the same number in kW and MW, not a disagreement |
| `campus_exceeds_worlds_largest` | over 8,000 MW on one site, beyond anything actually planned |
| `block_out_of_scale` | a tranche larger than the campus containing it |
| `giant_capacity_unconfirmed` | a gigawatt claim with no quote anywhere behind it |
| `usd_per_mw_out_of_band` | outside $0.3M–$60M per MW, when real builds run $2M–$30M |
| `h200_disagrees_with_capacity` | a derived figure that drifted from the capacity it came from |

Unit errors sort first, because those are the ones that poison totals.

On the live database it returns 22 findings across 20 of 225 projects: a rate you
can actually work through, which is the difference between a check people run and
a check people mute.

### Settling them: `tracker audit resolve`

The listing was half a tool. It reported the same 11,250 MW expansion on every run
because the only repair it could offer was a sentence telling somebody to go and
read an article. `resolve` is that somebody, and it climbs only as far as it has
to:

| rung | what it is | cost |
|---|---|---|
| 1 | **Arithmetic** — the answer is not a judgement | free |
| 2 | **You**, with every claim and quote on screen and one-key answers | free |
| 3 | **A reasoning model** on what the row holds | one call |
| 4 | **The open web**, when the model says the row lacks the answer | a search + up to 4 fetches |
| 5 | **The model again**, with those passages | one call |

Each rung runs only because the one above declined, which is the whole cost
control. Rung 1 is deliberately two cases and no more: `h200_equivalent` is a fixed
ratio applied to capacity, and a tranche *labelled* "2.4 MW Lease" carrying 2400 on
a 15 MW campus is that label read as kilowatts — the correct figure is written down
beside the wrong one, so nothing is being guessed. Rung 2 offers a third answer
besides the edits, `?`, which hands the question down; not knowing is the commonest
honest response and it should cost one keystroke.

**A model's output is one key from a list a person wrote**, plus a confidence and a
sentence. It cannot type a capacity. It may answer `m` — "the row does not contain
the answer" — which is what sends the question to rung 4 rather than forcing a
guess. Pages fetched there are read and not stored: they inform one decision, and a
page skimmed for one number is not a citation for anything.

Every edit is written into the row's notes naming who made it — `rule`, `operator`,
`model` or `model after search` — and a finding settled once is not asked again
unless you pass `--again`. `--no-ask`, `--no-llm` and `--no-search` each stop the
ladder at that rung; `--no-llm --no-ask` does the free repairs and nothing else.

An edit settles its finding while the row still holds what the edit wrote. A
dismissal — "the figure is right as it stands" — writes no edit, so it records the
figures the finding was raised on, `(judged on: 10204 20000000 2000)`, and settles
the finding only while those figures stay within 10% (`audit.JUDGED_TOLERANCE`).
Before 2026-10-30 a dismissal settled forever: Astra North was dismissed for $475M
of land, and the check stayed silent when a $20M community fund became the campus's
investment. A dismissal recorded without its figures is asked once more.

## One tranche wearing several names

```bash
tracker blocks                    # every project, strongest evidence first
tracker blocks 1 10                # only these projects
tracker blocks --only mergeable    # one verdict at a time
```

Free, read-only, no LLM — the shape `tracker duplicates` already established,
one level down: a campus read by 25 sources acquires a name per source.
Fairwater held `Building 2`, `Facility 2`, `Second facility` and `Area II` for
one building, because `blocks.block_key` folds ordinals hard ("Phase I" and
"first phase" already converge) but cannot fold *which noun a source chose*.

Three verdicts, and only the first proposes anything:

| verdict | what it means |
|---|---|
| `mergeable` | one tranche under several names; nothing disagrees |
| `collides` | two sources confirm *different* capacities for it — one figure told twice would agree, this doesn't, so it refuses rather than picks |
| `ambiguous` | a bare ordinal that fits two families — "Facility 1" reads as both `Building 1` and `Phase 1` |

It never writes: `block_key` is the write path's identity, and folding it
further to collapse these names would also fold `Phase 1` into `Building 1`.
On the live database: 23 groups across 16 projects, 21 mergeable (44 rows
that are 21 things), 1 collides, 1 ambiguous. The collision is worth more
than the merges — Hyperion holds `Phase 1` at 2,000 MW and `Phase 1 IT Load`
at 1,500, which are facility load and IT load, two measurements of one
phase, not a disagreement to resolve by picking.

## Values that contradict each other

```bash
tracker logic check                    # free: rules and source disagreements
tracker logic check --severity error   # only the impossible ones
tracker logic check --read 20          # also have a model read 20 rows
tracker logic check --audit 20         # audit the evidence behind 20 rows' values
tracker logic resolve                  # work through them, one at a time
tracker logic resolve --code built_exceeds_planned   # one kind at a time
tracker logic resolve --auto           # only the repairs needing no decision
tracker logic conflicts                # let a model read every source for one field
tracker logic conflicts 10 --field investment_usd --apply
```

Every other check asks whether a value is *supported*. This one asks whether the
supported values *agree*: a row can be perfectly cited and still be impossible. A
campus marked `operational` whose construction track has reached nothing is either
the wrong phase or a missing milestone, and both citations behind it can be sound.

Three layers, and only the last costs anything.

**Rules** are free and state their reasoning, so you can disagree with one without
reading code. On the live database they find 21 impossibilities and 125 warnings
across 221 projects — energised before operational, 100 MW built against 32 MW
planned, an expected-online date 944 days in the past on a project still marked
under construction.

A milestone only counts as reached when it has happened. `tracks.standing` leaves
out one dated in the future — an `energized` next December is a schedule — and one
filed as a **forecast**, whatever its date: "Switch Round Rock expected to begin
operations", recorded as `energized` for late 2024, read as a finished energisation
once 2024 had passed. The event gate files forward-looking wording as `forecast`,
from the quote and from the milestone's own description, and `tracker backfill
events` applies the same rule to milestones read before it existed (free; a preview
until `--apply`). `milestone_in_the_future` still reports future-dated milestones,
since a row that holds one is worth a look.

The rule reads **completion milestones only** — energised, broke ground, permit
granted and the rest of `crawl.COMPLETION_EVENTS`. An announcement, an expansion, a
filing or a delay is a statement of intent by nature, so its own sentence says "will
build" or "plans to". Until 2026-10-20 the quote check read every type anyway and
filed 46 of them as forecasts, 31 announcements among them, throwing their quotes
away; `tracker ingest recheck` re-reads those articles first (below), and the re-read
confirms each milestone through the same path that confirms any re-read one.

An announcement is also not dated by a directory's own date. Tracker pages print
when they listed or last touched a site — "Canceled · first reported Oct 7, 2026",
"Data updated Oct 2026" — and the gate keeps such a date as 待确认 with the reason
`listing_date`, for `first_announced` and for an `announced` milestone whose
sentence gives no other date. `tracker backfill events` applies the milestone half
to what is stored (15 on the 2026-10-19 copy); the field half reaches stored rows
when their article is re-read.

Two of them ask a narrower question than the rest: not whether the row's fields
agree with each other, but whether a stored **number** agrees with the citations
under it.

| check | what it means |
|---|---|
| `value_above_its_evidence` | the row holds more than its claims and blocks can account for |
| `value_without_evidence` | the row holds a figure no source on it claims at all |

Both are restricted to money and megawatts — the fields that feed `tracker capex`
and the national totals, where an unsupported figure misstates a rollup rather
than just one row. On the live database: **5 and 22** findings across 20 projects.

Stargate Abilene is why they exist. The row read `mw_built = 1200` while the only
`mw_built` claim on it was a well-quoted **200**. Both "1.2 GW" quotes had since
been re-extracted as `mw_planned`, correctly — committed capacity is not energised
capacity — but `mw_built` merges by MAX, and MAX counted the value already stored
among its own candidates. **So it could not come back down.** The figure outlived
the claim that produced it by 1,000 MW, against a ~0.4 GW satellite read and the
project's own `phase-1` block of 200 MW serving.

A recompute lowers that row now: MAX and MIN honour the ratchet flag they always
took, and both write paths turn it off. These rules stayed, because a repair needs
something to re-derive *from* — and the collision check below could not see this
row at all, which is the point: a collision needs *two* claims on a field to
compare. One claim and a row that disagrees with it is the cheapest possible
version of the error, and it was invisible.

**A figure with no live claim at all no longer survives a recompute.** The merge
used to hand back whatever the row held whenever no claim took part, so a value
outlived every claim that ever stated it: a re-extraction by a better prompt
dropped a figure the old one had misread, or a ruling took the last claim out, and
the figure stayed. On the snapshot that fixed it, 68 values stood that way — $487B
of investment, 6,699 MW planned and 812 MW built — among them $450B on one Michigan
campus whose only article gives that figure for the whole Stargate programme. For
the seven claim-owned fields (`upsert.CLAIM_OWNED_FIELDS`) no live claim now means
no value, the tranche and party reconciles may still refill it from their own
citations, and a rule's decision line in the notes records what was cleared. The
tranches refill a planned capacity only when every part of the campus still going
states a size: one tranche of nine with a figure is part of the campus, and on
2026-11-25 Google Haskell County took that tranche's 200 MW as its whole. So
`value_without_evidence` fires only between a citation going away and the next
`backfill derive`, which answers it.

Both consult the block rollup as well as the claims, because a tranche's capacity
is cited capacity whether or not `reconcile` writes the sum onto the campus. The
first cut of the rule did not, and reported 28 rows behaving exactly as designed.

**Collisions** are two sources claiming different values for one field. The winner
is read back from `upsert.resolve_field` — the same function the write path used —
and printed with its reason. That reason is **not always "the better source won"**:

| field | decided by |
| --- | --- |
| `mw_built` | the largest **claimed** figure; energised capacity only grows, but the row's own value is not one of its candidates |
| `first_announced` | the earliest **claimed** date; that is what "first" means |
| `phase` | furthest along, unless a source says it stopped and nothing newer shows it moving again: two publishers' quoted, first-hand stage reports, or two publishers' dated milestones. A directory's later stage counts when something else bears it out |
| `customer` | the company most publishers name; see below |
| `name`, `company`, `city`, … | first seen, never overwritten; churn beats staleness |
| everything else | credibility, then recency |

**A second customer is not a correction of the first** (`upsert._rank_customers`). A campus
can have several, and "credibility, then recency" made each new name replace the last:
between 2026-11-01 and 12-24 the customer changed 65 times on 35 campuses, and 13 of them
came back to a name they had left. Vineland alone went from Microsoft to Nebius and back
seven times. So within the filters every field shares, a customer comes ahead of another
when it is

1. a named company, not a description of one (`dedup.is_undisclosed`);
2. neither the campus's own operator nor a tenant whose role here has ended;
3. named by more publishers, one vote each, two spellings of one company voting together
   (`dedup.one_company`);
4. on equal votes, named within a year of the newest claim, then by the heavier source,
   then reported first.

The others stay on their citations and, where a sentence gives them the role, in the list
of buyers, which always starts with the campus's own customer (`parties.named_buyers`).
The dispute step skips the field: two names are not a contradiction, and asking which was
right struck real customers out as *superseded*. A tenant that has left is ended by
`parties.end_role`, on a report that says so.

Read by hand on the 2026-12-25 copy, the field was right on every campus where one company
is named by more publishers than another. On equal votes neither answer is wrong. Replayed on
14 nights from 11-24, changes fall from 30 to 15, and campuses going back to a name they had
left from 5 to 1.

Getting that wrong is not cosmetic. The first version re-derived the winner as
though credibility always decided, and reported **73 of 221 rows** as having
drifted from their sources. None had. After asking the real resolver: **zero** —
which is the correct answer for a write path that is working.

**Judgement** is `--read N`, one LLM call per project, off by default. It catches
what a rule cannot phrase. Every finding must name two fields and quote its
evidence or it is dropped, it is never allowed to pick a collision winner, and
nothing it says is written. Measured honestly: across four rows read during
development it returned **nothing** — the guard rails demonstrably hold, and its
usefulness on this database is still unproven. The rules are carrying the value.

**The evidence audit** is `--audit N`, the same cost, and asks the prior question:
does the sentence recorded as a value's evidence actually state that value *for
this project*? The gate that stored the quote checked mechanically — the figure
appears in the sentence — and what survives that and still goes wrong is
semantic: a programme-wide total quoted as one campus's money, a figure about the
building next door, an aspiration recorded as a schedule. Rows are read costliest
first, because the audit exists to protect the capex sums and the dollars at
stake pick the order. Findings carry one of three verdicts — `unsupported`,
`misattributed`, `hedged` — plus a reason checkable against the quoted sentence
alone, and nothing is written: a person confirms a finding by demoting the value
in `tracker review`, and an unconfirmed investment figure already stays out of
the capex sums, so the repair path existed before the audit did.

**`logic resolve` is the part that makes the other 149 worth finding.** It first
re-runs the merge policy on any row whose stored values its own sources no longer
support — arithmetic, no decision needed. Then it walks you through the rest one
at a time, with the values and the quotes behind them on screen, and the answers
as single keys:

```
#164 Cologix — COL4  Columbus, OH
built_exceeds_planned 50 MW built against 36 MW planned
  mw_built = 50.0
    "50 MW of power will be available across three data halls"
  mw_planned = 36.0
    "adding 36MW of power to its total capacity in the Region"
  u  the plan was revised — raise mw_planned to mw_built
  c  the built figure is wrong — clear it
  v  it is fine as it is — mark the row verified
  s  skip    q  stop here
```

That is the distinction the tiers actually draw. A *model* may not assert
`mw_planned = 100`; an *operator* looking at both quotes may, and until now had
nowhere to put the answer. Each decision is written into the project's notes as
plain prose — the one class of note re-ingesting never regenerates — so the record
of a human overruling the data survives the next `sync`. Committed after every
answer, because somebody triaging forty rows will stop partway.

With no terminal (the console runs commands without a keyboard) it does the
automatic repairs, reports what needs a person, and stops.

**`logic conflicts` is the one place a model compares two contradicting
sentences.** Everything else was extracted from one article in isolation, and the
disagreements between articles are settled by a sort — quote-backed first, then
source weight, then date. That is the right default and it cannot tell a
*superseded* figure from a rival one. Hyperion held Meta's 2024 $10B over its 2026
$50B because both sources are weight 3, both are quote-backed, and crawl order
decided it.

So this shows one model every quote-backed claim about **one field**: the value,
the verbatim sentence, the publisher, and when they published. 492 fields on the
live database qualify — a field is only contested when two or more *quote-backed*
claims genuinely disagree.

Four properties, and three of them are refusals to do the obvious thing:

- **It cannot type a value.** The options are figures publishers actually printed,
  already stored with their quotes. The model returns one key from a closed list,
  so a sentence nobody published has no route into the database at all.
- **Refusing is a real answer.** Two credible publishers stating two figures with
  nothing to separate them is not a coin toss. A refusal writes nothing and the
  disagreement stays disclosed in the row's notes, with both citations intact.
- **Two calls per field, hard.** One to decide, one adversarial call whose whole
  job is to knock the answer down. If it succeeds the field becomes a refusal
  carrying the objection — a third call arguing with itself is unbounded spend.
- **`--apply` never assigns the field.** It marks the losing claims `superseded`
  on their own citations and re-derives the row, so a value still equals what its
  citations imply, and the 2024 article still says what it said in 2024.

Identity fields are excluded before a call is made: "Hyperion" against "Richland
Parish Data Center" is two names for one campus, `FILL_ONLY` says churn there is
worse than staleness, and ruling against a claim would not even move the value.
That is 174 of 666 candidates removed for free.

Run `tracker backfill dates` first. Both the tiebreak and this model reason from
publication dates, and a claim with none is shown as *"publication date unknown;
crawled 2026-08-10"* rather than as a date — a model handed a bare date would
conclude the article we read second is the later one, which is the mistake the
whole change exists to stop.

`logic check` is in `LLM_COMMANDS` even though its default run is free, because
`--read 50` spends fifty calls and the console's gate gates command names, never
flags. `logic resolve` and `logic conflicts` are gated too: one rewrites fields in
bulk, the other spends up to two calls per contested field.

**`tracker enrich` now calls this machinery itself**, as its last stage — see
*Completing one project, cost no object* above. `logic conflicts` still exists
standalone for the same reason `logic resolve --auto` exists alongside `enrich`'s
own repairs: a bulk pass over the whole database on demand, not tied to any one
project's run. The default `deepseek_reasoning_model` moved to `deepseek-v4-pro`
(from `deepseek-v4-flash`) alongside this change — `infer` and `conflicts` are
both one call per project or per contested field, hundreds rather than the
thousands extraction pays for, so the heavier model was affordable exactly where
these two calls happen.

**That split is gone as of `deepseek-flash`.** Every tier now names the same
model, and the tiers differ by reasoning effort alone. The argument above held
while the two were a generation apart; a later flash model against an older pro
one inverts it, and the agent loop behind `logic resolve` — nine to twelve calls
per finding — is where a per-token premium is felt hardest. This has not been
measured on this corpus: if judgement gets visibly worse, pin
`TRACKER_DEEPSEEK_REASONING_MODEL` back to a pro model for one overnight round
and compare.

## A value is never lost unseen

A re-read replaces an article's citation wholesale, so a field the new reading did not
repeat goes with it: the quote, the value, and the row's figure. Traced over 10-18 to
10-28, 161 values went from set to empty. 75 of them a ruling cleared, and those are
decisions. The other 81 nobody decided: a second reading of the same article left the
field out, 42 times with a sentence on file that stated the value outright.

**Each night lists them; nothing puts them back by itself** (`tracker losses`,
`tracker.losses`). Whatever code emptied a value, the question is only what happened
to its evidence. If the citation still claims the field, a ruling or the merge set it
aside, and it is left alone. If the citation is gone, a merge or a person removed it.
If the citation stopped claiming it, the stored copy of the article says whether the
sentence is still there; with no copy, it is listed and not guessed. The loop runs
`tracker losses` once, before its report. `--restore` puts the listed claims back and
re-derives each row, so the merge chooses the figure as on every write — for a person
who has read the list.

**Why not automatically.** From 10-30 to 11-16 two rules did it without a person: a
re-read kept any field it omitted while the article still held the sentence, and the
night ran `losses --restore`. Both were switched off on 11-17. A newer reading may
leave a field out *because* it no longer trusts the sentence — a stricter gate, a
better prompt — and nothing tells that from a model answering differently twice. The
two values the restore would first have put back were a "2GW added in Kansas City"
headline stored as megawatts built and a ranking blog's 1,289 MW. The re-read rule
kept 32 distinct values, 21 of which still decided a row's figure on 11-17 — among
them a projection for Colossus 2 as Colossus's online date, a joint-venture stake as
an investment and an estimate from an unsigned memorandum — and a kept value never appears as a change, so no review saw them. Now a dropped value
shows in `tracker changes` and can be drawn for the spot check.

```bash
tracker losses --against <snapshot.db>             # what was dropped with no ruling
tracker losses --against <snapshot.db> --restore   # put it back, after reading the list
```

## Reading what a night changed

```bash
tracker changes --against <snapshot.db>     # every value changed, with its sentence
tracker logic rule-out 263 investment_usd \
    --citation https://example.test/article --why "a statewide total, not this campus"
```

**The quality counts cannot see a wrong value that has a real quote**, and those are
the errors a model makes. On the night of 2026-09-30 the share of values backed by a
sentence held at 74.4% and rows at T2 rose, while the night's models:

- replaced a campus's $600M with "invested $20 billion+ **in Ohio** since 2019" — a
  statewide figure, quoted verbatim;
- kept $475M as a campus's build investment while saying in their own reason that it
  was **the price of the land**;
- stored one new building's estimated cost as the whole campus's investment;
- wrote a self-built Meta campus's operator in as its **customer**.

Every one passed the evidence gate, because every sentence was really in its article.
What was wrong was what the sentence was *about*, which only a reader catches. So the
overnight loop's morning report ends with `tracker changes`: each value that moved,
old and new, the sentence now standing behind it, the rows created and removed, and
every decision noted on a row. It compares against the `VACUUM INTO` snapshot the
loop takes before round 1, and an id reused after a merge is reported as a new row,
not as an edit of the old one. A snapshot over two weeks old is compressed
(`tracker/snapshots.py`); this and every other `--against` open it by the name it was
taken under.

The sentence is looked for where the value came from, not only among the citations'
claims. A blocker is the summary of an open obstacle, so its sentence is the
obstacle's; a capacity or customer filled from the tranches is shown with the
tranche's sentence (and, for a sum, every tranche it adds up); a customer named by a
party with the party's; a county or coordinate with the Census lookup that derived it.
"no quote" is printed only when what states the value genuinely carries no sentence,
with the gate's reason when one was recorded, and a loud *NOTHING* only when nothing
states it at all. The report used to look among citations alone, and on 2026-10-19
said *NOTHING* or "no quote" against twenty blockers, sixteen of whose obstacles
carried a sentence.

`tracker logic rule-out` is the repair for what a reader finds. It does what the
audit's own repair does — marks the citation's claim decided-against (`misread` by
default: the sentence was about something else; `superseded` for a figure right once
and since restated), empties the field, re-derives it from what still stands — and
records the decision in the row's notes as the operator's, with `--why`. It never
types a value in. `--dry-run` shows the result first.

Two of the four errors above came from the audit step running at `low` reasoning
effort for that one night; it runs at `high` again (`overnight.sh --judgement-effort`).
The other two came from enrich's agent being asked about every empty field of a row
chosen for one T2 gap; under `--t2` it is now asked about that gap alone.

## The spot check: is what the loop writes right?

```bash
tracker checks                               # share judged right, by field, kind, night
tracker checks show [YYYY-MM-DD]             # one night's sample, with each answer
tracker checks mark 42 wrong --note "county total"
tracker checks draw --against <snapshot.db>  # the loop runs this; once per night
```

**Nothing else measures it.** The quote check says a sentence exists, not that it is
about this campus. The answer key below is a regression check: it says a night broke
none of the values somebody already verified. Those sit on the rows people corrected
hardest, applying the key rewrote the very values it scores, and a night can write
80 values elsewhere and still report "0 stopped being right". Asking a second model
would be the loop judging itself again. The only measure with ground truth behind it
is a person reading a fair sample of what the loop wrote.

**Fair means random.** At the end of each night the loop takes the night's changes to
stage, planned and built capacity, investment, the two dates and the customer, and
draws 15 of them uniformly at random, seeded by the night's date so a re-run draws the
same ones. A night already drawn is never redrawn, so a judged sample cannot be
swapped for a fresh one. Not the suspicious ones and not the big ones: a sample chosen
by any rule measures that rule. The blocker summary and the Census county are left
out — on 2026-11-15, 15 of the 80 changes were rewordings of a blocker, and a uniform
draw would spend a fifth of the checker's time on them.

**One question per change.** For a value set or changed, *is the new value right for
this campus?*; for a value emptied, *was the old value wrong, so emptying it was
right?*. Each row keeps the value before and after, and the sentence and citation
behind it, as they were when drawn, so a later night moving the row cannot change
what was judged. Answers are *right*, *wrong* or *unsure*; unsure (the article is
gone, the truth is not published) is counted apart and left out of the share.

**What the number means.** The share right among the judged, with its 95% Wilson
interval, estimates the share right across all the night's changes to those fields.
Fifteen a night is about ten minutes of reading; after a week, about a hundred
answers put the interval within roughly ±9 points. It is reported in every morning
report (last 7 nights and since the first sample) and on the console's Admin page,
where admins answer. It measures the *changes*, not the whole database: values the
loop has not touched are not in it.

**Each value shows how it was reached.** A capacity summed from tranches carries one
tranche's sentence, which on its own reads as stating another figure — Flexential's
15.25 MW beside a sentence saying 2.25 MW. The check shows the route ("the sum of 2
tranches: …") above the sentence, so the arithmetic can be judged as arithmetic.

## A replaced value can wait for a second report

```bash
tracker checks swaps --against <snapshot.db>          # what would wait, and why not the rest
tracker checks swaps --against <snapshot.db> --apply  # the night runs this before its report
```

**What the changes are worth.** On 2026-12-23, 1,528 of the loop's changes since 11-13 were
drawn at random and judged from the evidence on file by a stronger model than the loop's, a
third of them twice with the disagreements settled. The spot check above stays a person's:
these verdicts are kept apart from it and never counted in it.

| what the change did | new value right | made right | made wrong |
|---|---|---|---|
| filled an empty field (389) | 71% | 253 | 91 |
| replaced a value (888) | 57% | 307 | 225 |
| emptied a field (251) | 63% | 81 | 54 |

So the loop leaves the database better than it found it, 641 values made right against 370
made wrong, and the weak spot is replacement. Where the old value still had a live report behind it, on
campuses outside the answer key, swapping it was close to a coin toss: 148 better, 118
worse. The merge takes the newest of equally good reports, and the newest is often about a
phase, an older plan or the campus next door.

**What tells the two apart**, first, is on the row: how many publishers stand behind each
figure, which was published last, whether the figure shrank. A logistic regression on thirty
such facts (`tracker/swapcheck.py`, weights in `tracker/seed/swapcheck.json`) scores 0.71 on
the changes the check may hold, on campuses it has not seen. Second, it is in the sentences,
which the regression cannot read. So **a small model on the production host reads them**: both
values, the sentence each came from with what stands around it, and the other statements on
file. Its opinion joins the facts, and the two together score 0.76. [The judge](judge.md) has
how it was taught, what it is shown and how it fails safe. When it cannot be asked the facts
decide alone.

Both were fitted on 613 judged replacements, each read from the nightly snapshot nearest after
it, with the answer key's campuses left out. The suspicion score, which was asked the same
question, stayed at 0.5 on new nights: it learned from 200 answers on sixty famous campuses and
from what an agent had chosen to re-read.

**What it does.** At the end of the night every replaced value is scored. A low-scoring
investment, planned capacity or online date that one publisher states waits: the row keeps the
value it had, and the new claim stays on its citation, quoted and confirmed, marked *waiting
for a second report*. Nothing is ruled out. The wait ends when a second first-hand publisher
says the same, when the model that settles disputes reads the two sentences, when the reports
of the old value fall away, or when a verified answer covers the field.

**What it is worth.** Of 448 judged changes it may hold it holds 232, and in 177 of them the
value it keeps is the better one. The other 55 were improvements, and most of those are lost
rather than late: another publisher ever repeated 46 of 814 judged swaps, so the dispute
reading is the way out that counts. The first version, live for one morning, had 80 verdicts to
go by and looked right in 37 holds of 51; on 364 changes it had never seen it was right in 141
of 239.

**What it leaves alone.** Stage, first-announced date, running megawatts and tenant are scored
and logged but never held: holding a stage put off 8 better values for 11 it kept, among them a
denial, a cancellation and a pause, and there are too few verdicts on the others. A figure
somebody ruled on during the night, and a field a change report has reopened, are not held
either.

**One in ten it would hold goes through anyway**, chosen by the change itself and written to
`data/runs/swaps.jsonl` with that probability. Without them no later verdict could say
whether holding helps, because what it lets by is unlike what it stops. When there are new
verdicts, teach the judge and refit both ([how](judge.md#teaching-the-next-one)): fifteen spot
checks a night become usable ones slowly, a few hundred judged at once quickly.

Tried on the first verdicts and left out: fills (0.57 to 0.67, and holding one leaves a gap),
emptied fields (0.62), and letting later reports do the judging. Up to six weeks on, only one
swap in ten had been spoken to by another publisher. A later confirmation agreed with the
verdict three times in four, and a later denial hardly more than half the time.

## A value no sentence states is not stored

The evidence gate has always kept a value it could not confirm rather than delete
it — no quote offered, a quote not in the article, or one that does not state the
value — marked 待确认 on its citation. Until 2026-11-17 such a claim was also a last
resort for the campus: when nothing quoted stated the field, it became the stored
value, shown amber, and read and summed like any other. The first spot check drew two
of them in fifteen; Amazon's Bridgefield went from 121.62 MW to a 50 MW its only
sentence did not state.

Now, for the fields a campus's value must come from a citation (planned and built
capacity, investment, the two dates, customer — `upsert.CLAIM_OWNED_FIELDS`), an
unconfirmed claim leaves the merge as a ruled-out one does (`upsert.unsupported`).
It stays on its citation with its reason, where the evidence list still shows it and a
re-read that finds the sentence brings it back. A field nothing quoted states is empty.
The clearing is written into the row's notes. The stage was under the same rule until
2026-12-24; the next section says why it no longer is.

Measured on a copy of production on 2026-11-17, against the same copy re-derived by
the code before the change:

| | before | after |
|---|---|---|
| values changed | — | 403 on 363 campuses |
| emptied | — | 386 (first-announced 172, stage 114, online date 41, investment 16, built 15, planned 14, customer 10) |
| moved to a quoted or tranche value instead | — | 17 |
| stored values carrying a sentence | 86.5% of 5,076 | 91.4% of 4,809 |
| rows at T2 or better | 697 | 555 |
| rows at T3 | 278 | 223 |

The fall in T2 is the point, not a cost: those rows counted a value nothing stated as
present. They are below T2 again, so the nightly enrich puts them back in its queue
and searches for a sentence. The kilowatt rule (an unquoted figure a thousand times a
quoted one held out as kilowatts read as megawatts) was retired with this: it only
ever acted on unquoted figures, which no longer take part.

## A stage is not a figure

Two rules that are right for figures were wrong for how far a campus has got. Together
they left 223 of 1,890 campuses at the wrong stage on 2026-12-24, 172 of them reading
*announced*.

**An unquoted stage is a last resort again** (`upsert.LAST_RESORT_FIELDS`). Refusing an
unquoted figure leaves a gap. The stage column cannot be empty, so refusing an unquoted
stage put *announced* there, which nobody had said: 316 of the 561 campuses reading
*announced* had no quoted stage at all, and for 165 of them a citation gave another one.
They were mostly running sites, since a page about one says what it offers and rarely
prints a sentence saying it is open: Apple's Prineville, Google's Douglas County. The
claim still loses to any quoted one, and still shows as 待确认. Where nobody has given a
stage the console prints *not stated*; the column, the filter and the API keep
`announced`, labelled a default.

**A directory's later stage counts when something else bears it out**
(`upsert._later_stages`). A first-hand report beats a directory because it says what a
figure is. But a stage moves, one way, and a report is of the day it was written: a 2022
article held Google's Clarksville at *announced* over a directory listing it running. Of
17 judged nights a stage went back while a quoted directory still gave the later one, 12
were made wrong and one right. Every directory's word would be too much — read by hand,
about one in four of the later stages they gave was wrong, "This facility has been
commissioned" of a site awaiting its rezoning among them. So it counts only when

- another directory gives a stage at least as late;
- it says *operational* and a quoted source gives megawatts running; or
- every first-hand report of a stage is dated, and more than a year older.

A stop is untouched: a directory's *cancelled* beside a report of work stays out, and
no stage a directory gives lifts a campus a first-hand source calls stopped. The nightly
dispute step is not asked about these either, since a rule has settled them.

**A stop gives way to milestones reached after it** (`upsert.hold_out_outlived_stops`).
Newer stage reports from two publishers already restarted a stopped campus. Its milestones
say the same with a date and a sentence, and were not read: DAMAC's Edgerton site stayed
*denied* for a planning commission's vote after the city council had overridden it and
approved the site plan and final plat. So the stop leaves the merge, with every stage
reported before it, when two publishers quote an approval, ground broken or equipment
going in, dated after every quoted report of the stop. One publisher is not enough: after
Farmington went on hold its city page alone recorded a permit, to demolish what stood on
the land. An undated report of the stop could be the newest, so it stands.

Nor does a building that is only *planned* restart a campus (`blocks.lifting_blocks`); one
under construction, in an article newer than the stop, still does.

Of 179 campuses a source calls stopped on the 2026-12-25 copy, 4 restart, all right when
read by hand. On copies of five nights from 11-20 to 12-20 it moves no other.

**Every rebuild starts from the citations** (`upsert.restate_phase`). The rebuild a deploy
runs used to raise the stage it found stored, which the last recompute had already raised,
so 430 Jones Road read *announced* after one and *permitting* after the other.

Measured on the 313 judged changes of a stage, merged again from the citations of each
night: where the right stage is known, 61 that came out wrong come out right, and one the
other way. 50 of the 61 are from 2026-11-18, the night the first rule began. The second
rule was written with some of the other eleven in view, so expect it to do a little less
well than that. The verified answers do not move (47 of 52 stages right), nor do the
contradiction and audit findings, and one campus drops below T2.

Tried and dropped: never letting a *superseded* ruling lower a stage. It would have been
right on the judged nights (ten to one) and wrong on what is on file now, where most of
the struck stages are sentences about work still to come.

## The answer key

```bash
tracker answers load answers.json            # store a batch (on the host)
tracker answers                              # how the database scores, per field
tracker answers --against <snapshot.db>      # both scored; every answer a change moved
tracker answers show --project 597           # each answer beside what the row holds
tracker answers why --field investment_usd   # why each wrong one is wrong; who wrote it
tracker answers try kind --list              # what one check would fix, lose and empty, value by value
tracker answers try --list                   # every check a rule can be built from, with its settings
```

**`why` says what a score cannot.** For each stored value the key judges not right
it names the cause — a figure whose sentence is a guess or covers more than the
campus, the right value read and ruled out or passed over, nothing found, a date
stored too roughly, no citation at all — and the step that wrote the citations the
value rests on, then how often each step's values are right. Its first run, on
2026-11-11: 10 of the 13 wrong investment figures should have been empty (two
campuses, a power plant, a company's pledge to a state, an estimate), the right
figure was never read for 12, and the research agent's investment figures were 0 of
5 right against the article reader's 18 of 25. So the agent never sets investment
(`gapfill.AGENT_WITHHELD`), and the figures it had set are left out of the merge
(`upsert.WITHHELD`); its citations stay as evidence. Since 2026-12-18 it looks for
investment again, and what it finds is 待确认 on its citation: `agent_only`, or what its
own sentence says it is instead, a purchase price or a loan.

**`try` weighs a check before it is built**, on the key and on the whole database.
The key alone is not enough: refusing any sentence with a hedge word fixed 7 of 13
wrong investment figures and lost none of the 32 right, and would have emptied 86 of
628 across the database, half of them good — permit-filing construction values, the
developer's own estimates. The check that went live instead, `try kind`
(`crawl.money_kind`), asks what kind of money the sentence states rather than how
it is hedged: somebody else's estimate or an assumption, a contract's value, a price
paid, a loan, a tax incentive. On 2026-11-11 it fixed 2 of the 8 wrong investment
figures left after the agent's were withdrawn, lost none of the 37 right, and moved
35 of 593 stored figures (22 emptied, 13 to another sentence), every one read by hand
as a figure that was not the campus's construction cost — 7 of them financing, which
is the borrowed share of a cost rather than the cost. `try covers`
(`crawl.wider_kind`) followed for figures that cover more than the campus — several
campuses, a county's total, a power plant built with it — on investment and planned
megawatts: 2 more investment answers fixed, none lost (41 of 45 right), and 6 stored
values moved, all read by hand. It stays narrow because the obvious markers misfire:
"over the next ten years", "across all phases" and "combined investment" describe
one campus's own total, and a data center's demand is described beside a power plant
in most sentences about it.

**A rule can be right about the money and still miss most of the sentences.** On
2026-11-24 the purchase rule knew only "acquired … for $X", and every rule of the kind
read only figures written with "$". Of the statements behind stored investment, 13
were prices in another tense or as a noun, and once those were read, the same rows
turned out to hold the price in further wordings too ("set to pay $90 million for",
"this $670M transaction", "for a total transaction value of approximately $1.5
billion"). Covering them emptied 11 stored figures on a copy of production. All 35
newly refused sentences were read by hand as prices or fund-raises, and the answer
key stayed at 200 right. Three candidates were measured and dropped. Bonds stay out,
for the reason above. "Two data centers" stood beside four stored figures and never
meant two campuses' sum: it meant one site's buildings, or a list of other campuses.
Lawsuit wording stood beside nine stored figures, and each was the campus's own
total.

**A ruling is about a value, not a field.** Of the wrong answers whose right value had
been read, 7 held it on a citation ruled out while it said something else; a re-read
changed the claim to the right value and the ruling stayed. Re-reads now carry a
ruling only onto the same value, and `answers apply` lifts one that stands on a claim
the key proves right. Lifting those 7 moved no answer, though: in each row the wrong
value is also stated by newer citations. On 2026-11-11, 27 verified answers were
wrong, and most had been corrected by `answers apply` on 11-01 and re-asserted by
articles read since.

**An answer holds until a later report says the field changed.** It is true as of
the day it was recorded, and its claim now carries that day, so it grows stale beside
a source a year newer like any other. When a first-hand sentence published after it
reports a change ("raised to $50 billion", "delayed to 2028", a later stage), the
nightly `tracker logic expire` reopens it: it is no longer scored, applied or trained
on, and its own citation is set aside, until `answers load --replace` records it
again. A figure merely printed again is not a change — the news repeats old figures
for years. Until then the same step puts it back on its row every night, against the
evidence it was researched on and nothing published since. See
`docs/workflows/logic.md`.

**So the key has two scores.** `tracker answers` says how many answers the rows hold,
which the nightly step keeps high. `tracker answers --own` says how well the loop reads:
the same answers, scored on the rows as they would be had the key corrected nothing
(`tracker/unaided.py`, on a copy in memory). On 2026-12-23 the first read 166 of 220 and
the second 135; three weeks earlier, 189 and 141. The fall in the first was the key's own
corrections wearing off, not the loop reading worse. Weigh a rule on both, and read the
second over weeks: on 220 answers about one changes a night either way.

Reading those 27 rows gave the rules that followed: a construction sentence about a
power plant, or about construction not yet started, no longer sets a campus's stage;
a later expansion's ceiling is not the planned capacity; two more directories count as
second-hand (one's own estimate had displaced a quoted 1.2 GW); a paused, cancelled or denied
campus holds no online date (`upsert.drop_halted_online_date`); and an unquoted copy of
a figure whose quoted sentences were refused is not the fallback
(`upsert._fallbacks_of_refused`). Together they fixed 5 answers on the key. One rule
was tried and dropped: tranches from directories no longer lifting a campus's stage
fixed directories' "serving" on new campuses and demoted long-running ones whose
first-hand news is about expansions (Meta Los Lunas) — about 3 of 18 moves wrong.

**Nothing else here says whether a stored value is true.** The quote check says a
sentence exists, the tiers count open questions, and every merge rule was justified
by the incident that prompted it. On 2026-10-30 a researched draft for the 50
campuses carrying most of the money disagreed with 83 of 259 stored answers. Every
one of those values had a real sentence behind it, a programme total, the whole
tract or a phase's date, and no check had flagged them. So no change to how values
are chosen could be weighed on net. The answer key (`answer_key`, migration 0050)
holds verified answers, one per campus and field (stage, planned MW, investment,
online date, first announced). `--against` scores a snapshot with the same answers,
which is how a rule is weighed before it ships: "six wrong answers became right, one
right answer stopped being right".

**How a value is judged.**
- A figure within 5% of the answer is right: publishers round. A range answer
  ("$6–10B") takes any figure inside it, with the same 5% at each end.
- A date is right when its span lies inside the answer's span. It is *imprecise*
  when it agrees but more coarsely ("2025" for 2025-02-25), and wrong otherwise. A
  date stored on the 1st at day precision is read as that day, so a month written as
  a day is wrong, not imprecise.
- A stage must match. An answer may name alternatives ("paused|cancelled") when the
  evidence supports either.
- An empty field is *empty*, not wrong, so a gap and an error stay apart. An answer
  with no value says the field *should* be empty, such as a halted campus's old
  online date.
- Each field's share right comes with its 95% Wilson interval, because the key is
  small.

**What the answers mean.** Planned MW is the facility or utility power when a source
gives both it and the IT load; the IT load stays recorded as its basis. An online
date is when the first capacity comes online, not completion. A first-announced date
is the first public report of the campus. These are decisions, made on 2026-10-31.
Where the merge still prefers otherwise, the key scores the row wrong, which is what
the key is for.

**How an answer earns `verified`.** It is model-researched; no person confirms it,
which was decided on 2026-10-31. Correctness is enforced by the protocol instead:
- Two independent drafts. Neither sees the other or the database's value, and they
  must agree.
- Each cites a page that was actually fetched, with a quote. Code confirms the quote
  is on the page and states the value.
- A primary source, or two independent credible publishers. A directory never
  suffices alone, and a stage answer needs the latest report found.
- A third pass looks for counter-evidence: a later denial, a revised figure, another
  campus of the same name.
- An adjudicator settles any disagreement from primary evidence. If it cannot, the
  answer is stored as `unsettled` and never scored. `draft` answers are scored only
  with `--drafts`.
- A random tenth of verified answers is re-run from scratch, and the disagreement
  rate is reported as the key's own error. If it exceeds 5%, the protocol is
  tightened before any score is used to accept a change.

A merge carries the folded row's answers to the survivor. The two were one campus,
so the survivor's own answer for a field stands.

### Weighing a rule before it is adopted

**Every proposed rule comes with its counts.** On 2026-11-11, refusing every hedged
sentence fixed 7 of the 13 wrong investment figures on the key and lost none of the
right ones. It would also have emptied 86 of 628 stored investment figures, about half
of them right. The key alone said yes; only the count across the database said no. So
`answers try` builds a rule from a registry of checks and always reports both, for a
person or for the morning analyst planned in the director rebuild, which calls the same
thing in-process (`check_registry.evaluate`).

**A check tests one statement a value rests on**: its sentence (a guess, a wider scope,
a price paid, a loan, somebody else's estimate), its publisher (a directory restating
others), its figure against the campus (outside the audit's dollars-per-megawatt band,
or kilowatts read as megawatts), the same figure stored on another campus of the
company, a figure already ruled a misreading, or a first-announced date after a
milestone already on the row. `--list` prints all fifteen with their settings. **A
rule** is a check, its settings, its fields and an action: `empty` refuses the sentences
for good; `hold` sets them aside until a person rules, so meanwhile the row reads as it
would under `empty` and the touched count is the queue it adds; `flag` changes nothing.

**What comes back**: on the key, wrong values fixed, right values lost and wrong values
left; across the database, values touched, emptied and moved to another statement; and
an estimate of how many touched values are right, from the share right among the
touched values the key covers, with its 95% interval and the number of answers behind
it. Read it as a rough guide: the key's few hundred answers sit on the campuses carrying
the most money and on rows people corrected, not on a random draw. Emptied and touched
are floors, because a statement the evidence gate could not confirm still counts as
able to stand in, though the merge no longer lets one set these fields. The five checks
`try` knew before count exactly as they did, and nothing here writes.

```bash
tracker answers try per_mw --param hi=50m --action flag
tracker answers try repeat_ruled_out --param reasons=misread,superseded --list
tracker --json answers try --rule '{"check": "secondhand", "fields": ["mw_planned"]}'
```

## The suspicion score, and why it is gone

From 2026-11-01 to 12-23 a small model ranked every stored planned MW, investment and
online date by how likely it was to be wrong, from how the value was backed: how many
statements and publishers stood behind it, whether only directories did, how many sources
said something else. The night re-read the top of that list, 25 values a round, each an
agent session, and the agents could ask for a row's score. It was retired on 2026-12-24.
What it measured is kept here so nobody builds it again without meeting it.

**It pointed at the right values.** On the 106 verified answers it ranked, it put a wrong
value above a right one 81% of the time, and its top picks were changed more than twice
as often as the ones drawn at random beside them (25.6% against 10.8%).

**What failed was the look it bought.** From 11-12 to 12-22 the step re-read 1,340 values
for ¥60 (¥47 for the model, the rest for 1,775 searches) and 472 minutes: about ¥1.5, 43
searches and 12 minutes a night. On the verified answers it put one right and lost two. A
re-read can only take a figure away, and of the 43 answers wrong on 12-23, 20 should have
been another figure already on the row and 22 should have been empty, mostly for reasons
the agent is never told: a whole programme's figure, a ceiling rather than a plan. Its own
wrong rulings then spread, because a figure struck once as a misreading is struck wherever
it is repeated ([logic](workflows/logic.md)). A re-read that is given the answer key's
definitions may do better; that has not been tried.

**A better ranking would not have been enough.** Refitted on the newest labels it ranked no
better (0.79 against 0.81), and bigger models, boosting, one model per field and the
passes' own verdicts as extra training had all been tried and dropped by 11-30. The
nightly refit trained on the answer key as it stood before the key corrected anything, so
no mistake made since was ever a label, and it printed the same 0.80 each morning. The
agents asked for the score about 35 times a night, usually when they had found nothing,
and 18 of 2,408 written reasons mention it.

**What it left.** `tracker export training` still writes the table it learned from, and
`tracker answers apply` still keeps the key's labels as they stood before it corrects a
row (`data/models/key-labels-frozen.jsonl`), which nothing could recover afterwards. The
findings and verdicts the night logs for both stay (`tracker/labels.py`). Anything learned
next should answer the question a changed value raises, old sentence beside new: keep it,
replace it, or leave the field empty. That needs a labelled sample first.

## What the stored data actually rests on

```bash
python scripts/measure_extraction.py
python scripts/measure_extraction.py --mutants
tracker ingest reread --cached-only --existing-only --limit 20
```

`gaps` counts empty fields. This counts *full* ones, and asks the harder
question: does the value have a sentence behind it.

Two numbers already existed and neither answers that. The evidence gate's 98.7%
exact-substring rate measures the quotes that exist — a statement about a
population it never looked at. And "66% of claims carry no quote" counts the
model's raw output, most of which the gate correctly demoted to 待确认, so it
reads as a scandal and is mostly the gate working.

The measure that matters splits values three ways, and the third is the only
defect. Measured before and after one full re-extraction:

| | before | after |
|---|---|---|
| quote-backed | 368 (49.2%) | 434 (52.0%) |
| 待确认 — no quote, **and the row says so** | 286 (38.2%) | 385 (46.1%) |
| confirmed, no quote, and nothing says so | **89 (11.9%)** | **11 (1.3%)** |
| total values measured | 748 | 835 |

The second row is the gate doing its job. A measure that lumped it in with the
third would report 286 successes as failures and hide the rows that actually
needed re-reading.

**All 89 came from prompts that no longer exist** — 61 from `extract-v1@8eb51f2a`
and 28 from `extract-v1@cef10fb4`, both predating migration `0007`, the migration
that added the column a per-field quote lives in. There was nowhere to record the
sentence when those rows were written, so they read as established ever since.
None came from the current extractor.

That is a fact about *history*, not about any row, which is why no per-row check
surfaced it: `tracker audit` asks whether a number could be true and `logic check`
asks whether two fields agree, and each of those 89 values passed both.

`tracker ingest reread` is the re-read, and `source.extractor` is what makes it
possible: it has recorded which prompt produced every row since `0001` and
nothing had ever compared it to the current stamp. It serves from the article
cache by default, so it is a re-read rather than a re-fetch — the point is to
find out what a better prompt makes of the *same* article, and re-fetching would
confound that with the page having changed.

With `--cached-only` the selection skips, before `--limit` is applied, every URL that
read would refuse: no cached copy, a publisher `seed/sources.toml` ignores, a page not
in English. A refused URL is never re-stamped, so it stays the oldest; taken first and
refused after, the same 24 of the nightly 60 were wasted every night from 2026-10-11.

**Half the nightly re-read goes to rows still short of T2** (`--half-for-gaps`, since
2026-12-20). Every other place goes to an article cited by a row missing a field a
reader acts on (planned or built capacity, the online date, the date first announced,
the city), the oldest of those first; the rest stay oldest first. The current prompt
reads more than the ones before it, so re-reading those articles may fill the row as
well as correct it. Not all of it: the re-read is there to correct what replaced
prompts read, and ordering all of it by what it might fill would put the oldest
corrections off for good.

**A change to the gate needs its own re-read**, because it does not change the prompt
and so moves no stamp. `tracker ingest recheck` takes the articles holding a value,
milestone or party marked `quote_off_target` or `quote_unverified` before
`crawl.GATE_REVISED_AT`, most refusals first, and drops each once any crawl has tried
it since — so it is a backlog that empties, not a nightly rotation. `no_quote` is left
out: nothing was offered, and the same article offers nothing new. The nightly loop
runs it at 60 a night (`--recheck`). When a later gate change should reach old rows,
move `GATE_REVISED_AT` forward with it.

One refusal has a clock of its own: a non-completion milestone filed as a
`forecast`, which only the misapplied tense check ever did, counts until
`crawl.TENSE_CHECK_REVISED_AT`, and its article goes to the front of the line — the
model already quoted a sentence the gate accepted as real, so a re-read is as near a
certain gain as the queue holds. On the 2026-10-19 copy that is 46 milestones on 46
cached articles, 29 of them re-read since `GATE_REVISED_AT` and so out of reach
before; first in line, one night's 60 takes them all.

**A URL the current prompt has read is not read again**, whatever the read produced.
A re-read that wrote no citation used to re-stamp nothing and so stayed first in
line; `ingest_url.read_by` (migration 0038) records the prompt of every read that
reached the model or was refused by the reader, and `ingest reread` skips a URL
whose `read_by` is the current stamp.

**Pair it with `--cached-only`.** Serving from the cache "by default" only covers
the URLs that are *in* the cache; a miss used to fall through to a fetch, silently,
which turns a free re-read into a paid crawl. On the live database three quarters
of the stale URLs have no cached text, so an operator asking to re-read 113 pages
would have paid for 1,754 fetches. `--cached-only` refuses the miss and reports it
as `not cached` in the run summary, so a run that skipped most of its worklist does
not read as one that covered it. Same discipline as `backfill`'s `refetch=False`.

`--mutants` is the other half: it plants known faults in a throwaway copy and
counts what gets caught. It exists because this README and `HANDOFF.md` both
cited *"16 planted mutants, all caught"* as the evidence for `tracker audit`, and
no script, test or commit contained it — the run was manual, against a copy of a
live database nobody kept. A claim about detection that cannot be re-run is not
evidence, so now it can be.

**Why 14 remain, and why re-reading cannot clear them.** The write path is keyed
on `(project_id, url)`, but which project an article describes is re-derived from
the article on every read. So when a re-read routes to a different project — or
to none — the original row keeps its old source at its old vintage, orphaned. Of
61 URLs still stale after the run, 28 now return **no project at all**, 27 route
elsewhere, 2 are refused by the prose floor and 4 are 403s with no cached copy.
The Switch/Data Foundry acquisition story is the clearest case: the old prompt
built two campuses out of it, and the current one declines it entirely. Whether
that is the gate getting stricter or a regression is a judgement, so the rows are
reported and left alone rather than deleted.

## What a value is a value of

Hyperion (#10) carries three investment figures, and they are not a disagreement:

| figure | the sentence behind it | what it measures |
|---|---|---|
| $10B | *"the buildout of the infrastructure itself"* | this site |
| $27B | the Blue Owl campus joint venture | this site, later |
| $50B | *"more than $50B of investment to the region"* | roads, water, sewage, jobs |

Every merge policy in this schema exists to pick a winner among rival claims about
one quantity. These are three measurements of three different things, so picking a
winner is the wrong operation — and the row held the oldest and smallest of them
while its own notes read *"expanded to up to $50 billion"*.

Five qualifiers now travel with each claim, in `source.claim_meta`:

- **`scope`** — this site, a named tranche (`block:Phase 1`), the programme, the
  region, the operator's portfolio, or `unnamed`. `unnamed` is a correct and
  common answer; guessing `this_site` to be helpful is the error the axis exists
  to prevent. One more value, `building`, is never asked of the model: see
  "One building's figure" below.
- **`basis`** — which *kind* of megawatt: `it_load`, `facility`, `nameplate`, or
  `unspecified`. A different question from `scope`, which is why it is a fifth
  axis rather than a value inside the fourth: a figure can be unambiguously about
  this campus and still be the wrong quantity for the column it landed in. See
  below.
- **`bound`** — `exact`, `approximate`, `at_least`, `at_most`. Prompt RULE 4 used
  to say *"500-700 MW → 500 (the LOWER bound; say so in notes)"*, destroying the
  range on purpose and routing it to prose nothing could read back.
- **`modality`** — `speculated` → `targeted` → `planned` → `contracted` →
  `achieved`.
- **`as_of`** — the date the claim was true, when it differs from the article's.

**One of the four axes failed its own test, and was not promoted.** The kill
criteria were written down before the corpus was re-read: an axis whose modal
value exceeds 95% is reporting a default rather than the article.

| axis | coverage | modal value | verdict |
|---|---|---|---|
| `bound` | 32.0% | `exact` 87.4% | passes |
| `modality` | 32.0% | `planned` 84.3% | passes, weakly |
| `scope` | 32.0% | `this_site` **96.9%** | **failed** |

`scope` failed the decisive test too. Across every `investment_usd` claim in the
database it returned 44 `this_site`, 4 `unnamed`, 1 `block:VA13` — and **zero
`region`, zero `programme`**. The two values that would have separated Hyperion's
$10B buildout from its $50B regional figure never fired once. So it stays
captured and measured, and nothing is built on it.

`bound` earned its place on the same row: *"roughly $27 billion"* reads
`approximate`, *"more than $50 billion"* reads `at_least`.

**Every axis is checked against the quote.** That is the whole design, and the
reason to expect these to carry information where `risk.severity` does not —
severity is a judgement no article states, so it reads `watch` on every risk in
the database, fully populated and carrying nothing. A bound is not a judgement:
the article either hedged the number or it did not, and the hedge is a word in the
sentence. `bound: at_least` needs one. `scope: block:<label>` must resolve to a
tranche on the record. `modality: achieved` is demoted to `targeted` outright when
the date is in the future — which is Hyperion's live defect, where *"an interim
milestone of 1.5 GW is being targeted by the end of 2027"* was stored as
`announced`, dated 2027-12-31, and counted as **reached** on the track strip.

The check runs against the *stored* quote, never the model's offered text.
`_verbatim_run` may have repaired the quote to the article's own words, and
checking the model's version would let it license a hedge by writing one into a
sentence nobody published — the fabrication route the evidence gate closed,
reopened one level up.

**A refused axis never costs the value.** `axis_gate` returns labels and is never
given the figure, so the worst case is a claim described no better than it was
yesterday, and a model labelling everything `at_least` to sound careful gains
nothing. Nothing reads the axes to choose a value yet, deliberately: `source_type`
became load-bearing before anyone measured it, and `confidence.find_conflicts` is
now documented as too risky to correct.

On screen they cost almost nothing. `bound` is one glyph on the number (`~5,000`,
`≥$50B`) rather than a column that would be empty on most rows and would break the
numeric alignment on the rest. `scope` and `modality` appear as chips in the
citation popover **only when they say something** — no chip reading "this site" on
a row where nothing is in dispute. That is what the previous round of added fields
got wrong: they rendered unconditionally, so they were noise everywhere.

And dates now print at the precision the source gave. `normalize.parse_date` has
always returned `day|month|quarter|half|year`, and its docstring has always said
why it matters; nothing outside that module had ever read it, so a year-only
"in 2024" rendered as `2024-01-01`. It now renders as `2024` — shorter, and
claiming less.

That only held for dates the model *wrote* vaguely, and the prompt tells it not
to: a bare year arrives as `YYYY-01-01`, which parses as a day. So the precision is
also read from the stored quote — the words directly before the year — and
`tracker backfill precision` does the same for claims already on disk:

```bash
tracker backfill precision          # preview
tracker backfill precision --apply
```

A sentence that does not narrow the date, or names a period the stored date does
not start, records nothing rather than a guess. One exception moves the date: a
month, quarter or half named directly before a year the sentence gives once, beside
a date stored as 1 January — "the second quarter of 2027" held as 2027-01-01 — puts
the date on that period's first day (`normalize.period_named_in_quote`).

## Three kinds of megawatt in one column

```bash
tracker backfill basis            # preview: what the quotes already say
tracker backfill basis --apply
```

`mw_planned` is the power planned for the whole campus: the facility's own, where a
source gives both that and the IT load (decided 2026-10-31). What arrives in it is three
different quantities:

| basis | what it measures | how far off `it_load` |
|---|---|---|
| `it_load` | the computing load alone; it stands only where nothing states the site's power | — |
| `facility` | the whole site's draw, IT load times PUE plus everything behind the meter — what the column is for | 10-30% higher at modern hyperscale PUE |
| `nameplate` | a generator's rated output, not a data center quantity at all | routinely several times higher |

The pipeline has known this for as long as it has had a prompt — `_industry.txt`
explains PUE to the model, and `ingest/pjm.py` refuses to write a queue row's
nameplate into `mw_planned` for exactly this reason. Everywhere else the schema
discarded the distinction, so two figures 30% apart were stored identically and
nothing on the row said which was which.

**Nothing asks the model for this label**, and that is the correction `scope`
earned. Asking failed: measured across the corpus, `scope` came back 96.9%
`this_site` with `programme` and `region` never produced once, on the case it was
designed for. A label a model volunteers drifts to whatever is cheapest to say.
So `axis_gate` reads the sentence already stored beside the figure and looks for
the words a publisher writes when they mean one quantity rather than another —
"IT load", "critical load", "gross", "utility power", "nameplate". The number
itself is never consulted; inferring a basis from a plausible `$/MW` ratio would
manufacture a qualifier nobody wrote.

Two consequences worth stating plainly:

**`unspecified` will dominate, and that is the measurement.** An article writing
"a 200 MW campus" has not said which of the three it means. The share of the
database in that position is the number this axis was added to put on the table,
and `tracker capex` discloses it in the footer. It is deliberately *not* a
`tracker clean` tier condition — adding one would move every row's tier in a
single commit and bury the signal it exists to raise.

**And `unspecified` is counted rather than stored**, which is the one place this
axis had to give something up. Writing it would attach an envelope to nearly every
capacity claim in the database, and the neutrality rule above exists precisely to
stop that: `axis_census` decides whether these axes carry information at all, and
an envelope on everything would report coverage none of them had earned.

Nothing important is lost. A quoted capacity claim with no stored basis *means*
"the sentence was read and did not say", because both the ingest path and
`tracker backfill basis` evaluate every one of them. What the stored column cannot
distinguish is that case from "nothing has read this yet" — so
`capex.basis_census` reports a single `unrecorded` bucket, and the command that
separates the two is `tracker backfill basis`, which counts `unspecified`
explicitly and costs nothing to run.

Unlike the other envelope axes, this one is **backfillable**, and the difference is
what it reads. `bound`, `modality` and `as_of` are facts about how an article was
worded and only a re-read recovers them. `basis` is derived from the stored quote,
which is already on disk — so `tracker backfill basis` fills the whole table with
no LLM call and no fetch.

**The check is positional**, which it had to be. A sentence contrasting two bases
— *"the 260 MW gross figure corresponds to roughly 200 MW of IT load"* — contains
both phrases, so asking merely whether the wording is present gets one of the two
figures wrong however the tie is broken. Each figure takes the phrase nearest to
itself, within a window, and a phrase two clauses away qualifies nothing.

This is the same rule `bound` already follows for hedges, and the two now share
the machinery. Getting the figure to the gate is what unblocks the last place that
still does a presence test — see [known limitations](known-limitations.md) #11 and
#14.

### One building's figure is not the campus's

A capacity or investment sentence often gives its figure to one building or one
phase — *"the 36MW Hillsboro 3 data center"*, *"initially offering 75MW"*,
*"VA-2, a $225 million two-story data center"*, *"the first 12MW phase of CHI-2"*.
Stored as the campus's `mw_planned` or `investment_usd`, that figure displaced the
campus total outright, because both columns take one claim; the 2026-10-01 audit
found a building's $150M standing as a campus's investment.

`vocab.part_from_quote` reads the stored sentence for it, the way `basis` is read
and for the same reason — a label a model volunteers drifts to whatever is cheapest
to say. Scope `building` is recorded only when a building's name, number or code, or
a phase word ("first phase", "initially"), sits next to *this* figure in the same
sentence with no other number between; wording about the whole site nearer to the
figure ("on the 240MW campus", "a total capacity of", "rising to", "future
phases") wins, and so does a building the row is named after, which is the site.
The merge then lets such a claim fill the campus column only when nothing describes
the whole site (`upsert.contenders`). `mw_built` is left out on purpose: it takes the
largest figure, and a building's energised megawatts are a true floor on the
campus's.

It runs at extraction, on the agent's facts, and over stored claims in `tracker
backfill scope`, which the nightly loop runs before it re-derives. On a copy of
production on 2026-10-02 it labelled 16 stored claims and moved two values:
Galaxy's McGregor campus from an initial 75 MW to the 74 MW listed for the whole
site, and Aligned's SLC02 from an initial $600M credit facility to the $650M
investment another source states. Its use is mostly ahead: every read from now on.

The same free step answers two more questions from what is already stored (2026-12-23):

- **A computing load beside the site's power.** Planned megawatts are the facility's power.
  A sentence giving both ("430 MW of total utility power … up to 300 MW of critical IT
  load") sets the power (`crawl.facility_figure`), and in the merge a computing load gives
  way to a figure at least as large whose own sentence calls it the site's power
  (`upsert.it_load_beside_power`). A bigger figure that says nothing of the kind does not
  count: "30 kW per rack" had once been read as a campus's 30 MW.
- **An announcement dated by its article.** "Yondr has announced plans…" states no date, so
  the date was refused although the article's own says it. It stands when it is the day the
  article was published or the day before, the page is no directory, and a sentence of it
  announces the project without calling the announcement an earlier one
  (`tracker/ingest/dateline.py`). It fills a gap and never argues
  (`upsert._only_where_undated`): it gives way where something first-hand on the row was
  published more than two days earlier, or a sentence states another date, and it may
  narrow a year that contains it. Of 97 dates such claims moved without those two
  conditions, 15 were wrong when read by hand; with them 50 move and 3 of the 15 are left.

On the 12-23 copy the two move 9 planned capacities and 50 announcement dates; the answer
key goes from 166 to 169 right and loses none.

## Crawl order is not publication order

The measurement reports one more thing, and it is not fixed by re-reading.

`upsert.claims_by_field` ranks claims by `(confirmed, weight, fetched_at, url)`.
Most of this corpus is trade press, so ties on credibility are the common case,
and `fetched_at` is the moment the crawler happened to visit the page. Six stored
values are decided that way against publication order — Aligned Phoenix holds
65 MW from a 2017 article over 400 MW from a 2022 one, and Hyperion holds Meta's
superseded $10B over the $27B that replaced it, on a row whose own notes read
*"expanded to up to $50 billion"*.

Re-extraction made that sharper rather than better: it gave all three Hyperion
figures quotes, so they now tie three ways and crawl order still picks.

The date was already being collected — `discover` writes it to
`ingest_url.published_at` from the feed — and nothing downstream had ever read
it, because there was no column on `source` to carry it to. Migration `0014` adds
one and backfills it by URL (241 of 553 sources).

**But only a feed supplies a date, so the tiebreak was starved.** On the live
database `published_at` is set for **326 of 2,758 citations (11.8%)**, and the six
inversions above are a floor of a floor: the measurement can only see a pair where
*both* sides carry a date. Counting every stored value whose rivals tied on
credibility and disagreed gives **506**, of which 439 are invisible today.

The reference case is the argument for fixing it at the source rather than
refining authority. Hyperion's $10B and $50B come from **the same publisher**:

| source | value | type | published | fetched |
|---|---|---|---|---|
| 661 | **$50B** | government_doc | **2026-07-13** | 2026-08-09 11:39 |
| 1116 | $10B | government_doc | **2024-12-04** | 2026-08-10 05:35 |

Both `opportunitylouisiana.gov`, both quote-backed, both weight 3. No
source-type refinement can separate them — sub-dividing `government_doc` leaves
them in the same bucket however fine the categories get. Eighteen hours of crawl
order picks the stale one; publication order picks correctly by nineteen months.

So the fetcher now reads the date out of the page itself, in
`fetch.published_date`, on the raw HTML **before** `html_to_text` discards it.
That ordering is the whole trick: the article cache stores converted text, and
none of its 585 files contains `datePublished`, `article:published_time`, `<time`
or a JSON-LD block — the metadata was already gone, so no backfill over the cache
could ever have recovered a date.

A ladder, cheapest and most explicit first, mirroring the fetcher's own:

| rung | reaches |
|---|---|
| JSON-LD `datePublished` | 5 of 10 sampled live pages |
| `article:published_time` / `og:published_time`, either attribute order | — |
| `<time datetime="…">` | 2 of 10 |
| the URL path — `/2026/07/13/slug` | 175 citations nothing else dates |
| SEC's own record of when a filing was filed (below) | 172 of the 173 citations of sec.gov |
| the day Google gives the search result the page was found by | what is left of research's and the news watch's finds; 42% of research's December reads had no other date |

7 of 10 sampled pages carry a machine-readable date, and both sides of the
reference case resolve. The URL rung is free and offline and takes coverage to
**18.2%** on its own (project #10 from 6 dated citations to 15).

**A filing is dated by SEC, because its page states no date at all.** An EDGAR
document is inline XBRL with no `datePublished`, no `<meta>` and no `<time>`, so no
rung above finds anything in it however often it is fetched: on 2026-10-26, 172 of the
173 citations of sec.gov were undated, and an undated citation is ranked as if it had
been published the day it was read — a 2019 10-K passing for this month's evidence.
SEC's submissions API (`data.sec.gov/submissions/CIK##########.json`) lists every
filing a company has made with its filing date, so `edgar.FilingDates` asks once per
company and remembers: the 172 citations were pages of 90 filings by 24 companies.
The CIK and the accession number come out of the address (`edgar.parse_filing_url`),
whichever page of the filing it is — the document, an exhibit, an XBRL `R8.htm`, the
filing's `-index.htm`, the whole-submission `.txt`, or the inline viewer's `?doc=`
wrapper. A filing SEC's record does not list, or a night it does not answer, leaves the
date empty; a lookup never fails the read it belongs to. `crawl.run` asks after the
fetch and before the write, so the date reaches the prompt's `ARTICLE_DATE`, the queue
row and the citation together; `backfill dates --refetch` asks for the citations
already stored, and never fetches a filing's page for a date it cannot hold.

**It returns `None` rather than guessing**, and refuses a date before 2000 or more
than two days ahead — a copyright year and a scheduled-content placeholder are
the two things that selector routinely catches. `upsert._published_at` already
refused to invent a date for the same reason: a wrong timestamp does not degrade
this tiebreak, it inverts it.

`record_url` fills the column and never overwrites it, except on a page a search found,
where the date may be Google's and the page's own replaces it; and a research find gets
Google's only once the page has been asked for its own. That guard is load-bearing
rather than tidy: a cached body reports no date by construction, so without it a
re-extraction pass over the cache would erase every date the original fetch found.

**Articles already stored need a backfill**, since they were fetched by a version
that discarded the metadata:

```bash
tracker backfill dates                      # what the URL paths alone would date
tracker backfill dates --apply              # write those
tracker backfill dates --refetch --apply    # ask the publishers too, and SEC for filings
```

`--refetch` remembers what it asked (migration 0035, `date_probe`): a page that
answered with no date is not asked again for 90 days, a failed request for 14, and a
publisher that challenges every client is not asked at all. Without that memory a
capped run asked the same pages every time — 500 of the undated citations are
census.gov tables that will never state a date. It asks the newest pages first,
because a recent article's date is what decides whether it is news. The nightly loop
runs it in its first round, 150 pages a night (`overnight.sh --dates`); on a copy of
production 5 of the first 40 came back dated, among them articles from the previous
three weeks.

It only considers URLs where a date changes something. Two things read the column
— `upsert._published_at` for a URL backing a citation, and `crawl.published_dates`
for one still queued — and of 5,552 undated rows only **1,778** are either. The
other 3,774 are `no_project`, `fetch_error` and orphans, so the default scope cuts
the crawl by 68%; `--all` widens it.

The report counts those two apart — undated citations, and undated articles still
queued — because only the first is comparable from one night to the next. The queue
swings with whatever discovery found: the news watch's first look took the single
"undated at start" figure from 1,596 to 5,611 overnight on 2026-10-19, which read as
the database losing dates, while the undated citations went from 924 to 951.

Report-only until `--apply`. It deliberately does **not** go through `crawl.run`:
that path consults `_split_cached` first, so a backfill routed through it would
read the local text file, find no metadata in it, and conclude the publisher states
no date. `--limit` bounds the page fetching, not the run — capping the free pass the way
`backfill blocks` caps LLM calls throttled it to 25 of 5,552 rows. SEC's rung is not
capped either: it is a request a company and not a page, so it takes the whole backlog
at once, and what SEC did not answer for tonight is asked again tomorrow rather than
remembered against the page (`date_probe` is for pages that stated no date).

```bash
TRACKER_MERGE_BY_PUBLICATION_DATE=1 python scripts/measure_extraction.py
```

**The tiebreak is off by default, and stays off — that is a measurement, not
caution.** The backfill has run: 1,011 pages gave up a date, and citation coverage
went from **11.8% to 67.6%**. With the column filled, **65** values are settled by
crawl order against publication order. Flipping the flag fixes all 65 and gets
plenty of them wrong — of the 40 numeric ones it raises 18 figures and lowers 22:

| | keeps | would take |
|---|---|---|
| #10 `investment_usd` | $10B (2024-12-04) | **$50B** (2026-07-13) — the reference case, fixed |
| #1 `mw_planned` | 450 (2025-10) | **2,000** (2026-07) |
| #20 `mw_planned` | 100 (2016) | **545** (2026) |
| #78 `customer` | **Meta** (2022-04) | Facebook (2022-10) — the older name, restored |
| #389 `investment_usd` | **$86.5M** (2025-10) | $40B (2026-03) — a programme total for a site |
| #63 `mw_planned` | **120** (2026-03-16) | 6 (2026-03-17) — one day later |
| #164 `mw_planned` | **200** (2022) | 50 (2024) |

The failure a date cannot see is a later article about a different **scope**: one
building of a campus, one phase of a programme, is newer without being a
restatement of the whole. Publication order is the more *defensible* rule and it is
still the wrong lever on its own.

So the dates earn their crawl somewhere else — `tracker logic conflicts` shows
them to a model that reads the sentences rather than ranking them by date, which
is the distinction the sort cannot make. Run the line above to see the current
list before deciding; the flag changes the policy, so stored values move as each
row is next written.

**What counts as an inversion is a field the tiebreak decides.** `blocker` and
`notes` are not merged from claims at all — the obstacle is the most severe open
risk on the row — so a newer article's obstacle claim losing to an older one's
decides nothing, and `quality.recency_inversions` skips both, as `conflicts.disputes`
does. Counting them made 199 of the 259 inversions on the 2026-10-28 copy, and
`tracker clean`'s `no_inversions` failed 173 rows for them.

**And a field whose two figures genuinely disagree.** 260 MW kept over 262 MW is
crawl order choosing between two tellings of one figure, which `confidence.
values_conflict` — the 20% tolerance behind the row's own conflict notes and
`conflicts.disputes` — treats as agreement. Counting it failed a row that `logic
conflicts`, the condition's remedy, could never clear, because it finds no dispute
there: 23 of the 60 inversions left on the same copy.

The same fact fixes a second bug. The prompt's `ARTICLE_DATE` was always
`unknown`: `extract_one`'s `published_date` parameter existed, the prompt
interpolated it, and no caller ever passed it. RULE 5 resolves relative timing
against it, so with the date unknown every "next year" was correctly forced to
null. Nothing was fabricated — the cost was silent, in schedule fields never
extracted for want of a value already in the database.
