# Ingesting

Getting articles in: the API key or a local model, the one-command loop, the operators we are missing, depth versus breadth, operator press releases, optional search, and SEC filings.

Part of the [dc-tracker documentation](README.md).

---

## Setting the API key

Only the commands that read articles with a model need it — `ingest crawl` and its
siblings below, `sync`, `enrich`. Copy the example file and fill in one line:

```bash
cp .env.example .env
```

```
TRACKER_DEEPSEEK_API_KEY=your-key
```

`.env` is gitignored, and it is read by **absolute path** — so it applies no
matter which directory you run `tracker` from. Note the `TRACKER_` prefix: every
setting this tool reads carries it. `TRACKER_DEEPSEEK_API_KEY` and
`DEEPSEEK_API_KEY` are not the same variable, and only the first is read.

Keys come from `platform.deepseek.com` and work against the single host
`https://api.deepseek.com`. There is nothing else to configure.

> **Moved off MiniMax.** `TRACKER_MINIMAX_*` variables are no longer read by
> anything. A leftover MiniMax key in `TRACKER_DEEPSEEK_API_KEY` returns HTTP 401,
> and the error says so rather than leaving you to guess.

`tracker ingest crawl --check` verifies the key in one cheap call, before you
spend a run's worth of fetches.

### A reserve for when the balance runs out

```
TRACKER_OPENCODE_GO_API_KEY=your-opencode-go-key
```

