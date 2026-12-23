# `tracker logic` and its subcommands

> Find values that contradict each other, and settle the ones that can be.

Every other check in this project asks whether a value is *supported*. These ask
whether the supported values *agree*: a row can be perfectly cited and still be
impossible. A campus marked `operational` whose construction track has reached
nothing is either the wrong phase or a missing milestone, and both citations behind
it can be sound.

`logic check` never writes and runs anywhere. `logic conflicts` writes only with
`--apply`; `logic resolve` writes on every path except a non-interactive run with
no flags. Per `CLAUDE.md` §2, the writing forms run on the production host.

![The logic workflow: four layers of check ordered by cost, then the two commands that can settle something](logic.svg)

## `logic check` — four layers, and only the last two cost anything

| Layer | Flag | Cost | What it catches |
| --- | --- | --- | --- |
| Rules | always | free | deterministic contradictions computable from the row, its milestones and its obstacles |
| Collisions | `--collisions`, on | free | two sources claiming different values for one field |
| Judgement | `--read N` | one call per row | what no rule can phrase — a blocker describing a problem the milestones say is solved |
| Evidence audit | `--audit N` | one call per row | whether a value's own recorded sentence actually states it |

`--read` and `--audit` both default to 0, and `read_limit=None` means **none**, not
unlimited. That distinction is load-bearing: `None` meant unlimited once, and the
first `--audit`-only run silently started reading every row in the database.

### Rules are free and must stay that way

Paying an LLM to notice that `mw_built > mw_planned` is paying for arithmetic, and
a rule states its reasoning in a way anybody can check without reading code.
Twenty-four codes are in circulation and **only 8 carry an action** — the rest name
something only a person can settle, or a contradiction between a phase enum and a
campus that is two things at once.

Nine of those sixteen sit in `ACTIONS` as a deliberate empty tuple with a comment
saying why. The other seven are not in the table at all and reach the same answer
through `.get`'s default. The behaviour is identical; the record is not. An empty
entry is a decision somebody wrote down, a missing one is a rule added without
anybody asking the question — and one of the seven, `value_above_its_evidence`, is
worth asking about, because a claim does exist there and is too low.

**A date is overdue when the period it names is over, not when it starts.**
"The second half of 2026" is stored as 2026-07-01 and "2026" as 2026-01-01, so
`past_its_own_date` compared with the stored day called both late the morning they
began, and its one action clears the date. On 2026-10-13 the resolver cleared two
correct dates that way. The rule now reads `expected_online_precision` and waits for
the end of the month, quarter, half or year (`delays.period_end`); a date on the first
of a month with no recorded precision is read as the month, or on 1 January as the
year, because the wider reading only delays a warning and the narrower one deletes a
value. On the production copy that day it took 5 of 13 findings off the list.

