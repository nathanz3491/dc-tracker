# `tracker sync`

> Everything in one command: find what is missing, read it, settle it, list it.

Seven phases. Five run on a bare `tracker sync`, which is the cheap keep-current
run it has always been; the two that spend the most are off until asked for.

It **writes**, holds one write lock for the whole run, and per `CLAUDE.md` §2 runs
on the production host:

```bash
ssh $PROD 'tracker sync --full'
```

> **Not `scripts/sync_db.py`.** That moves the database *file* between machines and
> shares only the word. It is [below](#the-other-sync).

![The sync workflow: seven phases with their caps, where queued rows come from, and the identity arbiter at the insert point](sync.svg)

## The phases

Numbered within the plan *this* run chose. A phase that was not asked for is
absent from the count rather than shown as skipped — "2/7 prospect — skipped" on
every ordinary run would train a reader to ignore the labels, and the point of
numbering a long run is that somebody watching it knows how much is left.

| | Phase | Default | Cap |
| --- | --- | --- | --- |
| 1 | **discover** — poll feeds, walk every archive for what it added, run place-anchored searches | on | `--since-days 45`, `--search` |
| 2 | **prospect** — chase operators the roster says we hold no rows for | **off** | `--prospect N` |
| 3 | **extract** — crawl the queue into new project rows | on | `--limit 15` |
| 4 | **refresh** — re-read the cited articles tried longest ago | on | `--refresh-days 30`, `--refresh-limit 15` |
| 5 | **enrich** — every method at the thinnest rows we hold | **off** | `--enrich N`, `--enrich-budget 60` |
| 6 | **settle** — re-derive, then rescore confidence | on | free |
| 7 | **projects** — list the result, and what is still unread | on | `--rows 30` |

`--full` turns on both optional phases (`prospect 5`, `enrich 10`) and adds
`--deep` and `--retry-failed`. It does **not** override a number you gave:
`--full --prospect 1` means one operator, because a flag that silently discarded
the value beside it would be a trap.

### Four caps, not one budget

They buy different things, and a single budget spread across all four would
silently favour whichever phase ran first.

* `--limit` buys **breadth** — new rows.
* `--refresh-limit` buys **currency** — rows that are still true.
* `--prospect` buys **coverage** of operators we are blind to. Nebius was absent
  from 300 projects and no amount of feed polling was ever going to say so.
* `--enrich` buys **depth** on rows that already exist. Its agent pass — the
  ~77,000-token rung after the harvest — sees only the rows the harvest actually
  reached, as in `tracker enrich`; it was handed every chosen row, so even
  `--enrich-budget 0`, which reaches none, paid for a model call on each. It shares
  enrich's savings: a page unchanged since its last read under the same prompt is
  not sent again (the rule the refresh phase below applies), an article is read for
  the row being enriched only, and a row with no fillable field left empty is not
  chosen. See [enrich](enrich.md#what-a-read-costs-and-what-is-not-read-again).

## Keeping up: what discovery looks at every night

Built on 2026-10-18 after Meta's own post "Kuna, we are online!" (published 09-03)
reached the database on 10-17, by accident. Three things had to change, and the
nightly loop (`tracker/overnight.py`, started by `scripts/overnight.sh`) now runs all three **first**, before anything
else can crash or spend the night: a host reset at 19:32 on 10-16 came before
discovery, which then ran last, and the day's news was lost.

**The keyword filter matches whole words, and remembers what it drops.** A term in
`[filter]` (`tracker/seed/feeds.toml`) matches whole words, and one ending in `*` the
start of a word: `stock` no longer drops Stockton, `jobs` no longer drops "creating
100 jobs", and `announc*` still catches "announced". A headline that names a tracked
campus is kept even with no keyword (`discover.known_project_test`), unless an
exclusion names it a podcast or a careers page. Every entry a feed or archive shows
is remembered with its verdict in `seen_url` (migration 0039) — queued, already
known, dropped (with the term or the missing tier), or listed — so a miss can be
counted, and `tracker discover --rejudge` puts every drop through a revised filter
and queues what it keeps. Before this, a dropped entry left no trace at all.

**Every archive is walked every night, and only what it added is judged.** The
[[sitemap]] entries used to be walked only by a hand-run `--deep`, last on 09-25,
and through the keyword filter, which dropped every one of Meta's milestone posts
("Hello Tulsa", "Kuna, we are online!", "Montgomery, we're growing"). Now
`discover.watch_newsrooms` walks them all each night and compares what each lists
with what it listed before:

* **An operator's own data-center newsroom is read whole** — an entry with
  `company` and `topic_implied`. Everything new on it is queued with no keyword
  test; only the exclusions still apply, so a careers page stays out. A mixed
  newsroom (about.fb.com, which also announces Instagram features) and a trade
  archive keep the filter.
* **The first walk of an archive is a catch-up, not news.** On an operator's own
  newsroom it queues what passes the filter or names a tracked campus, from every
  year, and records the rest as `listed`; from the second night on, an entry the
  archive did not list before is new. That is what brings in the campuses Meta
  announced and the database never held (Tulsa, Beaver Dam, Bowling Green, Henrico,
  Los Lunas). A third-party archive (a trade site's back catalogue, a directory) was
  swept under the old filter already, so its first walk queues only pages naming a
  tracked campus: rehearsed on a copy of production on 2026-10-18, the broader filter
  would otherwise have queued 1,700 of their old pages, 851 from one directory. The
  first walk of all 28 archives queued 1,106 entries; the second, nothing.
  "First" means most of what the archive lists is unseen, not that its name is new,
  so renaming an entry does not start it over.
* **A surge is a catch-up too.** More than 25 unseen posts on an operator's own
  newsroom in one night (`NEWSROOM_SURGE`) is not what it publishes: it is a child
  sitemap that failed on the first walk, a child newly in reach, or moved URLs. Read
  whole, DataBank's 488-post second sitemap would have taken three nights of reading
  ahead of the news, dated by a site-wide edit. They are judged as on a first walk,
  and the morning report names the archive.
* **So is an entry listed late**: first seen more than 45 days after its own date
  (`LATE_LISTING_DAYS`, wider than a month because a WordPress path dates a post only
  to the first of its month). On the first production walk, 2026-10-19, Utility Dive
  answered six of its monthly child sitemaps with a Cloudflare challenge; the night
  they answer, their 2024 articles are unseen, and judged as news they would have
  been queued as that night's. The morning report names the archive.
* **A post is dated from its address when it can be** (`/2026/09/`), and from the
  sitemap's `lastmod` only when it is new tonight: Meta's 2021 posts carry 2025
  dates, a site-wide edit.
* **Media sitemaps are not walked.** Meta's index names its children `sitemap-1`,
  `image-sitemap-1` and `video-sitemap-1`, none of them a "post" or "news" name, so
  all three were walked and logo attachment pages were queued (`_MEDIA_SITEMAP`).
* **The walk is kept for the rest of the night.** Each sitemap that answered is saved
  in the `sitemaps` cache (`discover.RememberingFetcher`), and a later walk within
  twelve hours (`WALK_FRESH`) — enrich's archive harvest, prospect's sweep — reads
  that copy instead of asking the site again: on 10-19 enrich re-walked all 28
  archives an hour later, 101 requests for the same bytes. A dry run keeps nothing.
  See [enrich](enrich.md#the-six-harvesters).

**Every campus is searched for news, on a schedule.** `tracker news`
(`tracker/ingest/watch.py`) is the per-campus question the research never asked:
*what has been said about this campus since we last looked?* One news search per
campus — its company as the press writes it ("QTS", not "QTS Data Centers"; both
halves of "Amazon (AWS)"; Meta for a row filed as Facebook), and its town, county or
distinctive name — limited to the dates since its last look and sorted newest first
(a page of ten ranked by relevance could be filled by the week's older stories),
daily for a campus being decided or built, every three days once it operates, daily
for any campus of a company a reader watches. **A quiet campus is looked at weekly**:
one first looked at two weeks ago or more that has gained no citation first seen in
the last two weeks (`QUIET_AFTER`, `QUIET_CADENCE`, `is_quiet`). Over the 14 nights
to 2026-11-04, 396 of the 892 campuses searched daily and 221 of the 350 operating
ones produced no readable article. Nothing is lost by it — the next look's window
reaches back to the last — the news arrives up to a week later, and any new
citation, from the watch or anywhere else, makes the campus daily again the next
night. A campus a reader watches is never quiet. "Daily" allows eight hours' slack
(`EARLY`): the watch starts after discovery, whose length varies, and an exact 24
hours skipped every daily campus on a night that began a few seconds early; at six
hours, the first look at every campus, run by hand at 00:11 on 10-19, made them all
due at 18:11, seven minutes after that night's watch began. A look whose search
fails leaves the clock where it was, so the next one reaches back past it.
**The follow-ups of one company's campuses go out as one search**
(`watch.split_followups`, `watch.group_queries`): `"Meta" ("Kuna" OR "Rayville" OR
...) data center`, as many towns as fit in Google's 32 words, from the earliest last
look among them, its pages turned while they come back full (Serper's news endpoint
returns ten a page whatever it is asked for, at a credit a page). A day of one town's
news is nearly nothing -- on 11-03, 1,083 one-campus searches returned 2,011 results
-- and a search is a credit whatever it returns. Measured the same night on fifteen
companies over a week, the shared search spent 53 credits and kept 228 results
where one search a campus spent 99 and kept 202; each found stories the other did
not, most of them general (the midterms, Kansai). Each result is labelled for the
campus it names (`watch.judge_group`), or `watch:company:<key>` when it names none,
and every campus in the search gets its clock moved only when all its pages went
through. **A campus that is its company's only one due, or has no company, shares its
state's search** (`watch.PLACE`): `"Texas" ("Abilene" OR "Amarillo" OR ...) data
center`, its results labelled `watch:place:<ST>` when they name none of its campuses.
The state, not the country, because a town's name alone is not a place — "Aurora" is
in Colorado, Illinois and Oregon. On 11-10, 263 of 964 follow-ups were alone in their
companies and went out one search each; by state they are about 60, which takes the
night's campus searches from about 500 to about 300. A campus still goes alone when it
is the only one of those in its state, has no town or county, or is more than 14 days
behind (`GROUP_MAX_GAP`), whose window would widen the search it joined. A campus's **first** look reaches back a year,
with a second search for the words its stage is waiting on ("online", "energized",
"delayed" for one under construction); up to `--baselines` campuses get one a
night, largest first, so switching the watch on catches the whole database up in
two nights. A result is queued as `watch:#<id>` when its headline and snippet pass
the filter or name the campus, and its date is in the window. No model is called.

**A campus past its online date is searched for going live before it is called late**
(`watch.golive_query`, `delays.awaiting_search`; `--golive`, 40 a night, most overdue
first, ahead of the follow-ups). The client's rule for a suspected delay is "past its
date, and a search still finds no news of it going live", and the flag used to skip
the search: on 10-22 half of its 14 campuses had simply opened years before without
an article we read (Savvis MP2, 2014; CH3, 2018; NTT Mesa, 2022), because a first
look reaches back only a year. One web search per campus, from 120 days before the
stated date to today, for the words of opening, energising, slipping or stopping;
results are queued as `watch:#<id>` and read that night. The search's time goes on
the row (`project.golive_checked_at`, migration 0047), and `delays.assess` flags a
campus only once a search made after its period ended has run
(`delays.searched_since_due`). A campus whose date slips later needs a new search
once the new date has passed. **A flagged campus is searched again every 30 days**
(`delays.GOLIVE_RECHECK`), after the never-searched ones: searched once, Tesla's Dojo
stayed flagged on a query that could not find its 2025 shutdown, and nothing asked
again. **Only a date a source states in its own words can make a campus late**
(`facts.stated`): on 10-24 five of the ten campuses past their date rested on a
待确认 date or a directory's copy. Four were records to fix -- a directory page's
guess, a month an article never gave, a misread copied by a directory, a 2013
announcement -- and the fifth, DC Blox Conyers, a real slip whose date the reader
had stated without a quote. They are not searched for either; a re-read that quotes
the date brings a real one back. **Each go-live check also re-reads the campus's own
listing pages** when they are more than 30 days old (`watch.relist`,
`watch.LISTING_STALE`): the directory pages it already cites, queued again and read
first beside the search's results. A listing changes with its building, and a
citation keeps what it said on the day it was read: NTT's VA10 page on datacenterHawk
read "under construction" on 09-15 and "Commissioned" by 10-26, while the row stayed
a suspected delay on the old reading. Searches still skip directories: their listings
disagree with the record often enough (one listed DC Blox's first Conyers building as
running in 2025 while the county said in May 2026 it was being built) that only a page
already cited for the campus is read.

**A result no campus story can be in is never queued** (`screen.not_news`, asked in
`watch._screened`): a PDF, a stock-quote or stock-chatter page (Stocktwits, Simply
Wall St, Seeking Alpha and the like; not stocktitan or investing.com's news, which
read and cite), a job posting, a directory's ZIP-code page, a page on a site that has
refused every read (datacenters.com, 0 of 192). By 10-19 the watch had queued 125
such pages, and the 42 tried produced one citation. A result on a publisher the crawl
has [learned refuses every read](#a-publisher-that-refuses-every-read-is-learned-not-listed)
is still queued, and set aside before it is read: dropped here, it would be gone for
good. **Nor is local news about
something else**: a result kept only because it names the campus is dropped when it
reads as a game, an obituary, a killing or a restaurant and carries no data-center
term (`screen.off_topic`). A campus's town and company were in a New Albany football
recap, a taqueria near MIT and a Tesla diner in Palo Alto, and the first look queued
all three.

**Most results arrive as Google's redirect links, not as pages.** They are queued all the
same, and [turned into the pages they lead to](#a-finds-google-link-becomes-its-page-before-the-queue-is-read)
just before the night reads the queue. The rules above that go by an address are asked
then.

**Then each company is searched as a company** (`watch.run_companies`), because a
campus search can only find a campus the database already holds: Microsoft buying
land in a county with no Microsoft row is invisible to it. Every company with three
or more campuses here is searched weekly, and one a reader watches daily, for
`"Company" "data center"` since its last search; the first reaches back a month,
since the campus watch's first look already read a year about every campus held.
Results pass the same filter and are queued as `watch:company:<key>`, read in the
watch's turn. **A week's company searches are spread a seventh a night**
(`watch.tonights_companies`): a week after a night that searched many, they all came
due together — 75 on 11-10 against about 16 on an ordinary night, which took back
what the state searches had saved. A weekly company is held once the night has
searched a seventh of all of them, most overdue first, and goes a night or two
later; its search still reaches back to its last, so nothing is lost. A watched
company is never held. About 20 searches a night.

**Six searches are out at a time** (`watch.Searches`, `TRACKER_SEARCH_CONCURRENCY`). Each
is two or three seconds of waiting on Google, and one after another the 656 of 12-22 took
27.7 minutes. Only the waiting overlaps. A company's next page is still asked for only
when its last came back full, what comes back is judged, queued and committed on one
thread in the plan's order, and a search is counted against `--max-queries` and the
night's cap before it is sent, so neither can be passed. Tried on a copy of the 12-23
database with a search made to take 0.8 seconds: 100 searches took 17 seconds instead of
84, and a whole night's plan left the same 2,248 queued pages in the same order, and the
same clocks, as one search at a time. A run stops for an outage once five searches have
failed in a row for each that may be out, thirty at six (`GIVE_UP_AFTER`): the six fail
together when the line drops for a moment, and that costs those six and not the night.

**Searches have their own cap.** They are prepaid credit, not the model bill, so
the spend ledger records each one (model `serper`) and `TRACKER_SEARCH_CAP` — 1,700
a night from the loop since 2026-11-04 (2,000 before, every one of them spent), of
which the watch, running first, may use all but 500 —
stops every command at it, the research's searches included. Outside the money
ceiling is not outside the report: the spend report and the news report price them at
about ¥0.007 each (`spend.SEARCH_CNY`, Serper's $50 for 50,000) beside the model spend,
because on 2026-10-19 the night closed on "¥9.89" while its 780 searches had spent
about ¥5.54 more. A search the cap
refuses is not a search that found nothing: the research records no attempt for it.
Credit running out mid-night is read the same way as the cap (since 2026-11-23): Serper's
"Not enough credits" — 402, or 400, 403 or 429 saying so — stops each step's searching
with "Serper's search credit is used up", and every command believes it for an hour
(`SerperProvider._out_of_credit`, `CREDIT_GONE_FOR_S`) rather than each asking again.
**Any other 429 is Serper asking to slow down, and a 5xx is Serper failing**: both are
waited out — 2, 4 and 8 seconds, or what `Retry-After` says — and after the fourth try
only that search has failed (`SerperProvider._post`, `TRIES`). Until 2026-12-24 every 429
was read as spent credit, so one would have ended the night's searching. A search still
put off after the last wait was never made (`RateLimited`), so an agent that found nothing
without it records no attempt, as when the cap refused it.

`tracker news report` prints, in the morning, what each source showed,
kept, read, failed to read, set aside unread and changed, how late the news arrived,
and warns when no discovery ran, when a feed's newest entry is over 45 days old, when a
fifth or more of what the news watch found is still behind Google's links, of whatever kind
(`desk.UNOPENED_SHARE`), and when search credit will not last a fortnight.

The failures and the set-asides are counted because the reads alone made a source
look whole. On 2026-10-19 the news watch showed 146 reads and 62 finds and nothing
else, while 115 more of its articles would not load (66 refused with HTTP 403, 32
whose robots.txt did not answer) and 410 left the queue unread — copies of a story
already read or queued, and pages on publishers closed to us.

## Rules that apply to a place, read the same night

A page the news step reads and finds no campus in is still saved, and since
2026-11-10 the nightly loop reads those pages a second way, right after the news:
for **rules that apply to a place** rather than one campus — a state's permit pause, a
town's ban, a ballot measure, a grid operator's large-load rule
([conditions](../conditions.md)). The article reader keeps only what a named campus
did, so in the week after the 2026-11-03 elections 72 articles about the vote were
filed "no project", and the Texas governor-elect's permit moratorium reached 21 of 205
Texas projects — only those a stock story happened to name.

* **Which pages, and what they cost.** The pages the news step settled, or set aside
  unread by their score, in the last two
  days that a free word test passes — three or more words a rule is stated in, a word
  for a jurisdiction, and data centers; about 150 of ~700 a day — each put to a model
  once (`tracker conditions read --limit`, the night's `--conditions`, default 150, `0`
  to skip). Round 1 only, right after the news step, because those are the pages it has
  just saved; behind the money ceiling like every paid step, and inside it before each
  page starts.
* **It edits no campus.** A rule is kept only on the article's own sentences, and is a
  row of its own, kept apart from a campus's values, obstacles and tier.
* **Which campuses a rule reaches is code, every round** (`tracker conditions match`,
  in the free phase after `derive`, and once more after the last round): by place,
  stage and size. A campus the night placed, merged or moved to another stage is
  matched by morning. Free, so `--conditions 0` leaves it running.
* **The morning report** says, in one line after the news, how many pages were read,
  how many rules were kept and how many of those are new, and how many campuses a rule
  reached for the first time; `tracker loop` shows the same line.
* **A rule not yet settled is searched for** (`tracker news --rules`, default 20). Before
  the campus watch, `tracker news` searches every rule still proposed, pledged, passed or
  blocked by its place and kind, three days after the last word of it, out of the same
  `--max-queries` allowance. Results that pass the discovery filter and name the rule's
  place are queued as `watch:condition:<id>`; the crawl reads and saves them that night
  and the rule reader reads the saved pages, so a pledge that became an order reaches
  its campuses without waiting for a campus story to mention it.

## What search looks for, and why it is not a model's idea

Search used to ask a model to **name projects** to look for. That can only ever
reach projects somebody already wrote enough about for a model to have learned
them, which are the ones already stored — so the one phase meant to reach past the
configured feeds was pointed at the same ground they cover.

It now names a **place and an event** instead, and needs neither the operator nor
the campus: *"Loudoun County Virginia data center rezoning application"*. A county
votes on a rezoning before anybody announces anything and publishes the agenda
either way, which is how this can surface a site nobody here has heard of.

Both halves are derived rather than written down. The events are a fixed table of
ten, each carrying a term the discovery filter already recognises — a phrase the
filter would reject returns hits that are all discarded before they cost a fetch,
and leaves no queued row to say so. The places come from the database: counties
already holding two or more projects first, because campuses cluster; then states
carrying capacity on thin coverage; then, capped at two slots, states holding
nothing at all.

**A place the filter cannot accept is reported, not skipped.** An `exclude` term
matches whole words anywhere in the haystack, so a place named by one would be
unsearchable for any query. Until 2026-10-18 terms were substrings, and `summit`
(there for conference write-ups) and `stock` (there for finance coverage) made
Summit County and Stockton unsearchable. Left in the plan such a place spends a slot
every run and returns nothing.

**Each run walks the diagonal of the cross product**, preferring pairs that have
never produced anything. Taking the first N in rank order instead would spend a
whole run on one county and re-run the identical queries the following night.

`tracker search --plan 10 --print-only` shows the plan and its labels, costs
nothing and needs no key.

**`--search N` now means N queries.** It used to mean "ask a model for N queries",
while the number actually issued was capped separately inside the run — so
`--search 25` announced 25 and sent 10. The count is capped against
`TRACKER_SEARCH_MAX_QUERIES` before anything is printed, and the printed number is
the number run.

`--from-llm` still exists and still asks a model for project names. It is kept
deliberately: it is the one path that can name an operator in a place holding no
rows, and running both is what lets `tracker queue stats` say which is worth the
quota rather than leaving it asserted.

## A feed that refuses every client is closed, not deleted

On 2026-10-02 thirteen of the 28 feeds — datacenterdynamics, datacenterfrontier and
all eleven States Newsroom sites — and the datacenterfrontier archive answered every
request with a Cloudflare challenge: a page that lets through only a client that runs
the site's own detection script. A browser's User-Agent changes nothing, nor does a
browser's TLS fingerprint, and the article pages answer the same way. Getting past it
would mean passing the publisher's bot detection, which this project does not do, so
a request to any of them can only fail.

Those entries now carry `closed = "<date>: <what was measured>"` in
`tracker/seed/feeds.toml`, beside the measurements:

* **A closed feed is not polled, and a closed archive is not walked** — by
  discover, by `--deep`, or by enrich's archive harvest. The report counts them as
  `feeds closed`, apart from `feeds failed`: thirteen failures a night that everyone
  expects would teach a reader to stop reading that line, and the fourteenth, which
  nobody expected, would go unseen.
* **They stay in the file.** `tracker feeds` proposes publishers whose citations
  decide stored values and that the file does not list. datacenterfrontier decides
  more than any other, so deleting it would put it at the head of that list for
  good; a closed entry still counts as listed.
* **The same rule covers a block that is not a challenge.** globenewswire-data-center
  answered Akamai's "Access Denied" to the feed, its articles and its robots.txt from
  2026-10-10, from the proxy exit and from a second network, and was closed on
  2026-10-13.
* **A challenge is named when one is met.** Cloudflare marks the page
  `cf-mitigated: challenge`, and the failure line says `HTTP 403 (Cloudflare
  challenge: …)` rather than a bare 403, which reads as a header problem and is not.
* **What they queued before the block is taken out of the queue** — 650 rows on
  2026-10-02, 522 of them datacenterfrontier's — because those pages answer the same
  challenge. Only the ones whose syndicated body was cached stay queued; the rest are
  discarded until the publisher reopens; see rule 4 below.

**Each is asked again once a week** (migration 0034, `discover.probe_closed`):
one request to the entry's own URL, with discovery's usual client, from
`tracker discover` — so the nightly loop does it without being told. An entry whose
check comes back as a real feed or sitemap is polled again from that night, and its
pages stop being read last; the first poll that fails closes it again the same
night. The checks are rows in `feed_probe`, not edits to the file, because the
host's checkout is reset to the pushed commit every two minutes. When a reopening
has held, delete the `closed` line. `tracker discover --probe-closed --dry-run`
asks every one now. On 2026-10-07 all fourteen still answered with the challenge,
from two networks and from a browser.

## A publisher that refuses every read is learned, not listed

Marking a publisher closed takes a person who has measured it. Most refusals come from
publishers nobody has: on the night of 2026-10-27 the crawl of the queue read 900
pages and 332 failed to load, and of the 400 queued pages that failed that night 289
answered HTTP 403 after every rung of the fetch ladder had its turn, 44 answered 402,
28 found robots.txt unanswered and 19 were told 429. bizjournals.com alone refused 63.
365 of the 400 were the news watch's finds, which come from wherever a campus's news
was published. Every one was a read slot spent on a page that could not be read.

So the crawl now learns those publishers from what it already records
(`discover.refusing_publishers`). `ingest_url` holds the last answer each page gave,
written once the ladder has had its turn: `fetch.fetch_all` climbs it for a 403, a 503 or
a page too thin to be an article, and records a failure only when no rung read the page.

**A 403 passes over the browser-like client and the browser**, and goes straight to
DeepSeek's fetch, or nowhere when that is not to be had (`fetch.REFUSED_STATUS`, since
2026-12-24). A site that refuses the plain client refuses the other two as well: of the
6,032 pages the nightly log shows answered 403 from November to 12-23 the first read 24
and the second 15, DeepSeek's fetch 1,872, and the two cost an estimated four seconds on
each of some 160 climbs a night. A 503 or a shell of a page still climbs every rung; of
506 shells the browser read 198. `--browser` puts the browser back for a 403, for a
person who asks for it.

* **A publisher is refusing when the last four of its pages tried were all refused, on
  at least two days, with none of its pages read since** (`REFUSING_AFTER`,
  `REFUSING_DAYS`). Refused means HTTP 401, 402, 403, 429 or 451, or robots.txt saying
  no or not answering, which holds every rung back alike (`REFUSAL_STATUS`). A 404, a
  PDF, a timeout or a server error is about one page or one evening, and neither
  counts nor clears. A page served from the cache asked the publisher nothing.
* **A page read by any rung clears it** — the plain client, the browser-like one, the
  browser, DeepSeek's fetch — however many refusals came before. So a publisher some
  working rung can read is never on the list.
* **A publisher is a host, not a domain** (`discover.publisher_of`):
  investors.ironmountain.com reads while ironmountain.com answers every page 429, and
  the registrable domain the closed rule goes by files every Illinois town's site under
  il.us. A publisher marked closed in the file is left to that rule.
* **Its queued pages are set aside unread, unless a body is cached**, exactly as for a
  closed publisher, and come back the next time the queue is read once one of its pages
  has been read (`discover.requeue_reopened` puts back every discarded page the same
  test no longer flags). Nothing is deleted: a page held back waits.
* **A Google redirect link is no page of google.com's**, so its answers neither put
  google.com on this list nor take it off, and the weekly check never spends itself on
  one. It is unreadable by its own form instead
  ([below](#a-finds-google-link-becomes-its-page-before-the-queue-is-read)).

**Once a week each refusing publisher has one page read, first**
(`discover.probe_refusing`): its most recently queued page with nothing cached, put
back in the queue and read ahead of everything but a late campus's news, through the
fetch ladder. It is due once none of its pages has been asked for in a week, counted in
calendar days so that a page refused at 10:48 is checked by the crawl that starts at
10:30 a week on. A page read clears the publisher; a page refused moves its clock a
week. So a refusing publisher costs one read a week, and comes back within a week of
relenting — or of a rung that can read it working again. That is what happens when the
DeepSeek account has a balance again: its fetch is the one rung that gets past some of
these 403s (one of four local-news pages in a trial on 10-19), though in the nightly
loop every request it has made since 10-20 was answered 402, for an empty balance. Each
publisher it can read comes back at its next check. The ladder climbs
to DeepSeek only for a 403, a 503 or a shell of a page (`fetch.should_escalate`), so a
publisher refusing with 402, 429, 451 or its robots.txt comes back only by relenting; and
the step that only looks for publication dates never does (`escalation_ladder(paid=False)`,
used by `backfill dates`): its text carries none, and a page is sent there once, ever.
To check one now, read one of its
pages: `tracker ingest crawl --url <page>`. A night's checks are capped at a tenth of
`tracker ingest queue --limit`, longest unchecked first.

**Measured** by replaying the ten nightly reads from 10-19 to 10-28 on production's
history, the rule learning night by night and checking a page a week: four pages on
two days would have spared 629 of the 2,054 reads that failed — 114, 137 and 131 on
the last three nights, about one read in seven of a 900-read night — and held back 13
that would have read, 10 of which found a campus. Nine of the 13 came from two
publishers that relented between refusals: constructionreviewonline.com let five pages
through on 10-21 between two weeks of 403s, and newsfromthestates.com read again from
10-24. The other four were on nbc4i.com, ajc.com and archiwise.ai, which let a page
through now and then. Three pages in a row spared 724 and held back 35, 19 of them on
one host whose only refusals were robots.txt answers from before the fetchers' fixes of
10-19 and 10-20; five spared 557 and held back 11. On the snapshot of 10-28, 163 hosts
are refusing and 647 queued pages are on them; the first crawl sets those aside, less
any whose body is cached.

**The news watch still queues their results** (`watch._screened`). A result dropped
there is gone for good, since the next search starts where this one ended; one queued
and set aside costs nothing until it is read, and comes back when its publisher does.
A DCD or DCF headline's lead on a refusing publisher is passed over for another copy of
the story (`discover.follow_headlines`). `tracker queue unreadable` lists the refusing
publishers with what they were learned from.

## Headlines from a publisher we cannot read

**The headlines come from a news-search API since 2026-10-11.** They used to come
from Google News's RSS search. When every fetch began asking `robots.txt` first
(`tracker/robots.py`), that stopped: `news.google.com` disallows `/rss/search` for
crawlers. A feed with `news_search = "<query>"` in place of a URL is asked through
Serper's news endpoint instead (`SerperProvider.news`, `discover.search_news`). That
is an API this project pays for, about $0.001 a page of ten, not a page a
`robots.txt` governs. It runs two kinds of query, each limited to the past week (`news_search` and
`web_search`, unioned by `discover.search_news`):

- **The news endpoint, by the publisher's name.** A `site:` query there returns
  profile and directory pages, undated.
- **The web endpoint, with `site:` on the news section** (`SerperProvider.recent`).
  This finds stories the news index skips.

Measured on 2026-10-11: DCD's name gave 15 on-topic headlines in five pages, and
`/en/news` gave 11 in three, with little overlap. DCF was thin in both, with nothing
on topic that week, so it gets one page of each. That comes to about $0.01 a night
before lookups.

A result is kept only when its link is the publisher's own and not under
`/sponsored/` (`discover.news_headlines`). The publisher's studio segments, job
lists and "Global" round-ups are dropped with the surveys and polls. The link is
recorded as the `skipped` headline row, in place of Google's.

**So Google's redirect links are turned into their pages first** (`discover.search_news`),
by the resolver and within the limits [described below](#a-finds-google-link-becomes-its-page-before-the-queue-is-read).
Since 2026-11-18 most of what the news endpoint returns is such a link, which names no
publisher, and this rule dropped every one: DCD's headlines fell from about 60 a week to
about 40. (The web endpoint still returns real links.) Each feed's links are asked about
together once its searches are done, out of one allowance of waiting for both feeds. One that
cannot be turned is passed over that night, and `tracker discover` says how many were; it is
found again the next, because each search reaches back a week.

A lead's own title must share at least two of the headline's distinctive words
(`TITLE_OVERLAP`), whatever its snippet says. On the first measurement, a page
titled "The WA-AIR Room" matched two unrelated headlines through its snippet alone.
Company-profile stubs (CB Insights, Dealroom and similar) and Muck Rack are never
leads.

Measured end to end that night: 22 on-topic DCD headlines; 20 looked up gave 20
leads, about 15 of them real copies after these rules. If DCD or DCF reopens, its `skipped` headline rows need requeuing, because
they were recorded as headlines and never handed to the crawl.

A `[[feed]]` with `headlines_of = "<site>"` lists another publisher's articles —
Google News's RSS search for datacenterdynamics.com and datacenterfrontier.com, the
two most-cited sources before they closed. Its links lead back to the blocked page,
so nothing from it is queued. A headline has to name the topic itself or state a
capacity ("1GW") — DCD also covers telecom, chips and quantum, and on the first
night 23 of its 39 headlines were those — and the publishers' surveys and polls are
dropped. Then `discover.follow_headlines` looks each remaining headline up once (Serper, about $0.001, at most 40 a run), with every closed
publisher excluded, and queues up to two results that tell the same story — most
of the headline's distinctive words — dated like the headline so the news-first
crawl reads them first. A result whose title repeats the headline word for word is
a reposting site carrying the blocked article, and is skipped: reading it there
would be reading it anyway. The headline itself is stored as a `skipped` row, so
it is looked up once and never handed to the crawl. Measured on 12 DCD headlines
on 2026-10-07: 10 readable copies for 7 stories — PennLive and WJAC on AWS's
Indiana County campus, San José Spotlight on the IBM site, Applied Digital's own
release, and two reposts left out.

Bisnow is the other kind of failure. Its data-center feed went away when the site
was rebuilt — `/rss/data-center` now redirects to a 404 — so that entry was
replaced rather than closed, by `bisnow-latest`: the one feed it still serves, the
nine newest stories across every market.

## Every request asks robots.txt first

The feed client, the article clients and the browser all ask the site's
`robots.txt` before they request a page (`tracker/robots.py`). It is read the RFC 9309
way: a 4xx means no file and nothing disallowed, and a 5xx, a 429 or no answer means
nothing is fetched for half an hour (a 429 the way Google reads it: the site is asking
for fewer requests). A file that was read is kept for a day per process, and **one
reading serves every rung**: the browser kept a stricter one of its own until
2026-10-20, refusing pages on 58 sites whose file answered 403 or 429 on 10-19 that
every other rung, DeepSeek's fetch included, read as allowed. A disallowed page comes
back as a failed fetch with `via = "robots"`, from any rung, and no request is made.
It is not retried and not escalated, because a stronger client would get the same
answer; the browser's refusals used to come back untagged and were retried after a
backoff. `Crawl-delay` stretches the gap between two requests to one host, up to
60 seconds. On 2026-10-11, 43 of the 45 open feeds and sitemaps were permitted; the
two refused were the Google News headline feeds above, which now come from a news
API instead.

## A find's Google link becomes its page before the queue is read

A search result is an address to read, and most of the news watch's are not one. Google
lets only the top few links of a fresh results page be followed, and Serper hands the
rest on as `https://www.google.com/goto?url=...`, some as `https://www.google.com/url?...`.
Google's robots.txt forbids the first, so the reader refuses every one; the second opens,
and files what was read under google.com, which hides the publisher from every rule that
goes by it. Neither says what page it leads to, so the same story found on three nights is
three links and nothing notices.

**What that cost.** From 2026-11-18 it was 70-86% of what the watch queued each night —
1,409 of 1,673 on 12-22 — and about 6,200 headlines never seen in any other form. For a
month it cost no reading, only news: google.com had refused every read, so its links were
set aside like any [refusing publisher's](#a-publisher-that-refuses-every-read-is-learned-not-listed).
On 12-18 a research search read one page on google.com, a list of flight prices, which
took it off that list, and from 12-19 about 1,100 of each night's 1,350 reading places
went to links refused at the door. It had been mended once before, by a script run by hand
on 11-01, and no report said it was back.

**The cure is Serper's own resolver** (`tracker/ingest/links.py`), which costs no search
credit. A link is ready there about 30 seconds *after* its search, so asking inside each
search would stall the night. `tracker ingest queue` asks about them all together, before
anything else (`links.resolve_queue`):

* **The links first seen in the last three days** (`links.RECENT`): the night one is found
  and the two after it. The oldest are asked about first, so that those found seconds ago
  have the longest to become ready. Older ones are a backlog, and every page brought back
  is a page to pay for reading, so taking it is a decision a person makes:
  `python scripts/resolve_goto_links.py` (a dry run, `--days N` to take part of it,
  `--apply` to write). Nothing runs it by itself.
* **Twenty-five to a call**, which is all it answers (`links.PER_CALL`): of 40 sent 25 came
  back, and the script that did this first sent 40. When a reply says some are not ready
  and names a wait (`retryAfter`), those are asked again after it, for a minute and a half
  of waiting in all. Three failed calls in a row, or a refusal, end the asking until the
  next night. A reply with answers missing is not matched up by guesswork, which would file
  a story under another's headline. Its links are asked about again, after the wait if it
  names one, else in halves until the one left out is alone. The calls after that are whole
  again, so one link left out costs ten more calls at most; when they all stayed small it
  cost 628, and the ten minutes ran out.
* **One link of each headline, while its page was read or still can be** (`links.in_hand`).
  A headline is eight words or more, the length at which two sites' headlines count as one
  story below. When the page failed, came back thin, or is one tonight's read cannot have (a
  publisher closed to us or refusing every read, a PDF), only the link that led to it is
  settled, and the headline's next link is asked about: a paywall on the first site is no
  reason to lose the story. While links were real, 11-01 to 11-17, the watch found 99
  headlines on two sites or more whose first page could not be read, and 49 of them were read
  from another.
* **A headline's other links stand behind that page, and have their turn the night after it
  is lost.** They are set aside as copies of it (`discover.SAME_STORY`), and what each stands
  behind is looked up again at the start of every night's asking (`links.waiting`). So a page
  the read could not open one night gives the next link its turn the following night, however
  old that link is by then, and for two nights more (`links._due`). Links the queue once set
  aside behind another *link* go by their own age: 7,690 of them were over three days old on
  12-23, under 3,484 headlines, and taken whatever their age they would have come back on the
  first night, with more pages than two nights can read.

What becomes of a link:

| the page it leads to | the link's row |
| --- | --- |
| is new | becomes that page: waiting to be read like any new find, with the feed, headline and dates it was found under |
| is in the queue already, read or not | retired, `skipped` with the page named |
| is one search never queues: a social site or a directory, or an address the discovery filter excludes (`/opinion/`) unless the link was found for a campus | retired, `skipped` with the reason |
| could not be found out | unreadable: set aside at no cost (`links.UNRESOLVED`), never given a reading place, and asked about again while it is recent |

Serper is asked while nothing holds the database: the links are read in one session, and
the outcome written in one short transaction afterwards. Without a Serper key the step does
nothing, and the links are still never read. The command prints how many links it met and
what became of them. `tracker sync` does not ask: it sets the links aside, and that night's
read asks about them.

**The morning report's warning does not go by what a link looks like.** The step above
knows two kinds of link, and a count of those two would miss a third just as both were missed
for five weeks. So the report counts every find of the night that is still on google.com or
news.google.com, whatever its path, was not read, and has nothing recorded of what is behind
it (`desk._shut`). It says **NEWS LINKS NOT OPENED** when they are a fifth of the finds or
more, and names the kind when it is a new one. A retired link and a copy keep Google's
address too, and are not counted: with every link of 12-22 turned, on a copy and by a
stand-in resolver, they were 1,016 of that night's 1,673 finds.

Serper's resolver was probed by hand on 2026-12-23, before this was built, with 250 links
from the production queue: ten calls and nine seconds turned every one, into 240 different
pages, 124 of them not in the queue.

## Where the queued rows come from

Three phases end in the same queue and answer different questions. Discover and
search ask *what is being published*; prospect asks *who are we blind to*, which is
a question only the roster can pose. Prospect runs **before** extract so its finds
are eligible for this run's crawl rather than the next one.

The queue is ordered **before** `--limit` bites, never after — truncating first and
prioritising after would reorder a batch that was already chosen:

1. Candidates covering a project we already track go first (`known_first`). A
   queued article about a tracked project becomes a *second* source, which fills
   fields one article cannot and lifts confidence from 2 to 3. Draining oldest-first
   instead just grows the database sideways with more single-source rows.
   `--breadth-first` opts out.
2. Among those, the ones reporting an obstacle. A press release never names its own
   blocker, so those are the only calls that can record one at all.
3. Prospect's finds jump the whole queue. `known_first` sorts by "covers a project
   we already track", which an article about an operator we have **no** rows for can
   never satisfy — so left to the ordinary ordering it sits behind a permanent
   supply of better candidates and is never read.
4. **A page nothing can read leaves the queue.** A publisher marked `closed`
   answers every client with a challenge, its articles included, so a page on one
   can only fail unless its body was cached before the block. On 2026-10-02, 628 of
   the 2,287 queued articles were such pages, and they held six of the nightly
   crawl's next ten slots and all fifteen of a sync extract, because
   datacenterfrontier and datacenterdynamics both rank `priority`. Moving them behind
   every readable page fixed the slots but left them queued for good — 627 of 1,893
   on 2026-10-14, inflating every queue count. So before the queue is read, each one
   becomes `skipped` with the reason `discover.DISCARDED_UNREADABLE`
   (`discover.discard_unreadable`). That is not final: when the weekly check finds a
   publisher open again (feed and archive both), its discarded pages go back in the
   queue (`discover.requeue_reopened`), and a page skipped for any other reason
   stays skipped. **A publisher nobody marked closed is treated the same once it has
   refused every read lately** — [learned from the crawl's own record](#a-publisher-that-refuses-every-read-is-learned-not-listed),
   with `discover.DISCARDED_REFUSING` as the reason — except one page of it a week,
   which is read first. **So is a Google redirect link not turned into its page**, with
   `links.UNRESOLVED`, whatever is known of google.com.
5. **A page no campus story can be in is set aside before it is read**
   (`discover.set_aside_not_news`, the rules in `tracker/ingest/screen.py`). By its
   address: a PDF, which nothing here takes text from — the plain client handed the
   model its compressed bytes, and of 384 PDFs read since August none produced a
   citation; since 2026-10-20 a fetch that gets a file back, by whatever address,
   fails as one (`fetch.file_type`) rather than becoming text for the model; a
   translated copy (Google's campus pages in twelve translations, 114 of
   its 166 queued); a stock-quote or stock-chatter page; a job posting; a
   directory's ZIP-code page; a site that has refused every read. From a builder's
   own archive, also by its headline: a post naming a place abroad and none here
   (CyrusOne's Frankfurt, Cologix's Toronto, Google's Hamina — a campus abroad cannot
   become a row), and a post from before 2024 that names no place and no campus
   event (an award, an Earth Day post). On 2026-10-19 that is 284 of the 5,924
   queued pages; run against that night's 594 reads it would have set aside 76, of
   which one had produced a citation. **Each rule is narrower than first asked for,
   because the wider one cost campuses**: old builder posts naming a town brought in
   Henrico, Los Lunas and Umatilla, so they are read; a directory's county and state
   pages produced a citation as often as the night's average, so only its ZIP-code
   pages go. Set aside is `skipped` with `screen.SET_ASIDE` and the reason, and every
   such page is asked again on each run: one no rule names any more — reading PDFs
   one day, a campus newly held — goes back in the queue. It runs before the next
   rule, so a page that will never be read is not kept as a story's one copy.
   `tracker queue aside` shows what would go.
6. **One copy of a story is read.** An article can be queued more than once under
   different addresses: CyrusOne files every release under two paths, a story is
   syndicated to three sites, a search engine cuts a headline short, a page was
   already read through another outlet's copy. On 2026-10-19, after the news watch's
   first look, 159 of 6,646 queued articles were such copies (2.4%): 53 the same
   headline on another site, 45 a headline cut short, 42 the same headline twice on
   one site, 19 the same page under another address. Before the queue is read, each
   becomes `skipped` with `discover.SAME_STORY` and the address of the copy kept
   (`discover.drop_same_story`). Two headlines are one story when they are equal —
   six words or more on one site, eight across two, since short ones collide by
   accident — or when one cut short ("...") is how the other begins; a headline only
   longer than another is not taken for a copy. The copy kept is one already read,
   or set aside by its score (rule 8: it judged the text they all hold), else a
   readable one, with its full headline, queued first. If the copy kept fails
   or comes back thin, the others go back in the queue the next night: a paywall on
   the first site is not a reason to lose the story. (A copy that is a Google redirect link
   [is asked about instead](#a-finds-google-link-becomes-its-page-before-the-queue-is-read).)
   `tracker queue duplicates` shows what would go.
7. **With `--screen`, a model reads the headlines before the pages are**
   (`tracker/ingest/headlines.py`). Rule 5 judges a page by its form; this judges it by
   what its headline says. A call with no reasoning reads fifty headlines at a time
   and names the ones that are plainly a place abroad, a hire or award, an event, market
   commentary, a product, or nothing to do with data centers; every other page is read,
   and a page is kept whenever the model is unsure or the call fails. About half of all
   reads find no campus (2,235 of the 4,642 with a headline settled by 2026-10-26), and
   each costs a full extraction to learn what its headline already said. The screen asks
   only about the pages the crawl is about to read, and replaces each one it sets aside
   from further down the queue, so `--limit 900` still reads 900. Go-live results for a
   campus past its date are read whatever they say. A page set aside is `skipped` with
   `headlines.ASIDE` and the kind; a page kept is stamped with the prompt's version and
   not asked again, because each asking is another chance to lose it.
   **It is off until measured**: `tracker queue screen --measure` puts the headlines of
   pages already read through it and lists every read that found a campus it would have
   set aside, and the nightly loop runs it only with `--screen`. `tracker queue screen
   --undo` puts back everything it set aside. The first measurement, on 5,272 past reads
   on 2026-10-26, failed that bar: it would have set aside 42% of the reads that found
   nothing and 5.6% of those that found a campus, among them headlines naming a US
   county or state that the prompt itself says to keep. So **a headline that names a US
   place is never put to the model** (`headlines.names_us_place`): a state, a town or
   county the database holds a campus in, or "… County" or "… Parish" in the headline.
   Measured again, that lost 55 useful reads instead of 159, and by kind the ledger
   was uneven (useless reads spared : useful reads lost): abroad 230 : 4, product
   135 : 10, unrelated 125 : 12, people 97 : 13, markets 87 : 10, event 21 : 6. The
   other kinds cost real news — "Hut 8 Shares Soar 34% on $9.8 Billion AI Data Center
   lease" filed as markets — so **only a page about a place abroad is set aside**
   (`headlines.ACTED_ON`), and the nightly loop runs the screen by default. The model
   still names every kind; `--measure` reports them all, and what acting on
   `ACTED_ON` alone would do.
8. **A new page whose text looks unlikely to give anything is set aside before it is paid
   for** ([the page score](../page-score.md), `tracker/ingest/pagescore.py`). Fetching is
   free and reading is not, and 46% of the 3,522 new pages first read from 2026-12-15 to
   12-22 named no campus. So where a page too thin or not in English is refused, just
   before the call, a word model fitted on what past reads gave ranks the page among the
   last weeks' news pages, and one under the cut — about the least promising fifth — becomes
   `skipped` with `pagescore.ASIDE` and its score. It is never recorded as read. A page read
   before, a government or company filing, a late campus's news, a publisher's weekly check
   and what prospect found are none of its business, and a page that names a developer the
   database holds beside a place where it holds no row of that developer is read however low
   it scores: it may be a new campus. **One in twenty under the cut is read anyway**, and
   when the night ends those reads say what skipping costs and move the cut a step, down when
   the estimate's upper end passes 2% of the useful pages. Launched on 12-08 from what had
   been read by then, it would have set aside 63 pages a night to 12-22, a quarter of the
   empty reads, and lost 6 of 621 useful ones. `tracker queue score` shows the cut, what it
   is estimated to cost and what it set aside; `--undo` queues all of it again;
   `TRACKER_PAGE_SCORE=false` turns it off.

**Rules 4 to 6 are one step, shared.** Sync's extract phase and the nightly read of
the queue (`tracker ingest queue`) tidy the queue with the same function,
`discover.prepare_queue`, so a rule changed for one cannot quietly not apply to the
other; only the nightly read adds the weekly check of a refusing publisher, and asks
about the finds' Google links just before. The step is one transaction, committed before
the queue is read and before anything slow — the headline screen's model calls among them
— so nothing holds SQLite's write lock while it waits, and a run that dies part-way leaves
the queue as it found it. On a dry run it is rolled back, and the read that follows sees
the queue as it stood.

**A page the model failed on comes back the next night** (`discover.requeue_lost`, part of
that same step). A page whose text was fetched and whose reading failed, because the
provider was down or its reply could not be read, was tried, so it was in no queue, and
the nightly read never looked at it again: 140 of the 156 pages lost to the outage of
2026-12-01 had still been read by nobody three weeks later, and 38 from 11-02. They are
that night's news, since the news is read first. Now they go back in the queue before the
rules above run, so that each is held to them, and a story read through another copy in
the meantime is not read twice; on the 12-23 queue that settled 18 of the 214 for free.
**At most a quarter of what the crawl may read** (`discover.LOST_SHARE`; a `tracker sync`
by hand is held to a quarter of its own `--limit`), the latest night's first, and **three
tries each in all** (`discover.MAX_SAME_FAILURES`), whatever each failed on. A provider
that is down is [waited for](../ingesting.md#when-the-provider-stops-answering) first; this
is for the outage that outlasts the wait.

**Whatever the order, news of a campus past its date is read first**
(`discover.deciding`): the news watch's finds about a campus that is late by the
record. The console flags such a campus as a suspected delay once its go-live search
has run, and the search only queues what it found, so until those results are read a
campus can be flagged with its opening sitting unread in the queue. That happened to
all 13 campuses the first searches covered on 2026-10-22: 19 results queued, a crawl
in the backlog's order read one. They are a few dozen a night at most. **Right after
them come the night's weekly checks** of publishers refusing every read, one page each
(`pending(probes=)`): a check that sat behind the limit would not be made.

`tracker ingest queue --new-first` asks a different question, and is what the
nightly loop's discovery step runs. It reads the classes below in turn, and **within each
the most promising headline first** (`pagescore.headline_ranks`: rule 8's score from the
headline and address alone, which are known before a page is fetched), and between equals, or
until a model has been fitted, newest first (the last class, oldest first). Over five weeks of
news reads the first half of a night held 72% of the pages that added something read that way,
and 43% newest first, which matters on a night the money or the limit runs out part-way.

**The news goes first:** every article the
feeds and archives offered that was published within the email's window
(`feed.REPORT_WINDOW_DAYS`, 60 days),
whatever campus it names, because what the crawl reads tonight is mailed tomorrow. A
2026-09-21 report of a lawsuit against a *tracked* campus used to sort behind 1,600
backlog articles; it was read on 10-03 and mailed on 10-04 as news. **Then the pages an
earlier night lost at the model**, whoever had found them. **Then what was
looked for on purpose**, the two taking turns: the news watch's
results, whatever their date, and a
builder's own posts — those its newsroom added since the night before
(`seen_url.reason` = `NEWSROOM_NEW`) and those about a campus the database does not
hold, which is how a campus Meta announced and the database never had comes in. An
old `--deep` sweep's builder rows about tracked campuses stay in the backlog. The
watch's results are about a campus by construction, so the next rule would put them
last, and its first look finds news older than the window; the turns are because that
first look queued about 5,000 results on 2026-10-19, about 350 inside the window.
Counted as news, those took every one of the first 400 reads after the feeds' 124,
and read one after the other the rest would have kept the 703 builder posts about
unknown campuses waiting two weeks. Then
the articles naming **no** tracked campus, then
the rest — rule 4 applying throughout. A date more than a day in the future is no
date: an event page dated 2026-12-01 led the order on 2026-10-17. **The news group
is read in turn across its sources** (`discover.in_turn`):
a directory re-dated 60 pages in one site-wide edit on 10-14 and, read newest first,
they took 60 of the night's first reads. Enrich reads for
one row and creates none, so that step is the loop's only source of new campuses;
each article still goes through the identity arbiter below before it can insert a
row. The same rule orders `--retry-failed`'s fill, the refresh phase below, and
each round of [enrich](enrich.md#what-a-read-costs-and-what-is-not-read-again).

Publishers that `tracker/seed/sources.toml` ignores are partitioned out and **named**, not
merely subtracted: the queue still holds those rows and `tracker queue` still lists
them, so the number has to be attributable.

**A page is queued once, whatever its spelling.** Tracking parameters — Google's
`srsltid` rides on every search hit — are dropped before a URL is stored, and a
candidate is already known when another spelling of it (`www.`, a trailing slash,
`http`) is. The same identity keys a project's citations, so one article cannot be
cited twice: 19 projects on a copy of production did, and 69 queued URLs had a
second spelling already in the table.

Prevention does not reach rows already stored, so `tracker backfill urls` repairs
them — a preview, and `--apply` to write. A row's extra copies of one article are
folded into its earliest by the rule `tracker merge` applies to a shared citation
(what only a copy said is carried, a rival figure is named, milestones and
obstacles move with it), and an article a citation shows was read leaves the retry
pool its failed re-read had put it in. On the snapshot: 23 extra citations on 17
rows, one of them the same report five times, and 36 read articles, with no
figure moving. A second pass finds nothing.

**A page not in English is refused before extraction.** Search already dropped
non-English hits by their title and snippet; a feed or an archive had no such
test, and a translated repost is read for its identity, which is the part that
comes back wrong. Of 70 stored citations from Chinese-language pages, 68 carried a
"confirmed" city — "孟菲斯" for Memphis, "Salien" for Saline — and seven rows
rested on nothing else, each a garbled duplicate of a campus held under its
English name. `crawl.extract_one` marks such a page `skipped` before the call, the
run summary counts it as "not in English", and it is not retried.

**A project the reading names without a company, a US state or a place is dropped,
and counted.** Each is logged ("dropping a project from …: needs company, state and
a locality"), and since 2026-10-20 the run summary also counts them as "dropped: no
company, state or place" (`IngestReport.incomplete`): 73 on the night of 10-19, 61
in its main crawl — a county debating a moratorium with no company named, a
company's plans with no town, a campus abroad (Odense, Luleå, Frankfurt, Toronto). It
is the measure of what the model was asked to read that could not become a row.

**A new project that is not a data center is not created, and counted.** A reading
sometimes names a facility of another kind beside the campuses it is about: one
round-up of "products for data centers" gave the database a Ford battery plant, a
Corning cable plant and a Siemens switchgear plant, and SpaceX's chip fab and Crusoe's
factory for modular data centers came the same way — about $19.5 billion of the
investment total and no megawatts, until they were removed on 2026-10-20. Since then
the write step creates no row whose name says fab, foundry, factory, manufacturing or
plant with no data-center word beside it ("Nebius AI Factory", a "data campus" at a
generating station and "Imperial Valley Computer Manufacturing" are created as
before), and none under an identity `tracker exclude` removed — the key the row was
born with, the one it would be born with today, its aliases, and its county's key
when it also had a town. The summary counts both as "dropped: not a data center".
Only an insert is ever refused: a row that exists keeps receiving its news. Checked
against all 721 production rows, the name rule named those five and nothing else. A
real campus the same company later builds in the same town would be refused too,
which is what `tracker exclude --lift <id>` is for; `--list` shows every excluded key.

**A new row needs a size, a money figure or an online date, quoted.** Since
2026-12-18 an automated read (`crawl.run(require_figure=True)`, the default) starts a
row only when the article quotes, for that campus, its planned or built megawatts, a
dollar figure, or when it comes online — a tranche's figure counts
(`upsert.states_a_figure`). An announcement date does not: almost every article has
one. On 12-17, 151 of the 366 rows added since 12-03 were bare announcements — a
company and a town — and 1 of them had reached T2. Only an insert is refused: an
article about a campus already held still lands on it. The summary counts these as
"not created: no size, money or online date". A person adding a campus by hand
(`tracker point`, `ingest manual`) is not held to it.

**The article turned away is kept as a lead** (`project_lead`, migration 0061), under
the identity the row would have had. When a later article creates that row, the run
reads the kept articles onto it before it ends, `existing_only`, so the announcement
date and the parties they named are not lost ("kept articles read onto new rows").
Only an exact identity matches: a lead under a town is not read onto a row created
under its county.

**A write that would break a held relationship is refused, one record at a time.**
Running never above planned, a campus's capacity lines adding up to it, what it
delivers never above its total (`tracker/invariants.py`, the `held` kind) are
guaranteed by the merge code, so a record whose write would break one is a bug, not
a fact. The last thing `upsert_record` does is check them (`invariants.enforce`,
which raises `HeldBroken`); the crawl rolls back that record alone — the article's
earlier records are already committed — counts it as "refused: would break a held
relationship", logs the campus and the relationship, and leaves the URL as read but
not written, so the next read after the fix writes it. On production on 2026-10-22
no campus broke any held relationship, so nothing a crawl wrote that night would
have been refused.

**Quoted money that is not spending on the site is never the campus's investment.**
An analyst's extrapolation ("an extrapolated total capital expenditure … potentially
ranging from $8.3 billion"), a directory's own projection ("we project … a capital
cost of $8.1 B") and a customer contract's value ("a $9.7 billion AI cloud agreement
with Microsoft") all passed the quote check on 2026-10-21 and became campus
investment; on 2026-11-11 so had 19 land and building prices, 7 financing rounds and
8 extrapolations or other people's estimates. `crawl.money_kind` reads the verified sentence for
the claimed figure and marks it 待确认 with what it is: `speculative` (an
extrapolation, a projection, somebody else's estimate, a figure the sentence only
assumes), `contract_value`, `purchase_price`, `financing` or `not_spending` (a tax
incentive, revenue, an economic impact). Each stays on the campus as evidence and
leaves the merge (`upsert._not_this_figure`), so it is not even the fallback when
nothing else states a figure — the field is left empty instead. "Could reach", "would
cost" and the developer's own "estimated cost" are not enough — that is how ordinary
planned budgets are reported — the hedge must be on the figure claimed, and bonds are
never financing here, because a county's revenue bonds are usually issued for a
project's whole cost. A running total counts as financing too ("this brings the total
Red Oak campus financing to $2.65 billion"), and so does money still to be raised
("plans to raise $3.5 billion"). A price is read in every tense and as a noun, however
it follows the purchase: "has agreed to acquire … for $58.1m", "is buying … for $81.5
million", "completed the acquisition of … for a total transaction value of
approximately $1.5 billion", "set to pay $90 million for", "offered $90M for", "this
$670M transaction", "in a deal valued at about $1.5 billion". Until 2026-11-24 only
"acquired … for" was read, and 11 campuses' stored investment was a price written one
of the other ways. Building, developing or expanding between the purchase and the
figure makes it the project's cost ("plans to acquire land and build a data center
for $500 million"), so that is not a price. Every one of these rules also reads a
figure written in words ("63.5 million dollars", "USD 11bn"); before that date, none
did. The same rule re-runs over stored claims every night in `backfill scope`,
the search agent's own finds among them; a stored value moves when its row is next
re-derived.

**A figure for more than the campus is never the campus's value either.** "A $22.3
billion energy infrastructure campus", a power station converted into "an energy and
data center campus", two campuses summed into "Madison County investment", "an 800
megawatt power plant": the reader's own scope label said "this site" for each.
`crawl.wider_kind` reads the sentence beside an investment or planned-megawatt figure
and marks it 待确认 `covers_more` when it names several campuses or a county's total,
or makes a power plant part of the object, and the merge leaves it out the same way.
It reads only the clause around the claimed figure, stopping at the next figure, and
it is narrow on purpose: "over the next ten years", "across all phases" and
"combined investment" all describe one campus's total, a plant that powers or
neighbours the campus is not part of its figure, and a megawatt figure counts as a
plant's only when the plant is its own noun ("an 800 megawatt power plant"), because
a data center's demand is described beside a plant in most sentences about it. The
utility's side of the bill is not the campus's either: "AES will acquire or build new
generation, storage and grid infrastructure for a 390-MW data center … at an estimated
project cost of about $737 million" is what the power costs, and only infrastructure
built *for* or *to serve* the campus counts that way — a campus budget that includes
grid upgrades is still the campus's. A later expansion's ceiling is read the same way:
"a clear expansion path to 8GW+", "potential expansion to 1,500 megawatts" and
"potential scaling to 4 GW" are not the capacity being planned, though "designed to
scale to 1 gigawatt" is, because that is how a plan is often stated. Since 2026-11-15
three more: a fuel-cell plant's capacity ("up to 2.45 GW of installed Bloom fuel cell
capacity" set Project Jupiter's plan), a company's operations in a place ("its
Southaven operations could amount to an over $45 billion investment" set MACROHARDRR's
investment; for money only, and only with a place or kind named — "the facility's
operations" is the campus), and Epoch AI's directory pages, whose "capital cost" beside
"an estimated ... H100-equivalents" is its model's estimate (18 stored figures). A
hedged budget of the campus's own ("could reach up to $900 million") is still its
budget.

**The whole campus finished is not its online date.** `expected_online` is when a
campus first comes online. "The entire campus is currently scheduled for completion by
June 2036" became Homer City's on 2026-11-13. `crawl.online_kind` refuses a date whose
own words — since the year before it in the sentence — finish the whole: the entire
campus or facility, full build-out, all phases, the last building. Not when the first
part is named between them ("1.2GW at full buildout, with an initial phase ... by
October 2027"), and not "fully operational", which is how one building opens. On the
2026-11-15 database it refused 5 dates and moved 4, every one read.

**A stop dated before the campus was announced is another project's.**
`upsert.hold_out_early_stops` leaves out a paused, cancelled or denied claim whose own
sentence dates it in an earlier month than the campus's first quoted announcement:
"Tract's $14 billion project in Arizona was withdrawn in May 2024" had cancelled the
Buckeye park announced that August.

**A stop gives way to milestones reached after it.** `upsert.hold_out_outlived_stops`
leaves the reports of a stop out once two publishers quote an approval, ground broken or
equipment going in, dated after all of them; see `docs/data-quality.md`.

**An exact figure outranks an approximate one from a source of the same weight.**
Between sources that weigh the same, the merge used to keep the figure from the
article read most recently, so on 2026-11-11 one freshly read "computing capacity of
nearly 1 gigawatt" replaced Vantage Lighthouse's 1,300 MW, which five articles stated
exactly. `crawl.stated_roughly` notices "nearly", "about", "roughly" and the like
directly before a round claimed figure (two significant digits or fewer —
"approximately $1.234 billion" is a sum of filings, as precise as it gets), and
`upsert.rank_claims` ranks such a figure after an exact one of the same weight. Bounds
are left alone: "up to" is how plans are stated, and demoting "more than" was tried
and handed Rowan Temple's "more than $3 billion in planned investment" to an older
"$700 million data center". It stays in place when another live sentence
states the same figure exactly: Metrobloks Southfield's newest article said "roughly
$1.5 billion" and three others said $1.5 billion outright, and demoting it alone would
have handed the field to a lone "$500 million". A heavier source's approximation still
wins, and an exact figure more than a year older than its rival is already outranked
as stale, so a plan that has genuinely grown is not held back. Measured on a copy of
2026-11-13's database before
it shipped: no answer-key value moved, and every stored value that did was read by
hand.

**Construction that is not the campus being built does not set its stage.** The
phase check accepted the bare word "construction", so "construction of the first phase
to commence in late 2026" and "a natural gas power hub, which Laramie County said was
already under construction" each put a campus at construction while it was still in
permitting. `crawl.construction_not_of_the_campus` refuses a construction sentence
whose construction is still to come (and nothing in it has broken ground), or whose
subject is a power plant, turbines, a pipeline or the grid with no data center named
and nothing making the plant the campus's supplier. `backfill phase` holds stored
claims to it; on 2026-11-11 it refiled 28 of 2,124 stored construction claims.

**A month, quarter or half written as 1 January takes the sentence's period.** The
prompt asks for a bare year as `YYYY-01-01`, and the model does that for narrower
periods too: "completion projected in December of 2021" came back 2021-01-01 and was
labelled year-precise, and so did "the second quarter of 2027". The evidence gate does
it to a quarter the model got right, because it reads "Q2 2027" but not "the second
quarter of 2027" and keeps the bare year. `normalize.period_named_in_quote` corrects
the date after the gate — when its year appears once and the words before it name a
month, a quarter ("2Q 2027", "the second quarter of 2027") or a half ("2H 2026", "the
second half of 2026") — and `backfill precision` corrects stored claims. Seasons and
"early", "mid", "late" or "end of" a year stay the year: none names a calendar period,
and a narrower guess could call a campus late before its promised period is over.

**A citation is dated by its article, not by when the watch found it.** The news
watch dates a URL by its search hit, and the page's own date, learned on reading it,
replaces that on the queue row. A citation written in between kept the sighting —
DCK's 2017 Digital Realty article read as 2026-10-12 and won a capacity field on
recency. A citation now takes the earliest date known for its URL, never a later one,
on every write and in `backfill dates`. **A page the queue had no date for is dated in the
write that cites it** (since 2026-12-24), by its own word or its address or, where neither
says, by the day the search that found it did. The citation is written before the queue
row, so it used to stand undated until the night's next `backfill dates`, and what an
undated page says is never out of date.

**A filing is dated by SEC, because its page states no date.** An EDGAR document has no
publication metadata for the fetcher to read, so on 2026-10-26 172 of the 173 citations
of sec.gov were undated and ranked as if read that day — a 2019 10-K passing for this
month's evidence. SEC's submissions record lists every filing a company has made with
its filing date, one request to a company, so the 172 (90 filings, 24 companies) cost
24 company records and the few older-filings pages some of them need. The crawl asks
after the fetch and before the write, for each filing page no date reached, so the date
arrives at the model's `ARTICLE_DATE`, the queue row and the citation in the same read;
it is passed to the write because the citation is written before the queue row. In
`backfill dates --refetch` SEC is asked for the citations already stored, ahead of the
page rung, and a filing's page is never fetched for a date it cannot hold. A lookup that
fails, a filing SEC does not list or a night SEC does not answer leaves the date empty
and the read unharmed, and the dates job asks again the next night.

## The identity arbiter

`--verify-identity` is on by default. Before a phase creates a row that has a
near-match, one model reads the arriving article and says whether it is the same
site — preventing the duplicate rather than reporting it afterwards.

**It judges from the article extraction already read.** The proposed row is rejected
back to a model with everything needed in one turn: the article as the extractor saw
it, the row we think it duplicates (name, company, locality, phase, capacity and its
citations), and which of `_find_duplicate_candidate`'s three branches matched. It
answers `same_site`, `different_site` or `unsure`, and nothing else.

That is one call. The older path needed three or four, because its instructions began
by telling the model to `read_article` the arriving URL — re-fetching, over a corpus
where that answers 403 often enough to matter, the article that had just been read.
Extraction and adjudication stay different steps on different model tiers, which is
right; what crosses between them is the evidence, not a conversation. The cold path
remains for callers with no extraction context and for providers with no multi-turn
call.

**It is asked the same question as the two pair judges.** `triage.CONTRADICTIONS` is
one checklist shared verbatim by all three, so the judgement made at ingest and the
judgement made a week later on the stored rows cannot drift apart; a test pins the
copies together. It asks what would rule the match out, not whether the rows look
alike, and it reports what it checked alongside its verdict — that list is written
into the row's notes with the routing decision. See
[duplicates](duplicates.md#which-judge).

**It fails open, always.** Unsure, erroring, or short of the 0.9 floor and the row
is created exactly as it would have been. The worst case is the status quo, which
is what makes it safe to leave on. The floor is deliberately higher than the 0.85 a
*merge* of two stored rows needs: a merge is reviewed against two full rows of
citations, while this is decided from one arriving article.

**A `same_site` must quote the article**, and the quote is checked against the text
the model was *shown* rather than the full stored article. Extraction truncates —
head, marker, tail — so verifying against the whole thing would pass a sentence from
the omitted middle and leave a gate that proves nothing.

**It never runs inside an open write.** SQLite takes one writer and the console's
sign-in waits five seconds for it, so each record's writes are committed before the
next record is upserted — the arbiter used to be asked about an article's second
project with the first project's writes still holding the lock, for the length of a
model call. **A `--dry-run` does not ask it at all**: a verdict nothing is written
for is a cost with nothing to show, so the dry run counts the insert the arbiter
might have prevented. A dry run also rolls each article back as it goes rather than
holding one transaction from the first URL to the last.

It is passed to both the extract and refresh phases through one helper
(`_identity_arbiter`), so the two cannot drift into different rules about when a
row may be created. Refresh re-reads URLs already attached, so it matches by key
and the arbiter almost never fires there — but `force=True` means that path *can*
still create a row, and a duplicate born in refresh would be no cheaper than one
born in extract.

**A route it makes is remembered.** The arriving key is recorded in
`project_alias` against the row it was routed to, exactly as a merge records a
folded key, so the next article spelled that way finds the row by key and nothing is
asked twice. Until 2026-10-20 a route was only a note: on 10-19 the arbiter routed
`poolside ai` to its row at insert, and two hours later enrich refused an article
about the same campus because that key still matched nothing. See
[duplicates](duplicates.md#every-name-a-campus-goes-by) for the other keys a row is
kept reachable by.

See [duplicates](duplicates.md) for what the same judgement costs once the row
exists: 47 stored groups took a ten-hour agent run.

## What the refresh phase re-reads

The cited articles **tried longest ago**, by `ingest_url.last_tried_at` — falling
back to the citation's own `fetched_at` for a URL no crawl has recorded. It used to
be the URL with the oldest *citation row*, which only a successful write of every
row citing it ever moves: a re-read that failed, or that refreshed two of the six
rows citing a page, left that URL at the head for good. Measured on a copy of
production, the fifteen URLs the phase took every run were 11 `llm_error`, 3
`fetch_error` and 1 `ok`, tried 4 to 24 times each, and the other 1,945 stale URLs
were never reached. Any try now moves the URL to the back.

* **A URL that keeps failing waits longer each time.** Each failed re-read in a row
  doubles its interval (`ingest_url.failures`), up to sixteen intervals, so a page
  behind a WAF the ladder cannot clear stops costing a try every run without being
  given up on.
* **A page on a closed publisher, or one refusing every read, goes last.** The
  backoff would retire one after a few failed runs, but each of those runs spends a
  slot on it, and the publishers closed on 2026-10-02 include the most-cited one in
  the database. The refresh reads past the cache on purpose (below), so here every
  such page counts as unreadable.
* **A failed re-read does not unread the URL.** It keeps the `ok` its good read
  earned — the citations still stand — and records the failure beside it. Demoting
  it had put 35 cited URLs into the pool `--retry-failed` works.
* **An unchanged page is not paid for twice.** When a page hashes the same as its
  last good read, and every citation that read produced still stands under today's
  prompt, the model is not asked again (`crawl.run(skip_unchanged=True)`); the URL is
  recorded as tried and counted as `page unchanged, not re-read`. A citation stands when
  today's prompt made it, or an earlier one none of whose edits since is about anything
  the page says (`ingest/vintage.py`). A page read and found to hold no campus is not
  asked again either.
* **A re-read replaces its citation.** A field the new reading does not claim goes
  with the old reading, even while the page still has the sentence: a newer reading
  may leave a field out because it no longer trusts it. From 10-30 to 11-16 such
  claims were kept: 32 values, 21 still on rows on 11-17, none seen by a review. The
  nightly `tracker losses` lists each value dropped this way. See
  `docs/data-quality.md`.
* **Only what an article reading produced.** `derived:` and `inferred:` citations
  were computed, not read — the Census reference file behind 365 derived citations
  sat at the head of the old order and was fetched and sent through extraction on
  every run — and an ISO queue row's URL is the queue's listing page.

## Two deliberate cache decisions

* **Discover writes into the cache the extract phase reads.** Feeds that syndicate
  the whole article put it there, so phase 3 never requests a page that would
  answer 403.
* **Refresh passes `cache_dir=None`.** The point of refreshing is finding out
  whether the article changed, and serving it from the local cache would guarantee
  the answer is no.

## The settle phase

Two recomputations, both pure functions of what the rows now cite, and both wrong
to skip after a phase that added sources:

* `derive` reapplies every derived value — county, coordinates, capacity rollups —
  because those are only recomputed when something writes to the row. A whole-table
  run first records every row's current natural key (`tracker.keys.sync`), so a row
  whose identity has moved since its birth, or a spelling the company rules have
  learned since, still reaches it — and brings the company registry up to date
  (`companies.sync`, migration 0043): one record per company, its chosen name, and
  every campus and party pointed at it. A row's parties are rebuilt one per company:
  a name listing companies the registry knows ("Oracle, OpenAI") becomes each of
  them, and two spellings of one company in one role ("DPR", "DPR Construction") one
  party (`parties.parties_by_key`). Each row it re-derives also rebuilds that
  row's statements (`facts.rebuild`, migration 0045), the one table every source's
  claims sit in — and the one the project page, the API and the export read each
  figure's evidence from — so neither the page nor the download lags the sources.
  Statements that come out identical are left as they are: a pass that changes nothing
  used to delete and re-insert all 260,766 of them. A re-derived row that breaks a
  held relationship is logged as a bug (`invariants.campus_breaks`), not refused: its
  sources have not changed, and the row is already published.
* `recompute_confidence` runs because confidence is a cache of a function of the
  citations, so it is stale the moment a citation lands. It runs even when
  `--skip-derive` declined the first half.

## What the summary always says

Unread URLs are invisible to both `discover` (which never re-queues a known URL)
and the pending queue, so without an explicit line a run would report "queue empty,
0 failed" while articles pile up. The count is reported whether or not *this* run
retried them.

**`--retry-failed` stops at three identical failures.** A URL that has failed the
same way three tries running (`discover.MAX_SAME_FAILURES`) is left out of the
retry and named in the summary instead: a transient failure rarely repeats
identically on three separate runs, and a structural one repeats every time.
Measured on a copy of production, 9 URLs failing "reply truncated" had been tried 66
times and 14 failing with one SSL error 190 times. `tracker ingest crawl --url` still
reads one. **A Google redirect link is never retried**: nothing here may open one, so
a retry only repeats the refusal. The same test governs enrich's retry harvester and the
queued leads `--prospect` hands the crawl. The summary counts such links apart from the
pages it advises retrying, of which they were 6,437 of 19,739 on 2026-12-23.

Coverage of operators we should hold is likewise a separate question a clean sync cannot
see, so a run without `--prospect` points at `tracker coverage`.

## The other sync

`scripts/sync_db.py` is a different tool with a colliding name: it moves the
whole database file between this machine and the production host. Reads run
anywhere; **the host is the writer**, so the default direction is *pull*.

```bash
python scripts/sync_db.py            # pull the authoritative database down here
python scripts/sync_db.py --push     # only to seed or restore a host
```

Both directions **refuse when the destination holds rows the source does not**,
which is what losing an ingest looks like from the other end. `--force` overrides
it deliberately; `--dry-run` checks and changes nothing.

Neither direction copies the file. SQLite runs in WAL mode, so committed data sits
in `tracker.db-wal` until a checkpoint folds it back: copying `tracker.db` alone
yields a file that opens cleanly and is silently out of date — 16.3 MB of main file
against a 7.9 MB WAL, measured. `VACUUM INTO` asks SQLite for a consistent
single-file snapshot instead, run on whichever machine is the source, then
`pragma integrity_check` and a row-count comparison verify it *before* it replaces
anything. A pull also unlinks the old `-wal` and `-shm` siblings, which describe a
database that no longer exists here.

Row counts are compared over ssh rather than by fetching 16 MB. The table names are
singular, and getting that wrong is silent — an earlier version counted
`projects`/`sources`, nothing matched, and the snapshot was reported "verified"
having checked nothing. Both directions now refuse outright when no table is
recognised.

## Source map

Touching any of these means the poster is in scope. Re-render with
`python scripts/render_workflow_diagrams.py sync`.

| Concern | Where |
| --- | --- |
| Phase order, plan numbering, `--full`, the lock | `tracker/cli/sync.py` — `sync`, its `plan` list and `step` |
| Discover, archives, search | `tracker/ingest/discover.py` — `run`, `load_config`, `load_sitemaps`, `sweep_sitemaps`, `walk_sitemap`, `index_children`, `_MEDIA_SITEMAP`, `parse_feed` (newest `lastmod` first), `queue_candidates`; `tracker/ingest/search.py`; `tracker/normalize.py` — `canonical_url`, `url_identity`, `url_variants`; `tracker/backfill.py` — `repair_urls` |
| The keyword filter, and what it dropped | `tracker/seed/feeds.toml` — `[filter]`; `tests/fixtures/keyword_cases.json`; `tracker/ingest/discover.py` — `normalize_haystack`, `_SEPARATORS`, `_term_pattern`, `_term_regex`, `_tier`, `_TERM_START`, `term_in`, `first_term`, `_terms`, `FilterSpec.matches`, `judge_candidates`, `known_project_test`, `_GENERIC_NAME_TOKENS`, `_company_words`, `record_seen`, `rejudge`, `TOO_OLD`; `tracker/dedup.py` — `company_aliases`; `tracker/ingest/wiki.py` — `_keyword_pass`, `_substantive`; migration `0039_news_watch` (`seen_url`); `tracker/cli/sync.py` — `discover --rejudge` |
| Archives every night | `tracker/ingest/discover.py` — `watch_newsrooms`, `NEWSROOM_SURGE`, `LATE_LISTING_DAYS`, `NEWSROOM_NEW`, `_month_from_path`, `_absolute`, `run(sitemaps=)`, `RememberingFetcher`, `RecentWalkFetcher`, `walk_cache`, `WALK_FRESH`; `tracker/ingest/enrich.py` — `sweep_archives`; `tracker/ingest/fetch.py` — `date_from_url`; `tracker/normalize.py` — `url_variants`; `tracker/cli/sync.py` — `discover --archives` |
| The news watch | `tracker/ingest/watch.py` — `run`, `golive_query`, `relist`, `LISTING_STALE`, `GOLIVE_PER_RUN`, `GOLIVE_LEAD`, `GOLIVE_WORDS`, `due`, `cadence`, `recently_cited`, `is_quiet`, `QUIET_AFTER`, `QUIET_CADENCE`, `EARLY`, `plan_queries`, `anchor`, `_company_term`, `_places`, `_names`, `_VAGUE`, `window_for`, `_screened`, `judge`, `split_followups`, `group_queries`, `judge_group`, `PLACE`, `GROUP_WORDS`, `GROUP_PAGES`, `GROUP_MAX_GAP`, `CADENCE`, `NEXT_WORDS`, `BASELINE_PER_RUN`; how its searches are sent — `Searches` (`each`), `Answers`, `GIVE_UP_AFTER`, `tracker/parallel.py` — `map_ordered`, `tracker/config.py` — `search_concurrency`; the company watch — `run_companies`, `companies_due`, `tonights_companies`, `company_query`, `judge_company`, `COMPANY_MIN_CAMPUSES`, `COMPANY_CADENCE`; migrations `0039_news_watch` (`news_watch`), `0040_company_watch`, `0047_golive_check`; `tracker/delays.py` — `awaiting_search`, `GOLIVE_RECHECK`, `searched_since_due`; `tracker/cli/sync.py` — `news`; `tracker/ingest/crawl.py` — `record_url` (a watch row's date gives way to the page's) |
| A find's Google link becomes its page | `tracker/ingest/links.py` — `resolve_queue`, `Resolver` (`pages`, `_ask`), `is_redirect`, `redirect_rows`, `in_hand`, `waiting`, `_due`, `_by_headline`, `_unwanted`, `_held`, `_settle`, `_become`, `RECENT`, `PER_CALL`, `WAIT_S`, `LIMIT_S`, `GIVE_UP_AFTER`, `UNRESOLVED`, `RETIRED`, `UNUSABLE`; `tracker/cli/ingest.py` — `ingest_queue`, `_print_links`; `tracker/cli/sync.py` — `sync` (its summary); `tracker/ingest/discover.py` — `unreadable_test`, `unreadable_now`, `discard_unreadable`, `refusing_publishers`, `probe_refusing`, `drop_same_story`, `_worth_retrying`, `search_news`; `tracker/ingest/desk.py` — `UNOPENED_SHARE`, `Desk.unopened`, `_shut`, `_not_opened`; `scripts/resolve_goto_links.py` |
| A search the cap refused, or a rate limit | `tracker/agent.py` — `SEARCH_REFUSED`, `_search_web`; `tracker/gapfill.py` — `fill`, `conclude`; `tracker/ingest/search.py` — `QuotaExhausted`, `RateLimited` |
| Rules for a place, read nightly after the news | `tracker/night/steps.py` — `KINDS` (`conditions`), `commands` (`conditions`, `free`), `fixed_round`, `defaults_per_night`; `tracker/night/referee.py` — `frame`; `tracker/overnight.py` — `Options.conditions`, `Night.directed_round`, `Night.match_rules`, `Night.report_rules`, `RULES_LINE`, `frame_words`; `tracker/night/record.py` — `Metrics` (`rules`, `exposed`), `probe`, `RulesTonight`, `rules_tonight`; `tracker/night/briefing.py` — `placed_text`; `tracker/loopstatus.py` — `Night.rules`; `tracker/conditions.py` — `pages`, `worth_reading`, `read`, `fold`, `rebuild`; `tracker/cli/conditions.py` — `conditions read`, `conditions match`; the rule follow-up searches — `tracker/ingest/watch.py` `run_conditions`, `conditions_due`, `condition_query`, `CONDITION_CADENCE`, migration `0053_condition_checked` |
| Searches counted and capped; the morning report | `tracker/ingest/search.py` — `SerperProvider._spend_one`, `_post`, `TRIES`, `_out_of_credit`, `SERPER_CREDIT_GONE`; `tracker/llm.py` — `record_search`; `tracker/spend.py` — `searches`, `SEARCH_MODEL`, `SEARCH_CNY`, `FETCH_CNY`, `report`, `summary`; `tracker/config.py` — `search_cap`; `tracker/ingest/desk.py` — `build`, `Desk.lines`, `FAILED`, `SET_ASIDE`, `serper_credit`; `tracker/cli/sync.py` — `news report`; `tracker/night/steps.py` — `commands` (`news`), `fixed_round`, `SEARCHES_KEPT`; `tracker/night/referee.py` — `news_step`, `NEWS_SEARCH_FLOOR`; `tracker/overnight.py` — `Night.run_step` |
| Closed feeds, and naming a challenge | `tracker/seed/feeds.toml` — `closed`; `tracker/ingest/discover.py` — `FeedSpec.closed`, `SitemapSpec.closed`, `_closed_reason`, `DiscoverReport.closed`, `_RawFetcher`, `CHALLENGE_NOTE`; `tracker/ingest/probe.py` — `configured_hosts` |
| The weekly check of closed entries | `tracker/ingest/discover.py` — `probe_closed`, `record_probe`, `reopened_names`, `without_reopened`, `PROBE_EVERY`; migration `0034_feed_probe`; `tracker/cli/sync.py` — `discover --probe-closed`; for a refusing publisher, `probe_refusing` on the same clock |
| Asking robots.txt before every request | `tracker/robots.py` — `allowed`, `allowed_async`, `interpret`, `crawl_delay`; `tracker/ingest/fetch.py` — `permitted`, `refused`, `PlaywrightFetcher.permitted`, `fetch_with_retry`, `should_escalate`, `fetch_all`; `tracker/ingest/discover.py` — `_RawFetcher`; `tracker/config.py` — `respect_robots` |
| Headlines-only feeds | `tracker/seed/feeds.toml` — `headlines_of`, `news_search`, `news_pages`; `tracker/ingest/search.py` — `SerperProvider.news`; `tracker/ingest/links.py` — `Resolver`; `tracker/ingest/discover.py` — `news_headlines`, `search_news`, `_poll_news`, `_news_date`, `parse_headlines`, `follow_headlines`, `same_story`, `copies_headline`, `MAX_HEADLINE_LOOKUPS` |
| A page no campus story can be in is set aside | `tracker/ingest/screen.py` — `not_news`, `file_kind` (research's finds too: `enrich.Round.urls`), `attachment`, `translation`, `site_kind`, `_NOT_NEWS_HOSTS`, `_QUOTE_PAGES`, `_LISTINGS`, `builder_aside`, `abroad`, `us_places`, `post_year`, `_CAMPUS_EVENT`, `off_topic`, `SET_ASIDE`, `summary`; `tracker/ingest/discover.py` — `set_aside_not_news`; `tracker/ingest/watch.py` — `_screened`, `judge`; `tracker/ingest/discover.py` — `prepare_queue`; `tracker/cli/ingest.py` — `ingest_queue`; `tracker/cli/sync.py` — `sync` (extract); `tracker/cli/queue.py` — `queue aside` |
| A page set aside by its headline (`--screen`) | `tracker/ingest/headlines.py` — `KINDS`, `SYSTEM`, `STAMP`, `ASIDE`, `BATCH`, `judge`, `names_us_place`, `places_held`, `screen_queue`, `measure`; `tracker/ingest/screen.py` — `us_places`, `UsPlaces`; `tracker/cli/ingest.py` — `ingest_queue` (`--screen`), `_screen_headlines`; `tracker/cli/queue.py` — `queue screen`; `tracker/overnight.py` — `Options.screen` |
| A new page set aside unread by its score; the best headline first | `tracker/ingest/pagescore.py` — `gate`, `Gate.judge`, `Held.new_campus`, `sampled`, `ASIDE`, `PUT_BACK`, `put_back`, `was_set_aside`, `is_set_aside`, `headline_ranks`, `loss`, `tune`, `close_night`, `train`, `backtest`, `gave`; `tracker/ingest/crawl.py` — `extract_one(gate=)`, `run(gate=)`, `ExtractionOutcome.decision`; `tracker/ingest/records.py` — `IngestReport.set_aside`; `tracker/ingest/discover.py` — `pending`, `_what_it_said`, `drop_same_story`; `tracker/conditions.py` — `pages`; `tracker/cli/ingest.py` — `_read(unscored=)`, `ingest_queue`; `tracker/cli/sync.py` — `sync` (extract); `tracker/cli/queue.py` — `queue score`; `tracker/overnight.py` — `Night.morning_report`; `tracker/config.py` — `page_score` |
| A story's second copy is set aside | `tracker/ingest/discover.py` — `drop_same_story`, `SAME_STORY`, `SAME_STORY_WORDS`, `SAME_STORY_WORDS_ACROSS_SITES`, `_headline`, `_page_key`; `tracker/ingest/discover.py` — `prepare_queue`; `tracker/cli/ingest.py` — `ingest_queue`; `tracker/cli/sync.py` — `sync` (extract); `tracker/cli/queue.py` — `queue duplicates` |
| Pages nothing can read leave the queue, or go last | `tracker/ingest/discover.py` — `closed_domains`, `unreadable_test` (`refusing=`, `probing=`), `unreadable_now`, `prepare_queue`, `QueuePrep`, `discard_unreadable` (`refusing=`), `requeue_reopened`, `DISCARDED_UNREADABLE`, `DISCARDED_REFUSING`, `readable_first`, `pending(unreadable=)`, `retryable(unreadable=)`; `tracker/ingest/crawl.py` — `stale_sources(unreadable=)`; `tracker/cli/sync.py` — `sync` (extract, retry fill, refresh); `tracker/cli/ingest.py` — `ingest_queue`, `_print_prepared`; `tracker/cli/queue.py` — `queue unreadable`, `queue duplicates`; `tracker/ingest/enrich.py` — `run` |
| Publishers that refuse every read, learned | `tracker/ingest/discover.py` — `refusing_publishers`, `relearn`, `Refusing`, `Refusing.due`, `publisher_of`, `_refused`, `_what_it_said`, `_TRIED`, `REFUSAL_STATUS`, `REFUSING_AFTER`, `REFUSING_DAYS`, `probe_refusing`, `pending(probes=)`, `follow_headlines(refusing=)`; `tracker/ingest/fetch.py` — `fetch_all`, `should_escalate`, `REFUSED_STATUS`, `reads_refused`, `escalation_ladder` (what "after the ladder" means); `tracker/ingest/crawl.py` — `record_url`; `tracker/ingest/watch.py` — `_screened` (why the watch still queues them); `tracker/ingest/discover.py` — `prepare_queue(probe=)`; `tracker/cli/ingest.py` — `ingest_queue`; `tracker/ingest/desk.py` — `Desk.lines` |
| What search looks for | `tracker/ingest/search.py` — `_PLACE_TEMPLATES`, `rank_places`, `plan_queries`, `PlannedQuery.label`, `templates`; `tracker/normalize.py` — `state_name` |
| Judging a template | `tracker/funnel.py` — `feed_group`, `survey`, `verdicts`; `tracker/ingest/search.py` — `LabelStat` |
| A page lost at the model comes back | `tracker/ingest/discover.py` — `requeue_lost`, `LOST_AT_THE_MODEL`, `LOST_SHARE`, `MAX_SAME_FAILURES`, `prepare_queue`, `pending`; `tracker/ingest/crawl.py` — `record_url` (the streak); `tracker/cli/ingest.py` — `_print_prepared` |
| Queue ordering and counts | `tracker/ingest/discover.py` — `deciding` (a late campus's watch finds, ahead of every order), `pending` (`known_first`, `new_first`; news first by `feed.REPORT_WINDOW_DAYS`, read in turn across sources by `in_turn` and `_source_of`, then what an earlier night lost, then the watch's finds in turn with builders' posts, a future date as none), `pending_split`, `pending_risk_count`, `failed`, `retryable`, `given_up`, `MAX_SAME_FAILURES`, `failure_summary` |
| Prospect | `tracker/prospect.py`; `tracker/roster.py` — `hunt_order`, `measure` |
| Extract and refresh | `tracker/ingest/crawl.py` — `run` (`origins=`), `stale_sources`, `unchanged_reads`, `LastRead`, `record_url` (`origin=`), `_origin`, `failure_reason`, `MAX_REFRESH_BACKOFF`, `build_records(placeless=)`; `tracker/ingest/records.py` — `IngestReport.incomplete`, `IngestReport.not_a_data_center`; `tracker/ingest/vintage.py` — `EDITS`, `stands`, `settle` |
| A re-read replaces its citation; drops are listed | `tracker/upsert.py` — `upsert_record`, `reinstate` (by hand only); `tracker/losses.py` — `find`, `restore`; `tracker/ingest/crawl.py` — `still_states`; `tracker/overnight.py` — `Night.list_losses` |
| A write that breaks a held relationship | `tracker/upsert.py` — `upsert_record` (end), `recompute_from_sources` (end, logs only); `tracker/invariants.py` — `enforce`, `HeldBroken`, `campus_breaks`, `HELD`; `tracker/ingest/crawl.py` — `run` (rolls back one record); `tracker/ingest/records.py` — `IngestReport.held_refused` |
| A new row needs a figure | `tracker/upsert.py` — `upsert_record(require_figure=)` (`action="thin"`), `states_a_figure`, `FIGURE_FIELDS`, `remember_lead`, `waiting_leads`, `mark_leads_read`; `tracker/ingest/crawl.py` — `run(require_figure=)`, `_read_leads`; `tracker/ingest/records.py` — `IngestReport.thin_new`, `IngestReport.leads_read`; `tracker/migrations/0061_project_lead.sql` |
| Not a data center | `tracker/upsert.py` — `upsert_record` (`action="excluded"`); `tracker/exclude.py` — `barred`, `not_a_data_center`, `excluded`, `exclude`, `keys_of`, `lift`; `tracker/cli/duplicates.py` — `exclude`; `tracker/migrations/0041_excluded_key.sql` |
| The party gate | `tracker/ingest/crawl.py` — `_parties`, `_ROLE_MARKERS`, `_role_is_licensed` |
| Identity arbiter | `tracker/upsert.py` — `upsert_record` (a route is remembered through `tracker/keys.py` — `remember`); `tracker/cli/ingest.py` — `_identity_arbiter`, `_report_arbiter`; `tracker/gatekeeper.py` — `same_site_arbiter`, `_warm_verdict`, `_cold_verdict`, `_rejection`, `_suspicion`, `_verdict_tools`, `RULES`, `MIN_CONFIDENCE`; `tracker/triage.py` — `CONTRADICTIONS`; `tracker/ingest/crawl.py` — `ExtractionContext` |
| Enrich phase | `tracker/ingest/enrich.py` — `select_projects`, `run_many`; `tracker/cli/enrich.py` — `_gapfill_batch`; and [enrich](enrich.md) |
| Settle | `tracker/derive.py` — `run`; `tracker/keys.py` — `sync`; `tracker/companies.py` — `sync`, `attach`; `tracker/facts.py` — `rebuild`; `tracker/upsert.py` — `recompute_confidence`, `recompute_parties`, `apply_mw_basis` |
| Parties, and what fills them without a crawl | `tracker/parties.py` — `rebuild` (copies an ended role from `party_tenure`, migration 0044), `reconcile`, `parties_by_key`, `_inferred_parties`, `split_names`, `same_company_names`, `known_keys` |
| Which kind of megawatt a figure is | `tracker/ingest/crawl.py` — `axis_gate`, `_BASIS_MARKERS`; `tracker/vocab.py` — `basis_from_quote`, `BASIS_WINDOW`; `tracker/backfill.py` — `derive_basis`; `tracker/gapfill.py` — `_fact_axes` |
| Money that is not spending on the site, and figures for more than the campus | `tracker/ingest/crawl.py` — `money_kind`, `_dollar_signs`, `_WORD_FIGURE`, `_SPECULATIVE_MONEY`, `_CONTRACT_MONEY`, `_PURCHASE_MONEY`, `_FOR_PRICE`, `_NO_BUILDING`, `_FINANCING_MONEY`, `_OTHER_MONEY`, `wider_kind`, `_clause_figures`, `_INFRASTRUCTURE_FOR_IT`, `_OPERATIONS`, `_MW_IS_PLANT`, `_EXPANSION_CEILING`, `stated_roughly`, `_ROUGHLY`, `online_kind`, `_BUILD_OUT`, `_FIRST_PART`, `construction_not_of_the_campus`; `tracker/vocab.py` — `MONEY_REFUSALS`, `READING_REFUSALS` (`build_out`); `tracker/upsert.py` — `_not_this_figure`, `_fallbacks_of_refused`, `rank_claims`, `rough_claims`, `hold_out_early_stops`, `hold_out_outlived_stops`; `tracker/backfill.py` — `regate_scope`, `_regate_money`, `regate_phases`; `tracker/capex.py` — `_demoted_investment` |
| A citation's date: the article's, never the watch's sighting | `tracker/upsert.py` — `upsert_record` (`_published_at`); `tracker/dates.py` — `_propagate`; `tracker/ingest/crawl.py` — `run` (`dates=`), `record_url` (`found=`), `_FOUND_BY_SEARCH`, `_asked_its_date`; `tracker/ingest/discover.py` — `result_date` |
| A filing's date: SEC's record, never its page | `tracker/ingest/edgar.py` — `parse_filing_url`, `FilingDates`, `dates_of`; `tracker/ingest/crawl.py` — `run` (`filing_dates=`), `_filing_dates`, `_dated`; `tracker/upsert.py` — `upsert_record` (`read_dates=`); `tracker/dates.py` — `_ask_sec`, `_undated_filings`; `tracker/cli/quality.py` — `_backfill_dates` |
| A month, quarter or half written as 1 January; a season or hedge read as its year | `tracker/normalize.py` — `period_named_in_quote`, `_named_before`, `_MONTH_THEN_YEAR`, `_QUARTER_THEN_YEAR`, `_HALF_THEN_YEAR`, `_HEDGE_THEN_YEAR`, `precision_in_quote`; `tracker/delays.py` — `period_end`; `tracker/gapfill.py` — `_fact_axes`; `tracker/ingest/crawl.py` — `build_records`, after `evidence_gate`; `tracker/backfill.py` — `derive_date_precision` |
| Whether a figure is one building's | `tracker/ingest/crawl.py` — `axis_gate`; `tracker/vocab.py` — `part_from_quote`, `PART_FIELDS`, `PART_WINDOW`, `INITIAL_WINDOW`; `tracker/backfill.py` — `regate_scope`; `tracker/upsert.py` — `contenders`; `tracker/gapfill.py` — `_fact_axes` |
| Source ignore list | `tracker/policy.py` — `load`, `partition` |
| The database mover | `scripts/sync_db.py` — `pull`, `push`, `remote_snapshot`, `remote_counts`; `tracker/db.py` — `vacuum_into`, `verify_snapshot`, `table_counts`, `take_snapshot`, `SNAPSHOT_TABLES` |
