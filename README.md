# dc-tracker

Ingest, normalize and query US data center construction projects, where **every
non-null fact traces back to a source URL with a confidence score**.

SQLite is the source of truth. Ingestion is deterministic and re-runnable. Three
interfaces over one dataset: the CLI is primary, `tracker tui` is a full-screen
terminal interface with every command in it, and `tracker serve` exposes the same
dataset as a live console for anyone who would rather read than type — sign-in
optional on loopback, one watchlist per person once it is not.

## What it does

Three ingest paths converge on one normalizer and one write path:

| Path | Command | What it is good for |
|---|---|---|
| Hand-curated JSON | `tracker ingest manual --json sample-projects.json` | Projects you know about that no feed carries |
| ISO queue export | `tracker ingest pjm --csv FILE --iso pjm` | Candidate generation and corroborating citations — **not** a project feed ([why](docs/design-decisions.md)) |
| News extraction | `tracker ingest crawl --urls urls.txt`; `ingest queue` for what `discover` queued; `ingest reread`/`recheck` to re-read | The 12 tracked fields, pulled from articles by an LLM and gated on quoted evidence |
| SEC filings | `tracker ingest edgar` | Investment, in-service dates and named tenants, from the one publisher that cannot refuse us |

Articles to extract from come from `tracker discover`, which polls news feeds and
walks builders' own newsrooms for what they added, and queues candidates for triage;
from `tracker news`, which searches the news for every campus we hold, on a schedule
set by its stage, for what has been said since it last looked; and from `tracker
prospect`, which starts from the
opposite end: `tracker/seed/operators.toml` names the operators this database is supposed
to know about, `tracker coverage` says which of them have no rows, and `prospect`
goes and looks for those specifically.

Then query: `tracker list`, `tracker show ID`, `tracker stats`, `tracker capex`,
`tracker coverage`, `tracker duplicates`, `tracker blocks`, `tracker tranches`,
`tracker company`, `tracker party list ID`, `tracker invariants`, `tracker facts`,
`tracker review`, `tracker verify`,
`tracker export {md,csv,json,facts,training}` (`training` is a table to learn from, one
JSON line per campus and judged field; `--snapshots DIR` adds each value's history from
the nightly copies). `tracker lock` says which command holds the database's write
lock; `lock break` removes a dead holder's lock, and
`lock break --force` a running one's (dangerous: it makes a second writer, so the
first `--force` only warns and a second within ten minutes breaks it); `lock break
--stop-process` ends the holder and then breaks its lock, in the same two steps. `tracker merge` folds rows that turned out to be
one campus, and `tracker exclude` takes out a row that is not a data center — a chip
fab, a battery plant — and keeps any later reading from creating it again; they are
the only commands here that delete anything. `tracker rename ID "<name>" --why …` gives
a row the name its campus goes by (identity is company, place and state, so nothing
re-keys). `tracker point
"<name>"` goes and gets one named data center on demand — matching it to an
existing row (then `enrich`ing it) or building a fresh profile — instead of
waiting for the batch; add `--url` (repeatable) to read a link you already have
rather than searching for one. `tracker logic check` finds values that contradict
each other or themselves; `tracker logic resolve` settles them — by default a model
reads the articles behind the row, searches if they cannot settle it, and rules the
wrong citations out of the merge. It never assigns a field: a scalar is a cache of
the claim set, so an assignment is undone by the next `backfill derive`, and
superseding the claim is what survives. `--no-agent` gives you the keyboard,
`--auto` the mechanical repairs only. `tracker answers` scores the stored values
against a verified answer key, which says whether a change broke a value somebody
had already verified; `--against <snapshot>` lists every answer a change moved.
Whether the values the nightly loop *writes* are right is `tracker checks`: each
night 15 of its changes are drawn at random and a person judges them on the
console's Admin page, and the share judged right is reported with its interval.

Two of those commands now check their own work before writing. `sync` and `ingest
crawl` consult a model at the one moment a duplicate can be prevented rather than
reported: a row is about to be created, and a near-match already exists. It reads
the arriving article — the evidence no string comparison has — and routes the
citations onto the existing row when it is the same site. Unsure, or unable to quote
what it read, and the row is created exactly as before; `--no-verify-identity` turns
it off. And `enrich --agent` goes after the fields the harvest templates could not
reach, reporting a sentence in a document rather than a value, so what it finds
scores as `reported` and `capex` counts it.

`h200_equivalent` restates a site's capacity as accelerators, because megawatts
is what gets reported and compute is what people are actually asking about. It is
derived from MW at **1.3 kW per H200** (~770 per MW) and tiered `derived` — the
ratio comes from the H200's 700 W board, the DGX H200's 8.5 kW for eight GPUs
(1.06 kW per GPU of node-level IT load), and a 1.2 PUE for a liquid-cooled hall.
An article that states a chip count outright beats the conversion and carries its
own quote. A site nobody has sized stays empty rather than zero. `TRACKER_KW_PER_H200`
re-bases it; `tracker init` recomputes. It is deliberately *not* a thirteenth
tracked field, because "9 of 12" is quoted throughout.

