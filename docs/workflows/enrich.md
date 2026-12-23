# `tracker enrich`

> Throw every retrieval method at one or more projects until rounds stop paying.

`tracker sync` spreads a budget across the whole database and grows it sideways.
`enrich` does the opposite: it drives chosen rows towards the PRD's bar of nine
filled fields out of twelve, using six harvesters cheapest-first so an expensive
method never runs for a field a free one would have filled.

It **writes**, it takes the single-writer lock, and per `CLAUDE.md` §2 it runs on
the production host:

```bash
ssh $PROD 'tracker enrich --select 30'
```

![The enrich workflow: choosing rows, the six harvesters and the round loop, then the settle and agent passes](enrich.svg)

## Choosing rows

Three mutually exclusive entry points. Passing two is an error rather than a
precedence rule.

| | Chooses | `--target` default |
| --- | --- | --- |
| `tracker enrich 90 93` | exactly those ids | **0, meaning no target.** Naming a row is an instruction to work on it; a 9-field target turned `enrich 10` into a no-op that first fetched 22 sitemaps |
| `tracker enrich --select 30` | 30 rows, closest to target first | 9 (`DEFAULT_TARGET_FIELDS`) |
| `tracker enrich --all` | every row below target, same order | 9 |
| `tracker enrich --basics` | every row short of a field that *defines* it, fewest gaps first | none — `--budget` bounds it |

`select_projects` orders by fields already filled, descending, then by planned
capacity. Closest-first converts the most rows per call: 8 to 9 fields costs one
article, 4 to 9 may never arrive. `--all` is not unbounded spend — `--budget` is
the real ceiling, and the ordering decides who is served before it runs dry.

**`--group A --draw SALT` takes only one test group's rows** (since 2026-12-20). The
nightly loop runs each of its passes once per group, on half the rows and half the
articles (`tracker/night/groups.py`), so a change to how a pass chooses can run on
group A while group B keeps today's rule, and the morning report compares the two on
the same night. A row's group is a hash of its id and the draw's salt, so it never
changes while the draw stands. The night also holds each pass below its money
ceiling by what the re-read and recheck after it in round 1 will need
(`Night.reserve`): on 12-15 the passes took the money and the night stopped before
the re-read.

Closest-first is also stable, so without a further rule the same rows come back
every round: the ones a field or two short whose missing fields nobody has
published. The agent pass stopped asking about those (`tracker.attempts`), but the
harvest ran first and re-read their own citations at full extraction cost to find
the same nothing. A row whose every empty fillable field is exhausted — asked
`--max-attempts` times, with its wait not over or nothing published since — is now passed
over and the limit goes to the next one; what reopens its fields (below) brings it back.

**So is a row with no fillable field empty at all.** The rule above only fired when
at least one of the agent's fields was empty, so a row short of the twelve by
`blocker` or `city` alone — fields the agent is never asked and nothing records an
attempt at — passed it every time. On the night of 2026-09-29, twelve of the fifteen
rows the overnight loop chose were that shape, at 11 of 12, chosen again every round
and each re-reading four articles to gain nothing. `--max-attempts 0` still takes
them. A null that is *correct* (`mw_built` on a site not yet built — announced,
permitting or still under construction) no longer counts as empty here either.

**`--t2` changes what "best" means**, with `--select` or `--all`: rows that `tracker
clean` holds below T2 because `fields_present` fails, fewest missing first, counting
only the fields that condition measures — so `blocker` and `customer`, whose absence
is usually the truth, never put a row on the list. This is what the overnight loop
uses. Without it `--target 0` ranks the *fullest* rows first, which is how the loop
spent its nights on rows already past the bar while 514 below T2 went untouched.

**A field searched twice with nothing published no longer holds a row below T2**
(`gaps.t2_gaps`, `gaps.unpublished`), and `--t2` and the tier share that one
definition. Before 2026-10-05 the loop chose the same near-T2 rows night after night
and found nothing — 0 of 15 on 10-04 — because what they lacked was an investment
figure or a built capacity nobody had printed. Such a field reopens once a wait is over
and the row holds a citation published on or after the day of the last search, and
`tracker clean` still names it (`fields_published`). A field that cannot exist is never asked
for at all (`gaps.for_project`): built capacity before anything is energized, and an
online date for a cancelled campus.

**An old article attached later does not reopen it.** The news watch reaches a year
back on its first look at a campus, and until 2026-10-28 any citation the row gained
reopened every field it had given up on. On that day's copy of production 85
searched-out fields stood reopened — 46 by articles published before the search that
gave up, 13 by citations fetched no later than that search's day, 17 by an article
published since and 9 by undated pages fetched since — and 18 of the 50 rows `--t2`
would choose that night were those re-asks, picked first for being a field or two
short. The extractor has read every one of those articles and found the figure in
none. Now the 59 stay answered: 24 more rows are at T2 on that copy, and the re-asks
among the 50 fall to 6. An undated page counts by the day it was fetched, after the
search's day, so it still reopens a field rather than being ignored
(`attempts.published_since`).

**Nor does a new one, until a wait is over**, since 2026-12-24 (`attempts.WAIT_DAYS`).
A busy campus has a new article every few nights, and each one reopened its fields: one
campus was searched 64 times in 47 nights and gave nothing. The article had been read, and
was silent on the field. So a field looked for twice is left alone for 30 days whatever is
published, 60 after a third empty look, 90 after a fourth, and never more than half a year.
Of the 5,431 row passes the two nightly passes made from 11-06 to 12-22, 1,765 went to
campuses this holds back, and found 0.05 values each against 0.15 for the rest; the 382 that
only the growing part of the wait holds back found 6 between them. **A field that has not had
its two looks never waits**, so a row still owed one is always asked: the second empty
look is what settles a field as not stated and lifts the row's tier. The tier goes by the
same rule, so a row does not drop out of T2 for a question nobody will ask yet; on the
12-23 database that alone put 12 rows back at T2.

**A row with nothing new to search is not bought a pass**, with `--select` or `--all`
(`enrich.worth_a_pass`). A look whose agent run failed is not recorded, so its row came
back the next night with every fixed query answered from the week's result cache: 153 row
passes in the same weeks, which found nothing. Such a row is now passed over until it has
a query the cache cannot answer (`enrich.new_queries`, counted before the pass starts and
sending nothing), unless it is owed a look, which always goes through.

