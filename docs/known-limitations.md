# Known limitations

What this database gets wrong, or cannot yet say, as of the dates below.

Part of the [dc-tracker documentation](README.md).

---

This page exists because most of these were found more than once. Each was
measured, written into a plan or a changelog entry, and then re-derived months
later by somebody reading the same rows and reaching the same conclusion. One
register with a date on every line is cheaper than that.

**What belongs here.** A defect in the *result* — a number a reader would act on
that is wrong, missing, or not what its column name says. Not code quality, not
a wish list, not anything the code already says plainly about itself.

**Committed deliberately**, unlike the plans and reviews `CLAUDE.md` §6 keeps
local. Those are snapshots of a decision in progress and go stale when the code
lands. This is a standing statement about the dataset, in the same class as
[Government sources](government-sources.md): a fact a reader needs, and one they
would otherwise have to rediscover.

**Every line carries a date.** `first observed` is when the problem was first
measured, not when it started. `status` is `open`, or `fixed` with the date.

---

## Open

### 2 — Around half of stored values are not quote-backed

| | |
| --- | --- |
| first observed | 2026-08-06 |
| status | **open** |
| measured | 435 of 808 stored values quote-backed after the second full re-extraction; 11 confirmed with no quote at all |

The README opens by saying "every non-null fact traces back to a source URL with
a confidence score". The evidence gate makes that true of what it *confirms*, and
the rest of the database is the 待确认 tier — extracted, kept, and honestly
labelled as unproven. That is the gate working, not a defect.

The defect is the narrower bucket: **confirmed, with no quote**. Nothing on those
rows says the value is unsupported, so every reader and every rollup treats it as
a fact. It fell 89 → 14 → 11 across two re-extraction runs. The 11 that remain
are on rows whose articles no longer support them, which is a judgement about
stored values rather than a bug to fix.

Read `tracker clean`'s `values_backed` condition for the current figure rather
than trusting this one.

### 3 — The merge tiebreak is crawl order

| | |
| --- | --- |
| first observed | 2026-08-07 |
| status | **open, deliberately** — needs a person with the report in front of them |
| measured | six stored values decided against publication order |

Most of this corpus is trade press, so two sources tie on credibility constantly
and the tiebreak decides. That tiebreak is `fetched_at` — when the crawler
happened to visit — which is arbitrary with respect to the truth.