The 12 tracked fields are the ones the PRD requires: project name, city + state,
operator, end customer, planned investment, planned and built MW, first announced,
current phase, latest progress, biggest blocker, expected online date — plus the
citations that support each of them.

Two of those twelve could not say enough on their own, and each now has a table or
an axis beside it rather than a wider column.

**`operator` is one string and a campus has several parties.** One party builds a
site, one owns it, one occupies it and one sells it power, and every article names
whichever it cares about — so the Abilene campus was stored four times, under
Crusoe, Oracle, OpenAI and "OpenAI/Oracle", each spelling minting its own dedup
key. `project_party` records who plays which role, with a quote for each, and
`tracker capex` attributes on it. `company` still means "who runs it": it is the
UNIQUE dedup key and nothing moves it. Each company the rows name is one record
(`tracker company`): its printed name, its kind, its parent and every spelling folded
into it, and a person can fold a spelling the rules miss. A role that has ended — a
tenant whose lease was rejected — is recorded with `tracker party end`, and the
former party is nobody's buyer on any page.

**Every statement is one row of one table.** A campus figure, a tranche's figure, a
party's role, a milestone and an obstacle each sit in `fact` with the same columns —
the value, its unit, the sentence, the citation, how far it can be trusted and whether
the campus shows it — rebuilt from the sources on every write
(`tracker export facts`, API `/v1/projects/{id}/facts`). The project page, the API's
per-field evidence and the export read each figure's sentence and rival claims from
it, so what is downloaded is what is shown; every committed write rebuilds the
campuses it touched, whichever command made it (`facts.follow`). And the relationships the
figures must keep are declared in `tracker/invariants.py`: the held ones are checked
on every write, which is refused if it would break one; the rest are reported on the
campus's page and counted in the morning report.

**`mw_planned` is one number and there are three kinds of megawatt.** The
computing load, the whole site's draw (10-30% higher), and a generator's nameplate
(several times higher) all arrive in one column. Each capacity claim now records
which one its own sentence says it is — read from the quote, never asked of a
model — and `unspecified` is both the honest majority answer and the point:
`tracker capex` discloses what share of the database has never said. See
[data quality](docs/data-quality.md).

---

## Quick start

```bash
tracker init
tracker ingest manual --json sample-projects.json --allow-placeholders
tracker list
```

```text
                              3 project(s)
+----+-----------+------------------+--------------------+--------------+----+------------+------+-----+
| id | company   | name             | location           | phase        | MW | investment | conf | src |
+----+-----------+------------------+--------------------+--------------+----+------------+------+-----+
|  1 | Microsoft | Fairwater        | Mount Pleasant, WI | construction |  - |          - |  0   |   1 |
|  2 | xAI       | Colossus         | Memphis, TN        | operational  |  - |          - |  0   |   1 |
|  3 | Crusoe    | Stargate Abilene | Abilene, TX        | construction |  - |          - |  0   |   1 |
+----+-----------+------------------+--------------------+--------------+----+------------+------+-----+
```