[OpenCode Go](https://opencode.ai/docs/go/) serves the same DeepSeek models through
the same kind of API. **Since 2026-10-19 every model call goes to it**
(`TRACKER_RESERVE_WHEN=always`, the default): DeepSeek's own account pays only for
DeepSeek's Fetch tool, the last rung of the fetch ladder, so a model call must not
spend its balance, and without a Go key one refuses rather than fall back. The rules
below apply with `TRACKER_RESERVE_WHEN=low_balance`. **Each command asks DeepSeek's balance endpoint once** — it is
free — and starts on Go when the balance is below `TRACKER_DEEPSEEK_MIN_BALANCE`
(default ¥1) or DeepSeek says the account cannot be used. It used to go there only
after DeepSeek refused a call with HTTP 402, so on an empty balance every command of
a night opened with a failed request, and a balance of ¥0.73 is not empty: it
answers until it runs out part-way through. A 402 still moves a command that runs
out mid-way, for the rest of that command; a rate limit or a server error is retried
on DeepSeek as before. Each new command asks again, so topping up takes effect by
itself, with no setting to flip back. `TRACKER_RESERVE_WHEN=empty` restores the
oldest rule, DeepSeek until a 402.

### OpenCode Go or OpenKodo

```
TRACKER_OPENKODO_API_KEY=ok_live_…
tracker provider openkodo     # or: tracker provider opencode
tracker provider              # which one, its model, how full its windows are
```

The reserve can be either of two subscriptions to the same DeepSeek model:
OpenCode Go, or OpenKodo's Go plan. Both take the same OpenAI-style request and
meter it at DeepSeek's own price, so a switch changes only the address, the key, the
model id and the usage meter the nightly budget reads. `tracker provider` makes it by
rewriting the one `TRACKER_PLAN_PROVIDER` line of `.env`, and refuses a subscription
with no key there; a command already running keeps the one it started with.
`TRACKER_PLAN_PROVIDER=openkodo` in the environment switches a single run.

OpenKodo was added on 2026-12-15, the day OpenCode Go moved its `deepseek-v4.1-flash`
to DeepSeek's 1214 build under an unchanged name. OpenKodo's ids name the build
(`deepseek-v4.1-flash-1214`, `TRACKER_OPENKODO_MODEL`), so a new build is a change to
that line rather than something that happens to the night unannounced. On one real
article the same day it found the same rules as Go, at 183 tokens a second against
Go's 76, and charged $0.002289 -- Go's price table to the micro-dollar, so the spend
ledger prices both alike. The tracker has OpenKodo's plan to itself and plans to 95%
of its $120 month (`tracker.spend.OPENKODO_SHARE`); its week is $30 and its five
hours $20, read from the plan's own usage reply rather than written here.

The peak-hours guard below holds a run on the reserve as well: OpenCode Go doubles
its price in the same hours (its pricing page, checked 2026-10-18). Until then a run
the reserve would answer was let through.

Without a reserve, an empty balance ends a night where it happens: every call
after it fails the same way, and the loop stops with the rest of its work undone.
With one, the night finishes on Go, and the spend ledger names the model that
answered (`deepseek-v4.1-flash` by default, `TRACKER_OPENCODE_GO_MODEL`), so the
morning report shows which calls went there. Go caps spending per model by the
month, the week and five hours; a full overnight loop is about $5 at its
off-peak rates, well inside the five-hour cap. When the reserve is exhausted too,
calls fail as they did before there was one.

**Go says it is meant for coding agents, and this is not one.** Its docs ask every
client for typical coding-agent traffic, a user agent naming the client, and a
session ID per conversation, and say traffic is monitored for abuse. Without the
session header it refuses the request outright. The tool sends a session ID per
command and identifies itself as `dc-tracker/<version>`; it does not pretend to be
anything else. That is a known risk the operator chose to accept: a night of
article reading does not look like a coding session, and an account Go flags is
the operator's own Go account.

## Or a local model, on any command that spends LLM calls

Every command that costs LLM calls takes the same flag:

```bash
tracker sync --llm-provider ollama          # this run, free and local
tracker enrich 93 --llm-provider deepseek   # this run, the API — the default
tracker ingest crawl --check --llm-provider ollama   # verify the local side
```

The local provider is an [Ollama](https://ollama.com) server —
`TRACKER_OLLAMA_BASE_URL`, loopback by default — serving the model named by
`TRACKER_OLLAMA_MODEL`. Setting `TRACKER_LLM_PROVIDER=ollama` in `.env` makes it
the default for every run on that machine, including the console's briefing
panels, which have no flag of their own.

**DeepSeek stays the default deliberately.** Stored values carry no record of
which model produced them, so a silent switch of model is a quality change
nothing downstream can detect. Going local is a decision — per run with the
flag, per machine with the setting — never an accident.

Three things behave identically whichever provider answers, because they live
outside the provider: the JSON contract (parse → repair → validate → one
corrective retry), the thinking filter (a local model's `<think>` deliberation
is stripped the same way DeepSeek's `reasoning_content` is), and the tier
policy (extraction and `infer` reason, the drawer's briefing does not — on
Ollama the effort dial collapses to think-or-not).

The tiers, and why there are five: extraction runs at `high` because it is every
article; `infer` at `max` because it is one call per project; the agent loop at
`high` because it is nine to twelve calls per finding; the per-item judgements —
`risks confirm`, `audit resolve`, `logic conflicts`, enrich's settle step — at `high`
because each is one call per obstacle, finding or field, up to a hundred a round
overnight (`TRACKER_DEEPSEEK_JUDGEMENT_EFFORT`); and the drawer's briefing not at
all, because a person is waiting for it.

Two Ollama-specific settings are worth knowing about, and one is load-bearing.
`TRACKER_OLLAMA_NUM_CTX` (default 32768) rides on every request because
Ollama's own default context is a few thousand tokens and **input beyond it is
truncated silently** — an extraction would quietly read half the article and
the evidence gate would reject quotes the model never saw.
`TRACKER_OLLAMA_TIMEOUT_S` (default 600) is far above the API's, because a
local model generates at tens of tokens a second and a timeout that fires
mid-generation wastes everything already computed. A local reply is also held to
that context window, the one reply limit left (see the next section): here the prompt
and the reply share it, and a reply that outgrows it pushes the instructions out.

The flag is named `--llm-provider`, not `--llm`, because `--llm/--no-llm`
already means "let a model decide at all" on the three resolve commands — the
name predates there being more than one model to choose.

One caveat worth saying out loud: the tracked-field prompts were tuned against
DeepSeek. A local 27B is capable of them, but nobody has measured its
extraction accuracy here — run a few articles with `--llm-provider ollama
--dry-run` and read what comes back before pointing a whole `sync --full` at it.

**One tier can go local on its own.** `TRACKER_JUDGEMENT_PROVIDER=ollama` sends only
the per-item judgements — `risks confirm`, `audit resolve`, `logic conflicts`,
enrich's settle step — to the local model, and leaves extraction and the agents on
the API. Each of those is a pick from a short closed menu against evidence already
in the prompt, the least demanding question the tool asks, so it is where a free
model is worth trying first. `scripts/overnight.sh --local-judgement` sets it for one
night. The model has to be pulled first (`ollama pull`, the tag in
`TRACKER_OLLAMA_MODEL`), and the same caveat applies: read a night's rulings.

## How long a reply may be, and what becomes of one cut off

Every call may answer at the provider's maximum, 65,536 tokens for this model.
`TRACKER_MAX_COMPLETION_TOKENS` is the one place that is set. Reasoning is spent from
the same room as the answer, so a small limit saves nothing: it cuts the model off on
the way to its answer and the reply is paid for all the same. Until 2026-12-23 a dozen
steps each had a limit of their own, from 1,024 to 24,000 tokens, and about 25 replies a
night ended exactly on one, ¥1.5 of them. Of the article readings since 12-01 that
passed 12,000 tokens with room to go on, 97% finished by themselves, at 16,400 on
average. A night's cost is bounded by its money, not by the length of a reply.

A reply can still be cut off: at that maximum, at the ten minutes one reply may take
(`TRACKER_DEEPSEEK_TIMEOUT_S`), or by the provider, which stopped twelve replies at
exactly 16,000 tokens on 2026-12-23, whatever had been asked for. It is then asked
**once more with reasoning off**, never with more room, because a model still
deliberating at the end of one reply deliberates to the end of the next. The question
that still has no answer is said to have been cut off, which is not the same as an
answer of "nothing found", and is asked again another night. Only the rule reader does
not: a page it gets no usable answer on is marked as read, with the error (11 of the 5,897
it had read by 2026-12-23).

## When the provider stops answering

A call that fails is tried three times, a few seconds apart: a connection that will not
open or breaks, a reply that goes silent for three minutes, "too many requests", and
every answer that says the provider or the gateway in front of it is in trouble (408,
425, 429, 500, 502-504, and the gateway's own 520-530). So is a 404 that says the
*model* is missing, which is what a gateway that has lost its way to the model says; any
other 404 is a wrong address and fails at once, like every refusal that is about the
request.

**Then a command waits, and loses none of its work** (`llm._Outage`). The first call to
fail all three tries asks the provider for one word. If that is not answered either, the
provider is gone, and every call of the command stops where it is, an agent part-way
through a row included. One small question goes out at a time, after 10, 20 and 40
seconds and then every minute, and when one is answered everything carries on. If the
word is answered at once, it was only that call: it is tried once more and then reported.

**A word is not proof that it answers questions.** A server short of room can take a
short prompt and refuse a long one, or take the long one and never begin. So when six
calls in a row have failed although the word was answered, the command waits just the
same, and what goes out at those gaps is one of its own questions, until one is answered.

A command waits twenty minutes in all, and not past the end of the night
(`TRACKER_NIGHT_ENDS_AT`, which the nightly loop sets). After that its calls fail as they
come, one tried every five minutes, and the log says so; the pages it could not read come
back [the next night](workflows/sync.md#where-the-queued-rows-come-from). Nothing waits
while it holds the database: a dry run, which keeps its writes open to the end, fails its
call instead, because the console could not sign anybody in meanwhile. Ctrl-C ends a wait
at once.

Why it waits: on 2026-12-01 the provider was gone for some eighteen minutes, and one step
after another put its whole queue through in under a minute. 156 pages, 68 rule pages,
34 obstacles and 36 findings failed, in a night that then finished seven hours early. On
12-19 the gateway answered "model not found" for twelve minutes, which was not even tried
again: 85 pages, and 72 of the 75 rows an agent was to look into after their pages had
been read and paid for.

The console does not wait, because somebody is looking at it: a panel tries three times
and says the provider is not answering. After six calls in a row have failed, those that
do not stream their answer stop asking for five minutes. `tracker ingest crawl --check`
does not wait either: an outage is what it is there to report.

## What a call costs, and when it costs double

DeepSeek bills three things at three prices: prompt tokens it served from its
cache, prompt tokens it did not, and the reply. For the flash model, off-peak, per
million: ¥0.02, ¥1 and ¥4. The reply — which includes the model's reasoning — is
about 93% of what a night costs. `tracker/spend.py` holds the table and prices a
spend ledger line by line; update it there when the pricing page changes.

**The spend ledger** is one line for each paid call, tab-separated
(`TRACKER_SPEND_LEDGER`: a file a night, and one a month for everything else):

| column | what it holds |
| --- | --- |
| 1-4 | the time in UTC, the process, the command, the model (`serper` for a web search, `deepseek-fetch` for a page bought through DeepSeek's fetch) |
| 5-8 | tokens: the prompt, the reply, the part of the prompt served from the cache, the part that was not |
| 9 | which part of the command asked (`extract`, `settle`, `agent`), or `-` |
| 10, when there is something to say | for a call sent with reasoning switched off: `off`, or `ignored` when the provider reasoned all the same |
| 11, when the call was about one | the page, by the first twelve digits of the sha1 of its address, which its saved text is named by; a campus as `#12`; a pair as `#12#34`; a page enrich read for a campus as both, `0f1e2d3c4b5a#12` |

The last says what one page or one campus cost, second tries and identity checks
included. A campus's lines hold the pages read for it, because those are most of what
looking for its missing values costs: 71% of enrich's bill in the week to 2026-12-22.
Until then either could only be guessed from the clock. The news watch's searches name
nothing here; what each was for is on the pages it queued (`ingest_url.feed`,
`watch:#12`). A column is left off when nothing after it is set and is `-` when something
is, so lines have nine to eleven of them; `tracker.spend.parse` reads every length.

Between 09:00 and 12:00 and 14:00 and 18:00 Beijing time, Monday to Friday, every
price doubles. **A command that spends will not start in those hours**: building a
DeepSeek extractor then is refused the way a missing key is, before anything has
been fetched or paid for. Measured before the guard: five runs started by hand on
2026-09-25 cost ¥18 for what would have been ¥9 in the evening. `TRACKER_PEAK_GUARD=off`
in front of a command pays the peak rate deliberately, and `warn` logs and carries
on; `--llm-provider ollama` is never refused, and neither is the console. Chinese
statutory holidays are off-peak all day and are not modelled, so a holiday weekday
is refused too.

The reasoning dial is the other lever. The effort each tier asks for is sent as
DeepSeek's top-level `reasoning_effort` field; it used to be sent inside the
`thinking` object, where the API may never have read it. `python
scripts/probe_effort.py` asks the same small question at `low` and `high` and prints
what each reply spent — a few calls, well under ¥0.05 — which is the evidence for or
against moving a tier to `low`.

## Reading articles: one command per way of choosing them

```bash
tracker ingest crawl --url https://example.com/story   # links you name (repeatable), or --urls FILE
tracker ingest queue --new-first --limit 900 --screen   # what `tracker discover` queued
tracker ingest reread --cached-only --existing-only --limit 60    # what an older prompt read
tracker ingest recheck --cached-only --existing-only --limit 60   # what the gate refused before its revision
```

Each reads articles through the same crawl — fetch, model, quoted-evidence gate,
identity check — and differs only in how it chooses them, so each takes only the
flags that mean something to it. `--prompt`, `--browser`, `--dry-run`, `--no-cache`,
`--verify-identity/--no-verify-identity` and `--llm-provider` work on all four.

- **`ingest crawl`** reads the links you name, even ones a previous run read: a link
  named by hand is one somebody wants read now. `--check` only tests that the model
  answers. `--force` makes `--urls` re-read links already read.
- **`ingest queue`** is the nightly loop's read of the news. It first turns the last three
  days' finds that are Google redirect links into the pages they lead to ([below](#when-a-search-result-is-googles-link-and-not-the-page)),
  then tidies the queue — the same step `sync`'s extract phase takes ([the queue's rules](workflows/sync.md#where-the-queued-rows-come-from)) —
  and reads it in order up to `--limit`. `--new-first` reads the recent news and the
  articles naming no tracked campus first, the most promising headline first within each;
  `--screen` has a model read the headlines first and set aside the pages about a place
  abroad. A new page whose text looks unlikely to give anything is then **set aside unread
  by the page score**, and one in twenty of those is read anyway to learn what that costs
  ([the page score](page-score.md)). `enrich` and `sync` ask it too; the three commands
  that read a page you name, or one read before, never do.
- **`ingest reread`** and **`ingest recheck`** re-read articles this database already
  read: under the prompt as it stands today, or under the evidence gate as it stands
  today ([why](data-quality.md#what-the-stored-data-actually-rests-on)). Run them
  with `--cached-only`, which chooses only what the article cache can serve, and
  `--existing-only`, which never creates a row. `reread --half-for-gaps`, as the
  nightly loop runs it, gives every other place to an article that a row still short
  of T2 cites ([why](data-quality.md#what-the-stored-data-actually-rests-on)).
  **An edit to the prompt sends back only the pages it is about.** A prompt's version is
  a hash of its whole file, so any edit used to put every page ever read back in line:
  eight lines about the stage "denied" on 2026-12-05 queued about 12,200 of them, and
  they were still costing about ¥6 a night on 12-23. An edit can now be declared
  (`tracker/ingest/vintage.py`, `EDITS`) with the words that say a page is concerned.
  `reread` first takes every page without them out of the line, free, from the stored
  copy; the rest are read again. An edit nobody declares sends back everything, as before.

These were all `ingest crawl` once, chosen by `--from-queue`, `--stale-prompt` or
`--refused-before-gate`, with every other job's flags accepted and quietly ignored.
Those spellings now stop with exit 2 and name the command to run instead.

## One command for the whole loop

```bash
tracker sync         # keep current
tracker sync --full  # everything, including the operators we have no rows for
```

Up to seven phases. A bare `tracker sync` runs five of them:

| | phase | what it does | on by default |
|---|---|---|---|
| 1 | discover | poll the feeds, sweep archives, search -> queued candidates | yes |
| 2 | prospect | chase operators the roster says we have no rows for | `--prospect N` |
| 3 | extract | crawl the queue -> new projects | yes |
| 4 | refresh | re-read existing projects' sources -> updated fields | yes |
| 5 | enrich | throw every retrieval method at the thinnest rows we hold | `--enrich N` |
| 6 | settle | re-derive what the citations imply, rescore confidence | yes |
| 7 | list | show the result | yes |

Needs the API key set as above. When a search key is also configured (see "Search"
below), the discover phase also runs place-anchored web searches — `--search 0`
skips them for a run. Those cost search quota but **no LLM call**: the queries are
built from a fixed table of events and places ranked out of the database, with no
model involved.

Phases are numbered against the plan the run actually chose, so a default run says
`1/5 … 5/5` and `--full` says `1/7 … 7/7`. A phase that was not asked for is absent
from the count rather than printed as skipped — "2/7 prospect — skipped" on every
ordinary run only trains you to ignore the labels.

**Why the expensive two are off by default.** `prospect` and `enrich` are the phases
that can spend without a ceiling in sight, and the run people do daily is the cheap
one. `--full` is the deliberate version:

```bash
tracker sync --full                 # prospect 5, enrich 10, --deep, --retry-failed
tracker sync --prospect 3           # keep current, and chase three missing operators
tracker sync --enrich 20            # keep current, and complete twenty thin rows
tracker sync --full --prospect 1    # --full, but one operator: a number given beside
                                    # it is never overruled
```

Every phase that costs LLM calls is capped separately — `--limit`,
`--refresh-limit`, `--prospect`, `--enrich`/`--enrich-budget` — because they buy
different things. `--limit` buys breadth, `--refresh-limit` buys currency,
`--prospect` buys coverage of operators we are blind to, and `--enrich` buys depth
on rows already here. One budget spread across all four would silently favour
whichever phase ran first.

```bash
tracker sync --limit 25 --refresh-limit 25 --refresh-days 14
tracker sync --dry-run          # write nothing; see the note below on cost
tracker sync --browser          # insist on a browser rung (automatic once the 'browser' extra is installed)
tracker sync --skip-discover    # work the existing queue only
tracker sync --skip-refresh     # new projects only
tracker sync --skip-derive      # leave the derived values alone
```

**`--dry-run` writes nothing, and that is all it promises.** It is not a free
preview. The discover phase still polls the feeds and still runs its searches; the
prospect phase still searches and still asks the model for campus names; the
refresh and enrich phases still fetch articles and still put them through the
extractor, because "what would this run change" cannot be answered without doing
the reading. What it guarantees is the transaction: every write is rolled back,
article by article, so a dry run does not hold the database's write lock while it
reads. The one model call it does skip is the identity check, whose verdict nothing
would be written for — so a dry run counts as inserts the rows that check might
have routed onto an existing one.

The one phase a dry run genuinely does not spend on is **extract**, and for a
mechanical reason rather than a designed one — the candidates phase 1 found were
rolled back with everything else, so there is nothing queued to read. The run says
so rather than reporting an empty queue as good news.

The refresh phase is what keeps data current rather than merely growing: articles
get edited, and a campus that was "announced" last quarter is under construction
now. Re-reading a known citation updates every field it supports. It deliberately
bypasses the article cache — serving a cached copy would guarantee the answer is
"nothing changed". It takes the cited pages tried longest ago, waits twice as long
before retrying a page each time its re-read fails, and does not pay the model to
re-read a page that hashes the same as its last good read under today's prompt —
see [the sync workflow](workflows/sync.md#what-the-refresh-phase-re-reads).

The settle phase is free and deterministic. Every derived value — county,
coordinates, capacity block rollups — is a function of the row's citations and is
recomputed only when something writes to the row, so a run that added sources and
stopped there would leave them stale. Confidence is the same shape of cache.
Neither spends a call or a request.

## The operators we do not have

Discovery is source-driven: it finds what was published. That cannot answer "who are
we missing", because an operator nobody wrote about last month looks exactly like an
operator that does not exist. Measured on the live database: 300 projects, 102
distinct company spellings, and **no Nebius row at all** — a top-five AI cloud with
a Kansas City campus. CoreWeave had none under its own name either, appearing only
as a tenant inside two Core Scientific projects.

[`tracker/seed/operators.toml`](../tracker/seed/operators.toml) is the missing half of that
comparison: the operators this database is supposed to know about, hand-written and
checked in, including the private ones that can never appear in
`edgar-companies.toml` because they have no CIK.

```bash
tracker coverage                    # who is absent, thin, covered
tracker coverage --kind neocloud    # one class
tracker coverage --covered          # list the ones we do have, too
```

A read: it spends nothing and runs anywhere. Three answers per operator — `absent`
(no rows), `thin` (one row, or rows nobody has sized), `covered`. It also prints the
reverse, companies with projects that no roster entry claims, which is how the file
grows: each is either an operator to add or a spelling to alias.

Matching folds the spellings one operator files under. Both sides are normalized
through `dedup.company_key`, stripped of the words every data center company shares,
then compared as token subsets — so "Nebius" finds a row stored as "Nebius Group
N.V." and "Aligned" finds "Aligned DataCenters" with no alias needed. The aliases in
the file are for what no string rule can reach: renames (RagingWire became NTT),
acquisitions (DuPont Fabros is Digital Realty), and single-site LLCs filed under
their own names. A match made by the loose rule alone prints with a `~`, so a wrong
fold is visible rather than silent.

Then go and get them:

```bash
tracker prospect                    # the five worst gaps
tracker prospect Nebius CoreWeave   # these two, now
tracker prospect --dry-run          # the queries and the archive hits, nothing queued
tracker prospect --extract 0        # queue only; let the next sync read them
```

Three lead sources per operator, cheapest first — the same ordering `enrich` uses:

| source | cost | what it contributes |
|---|---|---|
| queue | free | URLs already in `ingest_url` that name the operator and were never read |
| archive | fetch | sitemap URLs whose slug or headline names the operator. No key, and reaches back years |
| search | search + one LLM call | four templated queries, plus one per US campus a model proposes |

**The queue source is not redundant, and it is the one that surprised us.** The
extract phase is depth-first on purpose: it spends each LLM call on an article
covering a project already tracked, because a second source fills fields one
article cannot. An article about an operator we have *no* rows for matches no known
project, so it sorts last behind a permanent supply of better candidates and can
wait indefinitely. That is one way a database ends up holding a Nebius URL and no
Nebius row. Inside `tracker sync --prospect N`, these URLs are moved to the front
of the extract phase's list for exactly that reason.

None of the three is required. Without a search key it reads the queue and the
archives; without an API key it runs the templated queries only. Both are
configurations rather than failures, and the command says which one it is in.

**The model's campus names are leads, never facts** — the same asymmetry the search
path rests on. They are only ever used to build a query. If it invents a site, the
search finds nothing and the run moves on; a row appears only where an article was
fetched and the evidence gate found a verbatim quote, exactly as on every other
path. `tests/test_prospect.py` asserts that directly.

The run ends by re-measuring coverage and printing `Nebius 0 -> 2 row(s)`, because
"queued 40 URLs" says what it spent and only the second number says what it got. An
operator that gained nothing is not necessarily a failure: the articles may exist
and say nothing quotable, which is what the evidence gate is for.

**Nebius also had a second, unrelated hole.** It was in `edgar-companies.toml` from
the start and produced no filings at all, because that file asked every filer for
10-K, 10-Q and 8-K — and Nebius Group N.V. is a Dutch foreign private issuer, which
files 20-F and 6-K. A `[[company]]` entry may now carry its own `forms = [...]`, and
Nebius does. Two independent blind spots, one missing operator, and the roster is
what made either of them visible.

## Depth versus breadth

Every article is one LLM call, so which article you spend it on matters. An
article about a project **already** in the database becomes a second source —
filling fields a single article cannot (no press release names its own blocker)
and lifting confidence from 2 to 3. An article about a new project just adds
another single-source row.

`tracker sync` therefore crawls depth-first by default: queued candidates whose
headline or slug names a tracked project go before the rest. `--breadth-first`
reverses that.

Within that first group, the articles that also carry an obstacle term go first.
That is the sharpest version of the same argument: the parenthesis above — no press
release names its own blocker — means an adversarial second source is the *only*
thing that can record one, so those calls buy something no other article can.

Matching is deliberately strict — the **full** company key plus either the
locality or a genuinely distinctive name token. Looser rules failed badly in
testing: a single company token plus a city matched every Ashburn article by any
operator (154 false hits for one project), and treating "campus" or a repeat of the
company name as distinctive matched every Sabey article to the Sabey *Ashburn*
project, including sites in other states.

## How long a run takes, and the one knob that changes it

The model is most of the elapsed time. A fetch is seconds and an insert is
milliseconds; an extraction with reasoning on is tens of seconds, and until
recently they went out strictly one at a time — while the fetches ahead of them
already ran four abreast.

`TRACKER_LLM_CONCURRENCY` (default 6) is how many extractions are in flight at
once. One article's extraction knows nothing about another's, so this changes how
long a run takes and **nothing about what it stores**:

- The prompts are untouched, so every quote is still checked against the article it
  came from.
- The token spend is identical. These are the same calls overlapped, not a bigger
  batch.
- Results are consumed in input order, so the run's log reads as it always did.
- Writes stay on one thread, keeping the commit-per-article checkpoint — so an
  interrupted run still resumes where it stopped.

**Putting several articles in one prompt would be cheaper and is not on offer.**
The evidence gate verifies a quoted sentence against the source it is filed under;
with five articles in one call the model can attribute article 3's sentence to
article 1's project, producing a quote that checks out against the batch and not
against the citation. That is a silent failure in the one mechanism the whole
dataset rests on.

Two things to know before raising it:

- **The ceiling is the provider's rate limit**, not this process. Every worker that
  meets a 429 pays the backoff, so past some point more workers is slower. Measure
  with `scripts/measure_extraction.py` rather than guessing.
- **A local model wants 1**, which is what `TRACKER_OLLAMA_CONCURRENCY` defaults
  to. Local inference is compute-bound: a second concurrent request queues behind
  the first and competes for the same VRAM. At 1 the code takes its original serial
  path, with no thread pool at all.

**The nightly news searches overlap too**, by a setting of their own:
`TRACKER_SEARCH_CONCURRENCY` (default 6) is how many `tracker news` has out at once. A
night sends about 650, each two or three seconds of waiting on Google, which one after
another was 20 to 30 minutes. It changes no more of what is stored than the other does:
the same searches go out, and their results are judged and queued in the same order. A
search the provider asks to slow down waits and is asked again, so a number set too high
costs time and nothing else.

## Reaching back for older projects — no API key

A feed only shows what published in the last few days, so a project announced in
2023 never appears in one. Sitemaps fix that for free: they list a site's whole
archive, they carry `lastmod` dates, and they exist precisely so machines can read
them.

```bash
tracker sync --deep
```

One measured run: **799 matching URLs across an archive going back to 2015, of
which 477 were new.** They queue up as a backlog, and each subsequent `tracker
sync` crawls `--limit` of them. Add more archives as `[[sitemap]]` entries in
[tracker/seed/feeds.toml](../tracker/seed/feeds.toml).

This is the recommended way to fill the database. Search (below) is optional.

## Operator press releases, and why they matter most

The three hardest fields — `investment_usd`, `expected_online`, `first_announced` —
are hardest because a trade-press article rewrites an announcement and drops the
numbers. The press release itself opens with all three: *"X announces a $N billion
campus, online in 2027."*

Measured across the database before adding any: trade press yielded **0.57** of
those three fields per citation, the two company sources in it yielded **1.50**,
and `company_filing` is weight 3 against trade press's 2. The vein was untouched
rather than exhausted — 2 citations out of 124.

Newsrooms are `[[sitemap]]` entries carrying a `company`:

```toml
[[sitemap]]
name = "cologix-newsroom"
url = "https://cologix.com/news-sitemap.xml"
source_type = "company_filing"
company = "Cologix"
topic_implied = true
```

`company` does two things. It tells `classify_source_type` the host is first-party,
without which `www.operator.com/news/…` scores `general_media` — ranking the
announcement below the rewrite. And it lets `matches_known_project` stop requiring
the company in the slug, since the domain already proves it: a release titled "New
Hillsboro campus announced" names the city, not the company. Measured, that took
the yield from 15 articles over 8 projects to 28 over 13. The
locality-or-name-token requirement stays, so a careers page still matches nothing.

Several operators serve their child sitemaps only to browser-like clients — curl
gets 200 and httpx 403 on the same URL, a TLS-fingerprint rule. Their robots.txt
explicitly permits crawling and advertises the sitemap, so this is an over-broad
WAF rule rather than a policy; the browser rung reaches them once the `[browser]`
extra is installed, and reads their `robots.txt` before it does. They are listed with their status in
[tracker/seed/feeds.toml](../tracker/seed/feeds.toml) rather than failing every run.

## Search: an optional alternative that needs keys

Feeds only surface what was published recently, so a project announced two years
ago never appears in them. Search reaches back for it.

```bash
tracker search "Meta Richland Parish Louisiana data center megawatts"
tracker search --plan 10                # place-anchored templates: what sync runs
tracker search --plan 10 --print-only   # the queries and their labels, free
tracker search --from-llm 20            # let the model propose the queries instead
tracker sync --search 10                # more searches than the default
tracker sync --search 0                 # skip searching this run
```

**What a query looks for decides what it can find.** `--plan` names a place and an
event — *"Loudoun County Virginia data center rezoning application"* — and so needs
neither the operator nor the campus name. That is what lets it turn up a site
nobody here has heard of: a county votes on a rezoning before anybody announces
anything, and publishes the agenda either way.

`--from-llm` asks a model to name projects to search for. That is circular — you
can only be told about a project somebody already wrote about, which is usually one
already stored — but it is kept, because it is the one path that can name an
operator in a place holding no rows, and because running both is what lets
`tracker queue stats` say which is worth the quota rather than leaving it asserted.

Both are safe for the same reason: **a query is a lead, never a fact.** Nothing a
model names is stored, and a project becomes a row only once a real article was
fetched and every value backed by a verbatim quote.

Details of the ten templates, how places are ranked, and the two counties the
keyword filter makes unsearchable are in
[the sync workflow](workflows/sync.md#what-search-looks-for-and-why-it-is-not-a-models-idea).

Needs one search key in `.env` — **this project uses Serper**
(`TRACKER_SEARCH_PROVIDER=serper`). Once any key is configured, `tracker sync`
runs its search phase automatically and `tracker enrich`'s search harvester
stops being skipped; `--search 0` opts a sync out. Four backends are supported,
and whichever key you add is picked up automatically:

| backend | variables | free tier | card to sign up | index |
|---|---|---|---|---|
| **Serper** | `TRACKER_SERPER_API_KEY` | 2500 queries | no | Google |
| Google | `TRACKER_GOOGLE_API_KEY` + `TRACKER_GOOGLE_CSE_ID` | 100/day | no | Google |
| Brave | `TRACKER_BRAVE_API_KEY` | 2000/month | yes | Brave's own |
| Bocha | `TRACKER_BOCHA_API_KEY` | pay-as-you-go | no (CN signup) | Chinese-web-heavy; leads, not citations |

Pin one explicitly with `TRACKER_SEARCH_PROVIDER=serper`. `tracker search` prints
exactly where to get each key if none is set, and `--print-only` works without any
of them so you can run the queries by hand.

**A Wikipedia hit is mined for its references.** The top result for a tracked
campus is routinely its Wikipedia article, and the article's References section
is a curated bibliography of primary sources — measured on Hyperion, 50 external
links including the investor-relations release behind the Blue Owl joint
venture, which no configured feed carries. Search (and `enrich`) queue the
survivors of a keyword pass alongside the article itself, with Wayback wrappers
unwrapped to the URL they archived. The article is also extracted like any page,
under one guard: a wikipedia.org citation never counts as an independent domain
in `confidence`, because Wikipedia summarizes the same coverage the row already
cites — it can supply quotes and leads, never corroboration. Facility directories
and digests are under the same guard and one more: their claim fills a field no
first-hand citation states, and never displaces one that does
(`confidence.TERTIARY_DOMAINS`).

**Serper is the least friction and the best default here.** It returns Google's
index, which has the deepest coverage of US data center trade press, and its
signup states "2,500 free queries, no credit card required" — one variable, done.
Google's own Custom Search API is the same index for free but caps at 100/day and
takes two setup steps (a Cloud API key plus a Programmable Search Engine set to
the whole web).

Brave earns its place only when you want results Google does not have: it runs an
independent index rather than reselling one, so it genuinely widens coverage
rather than the quota. That is a real advantage, but its free tier asks for a card
at signup, so reach for it second.

**There is no Bing backend, because the Bing Search API no longer exists.**
Microsoft retired the standalone Bing Search APIs on 2025-08-11 — their own
documentation page carries `is_retired: true` — so no new subscription key can be
created. The successor, Grounding with Bing Search in Azure AI Foundry, is
licensed for grounding a model's reply rather than for building a stored database
of facts and citations, which is exactly what this tool does; it is the wrong
instrument here regardless of the plumbing. Asking for it by name
(`TRACKER_SEARCH_PROVIDER=bing`) prints that explanation rather than "unknown
provider".

**Why search runs by default now, where it used to be optional.** `--deep` still
reaches the configured archives with no key and no quota — but only those. On a
database `sync` has already worked through, `enrich`'s free harvesters (queue,
retry, archive) draw from exactly the corpora sync drained, so search was the
one harvester that could reach new ground and it was silently skipped without a
key. Measured on Hyperion (#10) after configuring Serper: queue 0, retry 0,
search 42 URLs — the official campus page, the state economic-development
release, and 25 Wikipedia references among them.

**`--from-llm` lets the model guess, and that is safe for one reason: nothing it
says is stored.** Asked for candidate projects it returns names from its training
data — some real, some not. Each becomes a *search query* and nothing more. A
project only becomes a row once a real search returned a real URL, the article
fetched, and the evidence gate found a verbatim quote for every value. If the model
invents a project, the search finds nothing and the run moves on. Discovery is
allowed to be speculative precisely because storage is not.

The official Custom Search JSON API is used rather than scraping result pages.
Scraping would break Google's terms, and it would contradict this project's
decision not to defeat other sites' access controls either — see below.

### When a search result is Google's link and not the page

Most of what Serper's news search returns is `https://www.google.com/goto?url=...`, a
redirect Google's `robots.txt` forbids us to open: from 2026-11-18 to 12-23 that was
70-86% of what the nightly news watch found, and next to none of it was read. Before it
reads anything, `tracker ingest queue` now asks Serper's own resolver what page each of
those links leads to. It needs only the Serper key, costs no search credit, and prints
what came of it. For the links found on 2026-12-22 that is:

```
1,411 Google redirect link(s) found, or due another turn, in the last 3 days, 967 headline(s): ...
```

One link of each headline is asked about, 25 to a call: 39 calls for that night, about 35
seconds. The next link of a headline has its turn when the page behind the first could not
be read. A link that could not be turned into its page is set aside, never read, and asked
about again on the next two nights.

When a fifth or more of a night's finds are still Google's links, of any kind, the morning's
`tracker news report` says **NEWS LINKS NOT OPENED**. The lines `ingest queue` printed say
why: the resolver did not answer, or refused the key. When the links are of a kind the
resolver is never asked about, the warning names it, and `tracker/ingest/links.py` has to
learn it.

Links older than three days are left alone, because every page brought back is a page to
pay for reading: on 2026-12-23 they were most of the 20,589 links, under 10,909 headlines,
waiting for a page. Nothing takes them on its own. To do it on purpose, on the machine that
holds the database:

```bash
python scripts/resolve_goto_links.py                    # dry run: what each would become
python scripts/resolve_goto_links.py --days 7 --apply   # the last week's
python scripts/resolve_goto_links.py --apply            # all of it
```

The rules it follows, and why, are in
[the sync workflow](workflows/sync.md#a-finds-google-link-becomes-its-page-before-the-queue-is-read).

## Why DataCenterDynamics is not read

Until late September 2026 its RSS feed was served freely while the article pages
sat behind Cloudflare bot management, returning 403 to any non-browser client —
verified identical for our User-Agent, no User-Agent, and curl, so not a UA
filter. The headlines were worth having on their own, so the feed stayed enabled:
DCD said *which* projects exist, and the facts came from the operator's own
release or another outlet. Their `robots.txt` also sets
`Content-Signal: search=yes,ai-train=no,use=reference`.

We do not train on the content and we store only short attributed excerpts, but
the Cloudflare block is a deliberate access control and this project does not try
to defeat it. Data Center Knowledge covers the same beat and does permit fetching,
which is why it was added.

**Since 2026-10-02 the feed answers the same challenge**, and so do
datacenterfrontier and every States Newsroom site: Cloudflare's "Just a moment..."
page on every page, the feed included, for every client this project runs. A
browser's User-Agent or TLS fingerprint does not change the answer, because the
page lets through only a client that runs the site's own detection script. Those
entries are marked `closed` in `tracker/seed/feeds.toml` — not polled, not walked,
still listed — beside the measurements and a one-line check for when one re-opens.
`tracker discover` names the challenge when it meets one (`HTTP 403 (Cloudflare
challenge: ...)`), so the next closure can be recognised from the nightly log
alone, and asks every closed entry again once a week — one that answers with a
real feed is polled again that night (`docs/workflows/sync.md`).

**Their headlines come back another way.** Google News's RSS search lists each
DCD and DCF article with its outlet and publish date. Those two feeds are
headlines-only: each new headline is searched for once, the closed publishers
excluded, and the operator's release or another outlet's own report of the same
story is queued instead. The DCD and DCF article text is still not read — a result
that copies their headline word for word is a repost of it and is skipped. A headline
that comes back as Google's redirect link is
[turned into its address first](#when-a-search-result-is-googles-link-and-not-the-page),
because the address is what says it is theirs.

Every blocked URL stays visible rather than disappearing:

```bash
tracker queue --failed        # what could not be read, grouped by host
tracker sync --retry-failed   # re-attempt them
```

## Going and getting one named campus

```bash
tracker point "Monarch Compute Campus"                 # search for it, read what turns up
tracker point "Monarch Compute Campus" --url URL ...   # read links you already have
tracker point "Monarch Compute Campus" --dry-run       # say what it would do; costs one call
```

Matched to a row we already hold, it runs `enrich` on that row. Not matched, it
searches for that name specifically and the ordinary write path builds the row
with its citations.

**Identification happens after reading, not before.** With `--url` there is no
point paying to ask "which row does this typed string look like" when the article
is about to state the operator and the town outright — so each article is
identified from *its own extracted identity*, once it has been read, and the
answer is acted on rather than printed.

That reversal fixes a real failure. A dedup key cannot express *this town is in
that county*, so an article naming Point Pleasant produced a different key from
the row already stored under Mason County, and one campus became two rows —
`nscale|city:point pleasant|WV` beside `nscale|county:mason|WV`. Asking the
question from a name could not have caught it; asking it from the article, which
names both the operator and the place, can.

The rails did not move. The model still chooses from a deterministic shortlist,
still cannot answer with an id it was not offered, and anything below the
confidence floor still means a new row — because a wrong "no" makes a duplicate
that `tracker duplicates` finds and `tracker merge` fixes, while a wrong "yes"
attaches an article to another campus's history and nothing detects that.

Routing is **not** a merge. It attaches this article's claims to that row and says
so in the notes; the other identity stays unclaimed, and `tracker merge` is still
what makes the decision permanent. Identity fields are `FILL_ONLY`, so a routed
article cannot rename a row or move it — though it can fill a field that was
empty, which is how the county row learns which town it is in.

Batch crawls are unchanged: `ingest crawl` and `sync` have nobody asking about a
particular campus, so the dedup key still decides alone and a cross-granularity
split is still detected and disclosed rather than resolved.

## Completing one project, cost no object

```bash
tracker enrich 93 --dry-run     # what it would read, without writing
tracker enrich 93
tracker enrich --select 30      # the 30 worth finishing, chosen closest-first
tracker enrich --all            # everything below --target; --budget is the bound
```

`tracker sync` spreads a budget across the whole database. `tracker enrich` inverts
that: pick one project and recruit every retrieval method the system has, in rounds,
until a round stops paying.

Six harvesters, cheapest and most certain first, so an expensive one never runs for a
field a free one would have filled:

| harvester | cost | what it contributes |
|---|---|---|
| derive | free | `county`, `lat`, `lon` from Census data |
| queue | free | already-discovered candidates whose slug names this project |
| retry | fetch | this project's URLs that previously failed |
| archive | fetch | sitemap sweep filtered to this project — the key-free search |
| search | API | the configured backend (Serper here), queried against this project's *own* gaps; Wikipedia hits mined for their references |
| refresh | fetch | re-read its existing citations, which get edited |

Each round harvests, extracts, re-measures, and repeats. It stops when a round fills
nothing new, when no harvester has an unread article, or when every field is filled
(or every field it was asked about, under `--basics` or `--pipeline`) —
not at a fixed article count. `--max-rounds` and `--max-articles` exist only so a bug
cannot spend without limit.

Search queries are **templates anchored on the project**, not LLM-invented: the
project is already known, so there is nothing to infer, and an unanchored query like
"data center investment billion" returns the industry rather than the site. Every
query carries the quoted company and locality.

`--dry-run` harvests and reports without fetching or extracting. That matters here
specifically: `crawl.run(dry_run=True)` still fetches every page and still pays for
every LLM call — it only declines to commit — so on the most expensive command in the
tool, extraction is skipped outright instead.

**Without a search key, its reach is capped by the corpus.** Measured on a
94-project database with none: 17 projects had unread archive articles and 77 had
none, because the configured archives simply never covered them — on a database
`sync` has already worked through, the free harvesters draw from exactly the
corpora sync drained, and `enrich` honestly reports that it found nothing to
read. The configured Serper key is what lifts that ceiling: measured on Hyperion
(#10), queue and retry harvested 0 and search harvested 42 URLs, 25 of them
references mined from the campus's Wikipedia article.

**A last stage settles what harvesting just put into dispute.** Adding sources is
what *creates* contested fields, and until now the run ended by handing that to a
sort — quote-backed first, then source weight, then date — the same default
`tracker logic conflicts` exists to override. So the run's final step sends every
still-contested field (not only what this run added) to the reasoning model:
`--skip-settle` turns it off, `--dry-run` covers it like everything else, and a
missing reasoning-model API key degrades to a skip rather than losing the articles
this run already paid to read. Settlements and refusals both print, because a
refusal is the answer on a field two publishers genuinely disagree about.

## SEC filings: the publisher that cannot lock us out

```bash
tracker ingest edgar                        # every company in the list
tracker ingest edgar --kind utility         # one class of filer
tracker ingest edgar --company Meta         # just one
tracker ingest edgar --per-company 3        # the cost dial: filings per company
tracker ingest edgar --dry-run              # prepare and cache, extract nothing
```

Every other source here is somebody's website, and the good ones increasingly
answer 403 to anything that is not a browser. Filings are different in kind:
publication is a legal obligation, the format is fixed, and they come from a
government host with a documented rate limit rather than a bot filter. They are
also where the fields we cover worst actually live — investment in the cash-flow
statement, in-service dates in MD&A, and the end customer in the lease footnotes.

Needs `TRACKER_USER_AGENT` set to a real contact; SEC blocks the shipped
placeholder, and the command refuses to start rather than collect a run's worth
of 403s.

**Five classes of filer, and `--kind` reads one.** Hyperscalers and neoclouds are
the buyers; landlords hold the lease footnotes that name a tenant. The other two
were added because the buyers alone cannot answer the two questions that matter
most:

* `--kind utility` — the power company is the counterparty that cannot be
  bypassed, and its filings state which large load has actually signed an
  interconnection agreement and when energisation is expected. `power` is the
  track this database is worst at and the one it refuses to infer from
  construction. The fourteen utilities were picked by measured exposure: each
  serves a state holding at least ~1% of tracked capacity. Constellation and
  Talen are there because a nuclear PPA names its counterparty *and* its site,
  which is the customer-attribution fact 60% of the database lacks.
* `--kind contractor` — an E&C filer discloses backlog, and backlog leads
  energisation by a year or two. It is the weakest at naming sites: expect timing
  and corroboration rather than new projects, and judge the class on that.

Each class is searched with **its own phrases**, from `[search.by_kind]`. A
utility does not write "build-to-suit"; it writes "large load" and
"interconnection agreement". Adding a class of filer without adding its
vocabulary is how a new source returns nothing and looks like it had nothing.

Utilities and contractors are sources, never buyers — only `hyperscaler` and
`neocloud` count as end users in `capex.attribute`, so adding forty companies
cannot quietly move anybody's attributed capacity.

Which companies are read is [tracker/seed/edgar-companies.toml](../tracker/seed/edgar-companies.toml),
and that file **is** the precision mechanism. Full-text search scoped by CIK
returns only that company's filings; unscoped, `"data center campus"` returns
1,066 hits led by shell companies. The `sics` parameter is accepted and silently
ignored, so industry filtering is not available. CIKs must be **10-digit
zero-padded** — `1326801` returns nothing where `0001326801` returns 105, with no
error either way.

Three things the module does that the news path does not need:

- **Dates a filing from SEC's own record.** A filing's page states no publication
  date, so the fetcher can never read one, and a citation with none is ranked as if it
  had been published the day it was read. SEC's submissions API lists every filing a
  company has made with its filing date, so `crawl.run` asks it once per company, after
  the fetch and before the write, for each filing page no date reached; the date goes
  to the prompt's `ARTICLE_DATE`, the queue row and the citation together, whichever
  command found the URL (`edgar.FilingDates`). `tracker backfill dates --refetch` does
  the same for citations already stored. A lookup that fails leaves the date empty and
  never fails the read.
- **Selects a section rather than truncating.** A Meta 10-Q is 369,000 characters
  against a 24,000-character model budget. `crawl.truncate` keeps the head and
  tail, which is right for an article and wrong here, because a filing's facts sit
  in MD&A and the footnotes. Paragraphs are scored on the density of things the
  evidence gate can verify. Measured over 39 filings: ~6% of the document kept,
  and where the budget is not the binding constraint, 99% of the fact-bearing
  paragraphs survive.
- **Refuses contracts.** An 8-K exhibit is as often a credit agreement as a press
  release, and a credit agreement is dense with exactly what the scorer rewards.
  Legal vocabulary per 10,000 characters separates them cleanly — 0.3 for a 10-Q,
  0.5 for a press release, 20.1 for a financing exhibit — so anything above 5 is
  dropped before it costs a call.

Everything after that is the ordinary path: the selected section is written into
the same article cache the feeds use, and `crawl.run` reads it with the same
prompt, the same evidence gate and the same write path. A filing is held to
exactly the standard an article is.