**No search pass without searches.** Once the night's search cap is spent
(`TRACKER_SEARCH_CAP`), or Serper has said within the hour that its credit is
(`search.out_of_searches`), the nightly loop does not run a search pass and says why in one
line, and a run that chose its own rows stops before its next row, the agent pass with it.
On 12-22 a pass began after the night's last search: 53 minutes and ¥2.57 for nothing, and
on 11-05 one that ran out part-way spent another ¥2.8. Rows named by id are still worked,
with the harvesters that need no search.

**`--pipeline` points the work at campuses the forward views cannot place**, with
`--select` or `--all`: rows under construction or in permitting that have no expected
online date or no planned capacity, largest planned capacity first and unknown size
last, asked about those two fields and nothing else. A campus with no date is missing
from the supply-by-year chart and can never be flagged as late; one with no size adds
nothing to it. On 2026-10-26 that was 111 of 258 campuses under construction and 135
of 169 in permitting, and the `--t2` order seldom reached them: it ranks by how close a
row is to the bar, and these rows usually miss one of nine fields at most. The
overnight loop now gives them their own pass before the T2 one: 45 rows on 180 articles
since 2026-10-31, when the nights' volumes rose by half; 30 on 120 when the pass began,
out of the 80 rows the T2 pass had alone. Rows asked twice with nothing found are
passed over exactly as above, so the same campuses do not come back every night.

**`--fresh` makes a second pass the same night take new rows**, with `--select` or
`--all`: a row with any field looked for today (UTC, the day `tracker.attempts` stamps
on its lines), or answered today with nothing usable, is passed over. A field gets two
attempts, so without it a row the first pass asked about is still on the list,
closest-first hands it to the second pass, and that pass searches the same pages for the
same nothing — how enrich came to be 86% of the bill on the nights of 2026-09-24 to
09-29, and why it was cut to one round. Since
2026-11-04 the overnight loop enriches in two rounds again, the second with `--fresh`
on both the pipeline and the T2 pass: grouping the news watch's searches by company
freed about 500 searches a night, and on 11-03 enrich left ¥29.63 and seven hours
unused while 681 rows below T2 still had fields worth asking about and round 1 reached
75 (`attempts.asked_since`). Since 2026-11-15 a fixed night goes on past round 2, each
pass again `--fresh`, while the pass before it filled at least five values
(`steps.PASS_YIELD`, at most six passes of a kind, `Night.paying`): the three fixed
nights before stopped at their fixed point with 4-5 hours and up to ¥6 unspent after
second passes that had filled 5, 17 and 34 values. A pass that fills fewer ends it, and
the rounds after it go stale and stop the night as before.

**`--rank table` orders a test group's rows by what rows like them have yielded.**
The two rules above come close to the reverse of the order that pays. Over the 6,249 row
passes from 2026-11-06 to 12-22, a campus searched for the first time gained a field 35%
of the time, and one whose last five passes had found nothing, 1%; one campus had 64 passes
in those weeks, for nothing, and 666 that lacked a field a reader acts on had none. So with
`--group` (above) and `--pipeline` or `--t2`, `--rank table` takes the group's rows in the
order of the ranking table (`tracker/night/ranking.py`) instead of the pass's own rule:

* **What the table estimates.** From the outcome log ([below](#what-a-search-pass-records-about-each-row)),
  the chance that a search adds a cited value that holds, for each field the row lacks,
  in cells by the pass, the row's stage, the field, how often the field had been looked
  for in vain (never, once, twice or more), whether an article came out since the last
  look, and the kind of company that runs the row. A cell seen a handful of times is
  mostly noise, so each borrows from the cell above it with the weight of five trials:
  pass, stage and field; pass and field; the field alone; every field together.
* **Where it starts.** From what the passes found on the 41 nights before that log began,
  counted per cell and shipped with the code (`tracker/seed/search-yield.toml`, which says
  where the counts came from), so it orders rows from its first night. A cell of that
  history weighs at most 25 trials, however many it holds, so the nights since soon
  outweigh it.
* **Held, not merely found.** A find the next night's survival check ruled out counts
  as a failure, and one nobody re-read counts at the share of its field's re-read finds
  that held. Investment scores nothing: it is not a field a reader acts on, and the
  search agent's own investment figures are never set.
* **The score** is the sum of those chances over the fields the pass would ask the row
  for, divided by what the pass has cost a row over recent nights (the step record's
  median): values expected per yuan. It is then divided by one plus the row's empty looks
  in a row — the most any of those fields has had, as the row's notes record them, or the
  passes the outcome log saw end empty if that is more — because the table stops counting
  at two.
* **The order.** The pass's own filters run first — rows with something left worth
  asking, `--fresh`, the group — and the best-scoring rows are taken, with two shares set
  aside. **A third** are kept for rows no search pass has ever worked on (no look on the
  row's notes, no line in the outcome log), those lacking three or more of the fields a
  reader acts on first: on past nights a first look added 0.9 values to such a row, 0.5
  to one lacking two and 0.4 to one lacking one. **A tenth** are drawn at random from the
  rest, seeded by the night, the group and the pass, so a night run again draws the same
  rows; without the draw the table would only learn about the rows it already favours.
  Both are spread through the list, so a pass the money cuts short still has its part of
  each. Rows that score alike keep the pass's own order. A table that cannot be read or
  applied leaves the pass its own order and says so, and a log line in a shape the code
  cannot read is left out of it: the ranking is an experiment on half the rows, never
  worth the night's pass.
* **How well it orders.** Fitted to the nights up to 12-12 and tried on the 34 passes of
  12-13 to 12-22, the first half of each pass in this order held 176 of the 224 values
  found (0.23 a row) where the first half of the order those passes ran in held 72 (0.10
  a row). Not all of that is choosing better: what a pass's early rows leave of its articles
  goes to its later ones, and the rows this order puts first had read 4.4 pages each against
  2.5. Per yuan, which is what the morning report compares the groups on, it found a third to
  two fifths more when each order stops at half the pass's cost. It re-orders rows the old
  rules had chosen, so it says little about rows never tried; that is what the third is for.

**`--segment ACTION:KEY=VALUE,...` weighs the order by one of the morning analyst's
segments** (repeatable, with `--rank table` only): `exclude` leaves out the rows it names
and `boost` doubles their score in the table's order; the keys are `stage`, `field` (a
missing one), `company_type` and `state`, held to the same bounds as the analyst's
proposal (`tracker/night/powers.py`). The night gives group A's ranked passes the
segments in force, and only when a person reviews the analyst weekly; group B's never
([The morning analyst](../morning-analyst.md)). A boost multiplies the table's score, so
a row the table expects nothing of stays where it was, and the random tenth is drawn
from the rows left in.

`tracker director ranking` prints the table; `--row ID --kind pipeline` (or `enrich`)
explains one row's score field by field, with every level each chance borrows from. The
outcome log marks what chose each row (`table`, `unsearched` or `random`), with the values
the table expected of it, so its forecasts can be checked against what the runs found.
Each ranked pass also keeps its whole order with its night (`search-ranking.jsonl`, beside
the outcome log: the first 300 candidates and every pick of the last 400 passes, about three
months), so the ranking can be judged on the rows it passed over as well.

**The nightly loop ranks group A only.** Group A's passes run with `--rank table` and
group B's without (`groups.RANKED_GROUPS`, `steps.split`), so group B stays today's order
and the comparison between them says what the ranking is worth. Until 2026-12-24 group A
was to wait a week after the draw, both groups running alike to measure how far two groups
drift apart by chance; that wait was for a table that started empty. The step record marks
a ranked pass (`policy: ranked`), and the morning report's test-group lines say from which
night group A has been ranked and give the difference between the groups before and since.

## `--basics`: the fields that say what a project is

A modifier rather than a fourth way of choosing rows — it changes which *fields* are
chased, so it composes with all three entry points. Alone it also picks the rows.

| Flag | Cost | What it does |
| --- | --- | --- |
| `--basics` | the cheapest mode | Chases the eight fields that define a row: `name`, `company`, `state`, `country`, `phase`, `mw_planned`, `mw_built`, `expected_online`. The agent is asked about four of them instead of eight, and search queries narrow to match |
| `--fields a,b` | narrower still | An explicit list. Refuses anything outside `gapfill.FILLABLE_FIELDS`, naming the choices |
| `--token-budget N` | a ceiling, not a cap | Stops the agent pass **between** rows. `0` (default) means no limit |
| `--max-attempts N` | compounding | Stops asking about a field after N fruitless tries. Default 2; `0` asks every time |

**Presence alone could not be the check.** `name`, `company`, `state`, `country` and
`phase` are `NOT NULL`, and `ck_project_locality` forces a city or a county, so a
scan for *missing* basics returns nothing. The condition therefore asks two
questions: whether the three nullable fields are there, and whether the values rest
on a citation rather than on a schema default. A row whose `phase` nobody ever
stated reads `announced` and presents it as though a source had said so —
`gaps.provenance` has called that `DEFAULTED` all along and nothing acted on it.

`country` is deliberately exempt from the provenance half. No article about a campus
in Ohio says it is in the United States, so `US` arrives by default on essentially
every row and is *correct*; demanding a citation would fail the whole database for
being right. The hand-cleaned reference row caught that the first time it was asked.

**See the size of the job before paying for any of it.** `tracker clean` reports the
same condition as `basics_defined`, free, read-only and without the write lock. It is
reported but is **not** a tier condition, following `capex.suspected_duplicates`:
adding one moves every row's tier in a single commit and buries the signal it exists
to raise.

## The six harvesters

`derive` is stage 1 and sits outside the round loop. The other five run inside it,
and `Harvest.skipped` is what puts "search unavailable" on screen rather than in a
debug log.

| | Cost | Runs | Draws on |
| --- | --- | --- | --- |
| derive | free, no network | once, before round 1 | Census reference data |
| queue | free | every round | `ingest_url` rows still `discovered` |
| retry | one fetch each | every round | this project's URLs in `RETRYABLE_STATUSES`, less any that failed the same way three times running, and less Google's redirect links, which nothing here may open (`discover.retryable`; [what becomes of those](sync.md#a-finds-google-link-becomes-its-page-before-the-queue-is-read)) |
| archive | none when discovery walked the archives in the last 12 hours, else ~100 requests; once per batch | round 1 only | configured `[[sitemap]]` entries, read from discovery's walk when it is that recent |
| search | one query each, sent once a run, capped at `MAX_QUERIES` = 12 | every round | Serper / Google / Brave / Bocha |
| refresh | one fetch each | round 1 only | the project's own citations |

The archive is why this works without a search API: it reaches back years, needs no
key, and `matches_known_project` reduces thousands of URLs to the handful about one
project.

**It does not walk an archive discovery walked the same night.** `tracker discover`
walks every archive at the start of the nightly loop and keeps each sitemap it
fetched (`discover.RememberingFetcher`, in the `sitemaps` cache); a sweep within
twelve hours of that walk reads the copy (`discover.RecentWalkFetcher`,
`WALK_FRESH`). On 2026-10-19 the loop's enrich walked all 28 archives an hour after
discovery had: 101 requests, 69 of them sitemaps and 32 robots.txt files, for the
same bytes. Twelve hours covers the whole night, which starts at 18:01 with discovery
and stops within ten; enrich run by hand the next working day, 14 hours or more on,
walks the archives itself as it always did, and so does a sitemap discovery could
not fetch that night. A post an archive adds between discovery's walk and enrich's is
queued by the next night's discovery, where the queue harvester finds it. The sweep's
note says how many sitemaps came from the walk.

A search result is also kept on disk for `TRACKER_SEARCH_CACHE_DAYS` (default 7):
each overnight round is a new process, so the per-run memo forgot every query, and
one night sent 487 of them, most the same queries round after round.

**The day Google gives a result dates its page when nothing else does** (since
2026-12-24). A claim from an undated page can never be out of date, and 1,759 of the
4,174 pages research found by search and read in December had no date, while the search
client was dropping the one Google sends. It is kept as the day itself, not as "3 days
ago", because the result may be served from disk a week later, and a date counted in weeks
or months is not kept at all (`discover.result_date`). It goes to the prompt and the
citation (`crawl.run(dates=)`), and only ever stands in: the page's own date, the one in its
address and SEC's come first. One learned later replaces it on the queue row, and on the
citation when it is the earlier, as for any citation. **It reaches the queue row only once
the page itself has been asked** (`crawl._asked_its_date`): an undated row is what the
nightly `backfill dates` asks the publisher about, and text from the cache or from
DeepSeek's fetch carries no date. That step had found 269 of research's finds their own date
by 2026-12-23, 261 of them pages last read from the cache.

**Every URL a harvester offers is labelled with its name** when the queue did not
already hold it (`ingest_url.feed` = `enrich:search`, `enrich:archive`, ...). Until
2026-10-18 nothing was: 178 of about 205 URLs the phase touched on 10-17 carried no
label, the Kuna go-live among them, so nobody could say which harvester finds what.
`tracker news report` now counts each one. Each search is also a line in the night's
spend ledger and counts against the night's search cap (`TRACKER_SEARCH_CAP`), which
this phase shares with the news watch.

This is not the news watch. Enrich asks what a row is *missing* and stops asking once
it is full; `tracker news` asks every campus what has been *said* since the last
look. See [sync](sync.md#keeping-up-what-discovery-looks-at-every-night).

## What a read costs, and what is not read again

The reply is what the bill is made of, so the first four of these shorten or skip
it; the last two keep the article budget for pages that can be read at all.

* **A page unchanged since its last read is not sent to the model.** `crawl.run`
  compares the page's hash with its last good read, and when that read was under the
  same prompt the answer is already stored (`crawl.unchanged_reads`, the check the
  sync refresh phase has used all along). On 2026-09-29, 359 of the 420 articles
  enrich extracted came out of the local cache unchanged. A skipped page is counted
  as `unchanged`, not as read, so its share of the article budget goes to a page that
  is new. `--reread` sends it anyway — for when the gate in code has changed and the
  prompt has not.

  Two kinds of page got past that check until 2026-12-23, and were two thirds of what
  enrich read: ¥5.5 a night for a third of the values. One was **a page an earlier version
  of the prompt read**, though the edit since could not have changed its answer; its
  reading now stands unless the page says what the edit is about (`vintage.stands`). The
  other was **a page already read and found to hold no campus**, which was asked again
  for every row a search turned it up for; it is asked again only for a row it names, by
  town, county or campus name (`enrich.names_it`).
* **The model is asked about this row only.** A roundup page names eight or
  twenty-eight campuses; the prompt asked for all of them, the model wrote every one,
  and all but five were thrown away. `crawl.focus_note` is appended to the message —
  never written into `extract-v1.txt`, whose hash is the version stamp on every
  citation — asking for this project's object alone. The evidence gate is unchanged.
  `--no-focus` reads the whole article, which also updates the other rows it names.
* **A read for one row never founds another.** Asked about one project, the model
  writes it under the article's own name — "Nebius AI / Highridge Business Park",
  "Skybox Datacenters Austin" — which matched no row, so on 2026-09-30 each became a
  second row beside #1299 and #552, counted twice in the totals until merged. A
  focused read now runs `existing_only`: its reading lands on whatever existing row it
  routes to, and a campus that matches none is logged by name and not created.
  **And a record that names this row lands on it whatever its spelling**
  (`focus_route`, `keys.names_this_row`): the same operator, the same state, and a
  town or county that matches once spaces are ignored, or none. On 2026-10-19 nine
  reads fetched for their own rows were thrown away as "laporte" against "La Porte"
  and "boxminer io" against "Boxminer" — an exact key decided where they landed.
* **A new page that does not name this campus may be set aside unread.** A search brings
  pages that mention the company somewhere, or the town somewhere, and nothing of the
  campus. Before a page not read before is put to the model, its score says how promising
  its text looks ([the page score](../page-score.md)), and one of the least promising is set
  aside for free unless it names this campus's company with its town, county or name. Of
  396 such pages in the five weeks to 2026-12-22, the 254 that named it added something six
  times and the 142 that did not, never. It is counted like an unchanged page: its share of
  the article budget goes to the next page.
* **A page nothing can read is read last.** A publisher marked `closed` in
  `tracker/seed/feeds.toml` answers every client with a challenge, its articles
  included, so unless a body was cached before the block a fetch of one can only
  fail — and a failed fetch still spends the article budget, which is this row's
  share of the night's. Each round moves those pages behind every other harvested
  page before it cuts the batch, so they are tried only when nothing readable is
  left. See [sync](sync.md#where-the-queued-rows-come-from), rule 4.
* **A file is not read at all.** Nothing here takes text from a PDF, a spreadsheet or a
  picture, and research spent 24 to 48 reading places a night on them in the week to
  2026-12-22. Every harvester's finds are held to the queue's own test for files, by the
  address's ending (`screen.file_kind`), before the round cuts its batch (`Round.urls`);
  four in five give themselves away like that, and the rest are known only once fetched.
  County reports go with the others, because they never could be read: of the 1,193 such
  addresses on record not one ever was. The queue's other rules are not applied here,
  since research uses pages they name: it had asked for 52 ZIP-code listings by 2026-12-23
  and 46 are cited.

**What is the same for every row is worked out once a pass.** Which publishers refuse
every read takes a second to learn from the 44,000 pages tried, and matching a row to its
pages means turning some 23,000 queued, failed and archived addresses into words. Each
row used to do both again. On a copy of the 12-23 database a pass of 45 rows spent 86
seconds on it and now spends 12, and reads the same pages in the same order. The words are
remembered (`discover._page_words`); the list of publishers is made once by `run_many`
and brought up to date after each round for the publishers just asked
(`discover.relearn`), since the pass's own reads are all that changes it meanwhile. So a
publisher that refuses its fourth page goes last for the rows that follow, and one that
lets a page be read comes back, as before.

A reply that runs out of room inside its own reasoning is retried with reasoning off
(`llm.without_thinking`), not with more room: with reasoning on, a model told
not to deliberate deliberates anyway, and 31 calls hit the ceiling, 32,768 tokens then
and the provider's own maximum now, in four nights, most of them twice. So is an answer that began as JSON and did not
parse (`LLMJsonError.cut_off`), whatever the provider said about truncation: four
long multi-project replies on 2026-10-19 stopped short with the provider reporting
"stop", the retry repeated the identical request, and one article ended as a parse
error that way. The retry is told the answer was cut off, not that it reasoned too
long.

## Why a round stops

Nine reasons, each reported verbatim as `stopped_because` — one, **"read its share of
the article budget"**, is the batch budget below, and another, **"every field it was
asked about is filled"**, ends a `--basics` or `--pipeline` row as soon as the fields
it was chosen for are filled, so the rest of its share passes to the next row. Two
are worth knowing:

* **"a full round filled nothing new"** is the real stop condition. "Cost no
  object" means bounded by diminishing returns; `--max-rounds` and `--max-articles`
  exist only so a bug cannot spend without limit.
* **"nothing harvested — already holds N of the 12 tracked fields"** is a refusal
  to work, phrased so it cannot be misread as an accomplishment. It names the flags
  that override it.

## Budget arithmetic

`--budget` (default 200) is the whole run's article count, not per project, and it
is a ceiling. `run_many` divides it as it goes: each project may read the budget
still left divided by the projects still to run, **across all of its rounds**, and
never more than `--max-articles` in one round; what a project leaves unread passes
to the ones after it. Measured before any division, a budget of 120 across thirty
projects was consumed by the first five and twenty-five never ran — the run is
judged on how many rows clear the bar, so every selected project gets a turn.
Measured before the share was a total, it was applied per *round*, so a project read
it up to six times over and the budget was only checked between projects: `--budget
120` over ten projects read 144 articles and reached two of them. It now reads 120
and reaches all ten.

## The settle stage

After the rounds, before the report. Harvesting sources is what *creates*
disagreement, so this is the moment the question arises and the claims are in hand.
Every still-contested field — not only the ones this run added — goes to
`conflicts.solve` on the **judgement** tier (the reasoning model at `high`, one call
per field), deliberately not the extractor that read the articles. It writes, unlike `tracker logic conflicts`, which proposes;
`--dry-run` suppresses the write along with everything else.

**Each answer is committed as it is applied.** `sync` hands the same session to the
agent pass, which rolls back on its first error, so an answer left flushed was paid
for and then lost: on a copy of production one row went from 36 superseded marks to
39 and back to 36. The stage runs through the shared runner (`tracker.judged.run`,
the loop every paid pass uses), so a dispute whose write raises is rolled back and the
rest go on, and the night's money (`spend.ceiling_reached`) is asked about before each
dispute. One project's disputes are asked one at a time: they all name that project,
and the runner never has two questions about one row out at once.

A settled field needs no bookkeeping to avoid re-asking. Applying an answer marks the
losing claims `superseded`, which demotes them out of `confirmed`, and a dispute needs
two quote-backed claims — so a settled field stops being contested.

**A refusal is remembered** (`tracker.declines`, kind `settle`, migration 0031). It
writes nothing to the row, so it used to be re-asked on every run — and the overnight
loop re-selected the same rows each round and paid again for every refusal they
carried. It is keyed on a hash of the claims the model was shown, so a new claim, a
superseded one, or a re-read that changes a quote is a different question and is
asked; so is anything after the thirty-day cooldown. A failed look — the request
failed, or the reply was unusable — is held for the night only (`declines.ERROR`).
Until 2026-10-29 an unusable reply was held for a month as though the model had
refused, and a failed request not at all, so the next round paid for it again.

`LLMUnavailable` here is caught and reported as a skip rather than raised. The
harvest is already written, and losing it because the judgement tier has no key
would throw away every article the run paid to read.

## The agent pass

`--agent` (on by default) runs the agent per project **after** the harvest rounds
(`gapfill.fill_rows`, through the shared runner `tracker.judged.run`), committed per
project so a provider failure on row 20 keeps the first 19, and a row whose write
raises is rolled back while the rest go on. A provider that goes away mid-run is waited
for, each row where it was
([when the provider stops answering](../ingesting.md#when-the-provider-stops-answering)). The runs overlap — up to
`TRACKER_LLM_CONCURRENCY` rows at once, one for a local model — each reading through a
session of its own, since its evidence tools only read (`gapfill.investigate`); what
it found is stored on the main thread, in input order (`gapfill.conclude`).
`--token-budget` bounds how many rows start, at what a row has cost so far, counting
the rows still out. The night's money is asked about before each row starts and before
each project of the
harvest (`spend.ceiling_reached`, `TRACKER_SPEND_CEILING_CNY`); once it is spent the
command starts nothing more, keeps what it did, and prints `spend ceiling reached`. A
failed call is rolled back and asked again next round — it is not held for the night
the way the other passes' failures are, because the decline store has no kind for this
pass. An answer that could not be used is (below).
It is the expensive rung — roughly 77,000 tokens a row against a few hundred for a
query template — so it is pointed only at the residue the templates could not
reach. Rows with nothing left to fill return before making a call. Refusals are
printed as loudly as fills: a refusal is the evidence gate working, and a run that
quietly dropped four facts of five should not look like one that stored all five.

**The agent looks for investment and never sets it** (`gapfill.AGENT_WITHHELD`,
`upsert.WITHHELD`). Against the verified answers on 2026-11-11 every investment figure
it had set was wrong — 0 of 5, where the article reader's were 18 of 25 — each a real
figure that was not the campus's data-center investment: "estimated to exceed $25
billion", a price "between $70 billion to $90 billion" across all phases, a company's
pledge to a state over twenty years. From then until 2026-12-18 it was not asked at
all, and that cost more than the mistakes: only the agent records "looked, nothing
published", so investment could never be searched out. On 12-17, 928 of the 1,116 rows
held below T2 by an empty field were missing it, and the T2 pass kept choosing rows
whose only gap it could not ask — 60 of its 75 picks asked nothing.

So it is asked again. A figure it finds goes onto its citation as evidence, 待确认 with
the reason `agent_only`, and sets nothing; the look counts as one that set nothing. When
the find's own sentence says it is something else — a purchase price, a loan, a figure for
more than the campus — it is filed under that instead (`crawl.money_kind`, `wider_kind`,
the article reader's own rules), and a rule made later reaches the finds already on file
every night (`backfill._regate_money`). The run prints the row as "found only a figure it
may not set", with the figure, its page and what became of it on the line below.

Two such looks make the field searched out, which the console shows as **not stated** or,
when the agent found a figure, as **found, unconfirmed**, with the figure and what it needs:
a person or the article reader to confirm it is the campus's cost. A figure the row has
ruled out or refused **on any of its citations** is not offered that way
(`upsert.agent_finds`): the agent finds a struck figure again on a page nobody had read,
and 4 of the 13 campuses the finds of 2026-12-18 to 12-22 would have marked showed one. And
"not stated" says which of two things it means: "no source published one", or that what its
sources give was set aside. On 2026-12-23 the first was said of 177 empty fields that a
citation did give a value for. `tracker clean` tells the three apart as well.

The article reader gets its chance the next time enrich works on the row, which reads the
row's own citations again before the agent is asked, that page among them. A figure it
quotes there sets the field as any of its figures does. **One it says nothing of stays as
the agent left it** (`upsert._carry_finds`). The reading replaces the citation, and would
take the find with it; a second look that then came back empty, as 8 of 25 did from
2026-12-18 to 12-22, would leave "no source published one". The agent's other figures keep
whether the sentence states a plan, a contract or a guess (`_fact_axes`), as the article
reader's always have.

**The rule goes with the figure, whoever's citation it lands on.** When the row already
cites the article, the figure is added to a citation the article reader wrote: 34 of the
85 figures found from 2026-12-18 to 12-22. A rule that asked only who wrote the citation
let it become the campus's investment there, even over the article reader's own refusal
of the same figure as a purchase price. As a 待确认 claim it sets nothing on anybody's
citation, and its envelope says only the agent vouches for it, so that it is never handed
back as quoted when a rule that refused it changes or a ruling on it is lifted.

A citation holds one figure a field, so on such an article one of the two goes
(`upsert.fold_reading`, in a row merge too):

| What the citation holds | What becomes of the agent's find |
| --- | --- |
| No investment, or one with no usable sentence | it is kept, with its sentence |
| The same figure, ruled out or refused | the ruling or refusal stands: the figure is answered |
| Another figure, ruled out | the ruling stands, because it guards the next reading; the run says "not kept", and the find is only in the row's notes, until the page is read again |
| Another figure, refused for its own sentence | the find is kept: the price of the land says nothing of the campus's cost |
| Another figure, quoted | that one stands, and the field is set |
| A find of an earlier look | the earlier one stands; the other is in the row's notes, until the page is read again |

A find that was ruled out keeps its ruling when a verified answer, or the article reader's
copy in a row merge, quotes the same figure from that page. But it is no longer the agent's
alone, so once the ruling is lifted the figure counts (`upsert._Citation.absorb`).

**What a run leaves behind is decided field by field.** One answer can hold every kind
below, and none costs another its record:

| What the run did about a field | On the row | Counts as a look |
| --- | --- | --- |
| Quoted a value, and the field took it | the citation and the value | not needed |
| Quoted an investment figure | the citation, as evidence, or only the row's notes (the table above) | yes |
| Reported nothing for it | nothing | yes |
| Gave only facts that failed the evidence gate: a sentence not in the article, a page it never read | a dated line in the notes | no — a bad quote does not show that nobody published the figure. Asked again, another night |

A run in which nothing passed the gate prints "unusable" and is rolled back whole, like
one whose call failed. Until 2026-12-23 so was a run that had found only an investment
figure. The evidence and the look went with it, and the row came back at full price: 72 of
the 618 runs that answered from 12-18 to 12-22, one $11 million figure eight times over,
and 14 rows below T2 for nothing else.

**An answer that could not be used is not asked for again the same night**
(`attempts.note_unusable`, `attempts.resting`). It left no record at all, so the night's
next pass took the row up again: 22 times in those five nights, 14 of them to fail the same
way, 4 to come back with nothing, 1 to end in an error, 1 to find an investment figure and 2 to
fill the field. Now every field an unusable run was asked rests until the next day (UTC), as
does a misquoted field of a run that was otherwise good. It still counts toward nothing: the
field is asked the next night, and only two real looks settle it.

**The sentence has to state the value, as it does on the crawl path.** Until
2026-12-04 this pass checked only that the quote was *published* — `agent.verbatim`
— and not that it asserted the figure, so an agent could cite a real sentence from
a real article and attach a number the sentence never mentions. The value then
landed in `claims` with no 待确认 marker, so `upsert.derive_fields` counted it as
quote-backed: it raised the row's confidence, counted toward "9 of 12", and took
the field off the worklist (`enrich.pursuable`), so the right figure had to be
found again at full price or never was. `gapfill.apply_facts` now runs
`crawl._stated_in` on the accepted sentence, and `phase` goes through
`normalize.norm_phase` as every other path does — a model writing "Cancelled" used
to arrive as a string outside `vocab.PHASES`, which `upsert._resolve_ladder`
ignores by exact membership, so the terminal stop was dropped in silence.

A fact from an article the row already cites is **added to** that citation, not
written over it. The agent reports only the gaps it came for, so treating its
answer as a re-read of the whole article would erase every other claim the
citation made, and the purity rule would then clear each figure those claims were
the only evidence for. It is folded the way a second project from one article is
(`upsert.fold_reading`): the first reading stands wherever both quote a field.

**Three rails decide what it is not asked, and all three save by not calling.**

* **Only rows the harvest reached.** `run_many` stops when the article budget runs
  out and leaves the rest of the list untouched, but the pass was handed every id
  that had been *selected*. Measured on the shape that prompted this: `--all` over
  403 rows at `--budget 200` gives each row one article a round, exhausts the budget
  after roughly fifty of them, and then billed the agent for all 403 — about 85% of
  ~31M tokens spent on rows the cheap rung never opened.
* **Fields already looked for.** `tracker.attempts` records a fruitless asking in
  `project.notes`, the prose channel re-ingesting never erases, and `enrich` stops
  asking after `--max-attempts`. It is a cap, not a verdict: the record carries the
  day and the citation count at the time, so once its wait is over a field reopens on a
  row that has gained a citation published since.
  `audit.settled_codes` documents what a decision that never expires costs.
* **`--token-budget`, between rows only.** Aborting a run in flight would spend the
  tokens and store nothing, which is the waste it exists to prevent rather than a
  way to prevent it. A budget too small for one row attempts nothing and says so.

**And two rails inside a row's run**, from the agent loop every agent shares
(`agent.run`). Each tool has a ration per question — eight `read_article`s and four
`search_web`s (`agent.TOOL_LIMITS`) — past which it answers that it is used up. And
with two turns left the model is told to answer (`agent.WRAP_UP_TURNS`): running out
of steps threw away everything the run had spent, and on 2026-09-29 this pass ended
"reached 12 steps without deciding" twelve times and found one fact all night. A
"nothing found" answer is an attempt `tracker.attempts` records; running out is not.
Nor is a run whose searches the night's search cap refused (`agent.SEARCH_REFUSED`,
`TRACKER_SEARCH_CAP`), or that Serper put off through every wait (`search.RateLimited`):
it never looked, so its "nothing" is an error and records nothing, and one that found only
an investment figure records a look for that field alone. A run that did store something is
the exception: its other fields count as looked for, refused searches or not, because
nothing says which field each search was for. Once searches run out no further row is
started.

**Under `--t2` a row is asked only about the gaps that hold it below T2.** It was
chosen for those, and asking about every empty field as well is how a self-built Meta
campus got Meta written in as its own customer — a field T2 deliberately does not
demand, because its absence is usually the truth.

**A fact counts only if it reaches the row.** A fact attached to a citation whose
claim about that field an earlier ruling struck stays struck: COL4 re-found the same
ruled-out $150M on two nights and was reported as a gain both times. Now the pass
checks the field afterwards; a fact that did not land is reported as such and recorded
as an attempt, so the next night does not pay to find it again.

**The batch table counts what the pass found.** The table and its "projects at >=9 of
12" line were measured when the harvest ended, before this pass ran. On 2026-10-19
the table listed 13 rows gaining 15 fields while the agent pass, printed just above
it, had filled six more on six rows — #780's built megawatts and #879's investment
among them — and not one of them was in it. Each row is now measured again after the
pass (`EnrichReport.remeasure`), the harvest's gains and the agent's are listed in
columns of their own, and the closing line says how many fields the agent filled.

## What a search pass records about each row

A run that chooses its rows the way the nightly passes do — `--pipeline`, `--t2` — or
is given them by id writes one line per row it worked on to `fill-outcomes.jsonl`,
beside the night's step record (the directory of `TRACKER_SPEND_LEDGER`, else
`data/runs/`). The step record already says what each pass cost and how many values it
found; this says which rows the finds came from, which is what choosing better rows
needs. Each line describes the row as the pass found it, and what the run did:

* the night, the pass (`pipeline`, `enrich` for the T2 pass, `rows` for rows named by
  id) and the test group, when the pass ran on one;
* the row's stage, and the kind of company that runs it: a hyperscaler, a developer or
  colocation landlord, an AI cloud or former miner, or other. The kind comes from the
  company registry and the operator roster (`seed/operators.toml`), the same list
  capex reads, and a company filed under a parent takes the parent's kind;
* the fields a reader acts on that the pass asked for and the row lacked — planned and
  built megawatts, the online date, the first-announced date, the city; never
  investment — with how many times each had been looked for without success, and
  whether an article had come out since the last look; how many of those five fields the
  row lacked in all, and whether anything on it had ever been looked for;
* which of those fields held a value when the run ended, and the values. Every value a
  pass stores rests on a quoted citation, so a field that went from empty to held is a
  cited find.

A row the article budget or the money never reached gets no line, and neither does a
dry run or a run that chose its rows by closeness to the nine-field bar. Writing the
log can never fail the run: a line that cannot be written is lost, never the run's work.

**Whether a find held is checked the next night.** Nothing else re-reads a value no
rule flags, so in round 1 the nightly loop puts a random 20 of the previous night's
finds, half from each test group, back to the logic agent and files whether each held
or was ruled out (`logic resolve --survival`, `survival.jsonl`; [logic](logic.md)). It
is the loop judging itself, so the verdicts only rank rows.

## Two failures the comments record

Both invisible from the outside, and both shaped the current call:

* `cache_dir` was once absent from this call site alone, and a 36-hour `--all` run
  read ~3,000 articles while caching none. Three later steps read that cache rather
  than the network: `ingest reread`, `backfill blocks`, and
  `riskcheck.article_for`.
* The archive sweep once ran before anything asked whether it was needed, so
  `enrich 10` on a finished row fetched every configured sitemap and then declined
  to work. `will_harvest` mirrors the two conditions `run` breaks on, and lives
  beside them so a divergence is visible. The sweep also ran at `--budget 0`, where
  nothing is read; `run_many` skips it there now.

## When the loop director runs it

On a directed night ([The loop director](../loop-director.md)) enrich runs three ways.
The two selecting passes are the same commands as on a fixed night, at sizes the
director chooses: `--pipeline` and `--t2`, a second one the same night always
`--fresh`, never a third. The third way is new: **rows the director names**,
`enrich ID … --target 0 --budget N --fields F,…`, at most 40 rows a step, none merged
away and none already asked about today, with the attempt limit (`--max-attempts`)
left as it is. Everything above happens to those rows unchanged — harvest, extract,
settle, then the agent on what is still missing.

Two things can differ per step. The agent pass may run at an effort the director
sets — the only step allowed below today's, because its job is finding pages; the
reading and the settle stay at theirs. And the agent's task may end with a note of up
to 300 characters on where to look (`tracker/agent.py`, `_director_note`). The note
cannot reach the quote check: a value is still kept only when its sentence is in the
page.

## Source map

Touching any of these means the poster is in scope. Re-render with
`python scripts/render_workflow_diagrams.py enrich`.

| Concern | Where |
| --- | --- |
| Options, defaults, target defaulting, lock | `tracker/cli/enrich.py` — `enrich` |
| Round loop and stop reasons | `tracker/ingest/enrich.py` — `run` |
| Batch budget, one-time sweep and publisher list | `tracker/ingest/enrich.py` — `run_many`, `run(publishers=)`, `sweep_archives`, `ArchiveSweep`, `will_harvest`; `tracker/ingest/discover.py` — `unreadable_now`, `relearn`, `refusing_publishers(hosts=)`, `_page_words`; `tracker/ingest/discover.py` — `RecentWalkFetcher`, `RememberingFetcher`, `walk_cache`, `WALK_FRESH`, `run` (the walk it keeps) |
| Ranking a test group's rows | `tracker/night/ranking.py` — `choose`, `score`, `Score` (`empty`, `rank`), `Table` (`record`, `chain`, `chance`), `trials`, `HoldRates`, `load`, `history`, `empty_passes`, `cost_per_row`, `ranked_line`, `show`, `explain`, `PRIOR`, `EXPLORE`, `UNSEARCHED`, `MANY`, `HISTORY_CAP`, `ORDERS`; `tracker/seed/search-yield.toml`; `tracker/cli/enrich.py` — `enrich` (`--rank`, `--segment`, `--group`, `--draw`), `_ranked`; `tracker/night/powers.py` — `segment`, `segment_text`, `parse_segment`, `segment_score`, `segments_for_group_a`; `tracker/overnight.py` — `Night.apply_changes`; `tracker/cli/director.py` — `ranking_cmd`; `tracker/night/groups.py` — `group_of`, `RANKED_GROUPS`; `tracker/night/steps.py` — `split`, `RANKED`, `Step.policy`, `Step.segments`, `commands`, `label`; `tracker/overnight.py` — `Night.fixed_round`; `tracker/night/record.py` — `StepRecord.policy`, `group_report`, `ranked_since` |
| Row selection order | `tracker/ingest/enrich.py` — `select_projects`, `select_pipeline` (`keep`, `searchable`), `PIPELINE_PHASES`, `PIPELINE_FIELDS`, `pursuable`, `worth_a_pass`, `new_queries`, `t2_gaps`, `DEFAULT_TARGET_FIELDS`; `tracker/attempts.py` — `asked_since`, `resting`; `tracker/night/groups.py` — `group_of`, `load`, `order`; `tracker/overnight.py` — `enrich_rounds`, `Night.paying`, `Night.reserve`, `Night.run_fixed`, `Night.watch_accuracy`, `Night.checked`; `tracker/night/steps.py` — `split`, `FILL`; `tracker/night/steps.py` — `fixed_round`, `PASS_YIELD`, `FIXED_PASSES`, `commands` (`pipeline`, `enrich`, `rows`); `tracker/night/referee.py` — `review_step`, `SELECTING_PASSES`, `ROWS_STEPS`; `tracker/agent.py` — `_director_note`; `tracker/gaps.py` — `t2_gaps`, `unpublished`, `for_project`, `_NOT_BUILT_PHASES` |
| Harvesters | `tracker/ingest/enrich.py` — `harvest_queue`, `harvest_retry`, `harvest_archive`, `harvest_search`, `harvest_refresh`, `_derive`; `tracker/ingest/discover.py` — `retry_line`, `project_identities(project_id=)`, `matches_known_project`; `tracker/ingest/search.py` — `CachedProvider`, `cached` |
| Ignore-list filtering, and files | `tracker/ingest/enrich.py` — `Round.urls`; `tracker/policy.py`; `tracker/ingest/screen.py` — `file_kind` |
| The date of a page a search found | `tracker/ingest/search.py` — `SerperProvider.search`, `SearchHit.date`; `tracker/ingest/discover.py` — `result_date`; `tracker/ingest/enrich.py` — `Harvest.dates`; `tracker/ingest/crawl.py` — `run(dates=)`, `record_url(found=)`, `_asked_its_date`; `tracker/dates.py` — `undated_urls` |
| Reading, and not re-reading | `tracker/ingest/enrich.py` — `run(reread=, focus=)`, `focus_route`, `Round.refused_new`, `_origins`; `tracker/keys.py` — `names_this_row`; `tracker/ingest/crawl.py` — `run(existing_only=, origins=)`, `record_url(origin=)`, `_origin`, `unchanged_reads`, `focus_note`, `extract_one`; `tracker/ingest/vintage.py` — `stands`, `EDITS`; `tracker/ingest/enrich.py` — `names_it`; `tracker/llm.py` — `without_thinking` |
| A page set aside unread by its score | `tracker/ingest/pagescore.py` — `gate(focus=)`, `Gate.judge`, `names_row`, `Campus`; `tracker/ingest/enrich.py` — `run`; `tracker/ingest/records.py` — `IngestReport.set_aside`; and [sync](sync.md) |
| Pages nothing can read go last | `tracker/ingest/enrich.py` — `run`; `tracker/ingest/discover.py` — `unreadable_test`, `readable_first`, `closed_domains` |
| Settle stage | `tracker/ingest/enrich.py` — `_settle`, `settle_key`; `tracker/conflicts.py` — `disputes`, `solve`, `apply_outcome`; `tracker/declines.py`; `tracker/judged.py` — `run` |
| Agent pass | `tracker/cli/enrich.py` — `_gapfill_batch(t2_only=)` and the fields it returns per row; `tracker/gapfill.py` — `fill_rows` (its landed/unlanded check, `room`), `question`, `investigate`, `conclude`, `apply_facts` (`Applied`), `_standing`, `_fact_axes`, `AGENT_WITHHELD`, `Filled` (`verdict`, `kept`, `missed`, `unproven`), `TYPICAL_ROW_TOKENS`; `tracker/upsert.py` — `WITHHELD`, `_withheld`, `_Citation` (`finds`, `absorb`), `_carry_finds`, `fold_reading`, `_beside_a_find`, `agent_finds`, `any_claim`; `tracker/backfill.py` — `_reading`, `_regate_money`; `tracker/vocab.py` — `AGENT_ONLY`, `UNQUOTED_REASONS`; `tracker/webui/dataset.py` — `_nulls`, `_not_stated`; `tracker/facts.py` — `Statements.claims_by_field`; `tracker/clean.py` — `card` (`fields_published`); `tracker/agent.py` — `run`, `TOOL_LIMITS`, `WRAP_UP_TURNS` |
| The money ceiling, between projects and before each row starts | `tracker/spend.py` — `ceiling_reached`; `tracker/ingest/enrich.py` — `run_many`, `BatchReport.ceiling`; `tracker/judged.py` — `run` |
| No searches left | `tracker/ingest/search.py` — `out_of_searches`, `CachedProvider.holds`; `tracker/ingest/enrich.py` — `run_many` (`needs_search`), `BatchReport.unsearched`; `tracker/gapfill.py` — `fill_rows` (`room`); `tracker/overnight.py` — `Night.no_search`, `Night.run_fixed` |
| Spend by stage, page and campus | `tracker/llm.py` — `spend_stage`, `spend_about`, `record_spend`; `tracker/spend.py` — `parse`, `Call` |
| Waiting out a provider that is down | `tracker/llm.py` — `_Outage`, `OUTAGE_PATIENCE_S`, `arm_patience`, `providers_trouble`; `tracker/db.py` — `writing`; `tracker/overnight.py` — `Night.main` (`TRACKER_NIGHT_ENDS_AT`) |
| The basic field set, and the free scan for it | `tracker/clean.py` — `BASIC_FIELDS`, `BASIC_SOURCED_FIELDS`, `basics_missing`, `basics_worklist`, `basic_fillable` |
| Not asking twice | `tracker/attempts.py` — `exhausted`, `Attempt.waiting`, `WAIT_DAYS`, `MAX_WAIT_DAYS`, `owed`, `published_since`, `record`, `evidence_count`, `note_unusable`, `unusable_since`, `resting` |
| Parties and the megawatt basis | inherited: the harvesters run the crawl reader, so a citation from this command carries both. The agent pass builds its own citation and derives the basis, whether a figure is one building's, and how precisely a date was stated, itself (`gapfill._fact_axes`, `normalize.precision_in_quote`) — but unlike the crawl reader it does not move a month, quarter or half written as 1 January to its first day (`normalize.period_named_in_quote`); such a date reads as its year until `backfill precision` moves it; its parties come from `parties._inferred_parties`, which reads any citation's own claims |
| Scoring and reporting | `tracker/ingest/enrich.py` — `report_score`, `EnrichReport` (`remeasure`, `harvested`, `agent_gained`), `BatchReport` (`agent_filled`); `tracker/cli/enrich.py` — `_render_enrich`, `_render_batch` |
| The outcome log | `tracker/night/outcomes.py` — `chosen`, `asked`, `company_type`, `company_type_of`, `outcome_lines` (`picks`), `append`, `directory`, `night_of`; `tracker/cli/enrich.py` — `_chosen`, `_record_outcomes`; `tracker/night/record.py` — `ACT_ON` |

See also: [sync](sync.md), whose phase 5 is this command with `--enrich-budget` in
place of `--budget`; and [logic](logic.md), whose `conflicts` command is the settle
stage with `--apply` made explicit.