The live consequence is on record: **Hyperion (#10) holds Meta's superseded $10B
over the $27B that replaced it.** Re-extraction did not fix it, because giving
all three figures quotes left them tied.

`source.published_at` exists (migration `0014`) and
`Settings.merge_by_publication_date` reads it. It is **off**, and that is a
judgement rather than an oversight: turning it on takes the six inversions to
zero, and also moves #116 from 120 MW to 40 MW because the smaller figure was
published a day later. Publication order is the more *defensible* rule, not the
one that always yields the better number. Flipping it also needs a bulk
recompute, which `tracker backfill derive` now provides.

### 5 — The schedule columns cannot answer the schedule question

| | |
| --- | --- |
| first observed | 2026-07-31 |
| status | **open** |
| measured | `expected_online` on 29 of 124 projects, 17 of those already past; 34% of dated projects land on 1 January |

"Whose pipeline lands next quarter" is the question `tracker capex --by-quarter`
exists to answer, and it cannot. A source saying "sometime in 2027" normalises to
2027-01-01, so a third of the dated rows carry a date nobody stated.
`capex.date_precision` measures this and the footer discloses it — read the
quarters as a shape and the years as the number.

Migration `0015` added `first_announced_precision` and `expected_online_precision`
so a reader can at least see which dates are the vague ones — and for two months
they showed almost nothing: 2 of 482 rows. The prompt has the model write a bare
year as `YYYY-01-01`, so the parser saw a day and recorded none. The precision is
now read from the sentence stored beside the date (`normalize.precision_in_quote`,
at extraction and by `tracker backfill precision` for what is already stored):
on a production copy 444 of 661 quoted date claims gained one — 248 year, 130
month, 43 quarter, 27 half. A month, quarter or half the sentence names but the
date was stored as 1 January now moves to that period's first day
(`normalize.period_named_in_quote`): on the 2026-10-26 copy 37 claims, taking 5,231
MW of the quarter view out of first quarters it was never promised for. What is
still missing is a pipeline view that buckets by stated precision rather than by
the normalised day.

### 6 — Corroboration counts syndication as independence

| | |
| --- | --- |
| first observed | 2026-09-10 |
| status | **open** |

`confidence.compute` counts independent sources by registrable domain, and
reaching 3 requires two of them. One operator press release reprinted by three
trade outlets is three domains, so it reaches the top of the scale on what is
really one underlying claim.

The tertiary rule already handles the narrow version of this — a Wikipedia
paragraph or a directory listing written from a press release cannot corroborate
it — but syndication between publishers is not covered, and trade press dominates
the corpus.

Fixing it needs a way to tell a republished wire story from independent
reporting. The cheap signals are a near-identical body and a publication date
within a day of another source's.

### 7 — The one verified structured government source is not ingested

| | |
| --- | --- |
| first observed | 2026-07-31 |
| status | **open** |
| measured | 211 data-center buildings and 70 campuses available, naming tenants |

[Government sources](government-sources.md) records four bulk routes tested and
four rejected, which is the honest state of that search. It also records the one
route that *did* verify: Prince William County's ArcGIS layers, free and
unauthenticated, with `BuildingStatus`, `PlannedGFA`, `ApprovedGFA`, `OCCDate`
and a `CampusName` that names the tenant.

Nothing reads it. `tracker/ingest/` has no ArcGIS path, so Loudoun and Prince
William — between them the largest data-center market on earth — are covered by
whatever trade press wrote about them.

Two constraints for whoever builds it, both already established: **GFA is square
feet, not megawatts**, and converting is an estimate this project does not store
as fact, so it must be its own field and never `mw_planned`. And a county's own
`BuildingStatus` is a government document's claim, which is `government_doc`
weight — genuinely authoritative, unlike the ISO queue keyword match.

The symptom of having no power-side sources is visible in the risk table:
**2 open `transmission` risks across 124 projects**, which is obviously wrong for
this industry.

### 8 — The definition of done cannot be evaluated, and nothing is checked against reality

| | |
| --- | --- |
| first observed | 2026-09-10 |
| status | **open** |

Two halves, and the second is the larger.

`tracker/seed/required-projects.txt` is **empty**. The PRD's definition of done
names 30 specific projects, that list is not in the PRD text and was never
captured, so `tracker verify` reports progress against a target *count* instead
of the actual acceptance criterion. `tracker/required.py` is built and waiting
for somebody to paste the list in.

More broadly: **every quality measurement in this repo is internal.** Quotes are
checked against their own article, negative controls run across publishers,
duplicate detection is replayed against the project's own past merges,
`tracker audit` asks whether a number can be true. Nothing compares a stored
figure to an external record of the same site. A perfectly evidence-gated
database can still faithfully inherit an industry's promotional numbers, and
today nothing would notice.

### 10 — Re-reading an article can orphan the source it wrote

| | |
| --- | --- |
| first observed | 2026-08-07 |
| status | **open** |
| measured | of 61 URLs still stale after a full re-extraction, 28 yield no project at all |

The write path is keyed on `(project_id, url)` and project identity is
re-derived from the article every time. So a re-read that routes to a different
project — or to none — leaves the original `source` row sitting at its old prompt
vintage, and no amount of re-running the backfill will reach it.

Whether that is the gate getting stricter or a regression is a judgement about
the affected stored values, so those rows are reported and left alone. The
Switch/Data Foundry acquisition story is the clearest case: it built two campuses
under an older prompt and is declined outright by the current one.

### 11 — The `bound` hedge check is not positional

| | |
| --- | --- |
| first observed | 2026-08-07 |
| status | **open** — and now a small change, because the obstacle is gone |

`crawl.axis_gate` asks whether a hedge word appears in the sentence, not whether
it attaches to *this* number. Source 12's quote reads *"require more than $50
billion in investment, up from the roughly $27 billion plan"* — two figures, two
hedges — and the gate licensed `approximate` from a "roughly" belonging to the
other number.

`vocab.bound_from_quote` is positional and is what the display path uses, so the
two disagree.

**What has changed is the reason this was hard.** The gate could not adopt the
positional version because it was never handed the figure, and that was a
deliberate choice about keeping it a pure function of the entry and the quote.
`basis` needed the same anchor, so the figure is now passed in as one more
argument — purity intact — and `vocab.basis_from_quote` sits beside
`bound_from_quote` using the same window-and-distance machinery.

So the remaining work is to have the gate call `bound_from_quote` with the value
it now has, instead of its own presence test. Left open deliberately rather than
folded into that change: it moves **stored** bounds on existing rows, which is a
different kind of edit from adding an axis nothing had yet, and it wants its own
before-and-after.

### 12 — An operator's sign-off never expires

| | |
| --- | --- |
| first observed | 2026-09-10 |
| status | **open** |

`project.last_verified_at` records that a person checked a row, and
`confidence.compute` reads it as `operator_verified`, which is one of the two ways
a row reaches 3. It has no expiry. A row verified once carries that bonus
indefinitely, however far its sources have since moved.

More generally there is no staleness concept per row: nothing re-checks a project
whose `phase` was last read a year ago, and `tracker clean`'s `vintage_current`
condition measures the *prompt* that read it rather than the age of the reading.

### 19 — The sparse-row confidence guard cannot fire on 97% of rows

| | |
| --- | --- |
| first observed | 2026-12-04 |
| status | **open, deliberately** — fixing it is a scoring policy change, not a bug fix |
| measured | 13 of 437 rows fall under `MIN_FIELDS_FOR_HIGH_CONFIDENCE`; 424 can never be capped |

`confidence.compute` refuses the top of the scale to a row carrying fewer than
five tracked fields, so that a citation naming only a campus's identity cannot
lift it to 3. Four of the twelve tracked fields are **schema-guaranteed** —
`name`, `company` and `state` are `NOT NULL`, `phase` is `NOT NULL DEFAULT`, and
`city`-or-`county` is required to create a row at all — so almost every row
clears the threshold on fields that say nothing about the project. The guard is
effectively dead.

Counting only the eight evidence-bearing fields instead would make it real, and
would cap **46–71% of rows** at confidence 1 and flood `tracker review`. That is
a different scoring policy with a large operational blast radius, so it is
recorded here with the measurement rather than shipped as a correction.

### 20 — A stated chip count can never reach `h200_equivalent` from a crawl

| | |
| --- | --- |
| first observed | 2026-12-04 |
| status | **open** — needs a decision about trusting an unverifiable conversion |
| measured | 0 of 437 rows carry a citation for the column; the prompt asks for it on every article |

`prompts/extract-v1.txt` asks for `h200_equivalent` and devotes a field note to
how to convert other parts to H200-equivalents (H100 ~0.9, A100 ~0.3, B200 ~2.2,
GB200 ~2.5), ending "a guess here overwrites it with a worse number wearing a
citation". `crawl._coerce` has no key for the field and `_stated_in` no branch,
so every stated count is discarded and the column always holds the
megawatts-derived estimate.

**It is not a one-line fix.** The prompt asks the model to *convert*, so the
stored number is deliberately absent from the sentence it came from — no
value-match gate can evidence it. `upsert.apply_h200_equivalent` lets a cited
count beat the derivation, so enabling the write path means trusting a number
nothing published, on a column that would then override a correct derived figure.
The gate could bound the magnitude (the documented conversions span 0.3–2.5×),
which would catch a wild hallucination and not a wrong factor — but choosing that
band is a product decision, not a repair.

### 21 — The agent path records no claim envelope

| | |
| --- | --- |
| first observed | 2026-12-04 |
| status | **open** — one unit of work, and it starts with the tool schema |
| measured | `gapfill._fact_axes` passes `{}` to `axis_gate`; `record_facts` never asks for the axes |

`crawl.axis_gate` reads `bound`, `modality` and `as_of` **only from the model's
evidence entry**, never from the quote. `gapfill._fact_axes` passes an empty
entry, so all three collapse to their neutral defaults on every agent citation —
and the `record_facts` schema offers the model only `field`, `value`, `url` and
`quote`, so there is nothing to pass. `basis` and `scope` survive because they
are read out of the wording.

The consequence is that the rule documented at `upsert.py` — *a plan its sentence
states as a minimum is not contradicted by more running* — can never fire on an
agent citation: an agent-cited "more than 20 MW" plan is treated as an exact
20 MW and can be displaced by a rival figure. No repair command can recover the
axes, because they were never stored. Fixing it needs the schema to ask, the
fact dict to be carried through `apply_facts` rather than reduced to
`(value, quote)`, and only then a `backfill` to re-gate what is already stored.

### 22 — An obstacle on a finished track still reads as blocking it

| | |
| --- | --- |
| first observed | 2026-12-04 |
| status | **open, deliberately** — the obvious fix costs more signal than it saves |
| measured | 17 of 2,185 track-instances across 437 projects are complete *and* obstructed |

`tracks.RISK_TRACK` maps an obstacle to the track it blocks, and a track whose
ladder is finished has nothing left to block. `chip_supply` is the clearest
case: 3 of the 4 open ones sit on `operational` campuses, so the construction
track reads "complete, obstructed" — a campus that was built and is waiting for
accelerators, reported as a construction problem. The PRD's own line for
construction obstacles is 变压器或冷却设备 (transformers or cooling equipment),
which accelerators are not.

The general fix — an obstacle cannot block a track with no milestone left — is
one line on `TrackState.is_blocked`, and it is **not** the right change. The
binding constraint is what `binding_blocker` returns, and that is what "Blocked
on" prints; Colossus has all four tracks complete and obstructed at once, so the
fix would blank its binding constraint while leaving four real obstacles open.
Moving `chip_supply` to another track only relocates the mismatch, since no track
among the five is "compute deployment". `feed.py` already filters blocked tracks
on `next_milestone`, which is the reading the rest of the surfaces do not make.

### 23 — `as_of` is the model's date, and an invented one can delete a real `cancelled`

| | |
| --- | --- |
| first observed | 2026-12-04 |
| status | **open, deliberately** — the obvious gate was measured and would destroy the axis |
| measured | 8 of the 9 terminal-phase claims carrying an `as_of` state no year in their own quote; none of the 9 precedes its own source's announcement claim |

`crawl.axis_gate` checks `bound` and `modality` against the wording of the
sentence, and parses `as_of` for validity alone. That asymmetry is the defect:
`upsert.hold_out_early_stops` holds a paused, cancelled or denied claim out of the
merge when its `as_of` month precedes the campus's earliest quoted announcement,
and `stale_claims` dates a claim by `as_of` before its article's publication — so
a date the article never gave can delete a real `cancelled` or let a stale figure
beat a live one.

The obvious repair is to require the date to appear in the sentence, as the other
two axes do. **It was written, measured and reverted.** A cancellation is reported
as news and the date is the article's, not the sentence's: 8 of the 9 terminal
claims carrying an `as_of` state no year in their own quote, including a real
`cancelled` for Microsoft Racine, Cyxtera, the University of Delaware and Karis
Critical. The rail would have dropped 8 of 9 legitimate dates to close a hole that
holds nothing out on the snapshot.

Requiring the year *inside* `hold_out_early_stops` instead is worse, not better:
it trades "delete a real cancellation on an invented date" for "apply a foreign
cancellation on a real but unstated date", and the measurement says the second is
the likelier of the two. A gate that can distinguish them needs the article's
publication date in hand, which `axis_gate` deliberately does not receive —
checking `as_of` against it would refuse every correct backward reference ("as of
December 2016" in a 2026 article).

---

## Fixed

### 13 — `/api/health` could not report the commit from a worktree checkout

| | |
| --- | --- |
| first observed | 2026-09-10 |
| status | **fixed 2026-09-16** — `webui._git_dirs`, `webui.deployed_commit` (commit `0d2ea77`) |

`webui.deployed_commit` read `home()/".git"/"HEAD"` as a path, which is correct
for an ordinary checkout and for the production host. In a **git worktree** `.git`
is a pointer *file*, not a directory, so the read failed and the endpoint reported
`None` while `git rev-parse` in the same directory answered correctly.

`_git_dirs` now follows the `gitdir:` pointer and reads `commondir` beside it,
because **HEAD is per-worktree and refs are shared** — the loose ref and
`packed-refs` live in the common directory, not the worktree's. This entry sat
open for six days after the fix landed; the register is only as good as the pass
that closes it.

### 18 — The console downloaded the whole database before it could show anything

| | |
| --- | --- |
| first observed | 2026-09-11 |
| status | **fixed 2026-09-11** — `GET /api/projects`, `webui/query.py`, `dataset.light` |
| measured | 4,825 KB of JSON at 437 projects, 551 ms to build, all of it before the first row |

Every view was drawn from one response holding every project with every citation,
every milestone, every tranche and every provenance record — and the browser then
did the searching, filtering, sorting and paging itself. Measured on a 26-project
fixture that is 9.7 KB of wire per project; two thirds of it is per-project detail
no list view can show:

| key | KB of 252 | read by a list view? |
| --- | --- | --- |
| `sources` | 75.6 | only the citations view, which regrouped them |
| `standing` | 42.7 | the track strip needs `tracks`, not the full `timeline` |
| `prov` | 37.9 | yes — the underline under every value. Kept. |
| `events` | 22.7 | no. The timeline is on the project page. |
| `parties`, `basis`, `blocker_rationale` | 17.7 | no |

**Why it is a result problem and not a performance one.** A dataset that takes
longer to open with every ingest teaches the reader to open it less, and the
figures that go unchecked are the ones a reader would have caught. The cost also
grew in the wrong place: the capex rollup alone was 304 ms of the 406 ms build,
charged to five views that never draw it.

The table asks a question now — `?q=&state=&sort=&offset=` — and gets thirty rows
and a count for the whole filter. The shell keeps a light index of every project,
because the Map view plots all of them at once. Capex and the citations list fetch their own data
when opened; a publisher's articles arrive when its card is expanded.

| | before | after |
| --- | --- | --- |
| first screen, 437 projects | 4,825 KB raw / 114 KB gz | **390 KB raw / 17 KB gz** |
| server time for it | 551 ms | **73 ms** |
| citations list | (in every payload) | 1 KB at rest, ~40 KB per publisher opened |

Two things this deliberately did **not** do. The terminal UI still calls
`dataset.build` and still gets everything: it runs in-process with the database
beside it and pays no wire cost, so starving it would be a cost with no saving.
And the file export is unchanged — the guarantee there is that everything is in
the file.

**One defect found on the way.** The citations view grouped articles by "strip
`www.`, keep the last two labels" while the measured publisher record beside each
host was keyed by the CLI's registrable domain, under a comment claiming the two
matched. They do not, for any publisher under a two-part suffix — `bbc.co.uk`
grouped as `co.uk` — so that host's record was attached to the wrong row. One
definition now, the CLI's.

### 17 — A project's detail was a popup, so it could not be linked or hold the data

| | |
| --- | --- |
| first observed | 2026-09-11 |
| status | **fixed 2026-09-11** — `/projects/<id>`, `GET /api/project` |
| measured | 23.4 screens of scroll on a 70-citation project, 66% of it one section |

Project detail lived in a modal drawer. Two defects, and the second is the one
that mattered.

**It could not hold the data.** `width: min(1040px, 100vw)` with four tabs, so
most of what the database knows about a campus was behind a click and the visible
part was squeezed into 330px columns. That is what produced the empty column
beside the twelve-field table: a two-column grid where one card was ten times
taller than the other, so the short one sat at the top of a tall row and the rest
of that column was dead space.

**And it read as temporary.** A drawer has no URL. `openId` was React state, so a
project could not be linked, bookmarked, refreshed or reached with the back
button, and every nav click threw it away — while all six views met the standard
stated in their own test: *"a page you cannot link to, refresh or reach with the
back button is a tab."* The one thing in the console without that property was
the thing the console is about.

Now a page, fetched per visit from its own route, which also buys it the per-field
claim tables that are 48% of the list payload and deliberately absent from it.
Tabs became sections, so the capacity and the obstacle blocking it are on screen
together.

**What the extreme case then showed, and it was worse than the layout.** A
project with 70 sources, 40 events and 12 obstacles rendered **23.4 screens**, and
the citation list alone was 14,660px — fifteen screens, two thirds of the page,
with nothing telling a reader how much was left. Long lists are now capped at a
dozen rows with an exact count and an in-place expansion: 23.4 screens → 11.5,
citations 14,660px → 2,650px. That is not the tabs returning — a tab hides a
category and gives no hint what is in it; this shows the start of the list and
says exactly how many more there are.

**The timeline was a list, and a list cannot answer the question it is asked.**
Five tracks run in parallel, so *"which one is behind, and by how long"* is the
question — and the gaps between dates are the entire signal while a list renders
every gap the same height. It is five lanes on one time axis now, with colour
carrying state (reached, implied, blocked) rather than track identity, which the
lane labels already carry.

One bug found by measuring the rendered SVG rather than looking at it: the track
labels carry a Chinese gloss, and `customer & finance (客户/资金)` is 153 units in
a gutter that had been set to 132 by eye — so the longest label sat on top of its
own lane. The gutter is measured now.

### 16 — The console showed the data without letting a reader compare it

| | |
| --- | --- |
| first observed | 2026-09-11 |
| status | **fixed 2026-09-11** — `tracker/webui/static/app.js` |

Found by opening the console against a 25-project fixture rather than by reading
the code. Five defects, all the same shape: the page had the numbers and withheld
the comparison that makes a number mean something.

**Column headings were database field names.** `mw_planned`, `first_announced`,
`investment_usd` — precise, and answering none of a reader's questions. Worse,
the *unit* was left to be inferred from the values, so a capacity column and a
dollar column looked alike while scanning. Headings are now words, with the unit
under the label once instead of on every cell.

**Capacity figures did not say which kind of megawatt they were.** The axis added
in item 4 reached the project drawer and not the table, so a column mixing
computing load with whole-site draw looked uniform. Figures that are *not* the
column's own quantity now carry a mark; the ones that are, and the ones nobody
qualified, do not — marking the exception rather than the rule, because a label on
all 25 rows is the same information and unreadable.

**A ranked table with no way to rank it by eye.** The capex table printed twelve
buyers' capacities and left the reader to divide. Each row's planned capacity now
carries a share bar — one hue, uniform, scaled to the largest row. Deliberately
not a value-ramp: colouring bars darker-where-bigger double-encodes length as
lightness and spends the one free channel on information the bar already carries.

**Machine vocabulary in cells.** The obstacle column printed `grid_capacity/blocking`
— two facts welded into one slug. Now "Grid capacity · blocking", with severity
carried by the chip's colour.

**The citation list could not answer its own question.** Sources was an accordion
ordered by decided values, which answers "which is biggest" when the question a
reader has is "how much of this rests on one outlet" — a ratio, which a ranked
list cannot show. It now opens with the concentration figure. On the fixture that
immediately surfaced an inversion the old view hid: one publisher had more
articles read but fewer stored values resting on it than another.

**And the qualifications sat below the numbers they qualified.** Five paragraphs
stacked under the capex table, each true and each about a *specific column*, so a
reader had to hold all five in their head while scanning upward and work out for
themselves which applied where. They are numbered notes now, with a marker in the
heading of each column they attach to — `PLANNED¹ᐟ⁴`, `CONFIRMED $¹ᐟ³` — which is
the ordinary way a table carries a qualification and costs one character per
column. The list is built from one array, so a marker and its note cannot disagree
about the numbering, and a note whose condition does not hold is not rendered at
all rather than saying nothing happened.

Also on the landing page: 25 near-identical cards with no summary, and a filter
button reading "0 worth telling you about" — the one control on the page inviting
a click that empties it. The window now opens with its own shape, and the button
is only offered when it would leave something on screen.

### 15 — The new axes reached one write path out of five, and no rendering surface at all

| | |
| --- | --- |
| first observed | 2026-09-10 |
| status | **fixed 2026-09-11** — `parties._inferred_parties`, `gapfill._basis_axes`, `export.to_json_object`, the console |
| measured | 1 of 5 citation-creating paths covered; 0 of 3 read surfaces |

Items 1 and 4 were built into the article reader and stopped there.

**Five places create a citation** — the article reader, the enrichment agent, the
hand-curated seed, the ISO queue loader, and the Census geocoder — and only the
first produced parties or a capacity basis. So `enrich`'s harvesters carried both
and its `--agent` pass carried neither, which is the same field behaving
differently depending on which command wrote it.

Nothing produced a *wrong* number: buyer attribution falls through to the older
rule when no party is confirmed, and a missing basis reads as unrecorded. What was
lost was information the reader would have captured — a duplicate-matching signal,
and a basis waiting on a repair command.

The fix is derivation in one place rather than four paths each remembering.
`parties._inferred_parties` reads any citation's own `company`/`customer` claims
as an operator/customer party, marked `role_inferred` and carrying no quote,
because nobody asserted the role — it is what the column means. That covers every
path including whichever is added next, and it made `tracker backfill parties`
redundant, so that command is gone. It was also slightly overclaiming: it marked
a party confirmed when the *company name* was quote-backed, and a quote for a name
is not evidence of a role.

**And none of it was visible.** The CLI showed all three new facts; the console
and the export showed none. That is the worst arrangement — the console would have
shown buyer totals that had moved with nothing on the page saying why. Both now
carry `parties` and the two `mw_*_basis` columns (JSON schema `tracker/7`), and
the console renders the roles with their sentences, the out-of-scope money, the
programme-figure warning, and the share of capacities whose kind is unrecorded.

One thing found by looking at the rendered page rather than the tests: the drawer
labelled **both** capacity cards "IT capacity", which is what the column is
*defined* as and not what the article necessarily measured. It now labels each
card from that figure's own basis, so a campus quoted at 1,200 MW of IT load
beside 200 MW gross reads as two different quantities instead of two of the same.

### 14 — A role, and a capacity basis, were licensed by wording anywhere in the sentence

| | |
| --- | --- |
| first observed | 2026-09-10 |
| status | **fixed 2026-09-10** — `crawl._role_is_licensed`, `vocab.basis_from_quote` |
| measured | 2 of the 4 readings of a two-party sentence were accepted wrongly; 1 of 2 figures in a contrasting sentence was mislabelled either way it was ordered |

Recorded even though it was found and fixed inside one day, because it is the
third instance of one mistake and that is worth being able to point at.

Both new checks from items 1 and 4 asked whether the licensing wording was
*present* in the quote, not whether it attached to the thing being qualified.
Measured on the obvious cases:

> "Crusoe is building the campus that Oracle will lease in Abilene, Texas."

Both company names and both role words are in that sentence, so the gate licensed
**Crusoe as customer** and **Oracle as developer** exactly as readily as the two
correct readings.

> "The 260 MW gross figure corresponds to roughly 200 MW of IT load."

Both basis phrases are present, so whichever way the tiebreak was ordered, one of
the two figures came out wrong. The first version of item 4 shipped with an
ordering that preferred the reading which cannot inflate a capacity total — a
deliberate floor, and still wrong half the time.

Both are now comparative rather than presence-based. A role must sit strictly
nearer its own company's name than any other party's in that sentence; a basis
phrase must sit nearest the figure it qualifies, within a window. Ties fail, which
keeps the party or the figure and marks it unproven rather than guessing.

Two things this cost, both accepted: the party gate now runs in two passes,
because judging a role needs to know which *other* companies the sentence could
mean, and the basis axis needs the figure passed to the gate — which is what
makes item 11 above a small change rather than a blocked one.

Where a sentence names only one company, presence is still enough. That is the
ordinary case and making it harder would refuse correct roles for nothing.

### 1 — One `company` column, no roles, so one campus became four rows

| | |
| --- | --- |
| first observed | 2026-08-03 (colleague review) |
| status | **fixed 2026-09-10** — migration `0023`, `tracker/parties.py` |
| measured | 48 of 90 hand-performed merges had no key-level signal connecting the two rows |

The extraction prompt defined `company` as "who builds **and** operates the
site", so two roles arrived in one string, `customer` carried a third, and the
utility and the landowner had nowhere to go. The Abilene campus was stored four
times — as Crusoe, as Oracle, as OpenAI and as "OpenAI/Oracle" — and each name
minted its own `dedup_key`. Richland Parish was stored twice, as Meta and as
Entergy Louisiana. Every one of those rows contributed its full capacity to a
buyer's position.

`project_party` records who plays which role, with a quote per party.
`capex.attribute` reads it, and the duplicate report gains the signal a
comparison of company strings structurally cannot see — where four articles each
named one party and the composite string was never written anywhere.

`project.company` is **not** derived from it, deliberately: `dedup_key` is
`company|locality|state`, it is UNIQUE, and nothing re-keys it, so a `company`
that moved after insert would leave the key naming a company the row does not.

Not fixed by this: one operator's two distinct campuses in one municipality still
share a row. AZP-2 and AZP-3 are two campuses, and
[design decisions](design-decisions.md) names a `campus` column as the remedy.
That is a re-key of every live row and belongs in its own change.

### 4 — A megawatt and a dollar each meant several different things

| | |
| --- | --- |
| first observed | 2026-09-10 |
| status | **fixed 2026-09-10** — migration `0024`, `vocab.CLAIM_BASES`, `capex.out_of_scope_investment_ids` |

Two halves.

**Capacity.** `mw_planned` received the computing load, the whole facility's draw
and a generator's nameplate — three quantities 30% or more apart. The prompt
explained the difference to the model and `ingest/pjm.py` refused to put a queue
row's nameplate in the column, and then the schema discarded the distinction
everywhere else. `claim_meta` now carries a `basis`, read out of the sentence
already stored beside the figure and **never asked of the model**: that is the
correction migration `0015`'s `scope` axis earned by failing its own
pre-registered kill criterion at 96.9% `this_site`. `tracker backfill basis`
fills it for free, and the share still at `unspecified` is disclosed in the
`capex` footer — that share is the measurement, not a gap in it.

**Money.** The `scope` axis had recorded whether a figure was this site's,
a programme's, a region's or a portfolio's **since migration 0015, and nothing
read it.** `capex` excluded only `out_of_scale`, the `$/MW` ratio ceiling, so a
figure the gate had already labelled `programme` still counted in a buyer's
position whenever the ratio happened not to fire. It is now excluded and
disclosed separately. `unnamed` still counts, and must: it is the envelope's
default, so excluding it would drop most of the database's capex because nobody
wrote a qualifier.

Because the `programme` label itself never fired once — zero `programme` and zero
`region` across the whole corpus — `capex.programme_figures` adds the mechanism
that plan asked for: the same rounded figure, for the same operator, standing as
the winning `investment_usd` on two or more distinct sites. A site's own cost
cannot be identical to another site's. It carries a pre-registered kill criterion
in its docstring: if it flags nothing on production it is decoration and must not
become load-bearing.

### 9 — The live database went from 1,189 rows to 300

| | |
| --- | --- |
| first observed | 2026-08-12 |
| status | **not a defect — explained 2026-09-10** |

Recorded here because `HANDOFF.md` carried it as "unexplained" for eight
consecutive daily entries and it is the kind of thing a reader finds and worries
about.

It was **deliberate**. The rows removed were duplicates of a kind this schema
produces readily: one data center stored repeatedly, or a single building inside
one stored as though it were its own campus. A backup was written two minutes
before (`data/tracker.backup-before-purge-20260812.db`, 1,189 rows), which is why
the drop is visible at all.

Problem 1 above is the structural cause, and the reason the purge was manual work
rather than a merge the tool could perform.

---

## Reading this against the code

Three commands answer "is this still true", and none of them costs an API call:

```bash
tracker clean --snapshot
tracker capex
tracker audit
```

`scripts/measure_extraction.py` and `scripts/eval_pairs.py` re-run the two
measurements most of these entries quote. Both are read-only, so both can be run
on the production host — which is where they should be run, because a development
copy is a different corpus rather than a smaller view of the same one. That
mistake reversed a headline conclusion once; `duplicate-shapes.md` carries the
warning.