**The tranche rules read the campus's tranches as the tree they form**
(2026-10-21). `blocks_may_double_count` (one label inside another's) and
`block_label_ambiguous` (a phase that names no facility) are still report-only — which
tranche is part of which is a judgement — but a pair the structure already relates
(`blocks.structure`: one tranche under several names, a stated parent that is itself
a tranche, a campus-wide tranche its parts fit inside, or a ruling) is answered and
not reported again, and a phase a ruling placed is not ambiguous. The judgement
itself is not made here: `tracker tranches review` puts each campus whose tranches
still do not add up to the model, after `logic resolve` in the nightly loop, and
`tracker tranches rule` is a person's hand. The drift check and the stored-against-
evidence rule read the same tree `reconcile` fills a campus from, so they expect
exactly what a recompute stores.

**A campus that is late is the same campus on the console and here.** The client
asked for a campus whose expected date has passed, with no news of it going live, to
be flagged on the console as a *suspected delay*. `past_its_own_date` was already
that question, asked only here, so it now comes from the one function the console,
the export and the API read (`delays.assess`) and the two cannot disagree about a
campus. Three things changed in what it asks:

* **News of going live counts wherever it is recorded.** Running capacity
  (`mw_built`), a running tranche, or an energisation dated on or after the expected
  date — not a forecast — each settle it. Before, only the phase did: on a
  production copy on 2026-10-20, five of the eleven findings had one of these, among
  them Novva's North Las Vegas campus with 100 of its 100 MW running.
* **It is asked whether or not a tranche is late too.** It used to give way to
  `block_past_its_own_date`, so a campus whose only dated tranche slipped, with
  nothing running and nothing still to come, was reported as a tranche and never as
  a campus — sixteen campuses on that copy, against eleven reported. The tranche
  finding still names which tranche. A tranche still to come still explains a passed
  campus date, which was the first phase's; a paused or cancelled one dated ahead
  does not, and nor does the utility's plant filed as a tranche.
* **Its sentence no longer counts days.** A finding the agent could not settle is
  held back on a hash of the question it was shown, and "412 days ago" made that a
  new question every midnight, re-asked at full price.

On that copy the campus findings went from 11 to 22, the same 22 the console flags.

`block_past_its_own_date` reads each tranche with the same rule
(`delays.tranche_state`) as the console's amber "was due": the period has to be
over, and a tranche that is running, has an energisation date, or was paused or
cancelled is not late. A tranche records no precision, so its date is read the way
an unrecorded project date is. It used to compare the stored day, so a tranche dated
"2026" was late on 2 January, and the page kept its own copy of the test that
disagreed with it both ways — the page flagged paused and cancelled tranches, this
flagged ones with an energisation date. On that copy the change took the tranche
findings from 116 to 93.

**A date restated more precisely is not a delay, and the whole plan cannot run on a
campus that has not opened** (2026-10-28). Microsoft SAT82 (#1533), whose own sources
put construction in 2026 and completion in June 2028, read on the console as both
fully running and delayed:

* **"Delayed"** came from the milestone writer, `upsert._record_slippage`. It recorded
  a sourceless `delayed` milestone whenever the stored date moved later, including
  "2028" becoming "June 2028" — a narrowing, worded "this may be a more precise
  restatement rather than a delay". Only the delay-risk reader skipped such a
  milestone, by matching that wording. The page, the table's delayed filter, Capex
  and the email showed a delay.

  The writer now reads the old date at its recorded precision and writes nothing
  unless the new date lies past the end of the period the old one promised. March
  becoming September of one year is still a slip. The year boundary never was the
  test; the end of the promised period is.

  `restatement_recorded_as_delay` finds the 16 left on the 10-28 copy
  (`delays.restates`), and its free answer removes them. The delay-risk reader asks
  the same function.
* **"Running"** came from a directory page's "IT Load 51.54 MW", taken as built
  capacity: `mw_built` takes the largest figure any source states.
  `built_without_running_evidence` (an error) reports a row with every planned
  megawatt recorded as running, while the campus is still due online or only
  announced or permitted, and with no running tranche and no energisation.

  On the 10-28 copy that was 6 rows, SAT82 among them. The model reads the source
  behind the figure and may rule it out; the finding is never answered for free.

  It deliberately ignores part of a plan running under a lagging phase. 14 of the 20
  rows with running capacity and no running phase, tranche or energisation were that:
  Microsoft Cheyenne, Goodyear, Red Oak — campuses that run and grow. Offering a model
  their running figure to strike would have removed correct data.

### Collisions report the policy's answer; they do not re-decide it

The winner is read back from `upsert.resolve_field` — the same function the write
path used — and printed with its reason. Assuming that reason is always "the better
source won" is the mistake this module was built on: re-deriving winners that way
reported 73 of 221 live rows as having drifted from their sources, and none of them
had. A tool that invents 73 faults is worse than one that finds none.

**Five fields do not use credibility**, by declared policy:

* `mw_built` takes the **largest** figure — energised megawatts only go up, and a
  better source describing an earlier state should not walk it back.
* `first_announced` takes the **earliest**, because that is what "first" means.
* `phase` takes the **furthest along**, unless a source says it stopped and nothing
  newer shows it moving again. Only a newer, quoted, first-hand report of a stage past
  "announced", whose own sentence does not itself report a stop, restarts a stopped
  campus (since 2026-10-31). Before that, a February "on hold" outranked #2051 Joliet's
  March and May approvals.
* `name`, `company` and the location fields are **never overwritten** once set:
  churn in an identity field is worse than staleness.

And the facts a reader sums never keep a value **no live claim states**
(`upsert.CLAIM_OWNED_FIELDS`). With every claim ruled out, or none left after a
re-extraction, the field resolves empty — the tranche and party reconciles may
refill it from their own citations — and the clearing is recorded as a rule's
decision. The merge used to hand back whatever the row held, which is how $487B of
investment came to stand on rows where nothing claimed it.

### What the paid layers may never do

A model is not allowed to pick a collision winner. Which of two cited numbers is
right is a question about sources, and sources carry weights and dates precisely so
that nobody has to guess. Every judgement finding must name two fields and quote
its evidence or it is dropped, and nothing it says is written to the database.

Audit verdicts are a closed set: `unsupported`, `misattributed`, `hedged`. Rows are
read **costliest first** — the audit exists to protect the sums, so the dollars at
stake pick the reading order rather than the row id — and rows with no quoted
values are skipped outright, because a call that could only come back empty is not
worth paying for.

A truncated reply is said out loud rather than left in a table row: that call was
paid for and returned nothing, which is **not** the same as finding no
contradictions.

## `logic conflicts` — proposes

One to two reasoning calls per contested field. This is the one path where a model
compares two contradicting sentences.

**Why it exists.** Every other value in this database was extracted from one
article in isolation, and disagreements between articles are then settled by a sort:
quote-backed first, then source weight, then date. That is the right default and it
cannot tell a superseded figure from a rival one. Hyperion (#10) held Meta's 2024
$10B over its 2026 $50B because both come from the same publisher at the same
weight, and crawl order decided it.

Since 2026-10-22 one exception sits before weight (`upsert.stale_claims`): a claim
published — or dated by its own `as_of` — more than a year before a rival of the same
standing no longer wins for being heavier. Reading a builder's whole newsroom had made
its 2016 press releases beat 2026 trade press on capacity, tenant and date. Within a
year, and whenever either date is unknown, the order is unchanged, so the cases this
section exists for still reach it.

**What counts as a dispute** — five filters, each removing a case a model cannot
help with:

* quote-backed claims only; an unconfirmed claim already loses by rule;
* a directory, wiki or digest beside a first-hand report loses by rule too, and so
  does one building's figure beside the whole site's, so neither contest reaches a
  model;
* genuinely different values, by `confidence.values_conflict` — the same tolerance
  the row's own conflict disclosures use;
* tracked fields only; `notes` is assembled and `blocker` is derived from risk rows;
* **never an identity field.** "Hyperion" against "Richland Parish Data Center" is
  two names for one campus, and ruling against a claim would not even move the
  value. Measured: 174 of 666 contested fields were `name` or `company`.
- **Not a field that holds what a verified answer says.** There is nothing to ask, and a
  decision against it would be refused and asked again every night. When a later report has
  pushed the answer off the row there is, and the field is put to the model like any other;
  so is one whose answer is over a year old.

44 claims on one investment figure group down to 5 distinct values, which is what
the model sees — each with its stored quote, publisher and date. **It cannot type a
value:** the options are figures publishers actually printed, so a fabricated
sentence has nowhere to enter by this path.

Then one **adversarial** call tries to knock the answer down. Two calls a field,
hard: the flowchart this came from has a "go round again" arrow with no limit on
it, and an unbounded argument is unbounded spend. An error in the second call lets
the answer stand rather than refusing it — the pick already cleared the confidence
floor on evidence a person can read, and discarding it because a request timed out
would make the outcome depend on the network.

**Refusing is a first-class answer.** Two credible publishers stating two figures
with nothing to separate them is not a coin toss. A refusal writes nothing, and the
disagreement stays disclosed in the row's notes with both citations intact.

### What `--apply` writes is not the field

It marks the losing claims `superseded` on their own source rows and re-derives the
project. The field is never assigned, and that keeps the one guarantee this database
rests on: **every value equals what its citations imply.** An assignment would make
the row a thing somebody typed, and the next `backfill derive` would put it back.

`source.fields` is deliberately left alone — that column means "a verbatim quote
supports this", and a superseded value still has one. The article really did say
$10 billion, and it was right in 2024. It simply stops deciding the merge.

`superseded` and `misread` are separate reasons for the same mechanism, and the
difference matters to a reader: `superseded` says the figure was right when written
and has since been restated, a fact about the world; `misread` says the sentence was
always about something else, a fact about the sentence. The first could stop
applying; the second cannot.

Either is a ruling about the **value** the citation claimed when it was made. A re-read
of the same article carries the ruling only while it claims the same value
(`upsert._carried_reasons`); one that now claims something else is a new reading and
is judged afresh. Until 2026-11-11 the ruling followed the field, and that is how
seven verified answers came to hold their right value on a ruled-out citation:
ruled out while it said "construction" or "cancelled", re-read as "permitting" or
"denied", and still ruled out. `tracker answers apply` lifts a ruling standing on a
claim a verified answer proves right (`conflicts.lift_ruling`); lifting those seven
alone moved no answer, because each row's wrong value was also stated by citations
that arrived after the answer key's correction.

Run `tracker backfill dates` first — the tiebreak and the model both reason from
publication dates. A run of more than 20 fields asks for `--yes`, and writes are
committed per field so a run that dies partway keeps what it settled.

## `logic resolve` — settles what it can, then asks

Three stages before anything is put to a model:

1. **Drift repair, free.** A row whose stored value its own sources no longer
   support. This is the *only* contradiction in the whole report a machine may
   settle, and it is worth being precise about why: it is not a judgement about
   which claim is true — that was decided by the declared per-field policy — but the
   narrower observation that the row no longer matches the answer that policy gives,
   which happens after a hand edit or when a source is attached by a path that did
   not recompute. Re-running the policy is arithmetic.

   "The answer that policy gives" includes what happens after the merge. For
   `phase`, a milestone the campus has reached raises it first — an approved permit
   to permitting, a groundbreaking to construction (`blocks.phase_after_milestones`,
   since 2026-10-22) — and then a *named* building further along raises it
   (`blocks.phase_after_blocks`); both through `blocks.settled_phase`, which the
   write path and this check share. So a row whose claims say `construction` and whose
   serving TX-1 hall says `operational` has not drifted. Compared against the claims
   alone, 48 such rows were reported and "repaired" every night, and every
   recompute raised them straight back. An unnamed tranche ("Phase 1") no longer
   lifts a campus: no block status carries a quote, and on Switch's The Rock two
   unnamed "serving" phases — a neighbour's finished building, from a city page
   listing several operators — made it read `operational` over four quotes saying
   `announced`. The check and the recompute call the same function, so they cannot
   disagree about it.

   Nor does a planned or half-built tranche lift the campus once its own citation's
   stage claim has been ruled a misread on the row (a running one still does), and a
   campus the claims call cancelled, paused or denied is lifted only by a running
   (`serving`) building or by a tranche reported after the latest report of the stop
   (`blocks.lifting_blocks`, since 2026-10-30; the latest report since 10-31 — against
   the first, a roundup published between two reports of Sulphur Springs' halt lifted
   it back to construction). Digital Gateway read "under
   construction" over seven articles saying QTS had cancelled it, because a 2018
   article about QTS's separate Manassas campus — its stage already ruled a misread —
   still carried an "under construction" powered shell. Replayed on the 10-30 copy,
   11 campuses change stage: 4 to cancelled, 4 to paused, 3 down a step. A stage
   ruled *superseded* rather than misread still lets its article's tranches lift: the
   article was right in its day, and counting it lowered five running campuses.

   The same holds for capacity. Since 2026-11-17 a figure no sentence states never
   sets a campus's value at all (`upsert.unsupported`), which retired the rule that
   held out an unquoted figure a thousand times a quoted one as kilowatts read as
   megawatts — Englewood's "6,750 MW running" from a digest that wrote kilowatts as
   megawatts was unquoted, and is now simply not a candidate. One rule is applied
   after the policy (2026-10-21): running capacity never exceeds planned — whichever
   of the two is less well supported (only a directory's) gives way, a plan to the
   smallest stated figure covering what runs, a running figure to one the plan
   covers. That settles by rule what `built_exceeds_planned` used to put to the
   agent each night. The check applies it before it compares, or every row it moved
   would read as drifted and be "repaired" back across it each night. Since
   2026-11-23 it also holds when no source states a plan and the tranches fill one
   in: their sum is usually the buildings still to come, so it is raised to what
   runs (Eagle Mountain's 80 MW of new buildings beside 133 MW running).
2. **Answered by comparison, free.** Held to `audit.free_answer`'s bar: a read of
   data already stored, never a judgement between two sourced figures. Three codes
   clear it, and between them they were **448 of 536** resolvable findings — which
   is most of what makes a whole-database pass affordable.

   A fourth since 2026-10-20, `delay_on_an_operating_campus`: a `delayed` milestone
   no source wrote — `upsert._record_slippage` derives one when the stored forecast
   moves later — on a row the phase says is running. It overrules nobody, because
   no report stands behind it, and on 10-19 there were 54 of them, Google's Council
   Bluffs "delayed +1827 days" by a shuttle company's blog. The writer no longer
   derives a delay on an operating campus, or from a report older than the one it
   replaces; this clears the ones from before it learned.

   A fifth since 2026-10-28, `restatement_recorded_as_delay`: a derived `delayed`
   milestone whose new date lies inside the period the old one promised ("2028" to
   "June 2028"). A date comparison on a milestone no report stands behind; 16 on the
   10-28 copy.

   A past free answer never settles its code (`logic.FREE_CODES`). The condition it
   repairs comes back on its own — a new article adds another obstacle, a re-crawl
   restores a milestone dated next year — and an old `closed 3 obstacle(s)` line
   used to hide the new one from the very path that answers it for nothing. And an
   obstacle counts as sitting "on a finished track" only if it was reported before
   the track finished (`_reported_after_finish`, dating an implied milestone by the
   one that implies it). One reported afterwards is about what the milestone does
   not answer: Colossus is energised since 2024 and carries a 2026 lawsuit over the
   turbines behind that power. On a production copy that took the finding from 36
   to 6, and the free pass then closed 9 obstacles rather than the 86 the
   unrefined rule would have.
3. **What is left** goes to the agent (default), the older fixed menu (`--llm`), or
   to a person at the keyboard. `--auto` stops after stage 2, for scripts and for
   the console, which has no keyboard.

Findings already answered on their row are dropped unless `--again`. `audit resolve`
had skipped settled findings since it was written; `logic resolve` did not, so it
re-offered all 1,272 every run — including 384 of one code — and a person or a model
had to decline the same question every time. That is also what makes "open findings"
a number that can fall.

Findings something can be *done* about sort first. The list was ordered by project
id, so `--limit 30` handed over thirty questions whose only answers were "verify"
and "skip", while the ones with a real edit behind them sat at position 190.

**Then the ones about values likeliest to be wrong.** Within each group the order is
the suspicion score's (`tracker suspect`): the round is capped — 60 findings a night
— and reads in this order, so the cap falls on the least suspect findings rather than
wherever the project ids happen to fall. Across the nights to 2026-11-11 the round
read about 590 findings and changed a value in roughly 45%; the score is how the
next 60 are chosen from the many more that are open. Nothing is skipped: a finding
whose field the score does not rank sorts as 0 (`cli/logic._suspicion_of`).

### Why an agent, not the menu

The menu could only answer with a key from `ACTIONS[code]`, and 16 of the 22 codes
have none — a property of the menu, not of the finding. It returned "nothing to
choose between" **before calling the model** for 432 of 526 findings, 334 of them
about tranches. The model was never the cautious party.

An agent rules **claims** out of the merge instead. That is why its rulings last: a
project scalar is a cache of the claim set, so a field-assigning action is transient
— clear `mw_built` on #14, commit, derive, and 230.0 comes back. `no_inversions` sat
at exactly 30 failures across a run that "resolved" `built_exceeds_planned` 18 times.

The menu's own four editing actions were exactly that kind until they were rebuilt:
each assigned a column, the next recompute undid it, and the decision note stayed.
Twenty rows ended up saying they had been repaired while holding the value the note
said was gone — #72 among them, 6,750 MW built on an 11 MW campus, a quarter of every
built megawatt in the database. They now rule out the citations that state the value
and let the policy re-derive the field, which is the repair the agent makes; "raise
planned to built" became "rule out the planned figures below what is built", because
a planned figure no source states is not one this database can hold.

`RULEABLE_FIELDS` excludes the identity fields for the same reason `conflicts` does:
superseding a claim about them changes nothing and would only look like it had.

**What one finding may spend.** Every article read is re-sent on each later turn, so
reading is what makes a run dear: one finding read seventeen articles and three
searches for ~360,000 tokens. The loop every agent shares (`agent.run`) now gives
each tool a ration per question — eight `read_article`s, four `search_web`s — past
which the tool answers that it is used up; tells the model, with two turns left, to
answer with `leave_alone` if it cannot decide; retries a turn cut off mid-reasoning
with reasoning off rather than at a bigger budget; and sends a tool-calling turn's
reasoning back with it, which DeepSeek's thinking mode requires — without it the next
turn was refused with HTTP 400 and the answer already paid for was lost. Its searches are answered from a
week-long cache (`search.CachedProvider`) when the same query was asked before.

### What a ruling cannot reach, and why that was expensive

"Available on every code" was this page's claim for the agent, and it was wrong in a
way that cost real money. Superseding a claim moves a **project scalar**. It cannot
delete a milestone, close an obstacle, relabel a tranche or edit a quote.

The six tranche rules each declare a project-level field — `mw_built`, `mw_planned`,
`expected_online` — so each one *looks* answerable, and roughly 250 of them sit in
the backlog. Every one was being handed to a model that read whole articles at
~45,000-260,000 tokens and then said the only thing available to it. A seventh code,
`value_without_evidence`, fires precisely *because* no citation claims the field, so
`apply_rule_out` refuses it by construction — after the reading is paid for.

`triage.can_rule_on` now withholds those before a model is called, and the count is
printed by code. It removes spend and no outcome: every finding it holds back could
only ever have ended in `leave_alone`. The list is hand-written, because nothing in a
finding betrays that its subject is a tranche, so **a new rule about tranches means a
new entry in `UNANSWERABLE_BY_RULING`**; a test pins each member against the rule
that raises it.

The honest ceiling is unchanged: the repair those findings need is an edit to a
`capacity_block` row, and no such command exists.

**Two more things the agent is spared, both measured on one night that spent ~2.75M
tokens on ten findings and fixed none.** Seven came back unusable because the
citations the model named were already filed `misread`, and ruling a claim out twice
changes nothing. It could not have known: `list_sources` showed each citation's link
and excerpt but not what it claimed or that the claim was already out. It now shows
both (`claims: mw_planned 300 (ruled out: misread) · …`, `agent._claims_line`), and
the system prompt says a claim marked ruled out cannot be named again. And a finding
whose fields have no live claim left at all is withheld before the call
(`triage.has_live_claim`), since its only possible answer is known in advance.

**A ruling that changed nothing is remembered like a decline** (2026-10-22). Striking
a citation while another states the same value — `construction -> construction` —
leaves the finding open, which is right; but on unchanged evidence the next round
asked the same question and got the same answer. QTS Richmond 5 was ruled six times on
one night, "mw_planned 1434 -> 1434 (nothing left to rule against)", because its figure
came from tranches no citation ruling reaches. Both `logic resolve` and `audit
resolve` now record such a ruling in `model_decline` against the evidence it was shown
(`audit.held_back_as`): held for the rest of the night like any look, and after
that only while the evidence is the same — a ruling that did strike a claim changed it.

### A ruling has to be readable back as an answer

Decisions are recorded as prose in the row's notes and parsed back by
`audit.settled_codes`, which asks whether the edit still holds before it treats a
code as answered. It recognises the word `empty`; `apply_rule_out` interpolated the
raw value and wrote `-> None`, which the reader takes for a value that was reverted.

So an agent ruling that emptied a field — the headline case this design exists for —
was never recognised as an answer. It was re-offered, and re-paid for, on every later
run, while declines (which write no arrow at all) were recorded correctly. That
asymmetry is what made a parser bug look like a cautious model, and it is why the
open-findings count could not fall through this path. Both sides now use
`audit.fmt_value`, and a test walks the whole round trip.

The same fix closed a second hole: `conflicts.supersede` is idempotent, so re-ruling
an already-ruled claim marked nothing while still reporting a repair. It is now
refused — but only against its own reason, so relabelling a `superseded` claim as a
`misread` still counts as the real change it is.

### A ruling has to reach the value the row holds

On #72 the agent wrote "nothing on the page supports a 6750 MW built figure, so that
value must be removed" — and named the citation stating **18 MW**. The right figure
was ruled out, the wrong one stayed, and the sentence recorded `6750 -> 6750`. The
settled-finding reader saw an edit that still held and treated the code as answered,
so the finding was never offered again. Twenty-eight recorded rulings on the snapshot
changed nothing at all.

So `apply_rule_out` now refuses, before writing anything, a ruling none of whose
citations states the value the row holds: ruling out some other figure cannot settle
a contradiction about this one. The agent's instructions say so in one line. And
`settled_codes` no longer counts a recorded `X -> X` as an answer, which re-opens the
ones written before the rail existed.

**A ruling can still leave the value where it was.** The citation it strikes states
the value, but another one does too, and the re-derivation picks that one: on
2026-10-19 #143's `mw_built 750 -> 750` and `phase construction -> construction` on
#1449 and #1722. A claim did leave the merge, so the ruling is not refused, and the
finding stays open for the next run. But each was counted as a ruling — three of the
night's nine — so the run said it had fixed rows a reader would find unchanged. They
are now counted apart: `logic resolve` reports them as "struck a citation and left
the value as it was", `audit resolve` leaves them out of what it settled, and
`tracker changes` marks such a decision "(value unchanged)". All three ask one
question, `audit.left_as_it_was`, which reads the sentence the way `settled_codes`
does.

### `--suspects N`: values no rule can see

Every finding above comes from a rule, and a rule only sees a value that disagrees
with something. The answer key found 41% of the values it judged wrong while carrying
a real sentence and no contradiction: a county total stored as one campus's
investment, a power plant's output as the data center's load. `--suspects N` puts a
different question to the same agent. Instead of the night's findings it offers the
N values the suspicion score (`tracker suspect`, `tracker/suspect.py`) ranks likeliest
wrong, as findings coded `suspect_<field>`, eight in ten from the top of the ranking
and the rest drawn at random from below it, so the record does not only confirm the
ranking. The agent re-reads the sources and keeps the value or rules out the claims
behind it, exactly as for a finding, and the decline memory holds a value it could
not settle until its citations change.

**Every slot buys a question not already answered** (2026-11-11). Over the first ten
nights the round re-read about 240 values and changed 23, and 30 rows took 172 of the
reads — Madison County seven times — because the question was remembered by its
wording, and its wording carries the night's rank and probability. A suspect is now
remembered by the value and the citations that claim it (`declines.value_evidence`):
a value left alone, ruled unusable or struck without moving is not offered again until
a citation claiming that field changes, or a month passes. The selection
(`suspect.suspects`) walks past those, past a value the row's notes record as
answered, a field with no live claim and a field now empty, and takes the next one, so
all 25 slots go to fresh questions; the random fifth is drawn the same way from the
shuffled rest.

**The agent is told where the value comes from.** 28 of those re-reads ended "cannot
identify the citation that carries the figure": the citation list was cut off at
8,000 characters, and one row's ran to 16,762. Each suspect now names the citations
whose live claim is the held value, and `list_sources` takes a `field` — only the
citations claiming it, each with its sentence, its standing and whether it states the
value the row holds — and comes in pages that end on a whole citation and give the
next `offset`, so nothing is cut silently (`agent._list_sources`, `PAGE_CHARS`).

**A call the provider fails is asked once more.** 17 re-reads were lost to "overloaded"
(HTTP 429). A finding whose run never reached an answer goes to the back of the round
and is asked again after the rest, a minute later (`judged.run(retry_errors=True)`,
`judged.RETRY_WAIT`); only a second failure is reported and held for the night.

The rest were mostly the agent's own hesitation: of about 50 rulings refused for
confidence below 0.75, 21 sat at 0.70-0.72. Eleven more ruled at 0.10-0.30, which reads
as the model scoring how right the row is rather than how wrong the claims are; the
`rule_out_claims` schema now says which it means. The bar itself is unchanged.

The nightly loop scores every stored MW, investment and online date before round 1
(free), runs `logic resolve --suspects 25` in round 1 — and on a fixed night the next 25
in round 2 (on 2026-11-13 the first 25 changed 8 values for ¥0.87) — and at the end of
the night
files what the passes decided about the ranked values — changed, kept, or left alone
with a reason — beside the signals each value had when it was ranked
(`data/runs/suspect-outcomes.jsonl`), then refits the score on the answer key. The
filed outcomes test the ranking and, once there are 50, calibrate the probability the
agent is shown; they do not train it, because adding them lowered the score on both the
key and the passes' own verdicts (`docs/data-quality.md`, "The suspicion score").
Stages and first-announced dates are not ranked: the score finds their errors no
better than chance.

### `--survival N` and `--values`: did what the searches found hold?

The nightly search passes record which rows their finds came from
(`fill-outcomes.jsonl`; [enrich](enrich.md#what-a-search-pass-records-about-each-row)),
but nothing re-reads a found value that no rule flags, so without a check every find
would count as right for good. `--survival N` puts N of the previous night's finds to
the same agent, drawn at random and split evenly between the test groups, as findings
coded `survival_<field>` that ask what a suspect is asked: what the figure is of, with
the citations that state it. Each verdict goes to `survival.jsonl`, beside the outcome
log:

* **held** — the agent kept the value, or struck one citation while another still
  states it;
* **ruled out** — the value moved under its ruling. A find whose value had already gone
  before the re-read — emptied, or changed to another value — is filed as ruled out
  without asking, which costs nothing; one on a row merged away since is not judged.

A run that ends without an answer, or a ruling the rails refuse, files nothing. Only
planned and built megawatts and the two dates are drawn: a city is never overwritten
once set, so no ruling could take a wrong one back. Each group's share is drawn on its
own and seeded by the night, so a night run again draws the same values, and a find
already judged is never drawn again. `--values ID:FIELD,…` re-reads named values the
same way and files nothing.

**This is the loop judging itself.** The agent re-reading a find is the same kind of
model that found it, so "held" means a second look agreed with the first, not that a
person confirmed it. The verdicts teach the ranking of the search passes which kinds of
row yield values that last ([enrich](enrich.md)); they never promote a model, a prompt
or a rule.

The nightly loop runs `logic resolve --survival 20` once, in round 1 right after the
suspects and ahead of the night's searches, about ¥0.7 a night (`--survival N` on
`overnight.sh`; 0 turns it off).

### Two things a model may never do

* It cannot mark a row **verified**. That means "an operator says this is right",
  and it feeds the confidence score.
* Its edits are recorded as `agent` or `model resolved`, never `operator resolved`,
  so a reader six months later can tell that nobody looked.

**The agent pass runs through the shared runner** (`tracker.judged.run`, the same loop
every paid pass uses). Each finding is committed as it lands, so a run stopped after
row 40 keeps the first 39, and a database error while *applying* a ruling rolls back
that finding rather than ending the batch — an `IntegrityError` on `phase` once killed
the logic phase of three overnight rounds out of five after a single bad finding.
Before each finding starts it asks whether the night's money is spent
(`spend.ceiling_reached`, `TRACKER_SPEND_CEILING_CNY`); once it is, it starts nothing
more, keeps what is done and prints `spend ceiling reached`.

**The runs overlap.** With `TRACKER_LLM_CONCURRENCY` workers (1 for a local model),
each worker takes the next finding the moment it is free, never one about a row a
finding still out is about (`judged.startable`); findings are prepared in order as they
start, and the answers are applied and committed one by one in the order they started.
So every finding's question is built after every earlier finding about its row was
applied, as in a serial run. It used to go in waves of six, each waiting for its
slowest answer before the next was prepared, which on three nights' ledgers took 1.5
to 2.3 times as long. The agent's
evidence tools read the database while it works and only ever read, so with more
than one worker each run reads through a session of its own (`triage.investigate`);
the writes stay on the main thread (`triage.conclude`).

**What is kept where — a decision in the row, an inability to decide in
`model_decline`.** A ruling is written into the row's notes (`record_decision`), where
`settled_codes` reads it as answered while the edit holds. Everything undecided is
recorded in `model_decline` with a hash of the finding and the row's citations, and
held back until one of them changes or the cooldown lapses — but never asked twice in
one night (`declines.TONIGHT_HOURS`), however the citations moved in between;
`--again` asks anyway:

* `left alone` — the agent's own "the evidence I read does not settle this". Until
  2026-10-29 this was written into the row's notes, which `settled_codes` reads as
  answered, so a finding the agent could not settle stayed hidden for good — even after
  the article that settles it arrived. That is the inability to decide that a pair
  left alone has always been held as, and it is held the same way now. Notes written
  before stay as they are.
* `ran out of steps` — the run stopped or exhausted its turns without answering; it
  too used to be written into the notes as `left alone`.
* `unusable` — a ruling the rails refused. On the first overnight run it was 8 and
  then 12 of each round's 40 findings, re-paid every round at the full agent price.
* `ruling changed nothing` — see above.
* `error` (`declines.ERROR`) — the run never reached an answer: asked once more at the
  end of the round, then held for the night only, and asked again the next. It used to
  be asked again in the very next round.

The drift repairs and the free answers are committed before the first model call.
They used to share the agent loop's transaction, so the first refused or failed
ruling rolled them back — after both had been printed as done.

## Why there is no button that fixes everything

Whether 100 MW built against 32 MW planned means the plan was revised or that the
two figures describe different phases of one campus is not in the row, and a tool
that picked one would be inventing a fact. Measured on the live database: **0 of 149
findings were mechanically resolvable.** An unconfirmed investment figure already
stays out of the capex sums, so the repair path exists before the audit runs.

## `logic rule-out` — a person takes one claim back

```bash
tracker logic rule-out 263 investment_usd --citation <url-or-source-id> \
    --why "a statewide total, not this campus's"      # --dry-run to see it first
```

When a person reading `tracker changes` or a row's card finds a value wrong, this is
the repair, without the keyboard menu `resolve` needs. It is the ruling the agent
makes, made by hand: the citation's claim about the field is marked decided-against
(`misread` by default — the sentence was about a building, a programme, the land;
`superseded` for a figure right once and since restated), the field is re-derived from
what still stands, and the decision is recorded as the operator's, with `--why`. It
never types a value in: a surviving claim decides the field, or it stays empty. Named
citations that make no claim about the field are refused, and an unknown one is
answered with the list of citations that do.

`phase` works like any other field. Until 2026-10-21 it could not be ruled out at all:
the field was emptied before the re-derive, `phase` is NOT NULL, and the write failed.
Now only a column that may be empty is emptied first.

```bash
tracker logic rule-out 29 blocks --citation 3755 --citation 3760 --reason misread \
    --why "the 216 MW is the 2025 land purchase, now its own row"
```

`blocks` takes a citation's **tranches** off the row instead of one field's claim —
for an article about another site that named its buildings, such as NTT's 2025 land
purchase for a second Hillsboro campus, read onto the existing one as two planned
216 MW tranches. The ruling is kept on the citation (`blocks.RULED_OUT` in
`unconfirmed_reasons`), the tranches are rebuilt without it, and a re-read of the same
article does not bring them back.

## `logic expire` — how long a decision holds

```bash
tracker logic expire              # what would reopen, with the sentences
tracker logic expire --apply      # the night runs this in its free step, before derive
```

A ruling used to hold forever, and so did the answer key: its corrections were cited
with no date, so the rule that stops a source a year older than its rivals winning on
weight (`STALE_AFTER`) never reached them, and they outranked every later news article
for good. A decision is about the world on the day it was made, so each one now
carries that day and who made it (`source.rulings`, beside the reason), and a later
report can reopen it.

**What reopens one is a report that the figure changed** — a live, first-hand claim for
the whole campus, dated after the decision, whose sentence says the figure moved:
"increasing its investment from $12 billion to $18 billion", "raised the investment to
more than $50 billion", "delayed to 2028", or for a stage, a later stage, or a stop that
two publishers report. Then:

- **an answer reopens.** It stops being scored, applied or used for training
  (`answer_key.reopened_on`), its own citation is set aside as `superseded` — true when
  verified, restated since — and the merge decides between what is left.
  `answers load --replace` records it again, which is the re-check;
  `answers show` lists it as reopened. An answer that nobody had published a figure
  reopens on the first claim that states one of this campus by name, if the row did not
  know that figure already and nobody has ruled it a misreading (`_first_published`).
- **a reopening closes again** when the claim behind it falls (`close_reopenings`): it was a
  misreading, its page no longer says it or has left the row, or its site turned out to be a
  directory. Three of the nine answers standing reopened on 2026-12-23. One restated since
  did argue with the answer, so then it closes only if what stands now is the answer: $12
  billion does not come back because $18 billion became $25 billion.
- **a `superseded` ruling lifts** when the report goes back to its figure: "restated
  since" is no longer true of it.
- **a `misread` never lifts.** It is a fact about a sentence; it ends only when a
  re-read of that sentence claims something else (`_carried_reasons`).

**A judge cannot rule out a verified value** (`conflicts.JUDGES`). The model that settles
disputes, the agent and the automatic rules read a sentence and decide; a verified answer
was researched and checked against its page. When one of them would rule out a claim the
answer calls right, the claim stands and `rulings` keeps the attempt (`overruled`). From
11-14 to 12-23 the model had struck 66 right claims on 9 verified answers. (Seven of them
were right to go: Monarch had been paused since, which is why two reports of a stop now
reopen a stage.) A person still can, and so can a change report, which reopens the answer
first. After a year the answer no longer keeps anyone out.

**A repeat inherits a misreading** (`carry_misreads`). A ruling binds one sentence, so
a new article printing the same figure used to put it straight back: on 2026-11-28
Amazon's Louisa County campus took "$11 billion" — two campuses' figure — from one more
article after twelve citations of it had been ruled out. Now a live claim of a planned
MW or investment figure already ruled `misread` on another citation of the row is ruled
`misread` too, when its page was read after the ruling, its sentence reports no
change to the figure, and no verified answer calls the figure right. The figure must be
the same number; one within 5% counts only when its own sentence rounds it ("roughly 700
megawatts" for 672). And an agent's ruling on a directory's line, or on one no sentence
backs, reaches other listings and never a report with its own sentence (`_reaches`):
until 2026-12-24 it did, and struck city filings' "$3 billion" because a directory had
said the same. Repeats struck that way are let back in (`unreached_repeats`). Not a `superseded`
figure (a campus can go back to an earlier plan: such repeats were right seven times in
nine on the answer key) and not a date (compared by year, too loose). On the
2026-11-30 database it ruled out 33 repeats on 14 campuses and moved 10 values; the
answer key went from 193 to 201 right and lost none, and `logic check` found the same
603 findings.

"Read after the ruling" goes by the page's last read, not its first (`last_reads`). A page
already on the row, read again by a newer prompt, writes a new claim and keeps its old
fetch date, so until 2026-12-23 every re-read could put a misread figure back and this rule
looked past it. A ruling with no date reaches every repeat: nothing says the page came
first. Of the 30 claims this adds that the answer key can judge, it calls all wrong. On the
2026-12-23 database it rules out 40 repeats on 24 campuses and lets 7 back in; the answer
key goes from 166 to 176 right and loses none.

**The answers that still stand are put back, every night** (`answer_apply.hold`, the last
step). A correction wears off: applied on 11-01 and 11-13, the key read 204 of 220 right
on 11-13 and 166 on 12-23. Now each night

- a judge's ruling on a claim the answer calls right is lifted. A person's never is, and a
  field where a person struck what the answer says is left alone altogether;
- claims the answer refutes are ruled out **if they were there to be weighed when it was
  recorded**: their page was published by then, or first read by then when it carries no
  date, or is the answer's own, or it only prints one of those megawatt or dollar figures
  again. Only claims the merge would use: one nobody quoted keeps the reason it was left out
  for, and a stage the answer is already past is no rival;
- the answer's own sentence is cited again if no claim the merge would use says the same, in
  place of that one field on a page the row already cites.

A figure, date or stage nobody had given then is not touched, which was the objection to
running `answers apply` nightly since 11-13. Two real changes would still be missed: a page
updated under its old date, and a campus that grows to exactly the figure an old article had
wrong. After a year an answer is one more claim among the others.

On the 2026-12-23 copy the whole of `logic expire` takes the key from 166 of 220 right to 201
of 218 and loses none; a second run changes nothing. **It does not stop answers from slipping
off as news arrives.** Replaying what arrived from 12-01 to 12-23, with no judge at work, 219
of 224 held at the start and 194 of 214 at the end, against 162 of 220 without the step. A
later report with another figure stands beside the answer, and the dispute is put to the
model.

Every answer's claim is also dated with the day the answer was recorded (`as_of`), so
it grows stale like any other source.

**What does not reopen one, measured on 2026-11-13.** Not a timer and not a repeat. Of
4,932 standing rulings, 627 had their figure printed again after the ruling; the forty
read by hand were echoes — Hyperion's 2024 "$10 billion" in a November 2026 article,
"announced plans in spring 2024 to build a $3.3 billion data center", a neighbouring
building, a stale directory. Lapsing on either would have put them back. A possibility
("could grow to 10 GW") is a ceiling, and a change the clause dates before its own
article ("In September 2025, Microsoft revealed…") is a retelling. Real changes mostly
won already: of 111 sentences reporting one, 73 became the stored value and 26 were
overtaken by a later report; the 8 that rulings held back were right to be (a state or
regional total). On that day's database the first run dated 91 answer claims, moved no
value, and reopened one answer (Project Camellia's stage: the key's "permitting" of
10-31 against "a construction site already under way" on 11-12).

A ruling made before 2026-11-14 has no date and counts as made that day
(`DATED_FROM`), the latest it can have been made. First-announced dates never reopen.

## When the loop director runs it

On a directed night ([The loop director](../loop-director.md)) the director sizes the
logic step, never below 60 findings a night, with the suspect re-read at 25 (floors
since 2026-11-07: the first directed night ran six findings and no suspects) and the
survival re-read at 20, and may
narrow it: one kind of finding (`--code`) and the rows to work
(`--project N`, repeatable — findings on any other row are not offered). The agent
always runs at today's effort or above, because its rulings change published values.
Its task may end with the director's note on where to look, up to 300 characters; the
confidence floor (`--min-confidence`) and the verbatim-quote check are code the note
cannot reach.

## Source map

Touching any of these means the poster is in scope. Re-render with
`python scripts/render_workflow_diagrams.py logic`.

| Concern | Where |
| --- | --- |
| The four layers, and the spend dials | `tracker/logic.py` — `review`, `MAX_TOKENS` |
| Rules | `tracker/logic.py` — `check_rules`, `_check_stored_against_evidence`, `_nested_blocks`, `dedupe`, `ERROR`, `WARNING`; `tracker/blocks.py` — `structure`, `rollup` |
| Suspected delays, and tranches past their date | `tracker/delays.py` — `assess`, `suspected_delay`, `suspected`, `tranche_state`, `period_end`, `read_as` |
| Collisions and the per-field policy | `tracker/logic.py` — `check_collisions`, `why_decided`, `decision`; `tracker/upsert.py` — `FIELD_POLICY`, `Policy`, `resolve_field`, `claims_by_field` (the order), `stale_claims`, `STALE_AFTER`, `_moving_again` |
| Judgement and the evidence audit | `tracker/logic.py` — `examine`, `audit_evidence`, `parse_contradictions`, `parse_evidence_findings`, `AUDIT_VERDICTS`, `auditable_fields` |
| Actions, and which codes have none | `tracker/logic.py` — `ACTIONS`, `_stating`, `resolvable`, `free_answer`, `FREE_CODES`, `_resolve_finished_obstacles`, `_reported_after_finish`, `_drop_derived_delays`, `_drop_restated_delays`, `_clear_built`, `record_decision`; `tracker/audit.py` — `_rule_against`; `tracker/upsert.py` — `_record_slippage`, `_later_date_is_newer_news`; `tracker/delays.py` — `restates`, `period_end` |
| Drift repair | `tracker/logic.py` — `resolve_drift`, `check_collisions`; `tracker/upsert.py` — `recompute_from_sources`, `unsupported`, `settle_capacity`, `_cap_tranche_built`, `_raise_tranche_plan`; `tracker/blocks.py` — `settled_phase`, `lifting_blocks`, `phase_after_milestones`, `MILESTONE_PHASE`, `phase_after_blocks`, `raise_phase` |
| Contested fields, the two calls, the write | `tracker/conflicts.py` — `disputes`, `solve`, `_challenge`, `supersede`, `JUDGES`, `lift_ruling`, `apply_outcome`, `MAX_CALLS_PER_FIELD`, `MIN_CONFIDENCE`, `SUPERSEDED`, `MISREAD`; `tracker/answer_apply.py` — `plan`, `apply` |
| The agent path | `tracker/triage.py` — `triage_findings`, `triage`, `investigate`, `conclude`, `finding_question`, `finding_subject`, `finding_evidence`, `apply_rule_out`, `_claims_value`, `rule_out_tool`, `leave_alone_tool`, `RULEABLE_FIELDS`, `SYSTEM` |
| One loop for every paid pass: per-item commit, failures, overlap, the money ceiling | `tracker/judged.py` — `run` (`retry_errors`), `startable`, `Done`, `RETRY_WAIT`, `BACKLOG`; `tracker/declines.py` — `split`, `pick`, `holds`, `ERROR`; `tracker/spend.py` — `ceiling_reached`, `ledger_spent`; `tracker/cli/_shared.py` — `_workers`, `_print_held`, `_print_ceiling`, `_print_tally` |
| What one agent run may spend | `tracker/agent.py` — `run`, `TOOL_LIMITS`, `WRAP_UP_TURNS`, `MAX_STEPS`; `tracker/llm.py` — `without_thinking`; `tracker/ingest/search.py` — `CachedProvider` |
| What a ruling cannot reach | `tracker/triage.py` — `can_rule_on`, `UNANSWERABLE_BY_RULING`, `has_live_claim`; `tracker/agent.py` — `_list_sources`, `_field_lines`, `_claims_line`, `PAGE_CHARS` |
| The fixed menu and the keyboard walk | `tracker/logic.py` — `decide`, `TRIAGE_MIN_CONFIDENCE`; `tracker/cli/logic.py` — `_triage_by_agent`, `_triage_by_model`, `_triage` |
| Settled-finding bookkeeping | `tracker/audit.py` — `settled_codes`, `_no_change`, `left_as_it_was`, `free_answer`, `fmt_value`; `tracker/cli/quality.py` — `_print_resolution_summary`; `tracker/changes.py` — `render` |
| Suspects: the values the score ranks, as findings | `tracker/suspect.py` — `suspects`, `_still_open`, `_carriers`, `ranked`, `score`, `signals`, `SCORED`, `RANDOM_SHARE`, `record_outcomes`; `tracker/declines.py` — `value_evidence`, `field_citations`; `tracker/triage.py` — `finding_evidence`; `tracker/cli/logic.py` — `logic_resolve` (`--suspects`, `--project`), `_suspicion_by_field`, `_suspicion_of`; `tracker/agent.py` — `_director_note`; `tracker/overnight.py` — `Options.suspects` |
| Survival: re-reading what the searches found | `tracker/night/outcomes.py` — `sample`, `finds`, `previous_night`, `reread_finding`, `verdict`, `REREADABLE`, `CODE_PREFIX`, `HELD`, `RULED_OUT`; `tracker/cli/logic.py` — `logic_resolve` (`--survival`, `--values`), `_rereads`, `_file_rereads`, `_parse_values`, `_triage_by_agent` (the run it returns); `tracker/night/steps.py` — `KINDS` (`survival`), `fixed_round`, `commands`; `tracker/night/referee.py` — `Rules.floor`; `tracker/overnight.py` — `Options.survival` |
| How long a decision holds | `tracker/expiry.py` — `expire`, `change_reports`, `reopen_answers`, `reopen_rulings`, `carry_misreads`, `last_reads`, `ECHO_FIELDS`, `date_answer_claims`, `_later_stage`, `_first_published`, `close_reopenings`, `unreached_repeats`, `_repeats`, `_reaches`; `tracker/ingest/crawl.py` — `reports_change`, `_MOVED_TO`, `_FROM_TO`, `_NOW`, `_CHANGED_FROM`, `_NOT_YET`, `_DATE_MOVED`; `tracker/conflicts.py` — `ruling_of`, `note_ruling`, `Ruling`, `DATED_FROM`; `tracker/answer_key.py` — `answers` (`reopened`), `load`; `tracker/answer_apply.py` — `hold`, `plan` (`nightly`), `_known`, `_echo`, `_cite` (`as_of`); `tracker/audit.py` — `apply_action` (`by`), `_ACTING`; `tracker/night/steps.py` — `commands` (free step) |
| CLI | `tracker/cli/logic.py` — `logic_check`, `logic_conflicts`, `logic_resolve`, `logic_rule_out`, `_rule_out_blocks`, `logic_expire`; `tracker/blocks.py` — `RULED_OUT`, `rule_out`, `ruled_out`, `blocks_by_key`; `tracker/upsert.py` — `_carried_reasons`, `_same_claim` |

See also: [enrich](enrich.md), whose settle stage is `logic conflicts` with
`--apply` already implied and run automatically after every harvest.