The MW and investment columns are empty because `tracker/seed/sample-projects.json` ships
with every figure as the literal string `PLACEHOLDER`. That is deliberate — see
[The seed file](docs/design-decisions.md#the-seed-file). The confidence column is
`0` for the same reason: a placeholder URL is not a citation, so it earns nothing,
which is what stops a real project inheriting trust from a fake one.

Then the real loop, which needs one API key — or a local Ollama model instead,
`--llm-provider ollama` on any command that spends LLM calls — see
[Ingesting](docs/ingesting.md):

```bash
tracker tui           # all of the below, on screen, in six panes
tracker discover      # poll news feeds, queue candidates
tracker news          # search the news for every campus and builder that is due (`news report`: how it came in)
tracker ingest queue  # read what was queued: the tracked fields, gated on quoted evidence
tracker gaps          # see what is thin
tracker coverage      # which operators we hold no rows for at all
tracker users add you@example.com   # who may read the console (and `users admin`, `edit`, `disable`…)
tracker watch add xAI --user you@example.com   # what you want to be told about
tracker digest --user you@example.com          # what changed on it, good and bad
tracker notify send   # everyone's 8 a.m. email: what is new, or what Monitor shows
tracker serve         # the same dataset as a live console
```

With no account the console opens straight away, which is right on loopback. Once
one exists, a stranger at `/` gets a short public front page and the console waits
behind `/signin`; anyone can ask for an account at `/register`, and a forgotten
password is reset at `/forgot`. See
[Before signing in](docs/console-and-export.md#before-signing-in).

`tracker sync` is the one command for all of it: discover → prospect → extract →
refresh → enrich → settle → list. A bare run does the cheap five and `--full` does
every phase, because the two that hunt for what is absent — `--prospect` for
operators we have no rows for, `--enrich` for rows that are thin — are the two that
can spend without a ceiling in sight. See [Ingesting](docs/ingesting.md).

`sync`'s own `settle` phase only recomputes — `derive` plus a confidence rescore.
Everything that *settles an open question* is a separate command, and the nightly
loop is what runs them in dependency order: dates before derive (a merge tiebreak
falls back to crawl order without them), geo before duplicates (a merge rail needs
coordinates to fire at all), and the one step that deletes rows behind a verified
`VACUUM INTO` snapshot. Each round ends with `tracker clean --snapshot --since 1`, so
consecutive rounds and nights are comparable.

[`scripts/overnight.sh`](scripts/overnight.sh) starts it, and
[`tracker/overnight.py`](tracker/overnight.py) is the loop itself — the phases,
their order and the argument for it, the ceilings and the stop rules, tested with a
stub in place of each command. The shell keeps only what the deployer has to see (the
lock, whose pid must be a process named `overnight.sh`), `--status`, the wait for a
deploy already running, the night's spend ledger and the log — and the night's own
copy of the code: it exports the commit it starts on into `~/dev/tracker/night/` and
runs every phase from there, so a deploy during the night changes the console and not
the night (`CLAUDE.md` §1 has the deploy rules that go with it). It loops
until two consecutive rounds fail to reduce any count, because neither backlog is a
queue that drains — ruling a claim out re-derives a row and can raise a finding
the old value hid, and merging changes the survivor's claim set and can match a
third row. Ceilings on hours, rounds, **yuan** and tokens, a `VACUUM INTO` snapshot
before the first merge, and one run at a time. The money ceiling is tonight's share
of a month by default (`python -m tracker.spend allowance <ledger directory>`). Other
work shares the OpenCode Go plan, so the tracker keeps to 85% of its $100 month.
Since 2026-10-31 the share is read from Go itself: its usage endpoint
(`<opencode_go_base_url>/usage`, the Go key) reports how full the account's month,
week and five hours are. Tonight gets the smaller of two rooms, spread over the nights
left before Go's month resets:
- what is left of the tracker's 85%, by its own ledgers since the month began;
- what is left of 95% of the whole account in the month and the week, so other work
  on the plan is never squeezed out.

Go's month resets and keeps nothing, so a quiet stretch is spent before it ends, never
more than ¥45 a night. On OpenKodo (`tracker provider openkodo`, see
`docs/ingesting.md`) the same arithmetic reads OpenKodo's own meter, with the plan's
month, week and five hours sized from its reply, and the tracker plans to 95% of it,
since nothing else runs there: about ¥27 a night on its $120 month. Only the calls
OpenKodo answered count against it. The ledgers price calls as Go does: $10.04 for a week Go put at
25% of $40, measured 2026-10-31. When Go cannot be read, a night gets a thirtieth of
the month from the ledgers, ¥20.12, less a seventh of whatever the last 29 days spent
over their share. The ledgers count the daytime too: a command run by hand and the
console's AI panels write `data/runs/daytime-YYYYMM.spend` beside the nights' ledgers.
The night's log opens with the ceiling and where it came from. `--cny N` sets a flat
ceiling instead. It is
checked before every paid phase, and inside each one too: a command reads
`TRACKER_SPEND_CEILING_CNY` (and `TRACKER_SPEND_CEILING_TOKENS`; unset is no ceiling)
and asks `tracker.spend.ceiling_reached` before every item or wave it starts — every
judgement pass and the crawl's article reads — so a pass that begins under the
ceiling stops near it, keeps what it did, and prints `spend ceiling reached`. It
counts every paid model call: each one
appends a line to the night's spend ledger (`TRACKER_SPEND_LEDGER`, which the script
sets), `tracker/spend.py` prices it at the published rate for the hour it was made,
and the morning report breaks the total down by command and stage. The line also names
the page or the campus the call was about ([its columns](docs/ingesting.md#what-a-call-costs-and-when-it-costs-double)).
The ceiling also
goes to every command the night runs (`TRACKER_SPEND_CEILING_CNY`,
`TRACKER_SPEND_CEILING_TOKENS`), so a paid pass can stop where the ledger reaches it
rather than at the end of the pass. A token ceiling
could not do this job: nine tokens in ten are cached prompt at a fiftieth of the
price, and 93% of the money is the reply, so 25M tokens was anything from ¥20 to ¥31.
Web searches are another bill — prepaid Serper credit, about ¥0.007 each — bounded by
`--search-cap` rather than the money ceiling, and the morning report prices them
beside the model spend: on 2026-10-19, 780 searches came to about ¥5.54 against
¥9.89 on models (`python -m tracker.spend summary <ledger>` puts both on one line).

**Every night runs the fixed schedule** (since 2026-12-20). From 11-05 to 12-19 a model,
the loop director, chose every other night's steps; over those six weeks it did no
better than the fixed schedule, and its forecasts of each step's yield were no better
than a lookup of past results, so it is off by default. `--mode auto` on `overnight.sh`
brings back the alternation and `--mode director` a directed night. On such a night the
model chooses; code decides whether the choice is allowed, runs it as the same
commands, and measures it. Every ceiling stays in code, a referee clamps sizes, keeps
the order rules, adds the night's floors and never lets effort drop on a step that
rules on published values, and a director that fails — or a round that loses answers
in the answer key — hands the rest of the night to the fixed schedule. Every night
records what each step cost and produced (`data/runs/steps.jsonl`). See [The loop
director](docs/loop-director.md).

**Each search pass runs once per test group of rows** (since 2026-12-20), so a change
to a pass can run on group A while group B keeps today's rule; the morning report's
"the test groups" section compares the two on values found per yuan, night by night.
Each pass records which rows its finds came from (`fill-outcomes.jsonl`); the next
night a random sample of those finds is re-read to see which held (`survival.jsonl`);
and group A's passes take their rows in the order of what rows like them have yielded per
yuan, a third of them kept for campuses no pass has ever worked on, while group B's keep
their own (`tracker director ranking` shows the table). A pass is held below the night's
money ceiling by what the re-read after it needs, is not run once the night's searches or
the search credit are gone, and stops for the rest of the night when its reading made a
verified answer wrong. See [enrich](docs/workflows/enrich.md) and the `TEST GROUPS`,
`MONEY KEPT FOR UPKEEP`, `NO SEARCHES, NO SEARCH PASS` and `THE PAUSE` sections of
`tracker/overnight.py`'s docstring.

**A model reviews each night after it ends.** After the morning report it reads what
the night did — every value it changed, read once for how likely it is to be wrong, each
step's cost and result, the accuracy check, the audit's findings, the spot checks a
person judged — and writes a note of five to ten sentences, flags five values that look
wrong and that none of those lists holds, and may propose rules. It reads the database
read-only, on ¥1 a night of its own (`--no-review` turns it off), and changes nothing
unless a person has said they review its work weekly (`tracker analyst review on`):
then it may make three small changes that expire after three nights unless confirmed.
`tracker analyst show` prints the latest review; see [The morning
analyst](docs/morning-analyst.md).

**A night's log and its snapshot are both kept, and kept small.** The log,
`data/runs/overnight.log`, holds the current month: the first night of a month moves
the ones before it into `overnight-YYYYMM.log` beside it, and `tracker loop` and the
status page read those too. The snapshots, in `~/dev/tracker/backups/`, are never
deleted; a night's last act is to compress the ones over two weeks old to about a
quarter of their size, each only once its copy has been read back and found identical
(`tracker/snapshots.py`). Every command that takes `--against` opens a compressed one
by the name it was taken under. For anything else, unpack it first with `gunzip -k`,
which leaves the compressed copy where it is.

A command that spends refuses to start in DeepSeek's peak hours (09–12 and 14–18
Beijing time, Monday to Friday), when every call costs double —
`TRACKER_PEAK_GUARD=off` in front of it pays the peak rate on purpose, and
`--llm-provider ollama` is never refused. The console is not affected.

```bash
tmux new -s tracker
caffeinate -i scripts/overnight.sh --hours 10
# ctrl-b then d to detach; `tmux attach -t tracker` to come back
```

`tracker loop` draws where the latest night has got to, on the host: money, tokens,
searches, time and rounds used as meters against the night's ceilings, the night as a
line of time coloured by the phase that was running, the work left against the start,
each round's time, cost and effect, the phase under way, and the nights before it
(`--watch 30` redraws every 30 seconds; `--json` for scripts; `--palette 256` if the
colours come out wrong on a terminal without 24-bit colour).
`scripts/overnight.sh --status` prints the raw round lines from any other shell, with or
without a venv, and `scripts/overnight.sh --help` lists every option (the same as
`python -m tracker.overnight run --help`). Each round runs the free phases, then `audit` (a T1 gate, and cheap),
`risks`, the logic and duplicate agents, and — in the first two rounds
(`--enrich-rounds`) — `enrich`, the most expensive rung and the only one that can move
a row held at T1 by `fields_present`, pointed at the rows below T2 (`enrich --t2`); the
second round takes rows the first did not ask about (`enrich --fresh`). A fixed night
goes on enriching fresh rows in later rounds while the pass before filled at least
five values, instead of stopping with hours and money unspent.
Before it, a smaller enrich pass looks for the opening date and planned capacity of
campuses being built or permitted that lack one (`--pipeline`, default 45 campuses
and 180 articles), largest first: without a date a campus is missing from the
supply chart and can never be flagged as late.
The first round also reads the news and adds campuses (`--discover`, default 1350): it
polls the feeds, which costs nothing, and reads that many queued articles through
the crawl's identity check (`ingest queue --new-first`). A model reads
their headlines first and sets aside the pages about a place abroad (`--no-screen` to
skip it): measured on past reads, the one kind that loses next to no campus. Pages on a
publisher that has refused every read lately — its last four pages tried, on two days or
more, once the fetch ladder had its turn, with none read since — are set aside unread
too, about one read in seven on the nights to 10-28; once a week one of its pages is read
first, so a publisher that relents, or that DeepSeek's fetch can read once its account
has a balance, comes back with its pages ([how](docs/workflows/sync.md#a-publisher-that-refuses-every-read-is-learned-not-listed)). Everything
published within the email's two-month window goes first, so what the email reports is days
old rather than weeks; then articles naming no tracked campus; the most promising headline
first within each. A new page whose text looks unlikely to give anything is set aside
unread, about one news page in five, and the night learns from the one in twenty it reads
anyway what that costs ([the page score](docs/page-score.md)).
Enrich reads for one row and creates none, so without this step nothing in the loop
added a campus. Right after it, the first round reads the saved pages that may state a
rule for a place rather than one campus — a state's permit pause, a town's ban — one
model call each (`--conditions`, default 150, `0` to skip; [conditions](docs/conditions.md)).
Which campuses each rule reaches is matched by code, free, in every round's free phase
and once more before the morning report, whose line on it says how many pages were
read, how many rules kept (and new), and how many campuses a rule newly reaches.
The first round also asks publishers for the dates of up to 150
undated articles (`--dates`; one plain request each, newest first, never the same page
twice in 90 days) and SEC for the filing date of every undated filing, which no page
states (one request a company, outside that 150), and re-reads up to 180 cached articles
that an older extraction prompt last read (`--reread`, about ¥2.4), so a tightened gate
reaches rows written before it. A change to the gate itself does not change the prompt,
so it has its own re-read: up to 180 cached articles holding a value, milestone or party
the gate refused before its last revision (`--recheck`, about ¥3.6), each taken once.
A round counts as progress only when a count falls below the lowest it has been that
night, so counts that wobble up and back down end the night instead of prolonging
it. The per-item judgements run at `high` effort (`--judgement-effort`), or on the
local model with `--local-judgement`; one night at `low` made two of its three audit
decisions wrong. Before its report the loop lists every value lost with no ruling
behind it, such as a re-read that left a field out (`tracker losses`); it puts none
back by itself, because a newer reading may drop a value on purpose — see
`docs/data-quality.md`. The morning report ends
with every value the night changed, each with the sentence behind it
(`tracker changes`), then draws 15 of them at random for a person to judge
(`tracker checks draw`), and `tracker logic rule-out` takes back a claim a person
finds wrong. No decision holds forever: each ruling records when and by whom, and the free
step's `tracker logic expire` reopens a verified answer or a superseded ruling once a
report published after it says the figure changed. The same step rules out a later
article that merely repeats a capacity or investment figure already ruled a misreading
on that campus.

If the model provider stops answering, the step running waits for it, up to twenty
minutes and never past the night's end, instead of failing its queue call by call
([when the provider stops answering](docs/ingesting.md#when-the-provider-stops-answering)).

What a night costs, measured on the six nights to 2026-09-29, before these changes:
¥9–34, ¥23 on average, 86% of it enrich re-reading unchanged articles for rows it
could not improve. `python -m tracker.spend report <ledger>` prices any night's
ledger the same way the morning report does.

Sized from measurement, and re-measured after the first run: ~77k tokens a
finding, with **70% of the prompt served from the provider's prefix cache**. That
last number is why `agent.run` only ever appends to its conversation — an edited
prefix cannot hit, so the obvious "shorten old messages" saving reverses. The
first run cost ~221k a finding before the reasoning-effort tier was split out
(`TRACKER_DEEPSEEK_AGENT_EFFORT`). Later rounds cost less again. An answered finding
is recorded in the row's notes. A question a model looked at and could not decide is
recorded with a hash of what it was shown: a pair or a finding the agent left alone, a
refused ruling, an audit finding, an unclear obstacle, an obstacle with no article to
read. It is not asked again until that evidence changes or a month passes
(`tracker/declines.py`; `--again` on each command asks anyway). A look that failed —
the call, its reply, the search — is held for the night only. The enrich agent's
fields nobody has published are the same idea, kept in the row's notes by
`tracker/attempts.py`.

Every paid judgement pass — `duplicates resolve`, `audit resolve`, `risks confirm`,
`logic resolve`, `tranches review`, `conditions read` and the comparison of rules after
it, and enrich's settle and agent steps — runs through
one loop, `tracker/judged.py`: each answer is committed as it lands, one item's
failure is rolled back while the rest go on, the money ceiling is asked before each
wave, and the model calls overlap — `TRACKER_LLM_CONCURRENCY` at once (one for a local
model), never two about the same row at a time.

Asking publishers for dates (`tracker backfill dates --refetch`) is the one free phase
that is not cheap —
60 publication dates are readable straight out of the URL path and 965 need one
HTTP request each — and **measured on the live database it is not worth running**:
a 150-page tranche fetched 150 and wrote **0** dates, because 145 of those pages
state no date this tool can read. It stays for the day that parser improves; do not
reach for it expecting dates.

Two things about dates that are easy to assume and wrong. Filling them does not
change a single merge outcome until `TRACKER_MERGE_BY_PUBLICATION_DATE=1` — the
tiebreak still ranks on `fetched_at`, deliberately, until `logic conflicts` has run
and been measured. And refetching does **not** warm the article cache: only the
crawl path writes it.

The loop is resumable: every phase skips findings already answered on their row, so
running it again works the backlog down rather than re-asking. Expect
roughly a quarter of suspected duplicate groups to fold and the rest to be parked
or left — of the 47 measured, 28 are city-vs-county and 8 are name-overlap, and
`dupresolve.merge_blocked` refuses both unattended by design.

## The three ideas

Everything on screen is shaped by these, and they are also in the reader
documentation the console's **Help** button opens (`/help`).

**A model's answer is not a fact.** Every stored value carries a tier saying what
it rests on: `reported` (a verbatim sentence in a fetched article, checked against
that article), `derived` (a Census lookup — deterministic, but nobody said it),
`unconfirmed` (待确认 — extracted and unquotable, kept but never counted),
`inferred` (a model's judgement), `defaulted` (nobody said anything and the column
is NOT NULL). Absence is a fifth answer, and it is often the correct one.

**Progress is five tracks, not one ladder.** Site control, permits, power,
construction, commercial. A campus can own its land outright and be four years
into an interconnection queue. Power is never inferred from the others, because
building ahead of grid connection is normal and a finished shell waiting on a
substation is the most valuable signal here.

**Confidence is recomputed, never stored,** and one source can never reach 3
however authoritative — independence is counted by domain.

**"New" means newly reported, not newly found.** A crawl reads one article and
imports a project's whole back-history, so stored milestones run from 1997 to 2040
while the rows themselves arrived last night. `tracker digest`, the console's
Updates and Monitor pages and the morning email all keep only what was *reported* in
the last two months — the article's publish date, else the fact's own date, else
the day we stored it — and drop a milestone its own article is only recalling from
over a year before. An article from 2015 that the crawler found yesterday is not an
update anywhere. `tracker/feed.py` has the measurement.

**Coverage is a question the sources cannot answer.** Discovery finds what was
published, so an operator nobody wrote about last month is indistinguishable from
one that does not exist. Measured here: 300 projects, 102 company spellings, and no
Nebius row at all. `tracker/seed/operators.toml` is the checked-in opinion about who ought
to be here, and it is the only thing in the system capable of noticing an absence.

## Documentation

This file is the tour. The detail lives in [`docs/`](docs/README.md):

| | What |
| --- | --- |
| [Ingesting](docs/ingesting.md) | The API key, the one-command loop, the operators we are missing, depth versus breadth, operator press releases, optional search, SEC filings |
| [Sources and feeds](docs/sources-and-feeds.md) | Which publishers are worth crawling, what discovery costs, and the command that acts on the measurement |
| [Data quality](docs/data-quality.md) | Numbers that cannot be true, contradictions, three kinds of megawatt, and what each stored value actually rests on |
| [The judge](docs/judge.md) | The small model on the host that reads both sides of a replaced value before the nightly check decides whether it waits: what it is worth, and how to teach the next one |
| [What duplicates look like](docs/duplicate-shapes.md) | Measured against hand-merged pairs and model-ruled-out pairs on production — which detection rules actually catch a duplicate, and which don't |
| [Known limitations](docs/known-limitations.md) | What this gets wrong or cannot yet say, each dated and marked open or fixed. Read it before trusting a number |
| [Backfill and gaps](docs/backfill-and-gaps.md) | Finding thin data and filling it — capacity blocks, county and coordinates |
| [Analysis](docs/analysis.md) | Who is buying the capacity, what could stop these projects, slippage |
| [The terminal interface](docs/tui.md) | `tracker tui` — the six panes, why the run pane cannot fall behind the CLI, verifying it over ssh |
| [The console, and exporting](docs/console-and-export.md) | The live console, accounts (sign-up, invites, approval), driving it without a browser, publishing it, the reader documentation it serves, the public API, the status page |
| [The loop director](docs/loop-director.md) | The model that chose every other night's steps until 2026-12-20, off by default since and why: what it may and may not do when asked for, the referee's rules, how it fails safe, and the per-step record every night keeps |
| [The morning analyst](docs/morning-analyst.md) | The model that reads each night after it ends: what it reads, what it may do and the three small changes it may make once a person reviews weekly, how its flags are checked without a person, and the three past incidents it must diagnose before it is trusted |
| [Command workflows](docs/workflows/README.md) | The four commands that are pipelines, not operations — `enrich`, `sync`, `duplicates`, `logic` — each with a full-page diagram of its stages |
| [Architecture](docs/architecture.md) | How the CLI, the database and the console fit together |
| [Design decisions](docs/design-decisions.md) | Why it works the way it does, and where it diverges from the PRD |
| [The crawler](docs/crawler.md) | For publishers who see `dc-tracker` in their logs: what it requests, how often, what it keeps, and how to have it slowed or stopped |
| [Government sources](docs/government-sources.md) | Four routes to bulk permit data, all measured, all rejected — read before going looking |

## Install

Requires Python 3.11+. Developed and tested on 3.13.2 on Windows 11.

**To use it**, from anywhere — the migrations, the seed files and the prompts all
ship inside the package, so there is nothing to be standing next to:

```bash
pipx install "git+<this repository>"
tracker init
tracker paths          # where it put the database, and why there
```

Data goes in a home directory this installation owns: the checkout, if the package
was installed from one, and otherwise the platform's user-data directory
(`%LOCALAPPDATA%\tracker`, `~/.local/share/tracker`, `~/Library/Application
Support/tracker`). `TRACKER_HOME` overrides it, and two homes are two databases:

```bash
TRACKER_HOME=~/dc-data tracker list
```

**To work on it**, an editable install, which is what the production host runs. The
package then sits inside the checkout, so `tracker paths` reports that checkout as
home and the database is the one already in `data/` — unchanged from before this was
a package.

PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

Git Bash:

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
```

`requirements.lock` pins the full transitive set for a reproducible install
(there is no uv or poetry on this machine); `pyproject.toml` holds the supported
ranges. Regenerate the lock after any dependency change:

```bash
.venv/Scripts/python -m pip freeze --exclude-editable > requirements.lock
```

`textual` comes with the base install because `tracker tui` is one of the three
interfaces, not an add-on. It is still imported lazily, so an environment without
it keeps every other command working — see [the terminal interface](docs/tui.md).

Four optional extras, none required:

- `.[iso]` adds `openpyxl`, for the ISO queue exports that ship as XLSX rather
  than CSV. The loader reads CSV and JSON without it.
- `.[impersonate]` adds `curl_cffi`, which presents a browser's TLS fingerprint. It is
  asked, with no flag, for a page that answered 503 or came back nearly empty. It was
  added in August 2026 for hosts that answered 403 to `httpx` and 200 to `curl` for the
  same URL, and read 338 pages that month; by December those hosts refused it too, 24
  pages in two months, so it is no longer asked about a 403 (below).
- `.[browser]` adds Playwright, the last escalation rung: a real headless Chrome
  for pages that assemble themselves with JavaScript (an Applied Digital campus
  update is 74 characters of prose over HTTP and 4,090 in the browser). Download
  Chrome's headless shell, about 150 MB, into the checkout's ignored `.cache/`:
  `PLAYWRIGHT_BROWSERS_PATH=.cache/ms-playwright python -m playwright install
  --only-shell chromium`. Used automatically once installed, only for pages both
  cheaper rungs fell short on, and only where the site's `robots.txt` permits this
  crawler; for a page answered 403 only when asked for with `--browser`. `.[crawl]`
  (Crawl4AI) still works where it is the one installed.
- `.[reader]` adds `readability-lxml`, which is what the console's sources page
  uses to show a cited article. Ten of the fifteen most-cited publishers refuse to
  be framed, so the modal extracts the article from their HTML and renders it
  here, with the sentences the database quotes marked in it. Purely display —
  nothing in the pipeline reads it, and without the extra the modal falls back to
  the stored text.

**Escalation is a ladder, cheapest rung first**, the same ordering `enrich` uses
for its harvesters: plain HTTP, `curl_cffi`, the browser, then DeepSeek's Fetch tool. A
page climbs it when it answers 503 or comes back as a shell.

**A 403 goes straight to the last rung.** In August 2026 the two middle ones got past
firewalls that refused `httpx` on hosts whose `robots.txt` permits us (`entergy.com`,
Meta's investor site). Of 6,032 pages answered 403 from November to 2026-12-23 they read
39, at seconds a page and two more requests to a site that had said no, while the last
rung read 1,872 — so they are passed over (`fetch.REFUSED_STATUS`), and where there is no
last rung the page stays refused.

**The last rung is DeepSeek's Fetch tool**, whenever a DeepSeek key is set
(`TRACKER_DEEPSEEK_FETCH=0` turns it off). DeepSeek requests the page from its own
servers and returns its text. It is never asked about a page `robots.txt` refuses
us, and a site marked closed never reaches it. On 2026-10-19 it read one of four
local-news pages Cloudflare, CloudFront and Varnish refused every client of ours.
It is billed to the DeepSeek account, 5 yuan per 1,000 pages it returns, so that
account needs a balance; model calls never spend it, since every one goes to OpenCode
Go (`TRACKER_RESERVE_WHEN=always`). With no balance, the first refusal stands the rung
down for the run. A page is sent to it once, ever — the answer is remembered, so a
page it could not read is not paid for again each night it is retried — and never a
subscriber's page (bizjournals, Bloomberg, the NYT, the FT, …), whose text would be
the teaser our own clients already got. Nor for a page's publication date, which its text
never carries (`backfill dates`). Each page is a line in the night's
spend ledger, apart from the model's money, and the morning report prices the pages
beside it. A publisher that has refused every read lately is learned and its pages set
aside (`tracker queue unreadable` lists them); one of its pages is read once a week through
the ladder, so within about a week of the account being topped up, every such
publisher the fetch can read is back with its queued pages.

Nothing here defeats an access control, and the distinction is the whole
justification: those sites' `robots.txt` files permit crawling —
`investor.atmeta.com` says `Allow: /` with `Crawl-delay: 10` — so an over-broad
WAF rule is not a policy. Where a site genuinely refuses crawlers, as
DataCenterDynamics does with Cloudflare bot management, it is left alone — see
[Ingesting](docs/ingesting.md). Since 2026-10-02 `lailluminator.com` is one of
those: it and the rest of the States Newsroom network put a Cloudflare challenge on
every page, which no rung of this ladder gets past, so their feeds are marked
`closed` in `tracker/seed/feeds.toml`.

### Running `tracker` from anywhere

Launcher scripts in a directory already on your PATH make `tracker` available from any directory:

- `tracker.cmd` for cmd.exe and PowerShell
- `tracker` for Git Bash

Both call the project's own virtualenv, so the CLI works without activating it and
without putting that venv's `python`/`pip` on PATH where they would shadow the
system interpreter. Both also default `TRACKER_DB` to the project's database —
otherwise `tracker list` run from elsewhere would resolve `data/tracker.db`
relative to the current directory and create a stray empty database instead of
showing your data. An exported `TRACKER_DB` wins over that default, and `--db`
wins over both.

Assets that ship with the code (`tracker/migrations/`, the prompt files, the article
cache) are located relative to the installed package rather than the current
directory, which is what lets `tracker init` work from anywhere.

## Test

```bash
.venv/Scripts/python -m pytest -n auto
```

**Or on the production host's faster CPU**: lint here, every test there, in a
sandbox that cannot reach production's files, its services or the internet. It
proves that before each run:

```bash
.venv/Scripts/python scripts/remote_suite.py
```

It sends the working tree as `git add -A` would see it, uncommitted changes
included, and streams the host's output back. `-- --lf` reruns what failed there, and
`--attach` and `--stop` follow or end a run in progress.
[Testing on the host](docs/testing-on-the-host.md) has the whole flow and its guards.

4,730 tests. `-n auto` (pytest-xdist) spreads them over every core: about 70 seconds on
a 16-core machine, against five and a half minutes in one process. No single test is
the cost — the slowest takes 5 seconds and the average 69 ms — so running them side by
side is the only large saving. Leave `-n` off for one file or one test, where starting
the workers takes longer than the tests. **A fresh clone with no API key and no network access
must produce a green run.** Tests that would hit the network or spend DeepSeek
tokens are marked `network` / `llm` and deselected by default; run them
explicitly with `-m network` or `-m llm`. An unmarked test that reaches for the
network anyway fails and names the host: `tests/conftest.py` refuses every DNS
lookup and connection past loopback, with the proxy variables cleared so a local
proxy cannot hide one. Each test also runs with a temporary `TRACKER_HOME`, so no
cache it writes lands in the checkout for a later run to be served.

The coverage gate the PRD asks for:

```bash
.venv/Scripts/python -m pytest --cov=tracker.normalize --cov=tracker.confidence --cov-fail-under=80
```

Both modules sit above 90%. Lint and format:

```bash
.venv/Scripts/python -m ruff check . && .venv/Scripts/python -m ruff format --check .
```

---

---

## Known gaps

- The 30 required projects are not populated. `tracker verify` measures the gap,
  and `tracker discover` now supplies candidates to close it.
- **Discovery finds articles, not projects.** It surfaces what the feeds publish
  *now*, so a project announced three years ago will not appear unless an outlet
  writes about it again. `tracker prospect` and `--deep` reach back for it;
  otherwise backfilling older projects needs hand-supplied URLs or the ISO queue
  path.
- **The roster is hand-written, so it goes stale by itself.** `tracker/seed/operators.toml`
  covers the operators known when it was written; a company founded next quarter is
  absent until somebody adds it. `tracker coverage` prints the reverse gap —
  companies in the database that no entry claims — which is the mechanism for
  growing it, but nothing proposes new entries on its own.
- ERCOT and CAISO column names in `iso_maps.py` are unverified assumptions;
  PJM's and MISO's are taken from their real exports. A wrong guess fails loudly
  via `assert_headers` rather than ingesting nothing, and `--map-override`
  corrects a rename without a code change.
- The crawl path has been run live against a provider, not only fixtures: an initial
  live run surfaced four defects (fixed in `de4821c`), and `tracker enrich` was
  verified live on project #93 (OpenAI Stargate, Abilene).
- `project.country` is a dead column in v1 (`CHECK country='US'`), kept for
  forward compatibility. No CLI filter exposes it.
