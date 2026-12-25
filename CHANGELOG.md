# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

First working version. Nothing has been released yet, so everything below is the
initial build of the v1 PRD.

### Changed

- **A second customer no longer replaces the first.** A campus can have several, but the
  field took the heaviest source and then the newest article, so Nebius's Vineland site went
  from Microsoft to Nebius and back seven times in eight weeks while some thirty publishers
  named Microsoft. The customer is now the company most publishers name, one vote each. A
  description ("a U.S.-based investment-grade hyperscaler") comes after any named company,
  and so do the campus's own operator and a tenant that has left. On equal votes a name
  nobody has repeated for over a year gives way, then the first reported stays. Replayed on
  14 nights since 11-24, changes of customer fall from 30 to 15, and campuses going back to a
  name they had left from 5 to 1. Eleven campuses change on the 12-25 data. (`tracker/upsert.py` — `_rank_customers`; `tracker/logic.py` — `why_decided`;
  `tracker/quality.py` — `recency_inversions`, which no longer calls it a fault)
- **The nightly dispute step is not asked to choose between two customers.** Two names are
  not a contradiction. It had struck one out as *superseded* 134 times, with nothing saying
  that customer had left. (`tracker/conflicts.py` — `disputes`)
- **The buyers listed always include the campus's own customer, first.** Colossus listed
  Cursor, Google and xAI, and not Anthropic, which sixteen publishers name. A longer spelling
  of one company ("Anthropic, PBC") is no longer a second buyer, and "US-based AI cloud
  provider" or "a pharmaceutical company" is no longer a buyer at all. (`tracker/parties.py`
  — `named_buyers`; `tracker/dedup.py` — `one_company`, `is_undisclosed`)
- **A stopped campus restarts when its own milestones show it did.** DAMAC's Edgerton site
  still read *denied* for a planning commission's vote in June, after the city council had
  overridden it and approved the site plan and the final plat: only newer *stage* reports
  could lift a stop, and nothing read the dated milestones beside them. A stop now gives way
  when two publishers quote an approval, ground broken or equipment going in, all dated after
  every quoted report of the stop. A building that is only planned no longer lifts one. Four
  campuses move, each read by hand: DAMAC Edgerton and 430 Jones Road to permitting, Amazon's
  Devlin park to construction, Microsoft West Des Moines to operational. On five earlier
  nights' copies it moves no other. (`tracker/upsert.py` —
  `hold_out_outlived_stops`, `campus_claims`; `tracker/blocks.py` — `lifting_blocks`)
- **The morning review looks for mistakes nobody has listed.** On its first two nights all
  ten values it flagged came off lists it had been handed: the accuracy check's and the
  audit's. It had never been shown what the night changed, and of 1,370 such changes judged
  since 11-12, 522 were wrong. Code now lists every value the night changed that no list
  holds; a model reads each once with its evidence and says how likely it is to be wrong,
  the judge adds its opinion for nothing, and the review looks into the likeliest and picks
  its five. On 30 past nights the five likeliest were really wrong 81% of the time, against
  36% for five drawn at random. A flag on a value the accuracy check, the audit or the answer
  key already holds is refused, and a good value the night emptied may be flagged. Still ¥1 a
  night. (`tracker/night/doubts.py`, `tracker/night/doubts.txt`; `tracker/night/analyst.py`
  — `known_values`, `Analyst._flag`; `docs/morning-analyst.md`)
- **The review's score is no longer circular.** "4 of 4 agree" compared its flags with four
  answers it had looked up first. It now says how many flagged values the loop itself changed
  later, beside the same share of the night's other changes; the ten flags from before are
  not counted. (`tracker/night/analyst.py` — `score`)
- **A rule the review proposes comes with its numbers.** It names the check that comes
  nearest, and code prints what that would fix, lose and empty. It is shown what it proposed
  before, so as not to send it again, and a question the answer key has no answer to no
  longer uses up one of its ten lookups. (`tracker/night/analyst.py` — `Analyst._measure`,
  `Miss`)
- **Running data centers no longer read "announced".** On 12-24, 316 of the 561 campuses
  showing that stage had no quoted sentence behind any stage, and for 165 of them a source
  gave another one: Apple's Prineville, open since 2011, among them. Since 11-18 a value no
  sentence states is refused, which leaves a figure empty; the stage cannot be empty, so it
  fell to "announced", which nobody had said. An unquoted stage is a last resort again. It
  loses to any quoted one and is marked 待确认. On the 12-24 copy 175 campuses move, 100 of
  them from announced to operational. (`tracker/upsert.py` — `LAST_RESORT_FIELDS`,
  `unsupported`; `docs/data-quality.md`, "A stage is not a figure")
- **An old article no longer holds a campus back when directories say it has moved on.** A
  first-hand report beats a directory, so a 2022 "Google will build" kept Clarksville at
  announced over a directory listing it running. A directory's later stage now counts when a
  second directory agrees, when it says operational and a quoted source gives megawatts
  running, or when every first-hand report is more than a year older. One directory's bare
  word still moves nothing: read by hand, about one in four was wrong. 48 campuses move
  forward. Over the 313 judged changes of a stage the two rules put 61 right and one wrong;
  the verified answers do not move. (`tracker/upsert.py` — `_later_stages`, `contenders`;
  `tracker/logic.py` — `why_decided`)
- **A stage nobody has given reads "not stated" in the console**, not "announced". It is
  still filtered, counted and served by the API as announced, labelled a default.
  (`tracker/webui/static/app.js`)
- **The queue is read best headline first within each class.** The nightly read goes through
  the recent news, then what was looked for, then campuses nobody has heard of, and took
  each newest first, so when the money or the limit ran out part-way what went unread was a
  matter of dates. The page score's model, fitted on the headline and address alone, now
  orders each class. It is free, and the classes, the turns their sources take and the pages
  a delay flag waits on are as before. Over five weeks of news reads the first half of a
  night held 72% of the pages that added something that way, against 43% newest first.
  Without a model the order is the old one. (`tracker/ingest/discover.py` — `pending`;
  `tracker/ingest/pagescore.py` — `headline_ranks`; `docs/workflows/sync.md`)
- **Nightly snapshots over two weeks old are compressed.** Each night leaves a copy of the
  whole database, 310 MB on 12-23 and 5 MB more each day, and nothing ever thinned them:
  about 147 files. A night's last act, at the lowest priority, is now to compress the old
  ones to about a quarter: two real copies went from 435 MB to 95 in 14 seconds. The
  original goes only once its copy has been read back and matches it by size and SHA-256.
  None is deleted, the newest fourteen stay as they are, a file the loop did not name is
  never touched, and it stops where the disk has no room for both. Every command that takes
  `--against` opens a compressed one by the name it was taken under.
  (`tracker/snapshots.py`, `tracker/overnight.py` — `Night.pack_old`, `README.md`)
- **The night's log is written once, and holds one month.** It had been one file from the
  first night on, 107 MB, and the scheduler's own file held the same text again. The first
  night of a month now moves the ones before it into `overnight-YYYYMM.log`, and where the
  script's output already goes to a file, that file gets one line saying where the log is. A
  move cut short is finished by the next night, with no night lost or doubled. `tracker
  loop` and the status page read the past months too; `tracker loop` reads the host's real
  log in 0.07 s where it took 0.37. (`scripts/overnight.sh`, `tracker/overnight.py` —
  `rotate_log`, `log_files`; `tracker/loopstatus.py`, `tracker/webui/statussite.py`)
- **An article search sends the newest 100 and says how many match.** It runs as the reader
  types, and one letter brought back all 20,445 matching articles: 26 MB, 5 MB on the wire,
  1.6 s. The database now does the finding, and the page says "The first 100 of 20,445
  articles that match": 0.16 MB, 36 KB on the wire, 0.6 s. The quoted sentences, 70% of the
  old payload, come when an article is opened. (`tracker/webui/dataset.py` — `articles`,
  `article`; `tracker/webui/server.py`, `tracker/webui/static/app.js`)
- **The list every view loads first carries open obstacles only.** Obstacles were half of
  it, and 1,656 of the 6,008 sent were closed, which the map and Capex never read: 502 to
  420 KB compressed. A campus's own page still shows them all. (`tracker/webui/dataset.py` —
  `index_rows`)
- **A re-derive writes only the campuses whose statements changed.** Every pass, four to six
  a night, deleted and re-inserted all 260,766 statements though nothing about them had
  changed: 84 MB of write-ahead log a pass on the 12-23 copy, and a new id for every row.
  They are compared first now, in the order stored: 0 of 1,885 campuses rewritten, 2.7 MB.
  (`tracker/facts.py` — `rebuild`)
- **A campus's open obstacles have an index of their own.** SQLite looked them up by status,
  and 4,352 of 6,008 obstacles are open, so each campus read most of the table: 7.4 s a
  pass, now 0.03 s. The Projects page's obstacle and severity filters ask the same question;
  their lookups drop from about 6 s to 5 ms. (migration 0062, `tracker/models.py`)
- **Every reply may now run to the provider's own maximum.** A dozen steps each had a limit
  of their own, from 1,024 to 24,000 tokens, and a reasoning model spends that before the
  first character of its answer. In the week to 12-22 about 25 replies a night ended exactly
  on one: ¥1.5 of answers paid for and thrown away. Given room they finish: of the 302
  article readings since 12-01 that passed 12,000 tokens, 292 ended by themselves, at 16,400
  on average. The length is now set in one place, at 65,536; only a local model is held to
  less, because its prompt and reply share one window. A reply cut off all the same, by its
  length or by the ten minutes one may take, is asked once more with reasoning off.
  Obstacles, implausible figures and tranches used to be dropped instead, about seven a
  night. (`tracker/config.py` — `max_completion_tokens`; `tracker/llm.py` — `complete_json`,
  `ran_out_of_room`, `assemble_stream`; every step that asks a model; `.env.example`;
  `docs/ingesting.md`)
- **A model provider that goes away is waited for, not failed against.** On 12-01 it was
  gone for some eighteen minutes, and one step after another put its whole queue through in
  under a minute: 156 pages, 68 rule pages, 34 obstacles and 36 findings failed, in a night
  that then finished seven hours early. A command now asks for one word; if nothing answers,
  every call stops where it is, an agent part-way through a row included, and goes on when a
  word is answered. A provider that answers the word but has failed six calls in a row is
  waited for too, with one of the command's own questions going out at a time instead: left
  to fail call by call, 900 queued pages could have taken 45 hours. A command waits twenty
  minutes in all, never past the night's end and never while it holds the database. After
  that calls fail as before. The console does not wait: a reader is told at once.
  (`tracker/llm.py` — `_Outage`, `arm_patience`; `tracker/db.py` — `writing`;
  `tracker/overnight.py` — `TRACKER_NIGHT_ENDS_AT`; `tracker/cli/_shared.py`;
  `docs/ingesting.md`)
- **An answer nobody could use is not asked for again the same night.** When every fact the
  search agent reported failed the quote check, nothing was written down and the night's
  next pass asked the same campus again: 22 times from 12-18 to 12-22, 14 of them to fail
  the same way and 2 to fill the field. Every field such a run was asked now rests until the
  next day (UTC), and so does a misquoted field of an otherwise good answer: it is not
  asked, not searched for, and the campus is not chosen for it. It still counts toward
  nothing, so the field is asked the next night and T2 goes on waiting for it. A failed call
  is asked again the same night, as before, and `--max-attempts 0` asks every time.
  (`tracker/attempts.py`, `tracker/gapfill.py`, `tracker/ingest/enrich.py`,
  `docs/workflows/enrich.md`)
- **Half the campuses are now searched in the order that pays.** The nightly search passes took
  their campuses in close to the reverse of it. Over 6,249 row passes from 11-06 to 12-22, a
  campus searched for the first time gained a field 35% of the time and one whose last five
  passes had found nothing, 1%. One campus was searched 64 times in 47 nights for nothing,
  while 666 that lacked a basic field had had no pass at all. The ranking table of 12-20
  started empty and was to wait until 12-29. It now starts from what those passes found (counts
  per kind of campus, no names), and group A uses it from the next night; group B keeps today's
  order as the control. A campus drops with every empty pass in a row, a third of the places
  are kept for campuses never searched, those lacking three or more fields first, and a tenth
  stay random. Tried on the 34 passes of 12-13 to 12-22, the first half of each pass held 176
  of the 224 values found, against 72 today; for the same money the gain is a third to two
  fifths. Each order is kept with its night, so the ranking can be judged later.
  (`tracker/night/ranking.py`; `tracker/seed/search-yield.toml`; `tracker/night/groups.py`;
  `tracker/night/outcomes.py`; `tracker/cli/enrich.py`)
- **A field searched for twice in vain waits at least a month before it is searched for
  again.** Any new article about the campus used to reopen it, and a busy campus has one every
  few nights. It now waits 30 days, and 30 more for each further empty search, up to half a
  year. That would have held back 1,765 of 5,431 row passes since 11-06, which found 0.05
  values each against 0.15 for the rest. A field that has not had its two searches never waits.
  The tier goes by the same rule, so 12 rows return to T2 on the 12-23 copy. A campus owed no
  search and with nothing new to search for is passed over too: 153 such passes found nothing.
  (`tracker/attempts.py` — `Attempt.waiting`, `owed`; `tracker/ingest/enrich.py` —
  `worth_a_pass`, `new_queries`; `tracker/gaps.py`)
- **No search pass runs once there are no searches left.** When the night's cap is spent, or
  Serper has said its credit is, the pass is skipped with one line saying why, and one already
  running stops before its next campus. On 12-22 such a pass took 53 minutes and ¥2.57 for
  nothing; once the prepaid credit runs out, every pass would have been like it, up to ¥12 a
  night. (`tracker/ingest/search.py` — `out_of_searches`; `tracker/overnight.py` —
  `Night.no_search`; `tracker/ingest/enrich.py` — `run_many`; `tracker/gapfill.py`)
- **When a verified answer goes wrong, the night names the step that did it.** It went by the
  day the page was first downloaded, so a page read again from its saved copy was never named:
  of the ten answers lost from 12-16 to 12-23 it could put two to a step, and now puts all ten.
  The rule that pauses a search pass after it breaks an answer was as blind. A page a step only
  looked at does not count against it, nor does an answer lost before the step began. A field
  the key says to leave empty no longer pauses a pass when it is filled, since a source may
  have just stated it; it is still listed. (`tracker/night/guard.py`; `tracker/overnight.py` —
  `Night.checked`, `watch_accuracy`; `tracker/expiry.py` — `last_reads`;
  `tracker/night/analyst.py`)
- **The nightly news watch sends its searches six at a time.** Each is two or three seconds
  of waiting on Google, and they went out one after another: 656 in 27.7 minutes on 12-22.
  Only the waiting overlaps. A company's next page is still asked for only when its last came
  back full, and what comes back is judged, queued and saved in the old order. A search is
  counted against the run's allowance and the night's cap before it is sent, so neither can
  be passed. On a copy of the 12-23 database 877 made-up searches left the same 5,114 queued
  pages in the same order as the old code, and 100 searches of 0.8 seconds took 17 seconds
  instead of 84. A run stops for an outage after 30 failures in a row, five for each search
  that may be out, so one bad moment costs six searches and not the night.
  `TRACKER_SEARCH_CONCURRENCY` sets how many. (`tracker/ingest/watch.py` — `Searches`,
  `GIVE_UP_AFTER`; `tracker/config.py` — `search_concurrency`)
- **"Slow down" from the search provider no longer reads as "out of credit".** Any HTTP 429
  stopped the searching of the step that met it, which for the news watch is the night's
  news. A 429 or a server error is now waited out, 2, 4 and 8 seconds or what `Retry-After`
  says, and after the fourth try only that search has failed. Only an answer that says the
  credit is spent still stops the rest. A search counts once against the cap however often it
  is asked. One still put off after the last wait was never made, so a research agent that
  found nothing without it records no look. (`tracker/ingest/search.py` —
  `SerperProvider._post`, `_out_of_credit`, `RateLimited`; `tracker/agent.py`;
  `tracker/gapfill.py`)
- **The nightly comparison of a place's rules asks about six places at once.** One at a time
  it was 50 to 92 questions and 9 to 33 minutes on each night from 12-16 to 12-23; replaying
  those questions, 15.3 minutes a night become 4.4. The answers are applied and saved in the
  order of the places, so the same rules merge whichever comes back first, and the night's
  money is asked before each place starts. (`tracker/conditions.py` — `fold`;
  `tracker/cli/conditions.py`)
- **A page that refuses us goes straight to the last reader.** A page answered 403 was tried
  by the browser-like client and the browser before DeepSeek's fetch. Of 6,032 such pages
  from November to 12-23 the first two read 39 and the last 1,872, and the two cost an
  estimated four seconds on each of some 160 climbs a night, besides two more requests to a
  site that had said no. Without a last reader the page stays refused. A 503 and a page that
  comes back as a shell climb as before, and `--browser` still sends a 403 to the browser.
  The step that looks for publication dates no longer asks DeepSeek's fetch at all: its text
  carries no date, and it takes a page once, ever. (`tracker/ingest/fetch.py` —
  `REFUSED_STATUS`, `escalation_ladder`; `tracker/cli/quality.py`)
- **Research no longer spends reading places on files.** Nothing here takes text from a PDF
  or a spreadsheet, and 24 to 48 a night took a place among the pages research reads. They
  are left out by the address's ending, as in the queue. Of 1,193 such addresses on record
  none was ever read well, county documents included. The queue's other rules are not applied:
  46 of the 52 ZIP-code listings research asked for are cited. (`tracker/ingest/enrich.py` —
  `Round.urls`; `tracker/ingest/screen.py` — `file_kind`, `attachment`)
- **A research pass works out once what is the same for every row.** Which publishers refuse
  every read, and the words of some 23,000 queued, failed and archived pages, were worked out
  again for each row. On a copy of the 12-23 database a pass of 45 rows spent 86 seconds on
  that and now spends 12, and reads the same pages in the same order. The list of publishers
  is brought up to date after each round for the ones just asked. (`tracker/ingest/enrich.py`
  — `run_many`; `tracker/ingest/discover.py` — `relearn`, `refusing_publishers`,
  `_page_words`)
- **A page research finds is dated by Google until its own date is known.** The web search
  dropped the day Google gives, and 1,759 of the 4,174 pages research found by search and read
  in December had no other, so nothing they say could ever be out of date. It is the last
  resort for the prompt and the citation, after the page's own date, the one in its address
  and SEC's. It reaches the queue row only once the page itself has been asked, because the
  nightly date step asks only about undated rows and had found 269 such pages their own. A
  date counted in weeks, in the future or before 2000 is not kept. A page the queue has no
  date for is now dated in the write that cites it. (`tracker/ingest/search.py` —
  `SerperProvider.search`; `tracker/ingest/discover.py` — `result_date`;
  `tracker/ingest/crawl.py` — `run`, `record_url`, `_asked_its_date`)
- **An edit to the reading prompt sends back only the pages it is about.** A page counts as
  read under the version of the prompt that read it, and the version is a hash of the whole
  file, so eight lines about one new stage, "denied" (12-05), put about 12,200 pages back in
  line. Eighteen nights later 11,350 were still waiting, read again 180 a night by the
  re-read and by enrich each time it chose a row that cites them: about ¥6 a night. On the
  answer key's campuses the second reading left 199 values right as before and five more
  wrong. An edit can now be declared with the words that say a page is concerned; for this
  one they are the evidence gate's own words for "denied", so a page without them could not
  have stored it. On the 12-23 copy 9,253 of the 11,350 pages leave the line for free, in six
  seconds; the rest are read again as before, and so is every page after an edit nobody
  declares. The clean tiers' "read by a superseded prompt" goes by the same rule, so more
  rows count as settled (T3) from the first night. (`tracker/ingest/vintage.py`;
  `tracker/ingest/crawl.py` — `unchanged_reads`; `tracker/clean.py`; `tracker ingest reread`)
- **One failed connection no longer freezes the five model replies beside it for three
  minutes.** When one call failed on its connection, the tool closed the connection pool
  all six workers share, believing the others were waiting on connections the proxy had
  already dropped. Most were fine: seven in ten of those failures were a connection that
  would not open, or was dropped before it answered. On the production host a worker is
  not told that its connection was closed under it, so each healthy reply sat out the
  180-second silence limit, was thrown away half-read, and was asked for and paid for
  again. Since 11-24, 632 of the 658 "nothing sent for 180s" lines followed such a
  rebuild; in the week to 12-22 it cost 31 minutes and 42 replies a night. The ten-minute
  stalls of November, which streaming was brought in to shorten, were the same fault: all
  258 came after a rebuild, and none in the 14,076 calls of commands that never had one.
  New calls still get a fresh pool at once, but the old one now stays open until every
  reply on it must have ended (13.5 minutes with the default settings); the next failure
  after that, or the end of the command, closes it, and at most 128 are kept. A connection
  that really has died is still given up on after the same three minutes. Workers that
  start together also share one pool now, where six used to build six.
  (`tracker/llm.py` — `reset_client`, `_client`, `close_clients`; `tracker/config.py` —
  `deepseek_stream`; `tests/test_llm_timeout.py`)
- **A misread figure no longer comes back when its page is read again.** The rule that rules
  out a repeat of a misread figure only looked at pages first fetched after the ruling. A page
  already on the row, read again by a newer prompt, writes its claim afresh and keeps its old
  fetch date, so the December re-reads put such figures straight back: Amazon's Louisa County
  "$11 billion" returned that way. The rule now goes by the day a page was last read, and a
  ruling too old to carry a date reaches every repeat. It was also too loose: any figure within
  5% counted, and an agent's ruling on a directory's bare line went on to strike reports with
  sentences of their own ("$3 billion ... according to city filings"). A repeat is now the same
  number, or one its sentence rounds, and such a ruling reaches other listings only; the 7
  figures it had wrongly struck on 4 campuses come back. On the 12-23 copy: 40 repeats ruled
  out on 24 campuses, the answer key 166 to 176 right of 220, none lost.
  (`tracker/expiry.py` — `carry_misreads`, `last_reads`, `unreached_repeats`;
  `tracker/check_registry.py`; `docs/workflows/logic.md`)
- **Verified answers that wore off their rows are put back every night.** Corrections made from
  the answer key wore off at about one a night: pages were read again, judges struck the right
  claim, old figures were printed again. The nightly free step now puts each answer back, but
  only against evidence that existed when it was recorded, and never over a person's ruling. A
  report published since still wins or loses like any other. With it: an answer that no figure
  was published reopens on the first new one that names the campus (49 of the 220, which until
  now could never stop holding), a verified stage reopens when two publishers report a stop
  (Monarch, paused on 12-09, was the one case), and a reopening closes when the claim behind it
  turns out a misreading or leaves the row (3 of 9). With the repeat rule above, the key goes
  from 166 of 220 right to 201 of 218 on the 12-23 copy, none lost. Stored investment falls
  from $3.94 trillion to $3.77 trillion, because most of what leaves are programme totals and
  other figures the key says are not that campus's. `tracker logic expire` without `--apply`
  now runs on a copy in memory and lists exactly what applying would do.
  (`tracker/answer_apply.py` — `hold`; `tracker/expiry.py` — `_stopped`, `_fallen`,
  `close_reopenings`; `tracker/cli/logic.py`)
- **The answer key's score no longer hides behind its own corrections.** `tracker answers
  --own` scores the rows as they would be had the key corrected nothing: 135 of 220 on 12-23
  against 141 on 12-01, so the slide from 189 to 166 was corrections wearing off and not the
  loop reading worse. The morning analyst is shown both. (`tracker/unaided.py`,
  `tracker/db.py` — `memory_copy`)
- **Planned capacity is the site's power, not its computing load, when a source gives both.**
  That was decided on 10-31 and nothing in the merge knew it, so whichever article was read
  last set the figure, and the dispute solver was still told the opposite. A computing (IT)
  load now gives way to a figure at least as large that its sentence calls the site's power,
  and a sentence giving both sets the power. The reader of that wording also stopped taking
  "gross square feet" for gross power and "168MW of critical IT load (240MW gross)" for two
  loads. 17 campuses move on the 12-23 copy.
  (`tracker/upsert.py` — `it_load_beside_power`; `tracker/ingest/crawl.py` —
  `facility_figure`; `tracker/vocab.py` — `basis_from_quote`; `tracker/backfill.py` —
  `regate_scope`; `tracker/conflicts.py`)
- **The console marks a computing load, no longer a site's power, as the figure that does not
  compare.** The ◒ beside a capacity still followed the meaning planned megawatts had before
  10-31. The mark, its explanation and the reader docs in both languages now say it the right
  way round. (`tracker/webui/static/app.js` — `ODD_BASIS`, `BASIS`; `numbers-and-dates`,
  `glossary`, `fields`, `projects`, `limitations`)
- **"Announced today" counts as an announcement date, where the row has none.** The evidence
  check wants the date in the sentence, and a newspaper prints it above the story, so 481
  dates stood refused. One now stands when it is the article's own day or the day before, the
  page is no directory, a sentence of it announces the project, nothing first-hand on the row
  is more than two days older, and no sentence gives another date. 50 campuses get a first or
  a finer date on the 12-23 copy. The sentence shown under one says *dated by its article*,
  and so does the claim list where one gave way to a date a sentence states.
  (`tracker/ingest/dateline.py`; `tracker/upsert.py` — `_only_where_undated`)
- **The model that settles disputes can no longer rule out a verified value.** Nor can the
  agent or the automatic rules, for a year after the answer was recorded: the claim stands and
  the attempt is recorded. The model had struck 66 right claims on 9 verified answers since
  11-14. A contested field whose row holds what a verified answer says is no longer put to the
  model at all.
  (`tracker/conflicts.py` — `JUDGES`, `disputes`; `tracker/answer_key.py` — `calls_right`;
  `tracker/triage.py`)
- **A figure that would replace a stored one can be asked to wait for a second report.** 1,528
  of the loop's changes since 11-13, drawn at random and judged by a stronger reader, give the
  first fair measure of what it writes: 641 made a value right and 370 made one wrong. The
  weak spot is replacement. Where the old value still had a report behind it, the
  swap was close to a coin toss (148 better, 118 worse). A small model taught by those verdicts
  now scores each night's replacements on what the row says of both figures, 0.67 (0.60 to
  0.73) on campuses it has not seen. A low-scoring investment, planned capacity or online date
  that one publisher states waits: the row keeps its value and the new claim stays on its
  citation until a second publisher says the same, the model that settles disputes has read
  the two, or the old reports fall away. On the verdicts it holds 51 of the 80 changes it can,
  and in 37 of them the value it keeps is the right one. One in ten goes through anyway, logged
  with its probability, so later verdicts can tell whether holding helps. Free, no new package.
  It takes over the question the suspicion score was asked and could not answer. The JSON
  export marks such a claim `waiting` (schema 14). (`tracker/swapcheck.py`,
  `scripts/fit_swapcheck.py`, `tracker checks swaps`; `tracker/upsert.py` — `contenders`;
  `docs/data-quality.md`)
- **A campus's tranches are not reviewed again because a sentence changed.** The nightly
  review of how tranches nest was repeated whenever any quote behind a tranche or either
  campus total moved, which nearly every article does: of 903 rulings made again in twelve
  nights 726 came out the same, and one campus was reviewed twelve times. It now waits for a
  tranche to appear, go, or change its name, parent, size, state or tenant. The 108 campuses
  now waiting are reviewed once more, over about three nights.
  (`tracker/nesting.py` — `evidence`)
- **Two rows of one county are no longer kept apart by the distance between two towns.** When
  neither row has its site's own coordinates, each sits on the centre of the town it was filed
  under, and those can be 100 km apart in a western county. Six pairs the agent had judged one
  campus after reading both rows' articles were refused for that alone, and asked about again
  with every new article; the largest counts 6,000 MW twice. (`tracker/dupresolve.py` —
  `distance_limit`; `docs/workflows/duplicates.md`)
- **Enrich stops asking again about pages that held no campus.** The free check that a page
  has not changed since its last read covered only pages that gave a campus, so one that gave
  none was read again for every row a search turned it up for: 89 a night in the week to
  12-22, 15% of enrich's reading. It is asked again only for a row it names, by town, county
  or campus name. And the other way round: a page read for one campus is told to ignore every
  other, and was then skipped for a second campus it names, about eight times a night. Such a
  page is now asked about the second one too, and when it has nothing to say of that one it
  stays settled for the first. (`tracker/ingest/crawl.py` — `LastRead`, `unchanged_reads`,
  `record_url`; `tracker/ingest/enrich.py` — `names_it`)

- **Half the nightly re-read now goes to articles behind rows still short of T2.** The
  re-read of articles an older prompt read took them oldest first, whatever rows they
  back. Every other place now goes to an article cited by a row missing a field a reader
  acts on, so the newer prompt's wider reading can fill those rows too; the other half
  stays oldest first, so the corrections the re-read exists for keep moving.
  `ingest reread --half-for-gaps`; the nightly loop passes it. (`tracker/ingest/crawl.py`
  — `stale_by_prompt`, `backing_gaps`, `gaps_first`; `tracker/cli/ingest.py`,
  `tracker/night/steps.py`, `docs/data-quality.md`)

- **Each search pass now runs once per test group of rows, and the morning report
  compares the groups.** Comparing whole nights could not tell whether a change to
  the night helped: what the search passes found swung by 80% of its mean from one
  night to the next (about 22 values, give or take 17), mostly with how much news
  arrived. Rows are now split at random into groups A and B, fixed by a draw kept
  beside the logs, and each pass runs once per group on half its rows and articles.
  A change can run on group A while group B keeps today's rule, and the two are
  compared on the same night, where the news and the money move both alike: the two
  halves of a night's rows moved together closely (a correlation of 0.81 over 29
  nights), enough to see a 25% difference in about four weeks. The report's "the test
  groups" section gives each group's values on the fields a reader acts on per yuan,
  tonight and since the draw. Until a change is chosen both groups run the same rule,
  which measures how far two groups drift apart by chance. (`tracker/night/groups.py`,
  `tracker/night/record.py`, `tracker/overnight.py`, `tracker/cli/enrich.py`
  `--group`, `docs/workflows/enrich.md`)

- **A search pass no longer spends the money the re-read after it needs.** On 12-15
  the night reached its money ceiling before the re-read of articles an old prompt had
  read, because the passes in front of it took the money. Each pass is now held below
  the night's ceiling by what the upkeep still to come in its round will cost, priced
  at the dear end of its recent price (about ¥5.6 for the re-read and the recheck),
  and waits when nothing is left over. The night's own ceiling is unchanged.
  (`tracker/overnight.py` — `Night.reserve`, `Night.run_fixed`)

- **A search pass that made a verified answer wrong stops for the rest of the
  night.** With no model planning the nights, the hand-back it answered to is gone; it
  counted answers moved by anything, and would have fired on 6 of 17 fixed nights in
  November and December. After each round the free accuracy check now runs on every
  night, and a search pass whose reading lost an answer does not run again that night
  in either group. The news and the rulings keep running. A short "the night in brief"
  section opens the morning report: what the night spent, what it found, what it held
  back for upkeep and what it paused. (`tracker/overnight.py` — `Night.watch_accuracy`,
  `Night.step_of`, `Night.brief`)

- **Group A's nightly search passes take their rows by the ranking table, from a week
  after the groups were drawn.** The first week runs both groups the same way, so
  their difference measures chance alone; from then on group A's pipeline and T2
  passes run with `--rank table` and group B's keep today's order, so the table is
  tried on half the rows and judged against the other half on the same nights. The
  step record marks a ranked pass (`policy`), and the morning report says from which
  night group A has been ranked and compares the groups before and since.
  (`tracker/night/groups.py`, `tracker/night/steps.py`, `tracker/night/record.py`,
  `tracker/overnight.py`, `docs/workflows/enrich.md`)

- **Every night runs the fixed schedule; the model that chose every other night's
  steps is off.** From 11-05 to 12-19 it planned alternate nights and came out no
  better than the fixed schedule: the answer key moved -9 over 16 directed nights
  and -16 over 17 fixed ones, and its forecast of each step's result was off by 2.8
  on average over 724 steps, the same as the median of that step's last ten results.
  Most of what it changed mid-night was reacting to a step that cost more than
  estimated or chasing that night's best yield, which code can do. On 12-18 it never
  answered: both first replies spent the whole 20,000-token output limit reasoning.
  `--mode fixed` is now the default, and a fixed night runs no model at all, not even
  the background predictions; `--mode auto` brings the alternation back.
  (`tracker/overnight.py`, `docs/loop-director.md`, `README.md`)

- **A new campus needs a size, money figure or online date before it becomes a
  row.** Rows complete enough to act on (T2) had fallen from 657 on 12-04 to 564,
  while the table grew by 300. 151 of the 366 rows added since 12-03 were bare
  announcements — a company and a town — and 1 of them had reached T2. Now an
  automated read starts a row only when the article quotes, for that campus, its
  megawatts, a dollar figure or when it comes online; an announcement date does not
  count, since nearly every article has one. Articles about campuses already held
  still land on them, and a campus added by hand is not held to it. The article
  turned away is kept as a lead, and read onto the row the day another article
  creates it, so its announcement date is not lost. Migration 0061 adds the lead
  table, so this deploys after the night ends. (`tracker/upsert.py`,
  `tracker/ingest/crawl.py`, `docs/workflows/sync.md`)

- **The search agent looks for investment again, and still never sets it; two empty
  looks read "No investment stated".** Since 11-11 it was not asked at all, so
  nothing could mark investment as searched out: on 12-17, 928 of the 1,116 rows held
  below T2 by an empty field were missing it, and the nightly T2 pass spent 60 of its
  75 picks on rows it could ask nothing about. A figure it finds now sits on its
  citation as evidence and sets nothing. After two looks the console shows the field
  as "not stated", or as "found, unconfirmed" with the figure, when the agent found
  one only it can vouch for. (`tracker/gapfill.py`, `tracker/webui/dataset.py`,
  `docs/workflows/enrich.md`)

- **Updates, Monitor and Rules use the whole screen.** The three pages stopped at
  920px wide, so a large monitor showed a narrow column with most of the window
  empty. They now run to the edge, and their cards flow into two or more columns
  once there is room for cards at least 540px wide; a laptop still gets one column.
  (`tracker/webui/static/app.js`, `views-monitor.js`, `views-rules.js`, `app.css`)

- **The Account page uses the whole screen too.** It stopped at 760px; its two
  cards, the password and the API keys, now sit side by side when there is room.
  (`tracker/webui/static/views-account.js`)

### Added

- **A small model on the host reads both sides of a replaced value before the nightly check
  decides whether it waits.** The check on replaced investments, planned capacities and online
  dates went by counts and dates on the row; it could not read. The judge can: a
  2-billion-parameter model taught on 1,923 of the loop's own changes, each judged by a
  stronger one. It is shown both values, the sentence behind each with the article around it
  and the other statements on file, and its opinion joins the facts. On 448 judged replacements,
  from campuses it had not been taught on, the check now holds 232 and keeps the better value in
  177 of them; the check it replaces held 290 and kept it in 182. It runs on the host's own
  Ollama server, free, in under a second a value, about ten times a night, and before anything
  is written, so the database is not locked meanwhile. Without it (server down, model missing or
  not the one that was taught) the facts decide alone, the night's log says so, and every
  morning's summary has a line starting "THE JUDGE:". Off with `TRACKER_JUDGE=false`. The
  opinion is in `data/runs/swaps.jsonl` (`leaning`, `judge`). (`tracker/judge.py`,
  `tracker/swapcheck.py`, `tracker checks swaps`, `tracker/overnight.py` — `brief`;
  `docs/judge.md`)
- **Teaching the next judge is four commands.** `scripts/judge_data.py` writes judged changes as
  the text the judge reads, from the nightly snapshot after each, so nothing learned later leaks
  in, and lists what there is to judge; `scripts/train_judge.py` teaches it on a graphics card
  and scores it on campuses held out; `scripts/judge_weights.py` carries the weights over a slow
  link (the base once, 1.4 GB, then 90 MB each time) and puts them together. None adds a
  dependency: torch and peft are wanted only where it is taught. (`docs/judge.md`)
- **New pages that look unlikely to give anything are set aside unread, and the night learns
  what that costs.** Nearly half the new pages the night paid a model to read named no
  campus (46% of the 3,522 first read from 12-15 to 12-22), with their text already on disk.
  A word model fitted on what past reads gave now scores that text just before the call, and
  the least promising share is set aside for free. One page in twenty under the cut is read
  anyway, drawn by a hash of its address and logged with that chance. From those reads the
  night estimates the share of useful pages lost and moves the cut one step: down two points
  when the estimate may be over 2%, up one when there is room, never under 5 or over 35. The
  first model opens the log with a back-test of the four weeks before it, so the cut does
  not start blind. Once a week a new model is fitted and used only if it does at least as
  well on nights neither has seen. Never set aside: a page somebody named, read before or
  put back by hand; a government or company filing; news of a campus that is late; what
  `prospect` found; a page naming the campus it is read for, however it prints the name
  ("H&H", "J.P. Morgan", "San José"); and one naming a developer beside a place where it has
  no row, which may be a new campus. The rule reader still sees every page, a story set
  aside is settled for its other copies, and a page a search brings back and sets aside
  again is counted once. With the fifteen nights from 12-08 lived again on a copy of the
  database, it set aside 63 pages a night, a quarter of the empty reads, and lost 6 of 621
  useful ones, for ¥0.39 a night at those nights' prices. On the news watch's finds of 10-19
  to 11-11, the nearest thing to what the repaired Google links will bring, a cut of 22 sets
  aside 15% and loses 1.1% of the useful ones. `tracker queue score` shows the cut, its cost
  and what it set aside; `--undo` queues all of it again; `TRACKER_PAGE_SCORE=false` turns
  it off; without numpy or a model every page is read as before. Measured and left out:
  reasoning on the pages that score high, which found no more there (1.61 statements a page
  against 1.55) at two to three times the price. (`tracker/ingest/pagescore.py`,
  `tracker/ingest/crawl.py`, `tracker/ingest/enrich.py`, `tracker/ingest/discover.py`,
  `tracker/cli/queue.py`, `tracker/overnight.py`, `docs/page-score.md`)
- **A console page that cannot be shown is noticed the same day.** From 2026-12-18 to 12-23
  the Projects page failed for every reader and nothing said so: the console's background
  rebuild met the error after every change to the data and wrote it to a log nobody reads.
  What cannot be built is now kept in `status.db` and said where a person looks: one email
  to the administrators for each fault, however many rebuilds fail; a list on the Admin page
  with the error; a line in the night's report every morning until it is mended; and an
  incident on the public status page when a whole page fails for everybody. A shared page
  counts once it has failed twice running, so a database busy for a moment says nothing. A
  campus shown short is built again at each rebuild everywhere it is shown, and leaves the
  list only when it is whole. A reader's request answered with an error counts too, by what
  was asked for and not by which campus. On the 12-23 copy the rebuild found the fault
  itself 158 seconds after the console started. (`tracker/webui/faults.py`,
  `tracker/webui/warm.py`, `tracker/webui/dataset.py` — `shown_without`,
  `tracker/mailwatch.py`, `tracker/webui/statussite.py`, `tracker/overnight.py` —
  `console_faults`, `docs/console-and-export.md`)
- **The spend ledger says which page or campus each paid call was about.** It said which
  step made a call and what it cost; the cost of one page or one campus could only be
  guessed from the clock, which tied 1,356 of 7,536 readings to a line. A last column now
  holds the page (the first twelve digits of its address's sha1, the name its saved text
  goes by), the campus as `#12`, or a pair as `#12#34`. A page enrich reads for a campus
  carries both, because reading pages is 71% of what enrich spends (¥8.68 of ¥12.18 a
  night). Lines have nine to eleven columns and every reader takes them all.
  (`tracker/llm.py` — `spend_about`, `record_spend`; `tracker/spend.py` — `parse`,
  `Call.about`; `tracker/parallel.py`; `tracker/judged.py`; `docs/ingesting.md`)
- **The morning analyst's segments now reach group A's ranked search passes.** A
  segment could be proposed and stored but nothing read it. The night now hands those in
  force to group A's passes once the ranking table orders them (`enrich --rank table
  --segment exclude:stage=announced`): `exclude` leaves out the rows it names, `boost`
  doubles their score in the table's order. The same goes for the library note, which
  had reached group A from the first night; both now wait out the first week after the
  draw, which runs both groups alike to measure how far they drift apart by chance.
  Group B never carries either, and none of it applies until a person turns on weekly
  review. (`tracker/night/powers.py`, `tracker/cli/enrich.py`, `tracker/night/ranking.py`,
  `tracker/night/steps.py`, `tracker/overnight.py`, `docs/morning-analyst.md`,
  `docs/workflows/enrich.md`)

- **A proposed rule now shows what it would fix, lose and empty before it is
  adopted.** On
  2026-11-11 a check that fixed 7 of the 13 wrong investment figures on the answer
  key would also have emptied 86 of 628 stored investment figures, about half of them
  right, and only a hand count showed it. `tracker answers try` now builds a rule from
  a registry of fifteen checks: one named check, its settings (`--param key=value`),
  the fields it guards, and what it does to a value it names (`--action`): empty it,
  hold it for a person's ruling, or only flag it. `--rule` takes the same thing as
  JSON. Every run reports what the rule fixes, loses and leaves wrong on the answer
  key; how many stored values across the database it touches, empties or moves to
  another statement; and an estimate, with its interval, of how many of those are
  right. Besides the five checks it already knew, which count exactly as before, it
  can test a sentence for a price paid, a loan, somebody else's estimate or a word of
  wider scope; a directory as a value's only source; investment outside the audit's
  dollars-per-megawatt band; capacity read in kilowatts; the same figure stored on
  another campus of the company; a figure already ruled a misreading; and a
  first-announced date after a milestone already on the row. `--list` alone prints
  the checks with their settings, `--json` answers scripts, and the morning analyst
  planned in the director rebuild can call the same thing in-process. Reads only.
  (`tracker/check_registry.py`, `tracker/cli/answers.py`, `docs/data-quality.md`)

- **Bounds for what the morning analyst may change on its own word.** Three small
  changes: leave out or move up rows of one kind in group A's search order, size an
  upkeep step between its nightly minimum and one and a half times its default, and
  attach a note for the search agents chosen by number from a library a person keeps
  (never new text, which could carry web text into the agents' prompts). None of it
  applies unless a person has said they review weekly: of about 495 values drawn for a
  person to judge since 11-17, 5 were judged, and a change nobody looks at is one
  nobody can catch. Each change expires after three nights unless confirmed,
  submitting it again does not extend it, and code reverts it when group A falls
  behind group B since the change was made, or when an answer is lost on a row a step
  it shapes read. (`tracker/night/powers.py`)

- **A sandbox for read-only `tracker` commands, for the morning analyst.** A model
  that may run commands needs more than a read-only flag: on 12-19 the design review
  found that SQLite's `VACUUM INTO` writes a file even from a read-only connection,
  that the page fetcher's connections bypass Python's network checks, and that the
  API keys load from `.env` whatever the environment says. Each command now runs on
  a copy of the database, in a child process behind a guard that refuses the
  network, new processes, writes outside its own temporary directory, any database
  but its copy, and the fetch libraries; and only from a fixed list of commands read
  one by one, with the flags that make a command write refused by name. Output comes
  back clipped, as data. (`tracker/night/sandbox.py`)

- **A model reads each finished night and writes a note. It changes nothing.** No
  model chooses the night's steps any more, so after the morning report a model reads
  what the night did instead: each step's cost and result, the accuracy check against
  the snapshot the night began with, the audit's open findings, the latest spot checks
  a person judged, and its own last three notes. It may look up a row, a value's
  history night by night with the sentence behind each statement, and why the answer
  key says a value is wrong. It writes a note of five to ten sentences, flags exactly
  five values for a person to check, each with its reason and the records behind it,
  and may propose rules; nothing it says is applied. It reads the database read-only,
  makes at most eight model calls and ten lookups, and spends at most ¥1 a night,
  written to its own ledger so the night's ceiling cannot stop it while the month still
  counts it. On 12-18 the director's replies spent their whole 20,000-token limit
  reasoning and came back empty, so a reply may now use the provider's 65,536, and one
  cut off or empty is asked once more with reasoning off before the review ends with
  what it has. Its flags are scored against the answer key and against rulings made
  later, reported as agreement, since neither is a person's verdict. `tracker analyst
  backtest` puts three past incidents to it for a person to judge before it is trusted;
  `tracker analyst show` prints a review; `--no-review` turns it off.
  (`tracker/night/analyst.py`, `tracker/night/analyst.txt`, `tracker/cli/analyst.py`,
  `tracker/overnight.py`, `docs/morning-analyst.md`)

- **A search pass can take its rows in the order of what rows like them have yielded.**
  The nightly passes chose rows by a fixed rule — the largest campuses first, or the
  rows fewest fields short of T2 — that never asked whether a search there was likely
  to find anything. A ranking table, built from the outcome log, now estimates for
  each missing field the chance that a search adds a cited value that holds, by pass,
  stage, field, looks so far, whether an article came out since, and the kind of
  company; a thin cell borrows from its parents with the weight of five trials. A find
  the survival check ruled out counts as a failure, one nobody re-read at its field's
  measured hold rate, and investment scores nothing. `enrich --rank table` (with
  `--group` and `--pipeline` or `--t2`) takes the group's rows by values expected per
  yuan, with a tenth of the picks drawn at random so the table keeps learning about
  rows it does not favour, and a table that cannot be read leaves the pass its own
  order rather than stopping it; `tracker director ranking` prints the table and, with
  `--row ID`, why a row scores what it does. (`tracker/night/ranking.py`,
  `tracker/cli/enrich.py`, `tracker/cli/director.py`, `docs/workflows/enrich.md`)

- **Each night re-reads a sample of the night before's finds, to learn which held.**
  Nothing re-read a value the search passes found unless a check flagged it, so every
  find counted as right for good. In round 1, right after the suspects, the logic
  agent now re-reads 20 of the previous night's finds, drawn at random and half per
  test group, and files whether each held or was ruled out in `survival.jsonl`; a find
  already emptied or changed since is filed as ruled out without asking. About ¥0.7 a
  night; it runs ahead of the night's searches, so they cannot spend its money, and a
  directed night gets it as a floor. It is the loop judging itself
  — the same kind of model re-reading what one found — so the verdicts only rank rows
  for the searches; they never promote a model, a prompt or a rule. `logic resolve
  --survival N` runs it, `--values ID:FIELD,…` re-reads named values the same way, and
  `--survival 0` on `overnight.sh` turns it off. (`tracker/night/outcomes.py`,
  `tracker/cli/logic.py`, `tracker/night/steps.py`, `docs/workflows/logic.md`)

- **Each nightly search records which rows it found values on.** The step record says
  what a whole search pass cost and found, not which rows the finds came from, so
  nothing could say which kinds of row reward a search. `tracker enrich` now writes one
  line per row it worked on to `fill-outcomes.jsonl`, beside the step record, whenever
  it chose its rows the way the nightly passes do (`--pipeline`, `--t2`) or was given
  them by id: the row's stage, the kind of company that runs it (hyperscaler,
  developer, AI cloud or former miner, other), the fields a reader acts on that it
  lacked, how often each had been looked for in vain, whether an article had come out
  since, and which of those fields held a cited value when the run ended. A log that
  cannot be written never fails the run. (`tracker/night/outcomes.py`,
  `tracker/cli/enrich.py`, `docs/workflows/enrich.md`)

- **`tracker loop` shows its money in dollars as well as yuan.** The night's spend
  and ceiling get a line in dollars under the Money meter, and each round's cost and
  each night's spend carry the dollar figure beside the yuan, so the view can be read
  against the providers' own usage pages, which bill in dollars, without dividing by
  7.1. (`tracker/loopstatus.py`)

- **Model calls can go to OpenKodo instead of OpenCode Go, switched with
  `tracker provider`.** OpenCode Go moved its DeepSeek flash model to a new build on
  2026-12-15 without changing its name, so the night's model can change under it
  unannounced. OpenKodo serves the same model with the build in its name
  (`deepseek-v4.1-flash-1214`) at the same price, and answered twice as fast on a
  real article that evening. `tracker provider openkodo` (or `opencode`) rewrites one
  line of `.env` and refuses a plan with no key; bare `tracker provider` shows which
  is in use and how full it is. The nightly budget reads OpenKodo's own meter and
  plan sizes, plans to 95% of its month because nothing else uses that plan (about
  ¥27 a night), and counts only the calls OpenKodo answered, so the spend on Go
  before the switch is not charged to it. (`tracker/cli/provider.py`,
  `Settings.plan_provider`, `tracker.spend.read_plan_usage`, `parse_kodo_usage`)

- **Admins can switch sign-up approval from the admin page.** A switch at the top
  of Accounts does what `tracker users approval on|off` does, so changing it no
  longer needs a terminal on the host. Switching off with people waiting asks
  first, because they get in, and are emailed, at the same moment.

- **The console fits a phone.** On a project page the row of section buttons
  could not shrink, and the page's grid let it set the page width: a project page
  was 453px wide on a 375px phone, so every section scrolled sideways. Every page
  and section is now held to the screen's width. The sticky header drops from
  three rows to two (logo and buttons share a row; the version and the Help label
  give way to a "?"). The view tabs scroll to the current page and fade at the edge
  that has more, where the Map tab used to sit off-screen with no hint. The summary
  tiles go two across, aligned, instead of four stacked.

- **Sign-ups can skip the administrator's approval.** `tracker users approval off`
  lets a new account in as soon as it confirms its email: the click that confirms
  the address signs that browser in, and every admin gets a "new account" email in
  place of "new sign-up waiting". The email confirmation stays, since the morning
  email goes to that address, and new accounts still start without the AI panels and
  API access. `tracker users approval` shows the setting and `on` restores the wait.
  The setting is stored in the database (migration 0059) rather than `.env`, because
  the console reads `.env` only at start-up and reads the database on every request,
  so the change applies at once. Switching off lets in, and emails, anyone already
  confirmed and waiting. Switching back on locks out nobody who joined in between.
  The sign-up pages no longer count "of 3" steps, since there may be two.

### Changed

- **The Rules page opens with 30 rules and reads the next 30 as you scroll.** It
  drew every rule at once — 2,042 cards and a 1.9 MB download on production — so
  it was slow to open and slow to scroll. Thirty is about 26 KB. The counts and
  the state filter still cover every rule; the Market list below gets the same
  30 at a time, behind a button. `/api/rules` now answers a page at a time
  (`?section=rules|market&offset=`, `totals` for each list's length).
- **The pass that merges copies of a rule no longer merges different rules.**
  Run over every place for the first time, it proposed 276 merges, and about 85
  were wrong: a town's moratorium with the ban it adopted after, different bills
  on one topic, one governor-elect's four different pledges as one, a tax break
  with the proposal to end it. The model now reasons and says why it groups
  lines. Code refuses three kinds of merge whatever the model says: titles naming
  different bill or order numbers, a pause with a lasting rule, and a rule that
  restricts with one that eases. `tracker conditions fold --dry-run` prints each
  group's reason and each pair the checks kept apart.

- **The console has a new frame, and reads as an instrument rather than a magazine.**
  The top bar of seven tabs, counts and account controls needed 1,535px and wrapped
  below that; the pages are now a sidebar (an icon rail from 768 to 1,023px, and on a
  phone a bottom bar of four pages and More). Every page opens with its name and the
  question it answers, from one shared header (`static/ui.js`) where four copies
  printed a "FIG. 03" overline over a 30px serif headline. Cards are ruled rather than
  shadowed, on a page one step darker; headline figures sit in one ruled strip in the
  mono face; nothing fades or slides in. The Projects table's column breakpoints
  measure the table's box rather than the window, since the sidebar takes 220px of
  it. Direction from a design review; the components stay Meridian's vendored
  bundle, because `meridian add` emits TSX for a React 19 + Tailwind build this
  console deliberately does not have.

- **The front page is redesigned in the console's style.** It now shows the one
  thing the product claims: a specimen of the console — an invented campus's
  figures, one of them traced by a honey leader to the sentence it came from —
  under the headline "Every megawatt, traced to the sentence that reported it."
  Below it, three small drawings for the distinctions the console keeps (planned is
  not running, announced is not paid, reported is not sourced), a ruled grid of the
  seven pages plus the docs, and a closing call to sign up. The site-plan drawing
  and the numbered contents list are gone; the serif is kept for the wordmark only.
  Every figure in the drawing is labelled as invented. The sign-in and sign-up
  cards lose their shadow and serif heading to match. Direction from a design
  review.

- **Morning email subjects fit an inbox list.** A subject read "2 updates — xAI:
  community opposition — obstacle (+1 more needing attention)", and an inbox showed
  "2 updates — xAI: community …" — the count and the company, and nothing of what
  happened. Subjects now lead with the news and stay under 60 characters:
  "Obstacle: xAI — community opposition (+1)", "No news today — 3 projects still
  blocked", "Texas: pause on new data center permits — lifted". The count was
  already in the preview line under the subject.

- **The reader docs take the console's new frame.** Their contents are a
  full-height sidebar with the wordmark at its head and "Open the console" at its
  foot; search, language and theme sit in a slim bar above the page; page titles and
  headings are in the UI face rather than the serif; the page sits one step darker
  than the sidebar, as the console's does; the current page is marked with the same
  honey bar. On a phone the sidebar is still a drawer behind the menu button.

- **Every page downloads about 830 KB less.** All of Lucide (546 KB, 1,864 icons) was
  loaded for the 88 the console names; `vendor/lucide-icons.js` is that subset, made
  by `scripts/subset_icons.py` — run it after naming a new icon, which otherwise
  draws as nothing. d3 and topojson (287 KB) now load when the Map opens, the only
  page that draws with them.

- **One law is one rule again, not two with different labels.** About 150 rules
  for a place were a second copy of another, so a project in Asheville showed the
  same moratorium twice, and one in Cromwell, Connecticut showed its moratorium
  once as "proposed" and once as "in force". The cause was the label for what a
  rule bears on: one article calls a county moratorium a permit problem and the
  next calls it local opposition, and copies under different labels were never
  compared. The nightly
  pass that merges readings of one rule now compares every rule for a place,
  whatever its label. The reader is also shown the rules most likely to match: the
  towns the article names first, then the state's own rules, then at most 10
  national ones, where before 170 national rules crowded the 40 places. States
  written "Wis." or "Menasha, WI" now count as named. A town written "City of
  Northville" is now Northville, so its rules also reach projects filed under
  Northville. `tracker conditions fold --dry-run` lists the merges it would make
  and writes nothing. The rules already stored are cleaned up by running
  `tracker conditions fold` once on the host.

- **The capex JSON's accelerator figure is now named for the megawatts it
  converts.** `positions[].h200_equivalent` restated `mw_planned`, while the
  project column of the same name prefers built capacity per row — a per-site
  judgement that does not survive being summed. A buyer with one campus half
  running and one not started was credited the running half of one and the whole
  of the other, and a reader adding up the Compute column of those two rows got a
  different answer; 125 of 437 rows hold both figures. The key is now
  `h200_equivalent_planned`, with `h200_equivalent_built` beside it. Nothing in
  the repo read the old key, and the capex payload carries no schema tag.

- **The extraction prompt now offers `denied` as a phase.** `vocab.PHASES` has
  had it since the start and `normalize` maps "rejected", "vetoed" and "voted
  down" onto it, but the prompt's enum did not, so a model reading "supervisors
  rejected the plans" answered `cancelled` or `paused` and the gate dropped the
  phase as off-target — the denial was lost rather than stored, and
  `backfill regate_phases` could not repair what was never recorded.

- **The night no longer retrains the suspicion score's transformer.** Since
  2026-11-02 every nightly retrain scored worse on the answer key than the model
  trained on 1 November (0.71 to 0.75 against 0.77) and was thrown away, because the
  labels it learns from are frozen and do not grow. Agents keep consulting the 1
  November model on single rows; the logistic regression that ranks the night's
  re-reads is still refitted each night. `tracker suspect train --transformer`
  retrains it by hand once there are new labels.

### Removed

- **The suspicion score and the nightly re-read it chose.** It pointed at the right values: a
  wrong one ranked above a right one 81% of the time. The look it bought did not pay. From
  11-12 to 12-22 it re-read 1,340 values for ¥60, 1,775 searches and 472 minutes, and on the
  verified answers put one right and lost two; its wrong rulings then spread to every repeat of
  the figure. Gone are the step, `tracker suspect`, `logic resolve --suspects`, `overnight.sh
  --suspects` (now refused as an unknown option), the agents' `check_suspicion` tool, the
  nightly refit and the transformer. The training export and the answer key's saved labels
  stay. (`tracker/training.py`; `tracker/night/steps.py`; `docs/data-quality.md`)

### Fixed

- **A campus's stage no longer depends on which rebuild ran last.** The rebuild a deploy runs
  raised the stage it found stored, not the one the citations give, so 430 Jones Road and
  Microsoft West Des Moines read *announced* after a recompute and *permitting* after the
  next deploy, in turn. Both now start from the citations. (`tracker/upsert.py` —
  `restate_phase`, `recompute_blocks`)
- **The check on replaced values held too much, and was said to be better than it is.** It went
  live this morning fitted to 261 verdicts, 80 of them on changes it could hold, and looked right
  in 37 holds of 51. On 364 more, judged since, it would have been right in 141 of 239: hardly
  better than holding everything. Fitted again on 613 verdicts, each read from the night's own
  snapshot instead of today's database, the facts alone are right in 166 holds of 234. Holding
  now takes a little more than even odds, because what fell in between came out level.
  (`scripts/fit_swapcheck.py`, `tracker/seed/swapcheck.json`)
- **A test run on the host can no longer touch the night's own copy of the code** or the judge's
  weights: both folders joined the ones its sandbox denies. (`scripts/remote_suite.sh`)
- **One campus the console cannot work out no longer takes the Projects page with it.**
  Eight of 1,885 held a date where a note expected money, one of them among the first
  thirty, and a page of the table was built whole or not at all. Each part of a row is now
  built on its own: a part that fails is left out of that row, a **!** beside its number
  says what is missing, and the log names the campus. A campus whose evidence cannot be read
  at all is shown from its own columns with every value unconfirmed.
  (`tracker/webui/dataset.py` — `project_payload`, `index_rows`; `tracker/webui/faults.py` —
  `part`)
- **An email sent while the nightly loop is writing keeps its record.** What was sent is
  written down after it goes, so that it is not sent again, and the wait for a busy database
  began one step after the insert that asks for the lock: a record that met a re-derive was
  lost after five seconds. It never showed in the morning, when nothing else writes. The new
  page alert goes at any hour, and with the database held it went four times for one fault.
  The record now waits up to about three minutes, for every email. (`tracker/notify.py` —
  `_record`)
- **Sources says correctly how much rests on one publisher.** It took the eight largest
  publishers for the whole, so it said 41% of the values rest on one publisher where 13% do,
  and "nothing here rests on it yet" beside 1,505 that do decide values. It also counted
  citations as articles, 25,931 where there are 20,448, and an opened article never showed
  the sentences behind its fields. (`tracker/webui/server.py`, `tracker/webui/dataset.py`,
  `tracker/webui/static/app.js`)
- **Campus numbers are back in the Projects table.** The column was too narrow for the watch
  star beside them, so everyone signed in saw "…". (`tracker/webui/static/app.js`)
- **`tracker answers --against` reads a snapshot from before the newest migration.** It
  opened a snapshot as the live database is opened, so each new migration made it refuse
  every one taken earlier. (`tracker/answer_key.py` — `snapshot_rows`)
- **A gateway's refusals are tried again.** On 12-19 the provider's gateway answered 404
  "model_not_found" for up to twelve minutes about a model it had served a minute before.
  That counted as the request's own fault, and 166 calls failed on the spot: 85 pages, nine
  disputes and 72 of 75 agent rows. On 12-16 fourteen calls met its codes 521 and 524. Codes
  520-530 and a 404 that says the model is missing are now retried like any other trouble of
  the provider's, and count toward the outage breaker. Any other 404 still fails at once.
  (`tracker/llm.py` — `providers_trouble`; `tracker/overview.py`)
- **Pages an earlier night lost to a failed model are read after all.** The nightly read
  looks at what nobody has tried, and such a page had been tried: 140 of the 156 pages lost
  on 12-01 had still been read by nobody three weeks later, and 38 from 11-02. They now go
  back in the queue the next night, right after the news and before the backlog: the latest
  night's first, at most a quarter of the night's places (for a `tracker sync` run by hand,
  a quarter of its `--limit`), three tries each in all. On the 12-23 copy 214 come back; 17
  turn out to be stories read through another copy since and one is on a publisher that
  refuses every read, so 196 are read. (`tracker/ingest/discover.py` — `requeue_lost`,
  `LOST_SHARE`, `prepare_queue`, `pending`; `tracker/ingest/crawl.py` — `record_url`;
  `tracker/cli/sync.py`; `docs/workflows/sync.md`)
- **An investment figure the search agent found was thrown away and paid for again the next
  night.** Since 12-18 the agent may look for investment but not set it: what it finds is
  meant to stay on its citation as evidence, and two looks close the question. In the pass
  the night runs, an answer holding only such a figure counted as unusable, so the citation
  and the look were rolled back together and the campus came back at full price: 72 of the
  618 runs that answered from 12-18 to 12-22, on 31 campuses, one $11 million figure eight
  times over, and 14 campuses below T2 for nothing else. Such a run now keeps its evidence
  and counts as a look, whatever else it did. A field whose fact failed the quote check is
  asked about again and costs that evidence nothing. A failed call leaves no trace. When the
  night's cap refused a run's searches and it stored nothing, only the figure it found is
  recorded; a run that did store something still counts its other fields as looked for. The
  nightly report says "found only a figure it may not set", with the figure, its page and
  what became of it, instead of "unusable". (`tracker/gapfill.py`, `tracker/cli/enrich.py`,
  `docs/workflows/enrich.md`)
- **A figure only the search agent vouches for can no longer become a campus's investment
  through somebody else's citation.** The rule against it looked at who wrote the citation,
  but 34 of the 85 figures found in those five nights were in an article the campus already
  cites, where the figure is added to the article reader's citation. There it could set the
  field, even over the reader's own refusal of it as a purchase price, and a merge of two
  rows could do the same. The figure now carries the rule itself: it is 待确认, `agent_only`,
  on whichever citation it lands, and stays the agent's alone when a refusal or a ruling on
  it is taken back. It counts once a step that may set the field quotes it, the article
  reader or a verified answer, also where the find had been ruled out and the ruling is
  lifted. A campus's list of claims no longer marks the agent's figure as the one kept (20
  campuses on 12-23), and adding a fact to a citation no longer undoes an operator's ruling
  on its tranches. `agent_only` can now appear in a statement's `axes` in the API; the
  reference explains it in both languages. No campus's investment changes on the 12-23 copy
  of the database. (`tracker/upsert.py`, `tracker/vocab.py`, `tracker/facts.py`,
  `tracker/backfill.py`, `tracker/losses.py`, `docs/workflows/duplicates.md`,
  `docs/data-quality.md`, `docs/design-decisions.md`)
- **What the search agent found stays on file until something answers it.** A campus's own
  pages are read again before the agent's second look, the page with the find among them,
  and that reading replaced the citation and the find with it. 8 of the 25 campuses asked
  again after a find came back empty, and would have read "no source published one". The
  find is now carried over, as a ruling is. The sentence it brings for a figure the article
  reader had noted without one is kept instead of dropped. A find whose own sentence is a
  purchase price or a loan is filed as that, at once or on the night a later rule recognises
  it, and is not offered as the campus's cost. Neither is a figure the campus has already
  ruled out or refused on any citation: 4 of the 13 campuses those five nights would have
  marked "found, unconfirmed" showed one. When two rows merge, a ruling on the figure wins
  over the find and keeps its date. A find that cannot be kept, because the citation holds
  another figure that was ruled out, is reported as "not kept". (`tracker/upsert.py`,
  `tracker/gapfill.py`, `tracker/backfill.py`, `tracker/webui/dataset.py`,
  `docs/workflows/enrich.md`, `docs/workflows/sync.md`)
- **"No source published one" is said only when none did.** On 12-23 the console said it of
  1,037 empty fields, and on 177 of them a citation did give a value that had been ruled
  out, refused or had no sentence behind it: 34 citations on DOE's Paducah campus give an
  investment. The cell now says which of the two it is, and `tracker clean` tells "nothing
  published", "published and set aside" and "found, not confirmed" apart.
  (`tracker/webui/dataset.py`, `tracker/clean.py`, the reader page `empty-fields` in both
  languages)
- **A campus's page explains a kept claim only against claims that were weighed.** On the
  12-23 copy it explained a choice over the search agent's figure on 5 campuses (beside DC
  Blox Conyers's $800 million, "kept the newer reading (2026-09-15 over 2026-10-05)"), and
  on 147 fields it said which of two ruled-out claims had won, with neither kept. Claims
  that were left out are now counted, each with its reason: ruled out, refused as not this
  campus's figure, refused as the date the whole campus is finished, without a usable quote,
  or found only by the search agent. In the JSON, `set_aside` replaces `unquoted_rivals`.
  (`tracker/export.py`, `tracker/webui/static/app.js`)
- **Fourteen campuses are no longer placed on a town of the same name in another county.** The
  Census files the tracker looks towns up in list no townships, so "Augusta Township" was found
  under the village of Augusta, 140 km west of it. Of the 27 rows placed by a township's name 14
  were on the wrong town, up to 180 km away on the map, and two of those had taken its county
  as well: Microsoft's Gaines Township campus was filed in Genesee County, while its articles
  say Kent. A township now takes the point of its namesake only in the county the row is known
  to be in. The nightly lookup also gives a point to the eight rows that never got one, because
  each night it landed on another row of the same operator in the same town.
  (`tracker/ingest/geo.py` — `is_namesake`, `_retire_namesakes`, `run`)
- **Most of the news the tracker found each night was never read, and no report said
  so.** Since 2026-11-18 Serper's news search has returned most results not as the
  article's address but as a Google redirect link (`google.com/goto?url=...`, some
  `google.com/url?...`), which Google's robots.txt forbids us to open. That was 70-86% of
  what the news watch queued each night (1,409 of 1,673 on 12-22), and 6,246 headlines
  were never seen in any other form. For a month the links were at least set aside at no
  cost, because google.com had refused every read. On 12-18 a research search read one
  page there, a list of flight prices, which took google.com off the list of refusing
  publishers, and from 12-19 the links took about 1,100 of each night's 1,350 reading
  places. The same fault had been mended once, by hand, on 11-01.
  `tracker ingest queue` now first asks Serper's own resolver, which is free, what page
  each link of the last three days leads to, so that the publisher rules, the second-copy
  rule, the headline screen and the reading order judge the real page. Probed by hand on
  12-23 with 250 links from the production queue, the resolver turned every one in nine
  seconds, and 124 of the 240 pages behind them were new; the step itself has so far run
  only on copies of the database, with a stand-in resolver. One link of each headline is
  asked about, 25 to a call: 39 calls for the 967 headlines of 12-22. When its page cannot
  be read the headline's next link has its turn, the same night if the queue already knows
  that page is lost and the night after if the read finds out, because a paywall on the
  first site is no reason to lose the story: while links were real, 49 headlines in 17
  nights were read only from a second site. A link that cannot be turned into its page
  never takes a reading place, whatever else is read on google.com, and is asked about
  again on the next two nights. Research passes no longer retry such links, which took
  62-95 of their reading places a night, and `tracker sync` no longer lists them with the
  pages it advises retrying. The command prints how many links it met and what became of
  them. The morning report says NEWS LINKS NOT OPENED when a fifth or more of the night's
  finds are still on google.com or news.google.com with nothing known of what is behind
  them, whatever the links look like, so that a third kind would raise it too.
  `scripts/resolve_goto_links.py`, for older links, sent 40 a call to a resolver that
  answers 25, losing 15 of each without a word, and knew one of the two kinds of link; it
  now uses the same code, with `--days` to take a backlog in parts. Nothing runs it but a
  person. On 12-23 the backlog was 20,589 links under 10,909 headlines, the last three
  days' included.
  (`tracker/ingest/links.py`; `tracker/ingest/discover.py` — `unreadable_test`,
  `discard_unreadable`, `refusing_publishers`, `probe_refusing`, `drop_same_story`,
  `_worth_retrying`; `tracker/ingest/desk.py` — `UNOPENED_SHARE`, `_shut`;
  `tracker/cli/ingest.py` — `ingest_queue`, `_print_links`; `tracker/cli/sync.py` —
  `sync`; `scripts/resolve_goto_links.py`; `docs/ingesting.md`, `docs/workflows/sync.md`)
- **DCD and DCF headlines behind Google's links are found again.** The search for these two
  closed papers' headlines keeps a result only when its address is the paper's own, and a
  redirect link names nobody, so since 2026-11-18 every one was dropped without a word;
  DCD's headlines fell from about 60 a week to about 40. The links are now turned into
  pages first, by the same resolver and within the same limits. `tracker discover` says how
  many could not be; the next night's search, which reaches back a week, finds those again.
  (`tracker/ingest/discover.py` — `search_news`, `_poll_news`; `docs/workflows/sync.md`)
- **Reasoning nobody asked for is switched off both ways, and counted when it comes
  back all the same.** The news read, the re-read, the recheck and the headline screen ask
  the model not to reason. On most nights since the move to OpenKodo (12-16) it reasoned
  through them anyway, billed as reply: about ¥4 and 26 minutes a night, seen only when
  the replies' lengths were compared a week later. The provider answers from more than
  one set of servers and some ignored DeepSeek's switch (`thinking: disabled`); tried on
  12-23 at 22:15 it was honoured again. A request without reasoning now also says it the
  way both plans document (`reasoning_effort: none`), and a reply that reasoned all the
  same is marked in the spend ledger, warned of once in the log, and totalled in the
  morning report. (`tracker/llm.py` — `reasoning_off`, `reasoned`, `_switch`;
  `tracker/spend.py` — `Call.switch`, `report`)
- **The console's Projects table loads again.** Since v8.0.1 (live 2026-12-18 15:03) a
  field searched for twice shows "not stated", or the figure the search agent found and
  may not set. That second answer was given for every field, not only investment, and
  wrote the find as money: a found date is text, so one such row stopped the whole table
  (`TypeError`, on every rebuild; 8 of 1,885 rows on 12-23, the first on the opening
  page), and a found capacity read "$0M". Only investment is withheld from the agent, so
  only investment can have a find nobody set; every other field now reads "not stated".
  (`tracker/webui/dataset.py` — `_not_stated`)
- **The morning analyst can now see what each step of a night cost.** Its look-up
  commands run on a copy of the database in a folder of their own, and the two that
  report step costs (`director steps`, `director prices`) read the night's records from
  beside the database, so in that folder they found none: on the host they answered
  "no steps recorded yet" and pointed at a command that writes. The sandbox now copies
  the step records in with the database. Found running each allowed command on the host
  after the v8.2.6 deploy; the others answered as they do outside.
- **A model reply cut off part-way is now counted against the night's money.** The
  provider bills a reply it had begun, and the retry is billed again, but a streamed
  reply that broke off (a dropped connection, a silent stream, the reply's deadline)
  never reached the spend ledger, so the night's ceiling undercounted and the night
  spent past it. What had arrived is now entered as an estimate, rounded up; a stream
  that sent nothing is left out. (`tracker/llm.py` — `assemble_stream`,
  `DeepSeekExtractor._owe`)

- **The console answers in milliseconds where it took seconds.** Measured on a
  copy of production (1,647 campuses), before → after:
  - *Updates* 2.8s → about 1s for a reader following 350 campuses. The news digest
    loaded every campus with its events and risks (~70,000 objects) and all 20,000
    sources; it now loads the campuses the reader follows and the link and date of
    the sources they cite.
  - *The watchlist*, asked by every page, 0.7s even when empty → 0.005s empty, 0.025s
    with twelve entries. An empty list loaded every campus to match nothing, and
    every match made one extra query per campus (1,647). The campus index it
    matches against is now built once per database version and shared.
  - *A page of the Projects table* 1.1s → 0.35s the first time, 0.015s after. One
    query chose the wrong index and scanned 145,000 statements to read 30 campuses'
    (380ms → 1ms; migration 0060 adds the index it needed, which also makes the
    one-campus reads the nightly checks make each night). Built rows are kept until
    the data changes.
  - *Rules* sent 6.9 MB, 4.5 MB of it the quoted sentences behind every rule, shown
    only when one rule's articles are opened; it now sends 1.9 MB and fetches a
    rule's articles when they are opened.
  - *The first reader after any change* used to rebuild the shared pages — Capex
    3.8s, the Sources publisher survey 2.3s, the citations list and Rules about 1s.
    A background thread now rebuilds them once the data has been still for a
    minute (`webui/warm.py`), so nobody waits for it. While the nightly loop is
    committing it does nothing, since each commit would throw the work away.

- **The front page no longer promises an administrator's review.** It said
  "Accounts are approved by an administrator", which stopped being true on a
  console with approval off. It now says only what holds either way: you confirm
  your email before you first sign in.

- **An unquoted claim can no longer corroborate or contradict another source.**
  `confidence.find_agreements` and `find_conflicts` read every claim a citation
  made, while `source.fields` lists only what the evidence gate confirmed. So a
  second URL whose every claim was 待确认 took a row from confidence 2 to 3 as
  "independent agreement on mw_planned", and an unquoted *disagreement* dropped 2
  to 1 and into `tracker review`. Both now read a claim only when that field is
  listed in `fields` — which is exactly the question "did a sentence somebody
  published state this".

  **Net, this raises more scores than it lowers.** Measured on the 2026-12-05
  production copy, the deploy's recompute moves 268 of 1,581 campuses: 198 up and
  70 down. 113 rise because their only "conflict" was a guess disagreeing with a
  quote; 49 because guesses had been blocking agreement between real quotes; 36
  for both reasons; 70 fall because their only agreement was a guess. 73 rows
  leave `tracker review` and 26 join it. 35 rows end at 3 while still carrying an
  unresolved conflict on another field. That comes from the existing scoring, which
  adds a point for agreement on one field and takes one for conflict on another,
  and this change makes it more common.

- **The agent gap-fill pass now requires the sentence to state the value.** It
  checked only that the quote was published (`agent.verbatim`), not that it
  asserted the figure, so an agent could cite a real sentence from a real article
  and attach a number the sentence never mentions. The value then entered `claims`
  with no 待确认 marker, so `upsert.derive_fields` counted it as quote-backed: it
  raised the row's confidence, counted toward "9 of 12", and took the field off the
  worklist, so the right figure had to be found again at full price or never was.
  `gapfill.apply_facts` runs `crawl._stated_in` on the accepted sentence now, and
  `phase` goes through `normalize.norm_phase` as every other path does — "Cancelled"
  used to arrive as a string outside `vocab.PHASES`, which `_resolve_ladder`
  ignores by exact membership, so a terminal stop was dropped in silence.

- **The capex footer no longer counts a date-precision figure on an empty database.**
  `capex.date_precision` became one SQL aggregate, and `sum` over no rows is NULL
  rather than 0 — so a database with no dated-and-planned campus, which is every
  test fixture and a fresh install, divided `None` by 1 inside the console's capex
  payload and took the whole page down. The Python loop it replaced could not fail
  that way, and no test had an empty database to notice.

- **A company is no longer confirmed by a word that merely contains it.**
  `_stated_in`'s string branch was a bare substring test, so `company="Meta"` was
  confirmed by "the metaverse campus in Abilene" and by "a metal plant in Texas".
  `company` is `FILL_ONLY`, so nothing downstream ever corrects a wrong one, and it
  decides the row's `dedup_key`. Both that check and the party gate's in-article
  test now match on word boundaries.

- **A cached re-read no longer stamps its citation in the host's local time.**
  `fromtimestamp` without a timezone was the only naive-local conversion in the
  repo; every other timestamp is UTC. On a host east of UTC a cached re-read stamped
  a citation in the future, and `upsert` only ever moves `fetched_at` forward, so
  that stamp was adopted and then won every merge tiebreak while the source never
  looked stale.

- **A tranche's megawatts count as exposure even when it names the campus's own
  buyer.** `capex.rollup` credited `mw_at_risk` only to a tranche whose buyer
  differed from the campus's, so a 1,000 MW single-tenant campus with an open
  obstacle reported "1 project at risk, 0 MW".

- **A parked duplicate pair no longer welds two campuses together through a
  third.** `duplicate_groups` unions transitively, so parking (A,B) still let
  (A,C) and (B,C) put A and B in one group and hold B's megawatts out of the buyer
  totals. A group containing a parked pair now holds nothing out and says so.

- **The year grid discloses a year it dropped.** `capex.year_columns` keeps a
  continuous grid but stops at the last year carrying capacity, so a pipeline
  reaching further out was truncated with nothing said. `year_columns_dropped`
  names what was left off, in the JSON payload and under the table.

- **A substation, an interconnection and a battery are not a power plant.**
  `blocks._GENERATION_WORDS` matched `substation`, `interconnection`, `grid`,
  `transmission` and bare `storage` as generation, so a campus's own substation and
  a cold-storage expansion were classified as a plant and pulled out of the
  campus's delivering figure. Three kinds now, each with its own residual reason;
  `is_generation` keeps its exclusion behaviour for all three.

- **An accelerator count a source stated is no longer reported as drift every
  night.** `h200_disagrees_with_capacity` compares the stored count with the one
  the capacity implies, and `upsert.apply_h200_equivalent` lets a cited count beat
  the derivation on purpose — so on such a row the two are *supposed* to differ and
  the remedy the finding offered was one the recompute itself refuses. The check
  now reads provenance from the citations, as the console and `tracker projects`
  do; the console used to label every count "derived from megawatts, not cited",
  and did it by recomputing the conversion in JavaScript, where `Math.round` takes
  a half up and Python's takes it to even — a 16.25 MW campus read as a source's
  own figure. The CSV export also carried no accelerator column at all: `to_row`
  built it and `render_csv` writes only what `CSV_COLUMNS` names.

- **The `$/MW` message no longer contradicts its own threshold.** The audit
  finding for a stored pair outside the band said "real builds run $2M-$30M per
  MW" while the band it tests is $300k-$60M. It now states the band it uses. The
  two ceilings stay different on purpose: `crawl.MAX_USD_PER_MW` ($50M) demotes a
  figure at write time, the audit ($60M) checks a stored pair, and they answer
  different questions.

- **The capex coverage footer now attributes the way the table it captions does.**
  It counted raw `customer`/`company` columns while the table above it used
  `capex.attribute`, so a campus with a confirmed customer party was missing from
  the footer.

- **A figure ruled a misreading no longer comes back with the next article that
  repeats it.** A ruling held only for the sentence it was made on, so on 2026-11-28
  Amazon's Louisa County campus took "$11 billion" — the figure for two campuses —
  from one more article after twelve citations of it had been ruled out. The nightly
  free step (`tracker logic expire`) now rules such a repeat out too: a planned-MW or
  investment figure, in a citation fetched after the ruling, whose sentence reports no
  change and which no verified answer calls right. Figures ruled out of date are left
  alone, because a campus can return to an earlier plan. On the 2026-11-30 database it
  ruled out 33 repeats on 14 campuses; the answer key went from 193 to 201 right and
  lost none.

- **A campus's planned capacity is no longer filled from a few of its tranches.**
  When no source gives a campus total, the sum of its tranches stood in for one even
  when most tranches had no figure: Google Haskell County became 200 MW on
  2026-11-25 from one of its nine parts, against an answer key that says no total
  is published. The sum now fills the campus only when every part still going states
  a size, and the notes say which parts did not. On the 2026-11-27 copy 16
  campuses lose such a total (Amazon New Albany's 240 MW was one phase of eight
  groups of buildings); the answer key gains one right answer and loses none, and
  `logic check` reports four fewer contradictions.
- **An online date given only as a year no longer reads as earlier than the
  announcement in the same year.** "2025" is stored as 1 January 2025, so a campus
  due online in 2025 and announced in July 2025 was reported as coming online before
  it was announced, and on 2026-11-25 the night's agent cleared Meta Prometheus's
  correct online date to settle it. The check, and the nightly invariant that counts
  the same thing, now require the whole year (or quarter, or month) the online date
  names to end before the announcement.
- **A purchase price no longer counts as a campus's investment however the sentence
  words it.** The rule that keeps a price paid for land, buildings or a company out of
  a campus's investment knew only the past tense ("acquired … for $X"). On
  2026-11-24, 11 campuses' stored investment was still a purchase price written
  another way: "has agreed to acquire … for $58.1m", "is buying … for $81.5 million",
  "completed the acquisition of … for $60 million", "set to pay $90 million for",
  "this $670M transaction", "in a deal valued at about $1.5 billion". One more held
  money still to be raised ("plans to raise $3.5 billion"). Every rule about what kind
  of money a sentence states now also reads a figure written in words ("63.5 million
  dollars", "USD 11bn"), which all of them missed before. Measured on a copy of
  production: those 11 values go empty, every one of the 35 newly refused sentences
  was read by hand as a price or a fund-raise, and the answer key stays at 200 right.
  Refusing bonds, "two data centers" or lawsuit wording was measured as well and
  rejected: each time, those described the campus's own figure. The figures stay on
  their campuses as 待确认 evidence. The night's `backfill scope` and `backfill derive`
  apply the rule the first night after it deploys (`crawl.money_kind`,
  `_PURCHASE_MONEY`, `_FOR_PRICE`, `_NO_BUILDING`, `_FINANCING_MONEY`,
  `_dollar_signs`).

### Changed

- **`tracker loop` is redrawn in the style of the host's login banner, and shows the
  night as a line of time.** The old page was one boxed column of sections, and its
  picture of the night was a single bar grouped by kind of phase, which could not say
  when anything ran. Now the left column says the night in words (state, phase or why
  it stopped, who chose the steps) over a meter per allowance, each with "used /
  ceiling" and a percentage. The right column is one strip from the night's start to
  now, coloured by the phase running at each moment, with the clock above it, the
  start of each round below it, and each kind of phase with its time and share. The
  tables follow, each under a title, a note and a rule; the box is gone. On a terminal
  narrower than 119 columns the time line goes under the meters. Colours are Meridian's
  own tokens in 24-bit colour: a terminal reached over ssh announces only 256, which
  is why the page was drawn in hand-picked substitutes, but the terminals it is
  reached from show the real ones, as the login banner already assumes. macOS's own
  Terminal keeps the 256, as does `--palette 256` for any terminal where the guess is
  wrong; a pipe and `NO_COLOR` stay colourless. The bars now move by the half cell
  (`tracker/loopstatus.py`, `tracker/cli/loop.py`, `theme.Look`).
- **A model call on a dead connection gives up after three minutes of silence, not
  ten.** Model replies were sent whole, so nothing arrived until an answer was
  finished and a connection the proxy had dropped looked exactly like a long answer:
  the call waited the full ten minutes, up to three times. That happened 9 to 31
  times a night in the week to 2026-11-22, and because the night asks its questions
  in waves of six, each wait held the five finished answers beside it too — on 11-20
  the conditions step sat 25 minutes on one page and a rows step took 88 minutes.
  Replies now stream: a live one sends something every fraction of a second, so three
  minutes without a byte ends the attempt and it is asked again, while a long answer
  still has the whole ten minutes. The chunks are put back together into the shape a
  whole reply has — reasoning, tool calls and token counts included, checked against
  OpenCode Go — so nothing that reads a reply changed, and the spend ledger records
  the same numbers. A reply that ever came back without its token counts is priced
  on an over-estimate rather than as free, and the rest of that run is sent whole.
  `TRACKER_DEEPSEEK_STREAM=false` puts every call back as it was.
- **The night's model passes no longer wait for the slowest of every six answers.**
  The conditions reader, `logic resolve`, the duplicate judge, `risks confirm`, `audit
  resolve`, the tranche review and enrich's settle and agent steps asked their
  questions in waves: six went out together and the next six were not prepared until
  all six were answered and saved, so five workers sat idle behind whichever answer
  was slowest. On three nights' ledgers waves took 1.5 to 2.3 times as long as the
  same calls taken as workers came free — the conditions step about 45 minutes
  of model time for 20 minutes of work. Now each worker takes the next question the
  moment it is free. Nothing else moves: never two questions about one row at once,
  each question still built after every earlier one on its rows was saved, answers
  still saved one by one in the order they started, the money ceiling asked before
  each question rather than each wave, and one worker is still exactly the serial
  loop. At most three workers' worth of answers wait behind a slow one, which bounds
  what a crash could lose.
- **Web searches reuse their connection.** Each search opened a new connection to
  Serper and did its TLS handshake again — about 0.9 seconds a request against 0.3
  on a kept connection, measured from the host — and the night sends some 900
  searches one after another, so about nine minutes a night went on handshakes. They
  now share one pooled connection, and a search whose kept connection the far end had
  already closed is sent once more on a fresh one.
- **The night measures itself in half the time.** The three numbers taken after every
  step (findings, duplicate groups, rows below T2), the director's reading of the
  state and `tracker clean` each worked out every row's evidence five or six times —
  9,003 claim maps and 2,934 rule checks for 1,467 rows — and loaded every row's
  citations, events and tranches up to three times. A read-only sweep now works each
  row's answers out once (`tracker/sweep.py`) and loads the rows once. On a copy of
  production the counts fell from 17.6 to 8.2 seconds and the scan from 13.3 to 8.3,
  with every card, count and census identical; the night takes them about thirty
  times. Anything that writes still works its answers out afresh.
- **An empty DeepSeek balance is asked about once a night, not once a step.** The
  last fetch rung remembered the refusal only inside one command, and the night runs
  each step as a command of its own, so every step asked again, was refused again and
  printed the warning again — 4 to 9 times a night. The refusal is now remembered for
  twelve hours by every command, so a night asks once and the next night asks again in
  case the account was topped up.
- **The night's log keeps the web requests that failed and drops the ones that
  worked.** Every request a command made — each page, each robots.txt, each feed —
  was a line in the log, and those lines were 3,405 of the 9,343 of 2026-11-22 and
  235,000 of the 516,000 in the file (85 MB). A refused or failed request (403, 429,
  5xx) is still logged; a successful one is not, since nothing in it is news. `-v`
  shows them all again.
- **A log written to a file has one line per message.** The terminal formatting laid
  every message out to 200 columns and wrapped the rest onto lines of their own, so
  in the night's log a failed page's URL and its error landed on separate lines that
  grep found apart ("left alone for 30 minutes)" alone on a line). Written to a file
  or a pipe, a message is now one line with its level in front, as before; at a
  terminal nothing changes.
- **A value no sentence states is no longer stored as a campus's own.** A claim the
  quote check could not confirm — no sentence offered, one not in the article, or one
  that does not state the value — was a last resort: when nothing quoted stated the
  field, it became the stored value, read and summed like any other. The first spot
  check drew two such changes in fifteen; Amazon's Bridgefield went from 121.62 MW to
  a 50 MW its only sentence did not state. For stage, capacity, investment, the two
  dates and the customer such a claim now stays on its citation, shown in the field's
  evidence with its reason, and decides nothing; the field is empty (a stage reads
  *announced*) until a quoted source states it, and the clearing is noted on the row.
  On a copy of production it changes 403 values on 363 campuses — 386 emptied,
  172 of them announcement dates and 114 stages — and the rows at T2 fall from 697 to
  555, because those rows had counted a value nothing stated. They return to the
  nightly enrich's queue. The rule that held out an unquoted figure a thousand times a
  quoted one as kilowatts is retired with it: it only acted on unquoted figures.
- **The spot check shows how a value was reached.** A capacity summed from tranches
  shows one tranche's sentence, which read as stating another figure (Flexential's
  15.25 MW beside "2.25 megawatts"); the route is now printed above it.

### Added

- **The public sign-up form can no longer get the email account suspended.** Anyone
  could sign up, and each sign-up mails a confirmation link to an address nobody has
  shown works. A made-up address bounces, the budget allowed 60 such emails an hour,
  and Resend may shut an account down over a 4% bounce rate "without warning". At
  this console's few emails a day, a handful of fake sign-ups was enough, and the
  account was already at 7% from November's Outlook refusals. A real person confirms
  within minutes (the first sign-up through the form took 17 seconds); a made-up
  address never does. So once three sign-ups wait on their link, the form answers
  "Sign-ups are paused", the same for every address and with nothing mailed, until
  one is confirmed or expires after a week. At most three made-up addresses a week
  can now bounce. The morning alert says when the form is paused, deleting fake
  requests on the Admin page reopens it, and an invite code still works throughout.
- **An account email that never arrived is now reported the next morning.** The
  console sends these at any hour: a sign-up's confirmation link, a password reset,
  "your account is ready", and an administrator's "new sign-up waiting". Each got one
  attempt, and a failure went to the console's log and nowhere else. So a sign-up
  whose link never came looked exactly like somebody who changed their mind, and an
  approval that never reached the person was invisible. Each email is now retried
  like the morning email (rate limits, provider errors and dropped connections over
  about 40 seconds, under one key so a retry cannot send twice) and recorded once
  tried. The morning run asks Resend whether the sent ones bounced. Its alert names
  each one that failed or bounced, once, with what it means for the person waiting:
  sign up again, or tell them yourself. `tracker notify status` lists them under
  *account emails*. New table `account_mail` (migration 0058).
- **When the morning email breaks, somebody now hears about it.** The only warning
  was an alert sent by the run itself, through the same Resend account, to the one
  administrator's inbox. A run that never started, or died partway, said nothing at
  all. Neither did a run whose alert failed along with the email it was about. And
  when Outlook refused our domain for four mornings in 2026-11, the alert went to that
  same Outlook inbox. Now the console, which runs all day, reads the mailer's record
  after `TRACKER_NOTIFY_DEADLINE` (08:30). If the run did not happen, did not finish,
  or could not send its alert, the console alerts in its place, once a day, and tries
  again hourly while Resend is refusing. Every alert also goes to each
  `TRACKER_NOTIFY_ALERT_TO` address, a mailbox at another provider. Nothing new to
  sign up for: it uses only what the tracker already runs on. The machine being down
  is left to Cloudflare's Tunnel Health Alert, since the tunnel is already
  Cloudflare's. A first version (v7.5.3) checked in with healthchecks.io instead; it
  was replaced before anybody configured it, so nothing depends on an outside service.
- **A person now judges a random sample of what each night writes.** Nothing
  measured whether the values the loop writes are right. The answer key only says a
  night broke none of 228 values already verified — values on the rows corrected
  hardest, which applying the key itself rewrote — so a night could write 80 values
  elsewhere and still report "0 stopped being right". At the end of every night the
  loop now draws 15 of its changes to stage, capacity, investment, dates and customer
  at random (`tracker checks draw`, migration 0057), and admins answer each on the
  console's Admin page: is the new value right for this campus, or was the emptied
  one wrong? The share judged right, with its 95% interval, is in each morning report
  and in `tracker checks`. Random, so it estimates the whole night's changes and not
  whichever ones a rule found suspicious; drawn once per night and never redrawn.

- **Fixed nights keep working while the work pays.** The nights that run the fixed
  schedule (every other night) enriched in their first two rounds only, then repeated
  cheap steps that found nothing until two rounds without progress stopped them: the
  three before 2026-11-14 ended with 4-5 hours and up to ¥6 unspent, while their second
  enrich passes had filled 5, 17 and 34 values and hundreds of rows below T2 were left.
  A fixed night now runs another enrich pass, always on rows not yet asked that night,
  whenever the pass before filled at least five values (six passes of a kind at most),
  and re-reads a second batch of the 25 likeliest-wrong values in round 2 — on 11-13
  the first batch corrected 8 for ¥0.87. A night whose director fails runs the same.

- **No decision holds forever.** A ruling took a citation's claim out of the merge
  with no end and no date, and the answer key's corrections were cited undated, so
  the rule that stops a year-old source winning on weight never reached them and they
  outranked every later news article for good. Every ruling now records when and by
  whom (migration 0056). A new free nightly step, `tracker logic expire`, reopens a
  decision when a first-hand sentence published after it reports that the figure
  *changed* — "from $12 billion to $18 billion", "raised to $50 billion", "delayed to
  2028", a later stage. A reopened answer is not scored, applied or trained on, and
  its citation is set aside, until `answers load --replace` records it again; a
  `superseded` ruling lifts when the report goes back to its figure; a `misread`
  never lifts. Answer claims now carry the day they were recorded, so they age like
  any other source. A timer and a repeat were measured and rejected: of 627 rulings
  whose figure was printed again after the ruling, the forty read were echoes, such
  as Hyperion's 2024 "$10 billion" in a November 2026 article. On the 2026-11-13
  database the first run dated 91 answer claims, moved no stored value and reopened
  one answer (Project Camellia's stage).

- **A campus an authority turned down now reads `denied`.** A stage could only say a
  campus was paused or cancelled, so a county voting down the rezoning — where the
  developer may still appeal or sue, as King of Prussia's did within weeks — was
  stored as one or the other, and the two verified answers saying `denied` could
  never be met. `denied` joins `paused` and `cancelled` outside the progression: it
  overrides a stage the way they do, has no online date and stays out of Capex. The
  reader's "rejected", "voted down" and "denied" map to it, and `backfill phase`
  rewrites a stored stop whose own sentence is a refusal rather than the developer
  giving up. The console, the API reference and the reader docs show it (migration
  0055, which rebuilds the project table and keeps every project number ever issued).

- **Why a stored value is wrong, measured, and the research agent kept off
  investment.** Against the 229 verified answers, 10 of the 13 wrong investment
  figures should have been empty: real figures for two campuses, a power plant, a
  company's pledge to a state, or an estimate. The right figure was never read for 12,
  and the research agent's investment figures were 0 of 5 right where the article
  reader's were 18 of 25. `tracker answers why` names each wrong value's cause and the
  step that wrote it; `tracker answers try <check>` says what a check on a value's
  sentence would fix, lose and empty across the database before it is built — the
  first one tried looked harmless on the key and would have emptied 86 investment
  figures, half of them good. The research agent no longer looks for or sets
  investment, and the figures it set are left out of the merge with their citations
  kept as evidence (`tracker/answer_why.py`, `gapfill.AGENT_WITHHELD`,
  `upsert.WITHHELD`). Its other figures now keep whether they are a plan, a contract
  or a guess, as the article reader's always have.
- **Rules that apply to a place, not one campus.** A state's permit pause, a town's
  ban, a grid operator's rule: the reader dropped every article that named no campus,
  so in the week after the 2026-11-03 elections 72 articles about the vote went
  unrecorded and the Texas governor-elect's moratorium reached 21 of 205 Texas
  projects. `tracker conditions read` puts saved pages that may state such a rule to a
  model, keeps a rule only when its sentences are the article's own and name its
  place, status and threshold, and files every reading of one rule under one
  condition, its status set by the newest article. `tracker conditions match` works
  out by code which projects each reaches — by state, county, town or grid region,
  stage and size — and says why; town and grid-region matches are marked `likely`,
  because no project has a site coordinate and grid regions are inferred from the
  state. Whole-industry rules flag no project. Kept apart from obstacles, so no count
  or answer moves (`tracker/conditions.py`, migration 0051, `docs/conditions.md`).
  Each rule says whether it **restricts** building or **eases** it (migration 0052):
  the first dry run kept Utah's self-generation law and an equipment tax exemption
  beside the moratoriums, and help shown as a threat misleads.
- **The nightly loop reads those rules every night.** Right after the news step, up to
  150 of the pages it just saved, one model call each, inside the night's money
  ceiling (`--conditions`, `0` to skip); every round re-matches rules to campuses for
  free, and once more after the last round, so a campus merged or moved to another
  stage is under the right rules by morning. The morning report and `tracker loop` give
  one line: pages read, rules kept and new, campuses newly affected.
- **The console shows them, never as obstacles.** A project page has an **Exposed to**
  section — the rule, where it applies, where it stands, exact or likely, what would
  clear it, the articles behind it — and **Helped by** for rules that ease building.
  Monitor lists each rule reaching your projects once and never counts a project
  blocked because of one. A new **Rules** view lists them by state, with nationwide and
  whole-industry rules apart as market context.
- **Readers hear of them.** The morning email carries one card per rule per status for
  a reader whose projects it reaches ("Texas: pause on new data center permits —
  pledged — 31 of your projects"), a "cleared" card once when a rule they were told of
  is lifted or voted down, and easing rules under their own heading. The public API
  answers `/v1/conditions` and `/v1/conditions/{id}`, with each article's own sentences
  and every campus a rule reaches and why (additive; no existing shape changed). The
  news watch searches each rule not yet settled every three days, at most 20 a night,
  out of the same search allowance (migration 0053), so a pledge that became an order
  does not wait for a campus story to mention it.

### Changed

- **A value a newer reading drops is no longer put back by itself.** Since 10-30 a
  re-read kept any field it left out while the article still held the sentence, and
  each night ended by restoring values lost with no ruling. But a newer reading may
  drop a value *because* it no longer trusts the sentence, and nothing could tell that
  from a model answering differently twice. The re-read rule kept 32 distinct values;
  21 still decide a row's figure, among them a projection for Colossus 2 as Colossus's
  online date, a joint-venture stake as a campus's investment and an estimate from an
  unsigned memorandum. A kept value never shows as a change, so no review saw them.
  The nightly restore itself put back nothing after 10-30, but the two values it would
  first have restored (a "2GW added" headline as megawatts built, a ranking blog's
  1,289 MW) were both wrong.
  A re-read now replaces its citation as before, so a dropped value shows in the
  night's changes and can be drawn for the spot check, and `tracker losses` lists the
  night's unruled drops without restoring them; `--restore` is for a person who has
  read the list. The 21 kept values still on rows stay until somebody judges them.

- **The nightly re-reads aim at wrong values a little better, and the score is now
  tested on what the agent finds.** The suspicion score picks the 25 stored values the
  agent re-reads each night. It was measured on two label sets that share no campus:
  the answer key, and 105 values the nightly passes changed or kept elsewhere, each read
  from the snapshot taken before its pass. It now leaves out two signals — the age of a
  value's newest support and how cited its row is — that describe the campus rather
  than the value: ranking quality rose from 0.79 to 0.80 on the key and from 0.76 to 0.77
  on the passes' verdicts, and of the ten judged values it ranks highest, eight were
  wrong against six before. Everything else tried helped on the key and failed the
  second test, so none of it ships: the figure's size and dollars per megawatt (key 0.84,
  verdicts 0.65), sentence flags for hedges, power plants and purchases, the passes'
  verdicts as training, per-field models, boosted trees, and ranking with the
  transformer, whose 0.77 on the key is the luckiest of many retrains. A refit is now
  measured over five campus splits and kept only if it beats the saved model's own
  signals on the same labels, and the model saved before this change keeps ranking until
  then. Each night's outcomes are filed with what the ranking knew when it chose
  (`data/runs/suspect-outcomes.jsonl`): an honest running test, and, after 50, a
  correction to the probability the agent is shown, which the key alone sets far too
  high — values put at 86% were changed 54% of the time (`tracker/suspect.py`,
  `docs/data-quality.md`).
- **The nightly re-reads stop asking the same question, and the agent can find the
  citation behind a value.** Over ten nights the suspicion score's re-reads read about
  240 values and changed 23; 30 rows took 172 of the reads, Madison County seven
  times. A value left alone was remembered by the wording of its question, which
  carries the night's rank, so it came back the next night as a new question. A
  re-read is now remembered by the value and the citations that claim it: one left
  alone is not offered again until one of those citations changes, or a month passes,
  and every one of the 25 slots goes to a value not already judged. Each suspect names
  the citations that state its value. `list_sources` lists one field's citations with
  their sentences and comes in pages, so a long row's list is no longer cut off at
  8,000 characters; 28 re-reads had given up for that reason. A call the provider
  failed ("overloaded") is asked once more at the end of the round instead of losing
  the slot. The regular `logic resolve` round, capped at 60 a night, reads findings
  about the likeliest-wrong values first. The confidence a ruling gives is now asked
  for explicitly as confidence that the claims are wrong (`declines.value_evidence`,
  `suspect.suspects`, `agent._list_sources`, `judged.run(retry_errors=True)`).
- **A deploy during the night no longer changes the code the night runs.** On
  2026-10-19 two deploys landed mid-run and the night's later phases ran different
  code from its first, so every push had to wait for the loop to end. The loop now
  copies the commit it starts on into `~/dev/tracker/night/` (one folder, replaced
  each night, the commit in its log) and runs every phase from that copy, keeping the
  database, `.env` and logs in the checkout. A push during the night goes live on the
  console at once. The deployer still holds a commit that changes a migration or the
  dependencies until the night ends, deploys nothing between 17:55 and 18:05 while the
  night copies its code, and leaves `tracker init` (the recompute of stored values)
  until after the night, so one version of the code writes each night's data
  (`scripts/overnight.sh`, `ops/poll.sh`, `CLAUDE.md` §1).
- **Five ways a real sentence set the wrong value, closed.** Reading the 27 verified
  answers the database got wrong again found each held by a sentence about something
  else:
  - a power plant's construction, or construction not yet started ("construction of
    the first phase to commence in late 2026"), no longer sets a campus's stage — 28
    stored claims refiled;
  - a later expansion's ceiling ("a clear expansion path to 8GW+") is not the planned
    capacity;
  - two more directories count as second-hand, so one's own estimate ("960 MW … our
    estimate") no longer displaces a quoted 1.2 GW;
  - a paused or cancelled campus holds no online date — 15 rows;
  - an unquoted copy of a figure whose quoted sentences were refused is not the
    fallback.

  On the answer key: 5 more right, one moved to empty (Joliet's online date, now that
  the campus reads paused). Tried and dropped: stopping directories' tranches lifting a
  campus's stage, which demoted long-running campuses (`crawl.construction_not_of_the_campus`,
  `crawl._EXPANSION_CEILING`, `upsert.drop_halted_online_date`,
  `upsert._fallbacks_of_refused`).
- **A figure for more than the campus is never the campus's value.** "A $22.3
  billion energy infrastructure campus", a power station converted into "an energy and
  data center campus", two campuses summed into "Madison County investment", "an 800
  megawatt power plant": each was stored as one campus's investment or planned
  capacity, with the reader's own scope label saying "this site". The sentence beside
  an investment or planned-megawatt figure is now read for several campuses, a
  county's total or a power plant built with the campus, and such a figure leaves the
  merge with its citation kept as evidence. Narrow on purpose — a ten-year pledge, a
  total across phases and a plant that only powers the campus are its own figure. On
  the answer key it fixed 2 investment figures and lost none (39 → 41 of 45 right); 6
  stored values move (`crawl.wider_kind`, `vocab.READING_REFUSALS`, `tracker answers
  try covers`).
- **A price paid, a loan or somebody else's estimate is never a campus's
  investment.** 35 of 593 stored investment figures were another kind of money: 19
  land and building purchases ("acquired a 1,385-acre megasite for $26.8 million"), 7
  financing rounds, a cloud contract, and 8 extrapolations or other people's estimates
  (Epoch AI, Industrial Info, an EY model, a rumour). The check that already caught extrapolations now names each
  kind, and a figure it catches leaves the merge instead of standing as the fallback
  when nothing else states one — 22 figures go empty, 13 fall to another sentence. On
  the 45 verified investment answers it fixed 2 and lost none (37 → 39 right). The
  sentences stay on the campus as evidence with their reason. `tracker answers try
  kind` measures it (`crawl.money_kind`, `vocab.MONEY_REFUSALS`,
  `upsert._not_this_figure`).
- **The news watch spends about 200 fewer searches a night.** Searches are now the
  night's tightest limit. A campus whose company had no other campus due went out as a
  search of its own — 263 of 964 follow-ups on 2026-11-10. Those now share their
  state's search, `"Texas" ("Abilene" OR "Amarillo" OR ...) data center`, as many towns
  as Google reads, which made them about 60 searches; the night's campus searches go
  from about 500 to about 300. The state keeps a town's name to its own place
  ("Aurora" is in three states); a result naming none of the search's campuses is
  queued as `watch:place:<ST>` for the crawl to place (`tracker/ingest/watch.py`).
  The first night on it, 11-10, did not show the saving: the weekly company searches
  all came due together, 75 against about 16 on an ordinary night. They are now
  spread a seventh a night, most overdue first (`watch.tonights_companies`); a held
  company is searched a night or two later and its search still reaches back to its
  last, so no news is lost. A company a reader watches is searched daily and never
  held.
- **A deploy no longer signs readers out of the console.** The deployer restarts the
  console on every commit — eleven times on the night of 2026-11-09 — and sessions
  lived only in its memory, so each restart sent every reader back to the sign-in
  page. Each session is now also kept in the database (`console_session`, migration
  0054: the token's SHA-256, never the token), and a restarted console picks it up,
  re-reads the account first, and carries on for the rest of its twelve hours.
  Signing out, a password change, `tracker users signout` and a deleted account still
  end it (`tracker/webui/sessions.py`, `tracker/webui/auth.py`).
- **The administrators' alert says what went wrong and what to do, once.** The first
  alert of the Outlook refusals was four paragraphs, each the same SMTP reply with its
  server trace, and the cause — a missing DMARC record — was in none of them. Now
  each problem is one card: what happened, the mornings it hit as dates, what it
  means in plain words, what to do, and the server's reply last with the trace
  dropped. Refusals are grouped by address and cause, not by wording, because
  Outlook worded the same refusal two ways. Three causes are recognised (no DMARC
  record, an address that does not exist, a full mailbox); any other reply is shown
  as it came (`tracker/notify.py`, `Problem`).
- **A directed night no longer ends early on a misreading, and a busy provider no
  longer ends the director's part of a night.** On 2026-11-08 the director stopped at
  21:21 with 361 of 1,700 searches and nearly seven hours left. It had counted two
  values "set back to a week ago" as answers lost and believed one more would hand the
  night back; the answer key had lost none, and one of the two was a figure found again.
  Each check-in now carries the hand-back count done by code, and set-backs say which
  way they went ("filled again with …", "emptied again …"). The instructions and the
  stop tool say that only the answer key counts toward a hand-back, and that nothing
  runs after a stop. A stop called while more than 15% of the searches and an hour
  are left is answered once with what it gives up; a second stop stands. On
  2026-11-07 the provider answered "at capacity; retry shortly" 224 times, and one of
  those ended the background predictions at the first check-in, after the client's
  retries gave up within seconds. The director now waits 30 s, 1, 2 and 4 minutes
  before giving up, inside its 15 minutes a check-in. A missing key or an empty
  balance is not waited on (`tracker/night/director.py`, `guard.py`, `director.txt`,
  `tracker/overnight.py`).

- **The loop director is told which step moved each answer, and can no longer starve
  the logic pass.** On 2026-11-06, the first directed night, it was told only that one
  answer had stopped being right, blamed the rulings, and ran six logic findings all
  night and no suspect re-reads; open findings rose by 17 against 6 the night before.
  The news read had moved the answer, when "the newer reading wins" undid a right date.
  The accuracy check now records when the citation behind each moved value was read,
  and the night names the step running then (or says no reading moved it: a ruling, a
  merge or a re-derive), at every check-in and in every morning report. Logic now has a
  floor of 60 findings a night and the suspect re-read one of 25
  (`tracker/night/guard.py`, `steps.py`, `tracker/overnight.py`).

- **The nightly searches cost 15% less: the cap falls from 2,000 to 1,700 a night,
  and campuses with nothing new are searched weekly instead of daily.** Every night
  spent all 2,000 searches, about 60,000 credits a month, and the credit was running
  out. Over the 14 nights to 11-04, 396 of the 892 campuses searched daily and 221 of
  the 350 operating ones produced no readable article. A campus first looked at two
  weeks ago or more that has gained no citation since is now looked at weekly. No
  news is lost, since each search covers everything since the last; it arrives up to
  a week later, and a campus is daily again the night after anything new is cited for
  it. A campus a reader watches is never treated as quiet.

- **DeepSeek's page reader is no longer asked twice for the same page, nor for a
  subscriber's page.** Of 3,385 pages sent its way in 14 nights, 522 were repeats of
  a page it had already been asked about, and 11% were on paywalled sites
  (bizjournals.com alone 288) where it would only fetch the teaser. Together that is
  about a quarter of its bill.

- **The nightly loop fills empty fields on twice as many rows: enrich runs a second
  round, on rows the first did not reach.** Once the news watch halved its searches,
  the night had searches, money and hours left over that nothing used — on 11-03
  ¥29.63 and seven hours — while 681 rows below T2 still had fields worth asking
  about and one round reached 75. A second round used to be dropped because it
  re-picked the same rows and searched the same pages for nothing (86% of the bill on
  09-24 to 09-29, for one fact). It now passes over every row asked about earlier the
  same day (`enrich --fresh`, `attempts.asked_since`; `--enrich-rounds` defaults to 2).

- **The news watch searches a company's campuses together, so its nightly searches
  roughly halve.** Searches have been the night's binding limit: on 11-03 all 2,000
  were gone by 21:05 and the research left rows unsearched. The watch sent one
  search per campus every day, and a day of one town's news is close to nothing —
  1,083 searches returned 2,011 results, under two each — while every search costs
  a credit whatever it returns. Now the follow-ups of one company's campuses go out
  as one search, `"Meta" ("Kuna" OR "Rayville" OR ...) data center`, as many towns
  as Google reads in a query, with further pages fetched only while they come back
  full. Serper's news search returns ten results a page whatever it is asked for,
  so the saving is in filling pages, not in asking for more. Tested on the host
  first: fifteen companies over a week, 53 credits kept 228 results where one
  search per campus spent 99 credits and kept 202. Each result still goes to the
  campus it names, or to the company when it names none. A campus searches alone
  when it is its company's only one due or is more than 14 days behind. Tomorrow's
  996 follow-ups plan to about 500 searches instead of about 1,000, which leaves
  the research the searches it ran out of.
- **`tracker loop` and `tracker tui` wear Meridian's design tokens** (`tracker/theme.py`).
  Both used the terminal's stock named colours — cyan, magenta, a blue for "how much
  of the ceiling" — which matched nothing else the project shows. They now take
  Meridian's dark palette, copied once into `tracker/theme.py` and named by role
  (success, warning, danger, primary, the five chart series), so a colour is changed
  in one place: the TUI registers it as a Textual theme (espresso background, amber
  accents), and `tracker loop`'s badges, bars, time-line stretches and headings use the
  same values. The dark set rather than the light one, because a terminal's background
  is the reader's and both machines' are dark. The TUI's coverage bars are thin lines
  now too, like `tracker loop`'s: full blocks drew as a gridded slab.
- **The terminal palette survives a 256-colour terminal** (`tracker/theme.py`). A
  session reached over ssh announces 256 colours, and Rich and Textual squeeze every
  other colour to the nearest of those: Meridian's cream text became xterm colour 224,
  a pink, its warm greys and bar tracks olive, and its amber and gold one colour — the
  whole TUI read pink. Each terminal role is now one of the 256 exactly: the accents
  the nearest that keep Meridian's hue (amber, sage, a red for danger), the neutrals
  true greys, the rose chart series a steel blue. The TUI draws text at full strength
  (a blend is a colour the 256 lack) and highlights the cursor row amber.

- **The money ceiling is a day's, shared by every run that day** (`tracker/spend.py` —
  `day_allowance`, `day_start`). The loop reads OpenCode Go's usage when it starts and
  divides what is left of the month by the nights left; a second run the same day was
  handed a whole new share on top of the first's (2026-11-01: ¥43.18, then ¥43.18
  again after the first run had spent ¥16.06). Today's limit is now worked out from
  Go's windows with today's spend added back, as they stood when the day began, and
  each run gets what is left of it. A day runs noon to noon, Beijing time, so a night
  past midnight is one day. The token ceiling follows from what is left.

- **The nightly token ceiling follows the money ceiling** (`tracker/overnight.py` —
  `token_ceiling`). It was a fixed 25,000,000 tokens, and once the yuan ceiling rose
  with OpenCode Go's month it was the stop that bound: 2026-11-01 ended at ¥16.06 of a
  ¥43.18 ceiling, 37% of the money. It now defaults to 20% above what the yuan ceiling
  buys at the cheapest measured rate (¥0.61 a million tokens; the seven nights to
  11-01 ran ¥0.611-0.666), about 85 million at ¥43.18, so money is the stop that
  binds and tokens only a backstop. `--tokens N` still overrides it.

- **The host test suite runs on twelve workers with work stealing** (`scripts/remote_suite.py`,
  `scripts/remote_suite.sh`, `docs/testing-on-the-host.md`). pytest took 24 s on ten
  workers and takes 17 s now: an idle worker takes tests queued for a busy one, so a
  few slow files no longer hold the run open. The test environment is no longer
  rebuilt after every release either: its fingerprint left out nothing, so each
  version stamp counted as a dependency change.

### Fixed

- **A tranche's buyer that no sentence names is marked 待确认.** On the project page
  and in `tracker show`, a tranche's customer read as plain fact whether or not the
  sentence naming the tranche named its buyer — and 183 of the 331 tranches naming a
  buyer on 2026-11-22 had no such sentence. It is now followed by 待确认, and where
  two readings of one tranche name buyers, the quoted one is shown. Display only:
  what the campus's customer and Capex credit count is unchanged (the export's
  sections gain `customer_confirmed`, schema `tracker/13`).
- **Running out of search credit stops the searching, and says so.** Serper answers
  an empty account with 402, or with 400 or 403 and "Not enough credits" — its docs
  and its recorded answers disagree. A 403 was read as a wrong key, and a 400 or 402
  as one failed search, so the night went on sending every search it had planned,
  each refused, and the log blamed the key. Any of the three that names credit now
  ends searching the way the night's own search cap does: each step stops searching
  and carries on with what it has, and the log reads "Serper's search credit is used
  up". Every command believes it for an hour, so the night's later steps do not each
  ask again, and a top-up is noticed within the hour.
- **A plan filled in from tranches is never below what a source says runs.** When no
  source states a campus's plan, its tranches fill it in — and the tranches read are
  usually the ones still to come, so their sum could fall below the running figure a
  source does state. Meta's Eagle Mountain read 80 MW planned (two 40 MW buildings
  under construction) beside 133 MW running, and Flexential's Plano 15 MW beside a
  quoted 18 MW running. Both broke "running never exceeds planned" at every
  re-derive, which logged four errors every round of every night since 11-19, and a
  new campus read that way would have been refused at ingest. The rule already
  applied when nothing covers what runs now applies after the tranches too: a campus
  has at least what it runs, and the row's note says so. On a copy of production it
  moves exactly those two plans (15.25 → 18 MW, 80 → 133 MW) and nothing else.
- **Five more readings the 2026-11-13 night got wrong.** Homer City's online date was
  the year the *whole campus* is finished ("scheduled for completion by June 2036");
  Project Jupiter's plan was its fuel-cell plant ("2.45 GW of installed Bloom fuel cell
  capacity"); MACROHARDRR's investment was everything xAI runs in the town ("its
  Southaven operations could amount to an over $45 billion investment"); QTS Richmond's
  was Epoch AI's modelled capital cost; and Tract's Buckeye park was "cancelled" by a
  sentence about another Tract project withdrawn three months before Buckeye was
  announced. Each is now read as what it is: a whole-campus completion is not an online
  date (unless the sentence gives the year to a first phase), fuel cells are a power
  plant, a company's operations in a place cover more than one campus, Epoch's
  directory figures are estimates, and a stop dated before the campus was announced is
  another project's. On a copy of the 11-15 database the answer key went from 205 to
  208 of 228 with none lost; 8 stored values moved, every one read by hand.

- **Four ways a real sentence still became the wrong figure.** Each came from the
  2026-11-11 night: DataBank Red Oak held "total campus financing to $2.65 billion",
  Google Monrovia held the $737 million its utility will spend on generation and grid
  "for a 390-MW data center", Roswell's plan became the "potential scaling to 4 GW",
  and Vantage Lighthouse's 1,300 MW, stated by five articles, gave way to one freshly
  read "nearly 1 gigawatt". A running financing total is now financing, the utility's
  infrastructure for a campus covers more than the campus, a possible scaling is a
  ceiling like a possible expansion, and between sources of the same weight an exact
  figure ranks ahead of a round one its sentence hedges ("nearly", "about"), unless
  another sentence states that figure exactly. "Paying $X" is a purchase price like "paid $X" (`crawl.money_kind`,
  `crawl.wider_kind`, `crawl.stated_roughly`, `upsert.rank_claims`,
  `upsert.rough_claims`). Stored claims take the readings at the next
  `backfill scope`, the ranking at the next re-derive.

- **A ruling no longer follows a citation onto a value it was not made against.**
  When a citation was ruled out — superseded, or misread — and its article was read
  again, the ruling stayed on the field whatever the new reading said. Seven verified
  answers held their right value on such a citation: ruled out while it said
  "construction" or "cancelled", re-read as "permitting" or "denied". A re-read now
  carries a ruling only while it claims the same value, and `tracker answers apply`
  lifts a ruling standing on a claim a verified answer proves right
  (`upsert._carried_reasons`, `conflicts.lift_ruling`). Nothing moves until the next
  re-read or `answers apply`, and lifting those seven alone changes no stored value.
- **An email the recipient's server refused is no longer recorded as sent.** From
  2026-11-06 to 11-09 Outlook refused every morning email to one reader — "Message
  lacks SPF/DKIM/DMARC Auth Records": since 11-05 Outlook refuses mail from a domain
  with no DMARC record, and the sending domain had none. Resend had taken each
  message, so the mailer said "sent" four times, told nobody, and counted the updates
  in them as delivered. Each run now first asks Resend what became of the past week's
  messages; a refused one is marked failed with the server's words, its updates are
  owed again, and the administrators' alert names it (`tracker/notify.py`,
  `check_bounces`). The DMARC record itself is a DNS change, noted in `.env.example`
  and `docs/analysis.md`.
- **The morning report of what a night changed crashed, and 11-04's was lost.** A
  campus capacity added up from several tranches is shown with each tranche's
  megawatts; a tranche whose figure is stated only under another name for it has
  none of its own, and printing it stopped the report. Seven campuses are built that
  way (Fairwater, Project Rainier and EdgeCore Mesa among them), and 11-04 was the
  first night one of them changed. Such a tranche is now shown with the figure it
  counts and the name that states it (`tracker/changes.py` — `_reconciled`).
- **The night's findings record went to a folder called `file:`** (`tracker/labels.py`
  — `db_path_of`). A read-only connection names its database as an SQLite URI, and
  the label log took the URI for a path, so on 2026-11-01 the 449 findings landed in
  `file:/…/data/runs/findings.jsonl` inside the checkout. Moved by hand to
  `data/runs/findings.jsonl`; the URI's path is now read as the file.

- **Search finds lost to Google redirect links, recovered** (`scripts/resolve_goto_links.py`).
  From 2026-10-30 Google let only the top three links of a results page be followed,
  so Serper returned the rest as `google.com/goto` redirects, which robots.txt forbids
  us to read: 829 of 1,394 finds on 10-30 and 668 of 1,146 on 10-31 were never read.
  Serper restored real links on 10-31 at 17:00 UTC. The script sends the stored goto
  links to Serper's free `/resolve` and puts each real page back in the queue (or
  retires the link when that page was already found again). Dry run by default.

### Added

- **Every other night, a model chooses the loop's steps — inside rules enforced by
  code.** The fixed schedule ran the same steps at the same sizes every night and could
  not move effort to what was working: on 11-04 a round that searched 481 times gave
  seven rows a fact while a round with no searches gave eighteen. On a directed night
  the loop director decides which steps run, how big, in what order and when to stop,
  re-planning after every three steps in one conversation, and may put enrich on rows
  it names. A referee checks every step it asks for: sizes within range and within 1.5x
  of a fixed night, the order rules, the night's floors, a fresh second enrich pass and
  no third, and no step that rules on published values below today's effort. Every
  ceiling stays where it was. A director that fails, overspends its ¥5, or presides
  over a round that loses two answers in the answer key hands the rest of the night to
  the fixed schedule. Nights alternate by date; on fixed nights the director predicts
  each step's cost and yield in the background, so whether to trust it is measurable
  (`tracker/night/`, `tracker/overnight.py`, `docs/loop-director.md`).
- **Every night records what each step cost and produced** (`data/runs/steps.jsonl`):
  cost sliced from the spend ledger, time, exit status, and the counts before and
  after. The morning report gains "how the night was chosen"; `tracker director steps`,
  `prices`, `plan` and `guard` read it, and `backfill` rebuilds cost and time for the
  nights before it existed.
- **The accuracy check** (`tracker/night/guard.py`): answers in the key a night turned
  wrong, values set back to what they were a week ago, and values with nothing behind
  them — what a night is judged on besides its counts.
- **`tracker loop` shows the director**: who chose tonight's steps and whether it handed
  them back, its own spend, the referee's changes, the accuracy check, and a
  step-by-step table of cost and result against the prediction; the history says who
  chose each night. The status page reads a night the director stopped as finished.
- **`tracker director note "…"`** steers the next directed night; **`logic resolve
  --project N`** limits the agent to named rows; an agent step can carry a short note
  from the director, which says where to look and cannot change what counts as evidence.
- **`tracker loop`: the nightly loop at a glance** (`tracker/loopstatus.py`,
  `tracker/cli/loop.py`). `overnight.sh --status` printed the night's raw round lines,
  which said whether the loop was running and little else — not how much of tonight's
  money was gone, which phase it was in or for how long, or whether the rounds were
  still moving anything. This reads the same log and the night's spend ledger and draws
  them, each section a question answered in words first: what state the night is in,
  why it stopped or which phase it is in, and what it has spent of tonight's money;
  thin bars for money, tokens, searches, time and rounds against the night's ceilings
  (green, yellow past 70%, red past 90%); one coloured bar of where the time went, by
  kind of phase; whether the findings, duplicate groups and rows below T2 went down;
  what each round changed; the round under way phase by phase; and the last seven
  nights with what each spent of its ceiling and why it ended — telling the money
  ceiling from the token ceiling, which the log reports in one line. The first layout
  used shaded blocks, which the host's terminal font draws as one solid slab, so the
  used part of a bar could not be told from the rest. `--watch N` redraws every N seconds; `--json`
  gives the same figures for scripts. Read-only, and it runs on the host, where the log
  is; a console that cannot encode block characters gets ASCII bars.

- **`tracker answers apply`: correct what the answer key proves wrong, through the claims**
  (`tracker/answer_apply.py`; `tests/test_answer_apply.py`). For each verified answer
  the row holds wrong, the answer's page and sentence are cited on the row and the
  claims the key judges wrong are ruled out as misread, as `logic rule-out` does; the
  row is re-derived and judged again, and the decision is noted as the answer key's.
  Dry run by default. On a copy of production taken 2026-11-01 it corrected 80 of
  86 wrong values (the key's score 56% → 91%); the six left are stages a milestone or
  tranche lifts and one capacity built from tranches.
  Before it corrects anything it freezes the key's verdicts and each answered
  field's evidence as they stood (`data/models/key-labels-frozen.jsonl`), and the
  suspicion score trains on those: a corrected row reads "right" and would teach
  nothing. On the copy, the refit after correcting still saw all 205 labels.

- **`tracker lock`: who holds the write lock, and taking it back** (`tracker/cli/lock.py`;
  `tracker/db.py` — `inspect_write_lock`, `break_write_lock`, `WriteLock`;
  `tests/test_lock_cli.py`).
  - `tracker lock` / `lock check` names the holder (pid, command, since when) and
    whether its process is still running, beside the nightly loop's own lock.
  - `lock break` removes a dead holder's lock, which the next writer would reclaim
    anyway; it refuses a live one. `lock break --force` on a live holder only warns
    the first time, naming the process; a second `--force` on the same lock within
    ten minutes breaks it. That process keeps writing, so the next command becomes a
    second writer, and fails partway as SQLite allows one. A warning about one lock
    never arms the break of another that took its place.
  - `lock break --stop-process` ends the holder instead (asked to stop, killed after
    fifteen seconds) and then breaks its lock: no second writer, but its uncommitted
    work is rolled back. The same two steps, warned separately from `--force`. It
    refuses a pid that is no longer a tracker command, since pids are reused; a
    command mentioning `database_tracker` in a path is not a tracker command.
  - When the holder is one of the nightly loop's phases, either warning says so in a
    banner: the loop goes on to its next phase, and ending the night is a decision
    about the whole loop, not about one lock.
  - The break happens under the lock's own reclaim guard and only if the lock is
    still the one inspected, so a lock that changed hands is never the one removed.

- **A suspicion score that aims the nightly re-checks** (`tracker/suspect.py`,
  `tracker/suspect_transformer.py`; `tracker suspect`, `suspect score`, `suspect
  train`, `suspect row ID`; `logic resolve --suspects N`; the agents' `check_suspicion`
  tool; the `head` extra; `docs/workflows/logic.md`; `tests/test_suspect.py`).
  - **Why:** the answer key found 41% of the values it judged wrong, each with a real
    sentence behind it and no rule able to see it. Re-reading everything is not
    affordable; ranking what to re-read is.
  - **The loop:** before round 1 a logistic regression scores every stored MW,
    investment and online date (free, seconds); round 1 puts the 25 likeliest wrong
    (a fifth drawn at random) to the logic agent, which keeps each or rules out the
    claims behind it; at the end of the night both models are refitted. Each keeps
    its old weights unless the refit ranks the answer key well enough (the
    logistic: held-out AUC 0.65 or better; the transformer: no worse than before).
  - **Measured on 205 answer-key labels, scored on campuses each model never saw:**
    the logistic regression AUC 0.74 (plain Python; the host has no numpy), the
    transformer 0.78 without ever seeing a key label (pretrained on the tracker's own
    rejected claims). Reliable for MW, investment and online dates; stages and
    first-announced dates are not ranked, where it does no better than chance.
  - **Agents** can call `check_suspicion` on a row, like `search_web`: both models'
    P(wrong) per field, with what drives it, as a pointer and never a verdict.
  - The transformer needs PyTorch (`pip install -e ".[head]"`); without it the
    nightly refit says so and the logistic regression carries on alone.

- **Training labels the tracker keeps about its own values, and one table to train on**
  (`tracker/labels.py`, `tracker/training.py`; `tracker export training [--snapshots
  DIR]`; `judged.run(fields=…)`; the nightly loop's findings record;
  `tests/test_training.py`).
  - **Why:** the suspicion score that aims re-checks learns from labels, and the
    hand-checked ones are a few hundred. The tracker already judged its own values
    every night and kept no record. Measured 2026-11-01: a model trained only on the
    claims the tracker had already rejected ranked the answer key's wrong values as
    well as one trained on the key itself, so these records are worth keeping.
  - **Verdicts:** every paid pass that goes through `judged.run` now writes what each
    answer did to its rows (`data/runs/verdicts.jsonl`): each field that moved, and,
    for logic and audit findings, the fields looked at and left standing. Measured
    from the rows, so no pass has to report it.
  - **Findings:** before round 1 the loop writes the free checks' findings with the
    value each flagged (`data/runs/findings.jsonl`). Whether a finding was right is
    then read from what that value did next. Finding types differ widely: 2 in 10
    were wrong for an ambiguous phase label, 4 in 4 for investment below build cost.
  - **The export:** one JSON line per campus and judged field, with every claim and
    its quote, the row's identity, the value's history across the nightly snapshots,
    the findings and their outcomes, the verdicts, and the answer key's verdict. It
    reads and never writes; old snapshots are read for the columns they have.

- **An answer key, and a score of how many stored values are true**
  (`tracker/answer_key.py`; migration 0050 `answer_key`; `tracker answers`, `answers
  load`, `answers show`; `tracker/merge.py` carries a campus's answers to the
  survivor; `docs/data-quality.md` "The answer key", `docs/workflows/duplicates.md`;
  `tests/test_answer_key.py`).
  - **Why:** nothing measured whether a value is true. The quote check says a
    sentence exists, the tiers count open questions, and each merge rule was argued
    from the incident that prompted it. On 2026-10-30 a researched draft for the 50
    largest campuses disagreed with 83 of 259 stored answers, every one of them
    resting on a real sentence. With nothing to score against, a change to how values
    are chosen could not be weighed on net.
  - **What it does:** verified answers are held one per campus and field (stage,
    planned MW, investment, online date, first announced). `tracker answers` gives
    each field's share right with its 95% interval.
    - A figure within 5% or inside a stated range is right.
    - A date is right inside the answer's span, and imprecise when it agrees only
      coarsely.
    - An empty field is counted apart from a wrong one.
  - **Weighing a change:** `--against <snapshot>` scores both databases with the same
    answers and lists every answer a change moved.
  - **Which answers count:** only `verified` answers are scored. How an answer earns
    that, without a person, is in the data-quality page. No answers are loaded yet.
- **A re-read no longer deletes a value it simply did not repeat, and the nightly
  loop puts back any value lost without a ruling** (`tracker/upsert.py`
  `omitted_quietly`, `reinstate`, `upsert_record(quote_holds=)`;
  `tracker/ingest/crawl.py` `still_states`; `tracker/losses.py`; `tracker losses`;
  `tracker/overnight.py` `Night.restore_losses`; `docs/data-quality.md`,
  `docs/workflows/sync.md`; `tests/test_reread_keeps_evidence.py`,
  `tests/test_losses.py`).
  - **Why:** between 10-18 and 10-28, 161 stored values went from set to empty.
    A ruling cleared 75 of them, and those are decisions. The other 81 vanished
    because a second reading of the same article left the field out, and the
    re-read replaced the whole citation. In 42 of them the lost sentence states the
    value outright, and in 33 the article was re-read under the same prompt, so the
    model simply answered differently. 48 of those values were still empty on
    10-29, and each one dropped its row out of complete.
  - **In the write:** when a re-read does not claim a field at all, the earlier
    reading's quoted claim is kept, with its sentence, its qualifiers and any ruling
    on it, as long as the article just read still contains that sentence. An article
    edited to drop the sentence still withdraws it. A field the new reading does
    claim, even unconfirmed, stays the new reading's answer, so a stricter gate is
    never undone. The row's notes say what was kept.
  - **After the night:** `tracker losses --restore` compares every value with the
    snapshot taken before round 1. It doesn't matter which code emptied a value; only
    what happened to the evidence decides:
    - **The citation still claims it:** a ruling set it aside, and it is left alone.
    - **The citation stopped claiming it and the stored article still says it:**
      the claim is put back and the row re-derived, so the merge decides the figure
      as on every write.
    - **The article no longer says it:** it stays withdrawn.
    - **There is no copy of the article:** it is listed, not guessed.
    The loop runs this once, before the morning report.
- **A paid pass now stops part way when the night's money runs out, instead of
  finishing its whole batch first** (`tracker/spend.py` `ceiling_reached`;
  `TRACKER_SPEND_CEILING_CNY`, `TRACKER_SPEND_CEILING_TOKENS`). Before, the ceiling
  was checked only between passes, so one pass could overshoot by its whole batch.
  Every paid pass, and the article reads, stop starting new work once the ledger
  reaches the ceiling, keep what is done, print "spend ceiling reached" and exit 0.
  Unset means no ceiling; the nightly loop sets both for every command it runs.
- **`overnight.sh --agent-effort`** sets the reasoning effort of the agent loops
  (duplicates, logic, enrich's agent pass) for one night, through
  `TRACKER_DEEPSEEK_AGENT_EFFORT`. `--judgement-effort` and `--local-judgement` never
  reached them, and their help now says which passes they do reach.
- **One command lints here and runs the full test suite on the production host,
  without the tests being able to touch production** (`scripts/remote_suite.py`,
  `scripts/remote_suite.sh`, `tests/test_remote_suite.py`,
  `docs/testing-on-the-host.md`, README *Test*, CLAUDE.md §5 and §9, `.gitignore`).
  - **Why:** the suite was slow on the dev machine, which is in use for other work
    while it runs, and the host's CPU is several times faster.
  - **Lint stays here:** ruff fixes and formats here, because those rewrite files,
    so nothing has to be copied back.
  - **What is sent:** the working tree, uncommitted changes and new files included,
    goes as a commit object built on a throwaway index. The real index, HEAD and the
    branch are untouched, and `git push` carries only what the host lacks.
  - **Where it runs:** a scratch clone at `~/dev/tracker/tracker-dev`. The suite
    starts detached there, and its log follows here: the link to the host drops now
    and then (three times on the day this was built), and following resumes at the
    byte where it stopped.
  - **Sandbox:** the tests run inside a macOS sandbox. It denies production's
    checkout, database, deployer and backups, the credential folders, every port
    already listening on the host (the console among them) and the internet. The
    environment is scrubbed of keys and proxies.
  - **Proved each run:** before the first test, each of those guards is tried from
    inside the sandbox, and one that does not hold stops the run.
- **The nightly read stops spending slots on publishers that refuse every read, and
  notices when one stops refusing** (`tracker/ingest/discover.py`
  `refusing_publishers`, `probe_refusing`, `publisher_of`, `REFUSING_AFTER`,
  `REFUSING_DAYS`, `DISCARDED_REFUSING`, `requeue_reopened`; `tracker ingest crawl
  --from-queue`, `tracker sync`, `tracker queue unreadable`, `tracker enrich`;
  `docs/workflows/sync.md` and its diagram; `tests/test_discover.py`,
  `tests/test_cli.py`). A third of each night's 900 reads failed to load — 332 on 10-27,
  313 on 10-28 — mostly on publishers nobody had marked closed: bizjournals.com refused
  63 in one night, and Reuters, Bloomberg, Axios, Business Wire and dozens of local
  papers and stations answer every client of ours with 403, 402 or 429. The crawl now
  learns them from its own record: a publisher (a host) whose last four pages tried were
  all refused, on at least two days, after every rung of the fetch ladder, with none of
  its pages read since. Its queued pages are set aside before the night's limit is cut —
  a page with a cached copy is still read from it — and nothing is deleted. A page read
  by any rung, DeepSeek's fetch included, clears the publisher and brings its pages back.
  Once a week each refusing publisher has one page read first, so one that relents, or
  that DeepSeek's fetch can read once its account has a balance, is back within a week.
  Replayed over the ten nights to 10-28, the rule spares 629 of the 2,054 failed reads
  (about 130 a night by the end, one read in seven) and holds back 13 reads that would
  have worked, 10 of them finding a campus; those wait for their publisher's next good
  read rather than being lost. On the 10-28 snapshot it marks 163 publishers and sets
  aside 647 queued pages. The news watch still queues their finds, since a result it
  drops is gone for good; a DCD or DCF headline's lead on one is passed over for another
  copy of the story. `tracker queue unreadable` lists them with what each was learned
  from.
- **A model reads the queued headlines before the night pays to read the pages, and
  sets aside the ones about a place abroad — the one kind measured safe**
  (`tracker/ingest/headlines.py`; `tracker ingest crawl --from-queue --screen`;
  `tracker queue screen` with `--measure`, `--drop` and `--undo`; migration 0049
  `ingest_url.screened_by`; `scripts/overnight.sh` `--screen`;
  `docs/workflows/sync.md` and its diagram; `tests/test_headlines.py`,
  `tests/test_overnight.py`). About half of all reads find no campus — 2,235 of the
  4,642 with a headline settled by 2026-10-26 — and many headlines said so: a hire in
  Madrid, an award, a webinar, a VPS price list, Microsoft leaving a UK site. Each cost
  a full extraction. A call with no reasoning now reads fifty headlines at a time and
  names those that are plainly a place abroad, a hire or award, an event, market
  commentary, a product, or unrelated; anything else is read, and a page is kept when
  the model is unsure or the call fails. The crawl still reads its full limit, taking
  the next pages in the queue in place of those set aside, and go-live results are read
  whatever they say. A page set aside is marked with the reason, not deleted, and
  `--undo` puts them all back. **The loop does not use it yet**: `tracker queue screen
  --measure` first runs the headlines of the pages already read through it and lists
  every read that found a campus it would have set aside. Its first run on production,
  over 5,272 past reads, would have spared 42% of the useless reads but lost 5.6% of the
  useful ones (159), several naming a US county or state the prompt says to keep — so a
  headline naming a US place, a town or county the database holds, or "… County" is now
  kept by the code without asking the model. Measured again, the kinds differed
  sharply: pages about a place abroad spared 230 useless reads for 4 useful ones, while
  "markets" filed "Hut 8 Shares Soar 34% on $9.8 Billion AI Data Center lease". So only
  a page about a place abroad is set aside, and the nightly loop now runs the screen
  (`--no-screen` turns it off).
- **Every night now looks for the opening date and size of campuses being built or
  permitted, before anything else in its enrich pass** (`tracker enrich --pipeline`;
  `tracker/ingest/enrich.py` `select_pipeline`, `PIPELINE_PHASES`, `PIPELINE_FIELDS`,
  and the new stop in `run`; `scripts/overnight.sh` `PIPELINE`, `PIPELINE_BUDGET`;
  `docs/workflows/enrich.md` and its diagram; `tests/test_enrich.py`,
  `tests/test_cli.py`, `tests/test_overnight.py`). A campus with no expected online
  date is missing from the supply-by-year chart and can never be flagged as late; one
  with no planned capacity adds nothing to it. On 2026-10-26 that was 111 of 258
  campuses under construction and 135 of 169 in permitting, and the night's enrich
  rarely reached them, because it ranks rows by how close they are to the nine-field
  bar and these usually are. The loop now gives them their own pass first, largest
  planned capacity first and unknown size last, asking about those two fields only:
  30 campuses and 120 articles, taken from the 80 campuses and 200 articles the
  general pass had alone (now 50). A campus asked twice with nothing found is passed
  over until it gains a new article, as elsewhere in enrich, so the same thirty do not
  return every night. A run asked about a few fields now also stops as soon as those
  are filled and hands the rest of its article share to the next campus — this applies
  to `--basics` too.
- **A person can see which campus rows hold more than one campus, and which citation
  says which** (`tracker duplicates mixed`; `tracker/mixed.py` `mixed_rows`;
  `tracker/cli/duplicates.py` `duplicates_mixed`; the morning report in
  `scripts/overnight.sh`; `docs/workflows/duplicates.md` and its poster;
  `tests/test_mixed.py`). A row is one company in one town or county, so where a
  company builds several campuses there, every article about any of them lands on the
  same row and its capacity, dates and phase become a mixture nobody chose: AWS's
  Spotsylvania County row, named for the Carter's Store Tech Campus, also carried the
  Cosner, Orrock and Crossroads campuses, and each of NTT's three Mesa rows held both
  the Elliot Road campus, open since 2022, and the land at Pecos and Crismon roads
  bought in 2025 for a campus due in 2028. The new report is the mirror of `tracker
  duplicates`: it lists each such row with its sites, the citations that name each one
  and what they claim, and writes nothing — a person splits the row with `tracker
  logic rule-out` (a citation's claims, or with `blocks` its tranches), `tranches rule
  … elsewhere`, `rename` and `unalias`, and the row leaves the list once nothing the
  other campus's citations claim still stands. A site is what is left of a citation's
  name once industry words, places, company names and brands, codenames and building
  codes are taken out, plus the roads its location sentences give; a row is listed only
  when two sites never meet in one citation, one of them is a name rather than only a
  road, and each is named by two publishers or by an address. On the 2026-10-26
  snapshot it lists 14 rows, and read by hand all 14 hold two campuses or more; a first
  draft on name words alone listed 34, about 20 of them one campus under two names. The
  morning report prints its count under `tracker duplicates`'s. A figure the evidence
  gate left unconfirmed still helps tell the sites apart but is not shown: on
  production the first run listed ATL3's sites at "9,000 MW" and "40,000 MW", two
  misreadings no published number uses.
- **A reader can see which suppliers are being named on campuses for the first time,
  across the whole portfolio or one company's campuses** (`tracker/parties.py`
  `newly_named`, `NEW_DAYS`; `tracker/vocab.py` `PARTY_ROLES_SUPPLYING`;
  `/api/new-parties` in `tracker/webui/server.py`; `new_parties` on `/api/company` and
  `/v1/companies/{slug}` via `tracker/company.py` `profile`; `NewPartiesPanel` in
  `app.js`; `tests/test_parties.py`, `tests/test_webui.py`, `tests/test_publicapi.py`).
  The client asked for "recently mentioned new suppliers" (2026-10-22). A campus's own
  page already marked a party first cited in the last 30 days as new; nothing answered
  the same question across campuses. Updates now has a *Newly mentioned suppliers*
  section over the page's own window, every campus tracked, and each company page the
  same list for its campuses: one entry per company however many campuses named it,
  each campus with the role, date, sentence and article, a role that has ended left
  out. It opens on suppliers — contractors and utilities — because with every role at
  once each newly reported campus's own developer, owner and operator bury them;
  customers are one tap away with their count, as a new tenant is a demand signal. A
  company named only under a role its sentence does not support (a bank filed as a
  contractor) waits behind a 待确认 button. On the 10-22 copy of production the last
  30 days name 174 suppliers (80 as contractors, 95 as utilities, one as both), 68 with
  a confirmed role and 137 on campuses already tracked; it reads in five statements
  whatever the fleet's size, about 0.3 s, and is cached until the database changes.
- **`tracker unalias KEY --why` undoes a wrong fold for the next reading**
  (`tracker/cli/duplicates.py`; `tests/test_operator_tools.py`). A merge leaves the
  folded campus's key pointing at the survivor, so every later article about it is
  filed there. Related Digital's 1 GW data center at South Works was folded into the
  Illinois quantum park on the same land on 10-17 and could not get its own row back.
- **A figure that breaks a relationship the tracker guarantees is never published**
  (`tracker/invariants.py` `enforce`, `HeldBroken`, `campus_breaks`; `tracker/upsert.py`
  `upsert_record`; `tracker/ingest/crawl.py` `run`; `tests/test_write_checks.py`). Step
  4.6 of the client plan. Running never above planned, a campus's capacity lines adding
  up to it and what it delivers never above its total were checked across the database
  after the fact; now the last thing a write does is check them for that campus, and a
  write that would break one is refused — the crawl rolls back that one record, counts
  it in the summary as "refused: would break a held relationship", names the campus in
  the log, and leaves the article to be read again after the fix. A re-derive logs
  instead of refusing, since the row is already published. On the 10-21 evening copy
  of production no campus breaks a held relationship, so nothing would have been
  refused.
- **The morning report says how each relationship moved overnight** (`tracker
  invariants --record`, migration 0046 `invariant_tally`, `scripts/overnight.sh`
  report). After `logic check`, the loop records how many campuses break each
  relationship and by how many megawatts, and prints each beside the night before —
  `tranches_once 113 (80,410 MW) -2, -1,200 MW`, or `unchanged` — so rulings landing and
  new double descriptions arriving are visible day by day. First counts on the copy:
  tranches describing a campus twice 113 (80,410 MW), tranches tied to no facility 70
  (27,286 MW), live tranches past the running figure 19 (4,440 MW), a tranche larger
  than its campus 1 (420 MW), announced after expected online 4.
- **A campus's page lists the relationships its sources do not yet close** (the project
  payload's `relations`, `tracker/webui/dataset.py`; the fold under *Capacity by
  tranche*). Each in a sentence, with what breaks it there; none changes a figure.
- **Every statement every source makes is one table, and can be downloaded** (`tracker/
  facts.py`, migration 0045 `fact`, `tracker facts`, `tracker export facts`, API `GET
  /v1/projects/{id}/facts`, `tests/test_facts.py`). Step 4.5, the client's "every
  channel in one table, the relationships defined, the data classified". A campus
  figure, a tranche's figure, a company's role, a milestone and an obstacle used to sit
  in five shapes; each is now one row with the same columns — what it is about, the
  value as stated and as a number, its unit, when it was true, the sentence, the
  citation, how far it can be trusted (confirmed, directory, derived, inferred,
  unconfirmed, ruled out) and whether it is the value the page shows. It is a cache,
  rebuilt from the sources whenever a campus is written and by `tracker init`, and read
  by nothing that decides a value. 59,273 statements on the 788 campuses of the copy.
- **A role that has ended is recorded, and the former party is nobody's buyer**
  (`tracker party list | end | resume`, migration 0044 `party_tenure`, `tracker/
  parties.py` `end_role`, `former_customer`, `current_customer`, `tests/test_tenure.py`).
  Step 4.4. Sources go on naming a tenant after it has gone — Cyxtera at Prime's
  Comstock campus, whose lease was rejected in its 2023 bankruptcy, was still credited
  the campus. A person records when and why a role ended (with who decided); it holds
  through every re-read and moves with a merge. The party stays on the campus's page
  under *Former* as evidence of which campus this is, and every reader of "who buys
  this campus now" skips it: Capex, the campus's tranches, the page's header and
  summary (*formerly for …*, *none now*), its company page, a watch, the open-obstacle
  scan behind delay risk, and the AI briefing. The API's party rows gain `ended_on` and
  `ended_reason`. No role is ended on production yet.
- **Companies are records, not strings** (`tracker/companies.py`, migration 0043
  `company`/`company_alias`, `tracker company [show | alias | unalias | rename |
  parent]`, `tests/test_companies.py`). Step 4.3. The key every row is filed under is
  unchanged; each key is now one record holding what a string could not — the name
  printed everywhere and who chose it, the kind of company (from the roster and the
  EDGAR list), its parent, and every spelling folded into it. A person can fold a
  spelling the rules miss (`company alias`), and it re-keys the rows it touches at once
  rather than at the next deploy; a parent puts *Part of* and *Subsidiaries* on the
  company pages without moving a figure. Company pages and the API's company answer
  gain the kind, the parent, the subsidiaries and the other spellings the campuses use.
  On the copy: 1,250 companies, every campus and party pointed at one, names as before;
  stored values and Capex (276,267 MW by buyer) identical under old and new code.
- **A campus's tranches nest, and are summed as the tree they form** (`tracker/blocks.py`
  `structure`, migration 0042 `block_nesting`, `tests/test_blocks.py`). Step 4.2 of the
  client plan's master data model. Sources describe a campus as a whole, again phase
  by phase, again building by building, one building under three names, and now and
  then another site altogether; summed as siblings those counted the same megawatts
  several times — 128 campuses on the 10-21 evening copy, 103,706 MW. Each tranche can
  now be *part of* another, *the same as* another, its *own part* of the campus,
  *superseded*, or *another campus's*. What the labels settle on their own is derived
  on every read and never stored: one tranche under several names (no confirmed figure
  in dispute, no two stated parents, never a range like "DC4-DC6"), a stated parent
  that is itself a tranche (not an "expansion" of it, which adds to it), and a
  campus-wide tranche equal to the cited total that its parts fit inside. A tranche
  counts what its parts add up to, or its own figure where that is larger — the
  remainder nobody broke down — and one set aside is named on a line of its own
  beside the total, together with anything ruled part of it. On the copy the free rules alone settle 15 campuses and take the
  double count from 103,706 to 80,833 MW; one stored figure moves at the next
  re-derive (Elk Grove's running 15.5 → 12 MW: a 3.5 MW lease inside a 12 MW
  building), and Capex moves 210 MW (Colossus: the 300 MW Anthropic lease sits inside
  Colossus 2, so Anthropic −210, the campus's own buyer +210). A ruling on a folded
  row moves to the survivor of a merge.
- **The nightly review nests what the labels cannot: `tracker tranches review`**
  (`tracker/nesting.py`, prompt `nest-v1`, `scripts/overnight.sh` phase *tranches*
  after *logic*, `--nest N`, default 20 a round, `tests/test_nesting.py`). One model
  call per campus whose tranches still do not add up, worst first by the megawatts at
  stake, showing every tranche with its figures, its stated parent and the sentences
  quoted for it. A ruling is kept only when it names tranches that exist, would not
  make one part of itself, is at least 65% sure, and leaves a person's ruling alone;
  the model's rulings on a campus are replaced by its next review of it. A campus
  still open afterwards is remembered with a hash of its tranches (`declines`, new
  kind `nest`) and not paid for again until they change. `--dry-run` measures at full
  cost and writes nothing. Each call may spend 24,000 tokens: at 8,192 the first
  rehearsal on a production copy had 6 of 12 replies cut off mid-reasoning, and the
  prompt now asks for brief reasoning and one relation per tranche. On that copy the
  six that answered settled three campuses outright (CyrusOne Freestone, Pecos, Sulphur
  Springs) and took the double count from 80,410 to 67,322 MW, with no buyer's Capex
  figure moving.
- **A person's hand on it: `tracker tranches`, `show`, `rule`, `undo`, and the project
  page** (`tracker/cli/tranches.py`, `POST /api/admin/tranches/rule` and `/undo`). Bare
  `tracker tranches` lists the campuses still open with what is at stake; `show ID`
  draws one as its tree with who placed each tranche and why; `rule` and `undo` record
  or take back a person's ruling, which outranks the model's and every automatic rule.
  On the project page the tranche list is drawn as the tree — parts indented under
  what they are part of, *N set aside* listing what is in no figure and why — and an
  admin can rule on any line, or take a ruling back, from the same place.

- **The relationships between the figures are declared and checked: `tracker
  invariants`** (`tracker/invariants.py`, `tracker/cli/quality.py`, reader docs *How the
  figures relate*, `tests/test_invariants.py`). The first step of Batch 4 of the client
  plan, the master data model: the client asked for the data's 勾稽关系 to be defined
  clearly (A4). Ten relationships between a company, its campuses and their tranches,
  each a sentence in English and Chinese, a level, and a check that names every campus
  breaking it with the megawatts involved. Four are *held* — running ≤ planned, a
  campus's lines add up to its total, delivering ≤ total, a company = the sum of its
  campuses — enforced on write, so a break is a bug; six are *reported*, what the
  published sources do not yet close. On a copy of production the held four hold
  (two were broken until the two fixes below) and the reported ones measure the
  missing hierarchy: 124 campuses whose tranches describe them twice (102,286 MW),
  77 with tranches tied to no facility (29,908 MW), 17 whose live tranches exceed the
  campus's running figure, 15 with a tranche larger than the campus, one phase
  behind its tranches, four online dates before the announcement. Free and read-only;
  `--json` for the machine-readable report.

- **A project's page is rewritten for reading: a summary first, sections in an
  investor's order, the low-value ones closed** (`tracker/webui/static/app.js`,
  `tracker/webui/static/app.css`, `tracker/webui/dataset.py`, `tracker/supply.py`,
  reader docs *A project's page*, *Company pages*, *Release notes*, *Tour*, *Numbers and
  dates*, *Glossary*). The client's review of 2026-10-21 found the page "very long, with
  many modules" and asked which of it matters for investment and how to show it; it also
  found the twelve fields "tabulated", narrow values taking tall rows, and the page loose
  and hard to read (batch 3 of the plan). The page now opens with **six figures** —
  planned, running, still to come and when, expected online, delay risk with its first
  reason, and investment with its cost per planned MW — then the buyers (all of them;
  several named means Capex credits none), operator, utility, what to watch for, the
  biggest obstacle and how well the row is sourced. Each figure answers a hover with
  its sentence, as the table does. Below it: capacity by tranche (the first twelve
  sections, then *show N more*), who is involved, **delay risk and obstacles** (every
  reason, then the obstacles **one line each**, the sentence when a line is opened,
  resolved ones folded away, and the model's inferred analysis), and **fields and
  evidence** — the twelve fields as **two columns of one-line facts**, named in English
  and Chinese with their tier; opening a field shows its sentence, its source, its
  stored name and every rival claim with why one was kept. *Progress and timeline*, *In
  context* and *Citations* start closed; a heading opens or closes its section and the
  page remembers the choice in the browser, while a jump from the section bar opens a
  closed one for that visit only. Measured at 1,456 px on a copy of production, the page
  is 60–66% shorter: Abilene 12,228 → 4,190 px, Hyperion 10,788 → 4,026, NTT Gainesville
  7,917 → 3,134, Englewood 6,224 → 2,486. The summary decides nothing in the browser:
  `dataset.project_payload` now carries the campus's delay risk (`supply.delay_risk`),
  its buyers (`parties.named_buyers`), what is still to come and when
  (`supply.still_to_come`, the company page's supply reading for one campus: its own
  date while the period is open, overdue when it is a suspected delay, else the next
  tranche's year) and its online date as the source stated it, so the project page
  cannot call a campus low risk while its company's supply table calls it high —
  `tests/test_surfaces_agree.py` holds them together, and `tests/test_webui.py` pins the
  section order and which sections start closed. The order is our reading of what an
  investor looks at first, held in one list (`PAGE_SECTIONS`) so the client's review can
  move it.

- **The release notes end with this changelog, by month and week, loaded as it is
  read** (`tracker/webui/docsite.py`, `tracker/webui/server.py`,
  `tracker/webui/static/docs/docs.js`, `tracker/webui/static/docs/markdown.js`,
  `tracker/webui/static/docs/docs.css`, reader docs *Release notes*). Asked for on
  2026-10-21. The file is 585 KB and grows every day, so the docs never send it whole.
  The page loads an index of every change's title, heading group and the day it was
  written — 83 KB, 20 KB over the wire, against 220 KB for the whole file — and draws
  the history from it: a header per month, also listed under *On this page*, a card
  per week with its changes counted, and Added / Changed / Fixed headings within each
  week. A change's text is fetched when its row is opened, from a part of at most 15
  entries or 32 KB that its neighbours share; **Open all** reads a whole week. The
  headings carry no dates and everything sits under one `[Unreleased]`, so each change
  is dated by the commit that wrote its first line (`git blame`, in its author's own
  time zone); an install without the file's history lists the changes undated, by
  heading.

- **A company page reads in megawatts, and names the campus its near-term supply rests
  on when that campus could slip** (`tracker/supply.py`, `tracker/company.py`,
  `tracker/webui/static/app.js`, reader docs *Company pages*). The client asked for
  the company page by megawatts rather than project counts, and for a warning such as
  "one project is 30% of the next three years' supply and has a major delay risk". The
  four cards are now planned, running, under construction, and due in the next three
  years (with how much of that is at high delay risk); the campus count moves into the
  summary line. *Stage, in megawatts* splits the planned figure into running, under
  construction, planned or permitting, and still to come at operating campuses. A new
  *Supply* section files the capacity not yet running by the year each campus is due,
  this year and the next two, with overdue capacity — exactly the suspected delays —
  under this year in amber, and lists each campus with its share and a **delay risk**
  of high, elevated or low with the evidence: a passed date with nothing running, two
  slips, or an obstacle that stopped work is high; one slip, an obstacle that moved the
  schedule, or a date within a year with no construction reported is elevated; only
  quoted obstacles count. A campus that is a fifth or more of the window and at
  elevated or high risk is named above the bars — on a production copy, *Aligned's
  Conesville is 38% of this supply (600 of 1,596 MW), and is at high delay risk: its
  stated online date (Jul 2026) passed 81 days ago with no news of it running*.

- **A campus whose expected online date has passed with no news of it going live is
  flagged as a suspected delay** (`tracker/delays.py`, `tracker/logic.py`,
  `tracker/export.py`, `tracker/webui/dataset.py`, `tracker/webui/query.py`,
  `tracker/webui/server.py`, `tracker/company.py`, `tracker/webui/publicapi.py`,
  `tracker/webui/static/app.js`, the reader docs, `docs/workflows/logic.md`). The
  client asked for it, and nothing a reader sees said so: the one place the condition
  was worked out was `tracker logic check`. A project page now carries "Suspected
  delay — expected online Q3 2025, passed 385 days ago, no news of going live"; the
  Projects table has a **Late** column beside the phase, which sorts the most overdue
  first, and a **Suspected delays only** switch that says how many there are; a
  company page lists its late campuses and the capacity they hold; and the export and
  the API carry `suspected_delay` on every campus (export schema `tracker/10`; added
  to the API, nothing renamed). Late means the whole period the date names is over —
  "Q3 2025" is late from 1 October — the campus is not operational, paused or
  cancelled, nothing says it went live (no running capacity, no running tranche, no
  energisation reported on or after the date that was more than a forecast), and no
  tranche is still due later. One function decides it everywhere, `logic check`'s
  `past_its_own_date` included, so the console and the command line cannot disagree.
  On a production copy on 2026-10-20 both say 22 campuses holding 4,559 MW planned,
  the largest Riot's 1,000 MW Corsicana facility, due October 2023. The command line
  used to say 11: it hid 16 campuses whose only dated tranche had slipped behind that
  tranche's own finding, and flagged 5 that were already running at least in part.
  The finding's sentence no longer counts days: a finding the agent could not settle
  is held back on a hash of the question, and a count that changed every midnight
  made it a new question every night, asked again at full price.

- **Operator tools for untangling two sites read as one** (`tracker rename`,
  `tracker logic rule-out ID blocks`, `tracker/cli/duplicates.py`,
  `tracker/cli/logic.py`, `tracker/blocks.py`, `tracker/upsert.py`,
  `docs/workflows/logic.md`, `README.md`). Found fixing three rows by hand on
  2026-10-21. A row keeps the first name a source gave it, and Prime's #6 was "1231
  Comstock" — a building still only proposed — while holding the 9 MW already built at
  1111 Comstock; `rename` changes the display name with the reason in the notes, and
  re-keys nothing. And an article about another site that names its buildings left
  its tranches on the row: NTT's 2025 land purchase for a 216 MW second Hillsboro
  campus sat on the existing 126 MW one as planned tranches, with no way to take them
  off. `logic rule-out ID blocks --citation …` does, and the ruling survives a re-read
  of the article.

- **Rows that are not data centers are taken out, and kept out** (`tracker exclude`,
  `tracker/exclude.py`, `tracker/upsert.py`, `tracker/ingest/crawl.py`,
  `tracker/ingest/records.py`, migration 0041, `docs/workflows/sync.md`, `README.md`).
  A reading sometimes names a facility of another kind beside the campuses it is about:
  Industrial Info's round-up of "products for data centers" gave the database a Ford
  battery plant, a Corning cable plant and a Siemens switchgear plant, and SpaceX's chip
  fab and Crusoe's factory for modular data centers came the same way — five rows,
  about $19.5 billion of the investment total and no megawatts. `tracker exclude ID…`
  deletes such a row with everything hanging off it and records every key it could
  come back under (the key it was born with, the one it would be born with today, its
  aliases, its county's key when it also had a town), so neither a re-read of the same
  article nor a new story about the same plant creates it again; `--list` shows what is
  excluded and `--lift ID` lets one back. A new row whose name says fab, foundry,
  factory, manufacturing or plant with no data-center word beside it is refused the same
  way, so "Nebius AI Factory", a "data campus" at a generating station and "Imperial
  Valley Computer Manufacturing" are still created. Checked against all 721 production
  rows, that rule named those five and nothing else. Only an insert is ever refused —
  a row that exists keeps receiving its news — and the crawl summary counts what it did
  not create as "dropped: not a data center". Rehearsed on a copy of production: 721
  rows to 716, the investment total $2,049.0B to $2,029.6B, megawatts unchanged, nothing
  left behind in any table that hangs off a row. On 2026-10-21 the name rule learned
  generation — power station, generating station, substation, solar, wind farm, battery
  or energy storage, reactor — after Entergy's two power stations and a solar farm built
  to supply AWS in Mississippi turned up as three campuses with Amazon as the buyer,
  1,588 MW on Amazon's page; against every stored name it matches those three only.

- **A queued page no campus story can be in is set aside before it is read**
  (`tracker/ingest/screen.py`, `tracker/ingest/discover.py`, `tracker/cli/ingest.py`,
  `tracker/cli/sync.py`, `tracker/webui/catalog.py`, `docs/workflows/sync.md`). The
  night reads 600 queued pages, and some could never produce a campus: a PDF, which
  nothing here takes text from (of 384 read since August none produced a citation);
  Google's campus pages again in twelve translations; a stock-quote or stock-chatter
  page; a job posting; a directory's ZIP-code page; a page on a site that has refused
  every read; and, from a builder's own archive, a post about a place abroad or a post
  from before 2024 naming no place and no campus event. Each is now skipped with its
  reason, and asked again on every run, so a rule that is narrowed or removed gives its
  pages back. On the 2026-10-19 copy that is 284 of 5,924 queued pages; against that
  night's 594 reads it would have set aside 76, one of which had produced a citation.
  Each rule is narrower than the obvious one because the wider version cost campuses:
  old builder posts naming a town created the rows for Henrico, Los Lunas and
  Umatilla, and a directory's county and state pages cite about as often as the
  night's average. `tracker queue aside` shows what would go; `--drop` sets it aside
  now.

- **The crawl's summary counts the projects it drops for want of a company, a state or
  a place** (`tracker/ingest/crawl.py`, `tracker/ingest/records.py`,
  `docs/workflows/sync.md`). Each was only a log line, so the morning report could not
  say how much of what the model read could not become a row: 73 on the night of
  2026-10-19, 61 of them in the main crawl. The outcome table now shows "dropped: no
  company, state or place" when there are some.

- **Each builder is searched for news as a company, for campuses we do not hold**
  (`tracker/ingest/watch.py`, `tracker/migrations/0040_company_watch.sql`,
  `tracker/models.py`, `tracker/cli/sync.py`, `docs/workflows/sync.md`). The campus
  watch asks about the campuses the database holds, so it cannot hear of Microsoft
  buying land in a county with no Microsoft row. `tracker news` now also searches
  `"Company" "data center"` since the last search for every company with three or
  more campuses here, weekly, and for each one a reader watches, daily; the first
  search reaches back a month. Results pass the keyword filter and are read in the
  news watch's turn. About 20 searches a night. `--no-companies` skips it.

- **DC Pulse is walked every night** (`tracker/seed/feeds.toml`,
  `tracker/confidence.py`). A global project database -- 1,619 campus pages -- and
  208 dated articles that rewrite company announcements with links to them. It
  has no feed and its sitemap no dates, so it joins the nightly archive walk: its
  first walk queues only pages naming a campus we track, and after that the pages
  it adds are judged by the keyword filter. It is read as a directory, so it fills
  a field only nothing first-hand states, and never counts as a second source.

- **DeepSeek's Fetch tool reads a page our own clients were refused**
  (`tracker/ingest/fetch.py`, `tracker/config.py`, `tracker/spend.py`,
  `tracker/llm.py`, `docs/crawler.md`, `README.md`, `docs/design-decisions.md`,
  `.env.example`). The fetch ladder now runs: direct request, the browser-like
  client, the headless browser, then DeepSeek, which requests the page from its own
  servers and returns its text. Local TV and business sites put Cloudflare,
  CloudFront or Varnish in front of their articles and answer 403 to any client
  that is not a person's browser; of four such pages about Google's Chesterfield
  campus, DeepSeek returned WRIC's whole. It is never asked about a page
  `robots.txt` refuses us, a site marked closed never reaches it, and it is tried
  once a page. It is billed to the DeepSeek account, 5 yuan per 1,000 pages, so that
  account needs a balance even while the model calls go to OpenCode Go: the first
  "insufficient balance" stands the rung down for the rest of the run, with one line
  saying why. Each page is a line in the night's spend ledger, apart from the model's
  money. `TRACKER_DEEPSEEK_FETCH=0` turns it off.

- **The queue reads one copy of a story** (`tracker/ingest/discover.py`,
  `tracker/cli/ingest.py`, `tracker/cli/sync.py`, `docs/workflows/sync.md`). An
  article can be queued more than once under different addresses -- CyrusOne files
  every release under two paths, a story is syndicated to three sites, a search
  engine cuts a headline short, a page was already read through another outlet's
  copy -- and each copy was a model call for facts already in hand. After the news
  watch's first look, 159 of 6,646 queued articles were such copies (2.4%). Before
  the queue is read, a copy is now set aside with the address of the one kept:
  equal headlines (six words on one site, eight across two), a headline cut short
  that begins another, or the same page under another address. The copy kept is
  one already read, else a readable one with its full headline; if it fails or
  comes back thin, the others go back in the queue. `tracker queue duplicates`
  shows what would go.

- **The news watch: every campus is searched for news, on a schedule set by its
  stage** (`tracker/ingest/watch.py`, `tracker/migrations/0039_news_watch.sql`,
  `tracker/models.py`, `tracker/cli/sync.py`, `tracker/cli/_shared.py`,
  `scripts/overnight.sh`, `tests/test_news_watch.py`, `docs/workflows/sync.md`).
  Meta's own "Kuna, we are online!" (2026-09-03) reached the database on 10-17, by
  accident: the research that fills a row asks only what it is missing, and stops
  asking once it is full, so nothing ever asked whether a campus had gone live.
  `tracker news` asks each campus what has been said since it was last looked at —
  one dated news search for its company and its town, county or name — daily while a
  campus is being decided or built, every three days once it operates, daily for any
  campus of a company a reader watches. A campus's first look reaches back a year,
  with a second search for the words its stage is waiting on ("online", "energized",
  "delayed"); 300 a night get one, largest first, so the whole database is caught up
  in two nights (`--all` does it at once). Results that pass the keyword filter or
  name the campus, dated inside the window, are queued as `watch:#<id>` and read
  ahead of the backlog. No model is called; a search is about ¥0.007.

- **Builders' own newsrooms are read every night, without the keyword test**
  (`tracker/ingest/discover.py`, `tracker/seed/feeds.toml`, `tracker/cli/sync.py`,
  `docs/workflows/sync.md`). The 17 operator sitemaps were walked only by a hand-run
  `--deep` (last on 09-25), and through the keyword filter, which dropped every
  milestone post Meta writes ("Hello Tulsa", "Kuna, we are online!", "Montgomery,
  we're growing"): 34 of Meta's 64 posts had never reached the database, among them
  campuses with no row at all. `tracker discover` now walks every archive each night
  and queues only what it added since the last walk; on an operator's own
  data-center site that is everything new, with no keyword needed. The first walk
  of an archive catches up, queuing every post that passes the filter or names a
  tracked campus, from every year. Posts are dated from their address, not from a
  sitemap's site-wide edit date; media sitemaps are no longer walked. Added:
  Google's data-center site, Aligned, EdgeCore, Crusoe, Nscale, Flexential, and
  Microsoft's community site; repaired: Microsoft's newsroom feed (dead since
  2025-05), Google's (now its infrastructure category), Amazon's (its corporate
  news, not the AWS product blog); closed with the date measured: NTT (robots.txt,
  and redirected abroad), Prime (Cloudflare challenge). A third-party archive's
  first walk queues only pages naming a tracked campus: it was swept under the old
  filter already, and the new one would have queued 1,700 of its old pages.

- **Discovery remembers everything it saw, and `--rejudge` reapplies a revised
  filter** (`tracker/ingest/discover.py`, migration 0039 `seen_url`). A dropped entry
  used to leave no trace, so a miss could not be counted or undone. Every entry is
  now kept with its verdict — queued, already known, dropped (and by which term), or
  listed on a newsroom's first walk — and `tracker discover --rejudge` queues what a
  changed filter would now keep.

- **The morning report says how the news came in** (`tracker/ingest/desk.py`,
  `tracker/cli/sync.py` `news report`, `scripts/overnight.sh`). Per source: entries
  seen, kept, read, and how many changed something; the median and 90th-percentile
  delay from publication to the database; and a line when no discovery ran, when a
  feed's newest entry is over 45 days old, when fresh news is still waiting, and
  when search credit will not last a fortnight (Serper's balance is read directly).
  Every URL the research finds is labelled with the harvester that found it
  (`enrich:search`, ...); 178 of about 205 on 10-17 carried no label.

- **A public status page on its own hostname** (`tracker/webui/statussite.py`,
  `tracker/webui/server.py`, `tracker/webui/assets.py`, `tracker/config.py`,
  `tracker/cli/serve.py`, `tracker/webui/static/pages/`,
  `tracker/webui/static/public/status.html`, `tests/test_public_sites.py`,
  `docs/console-and-export.md`, `.env.example`). It says whether the console, the
  API and the docs are answering — checked through the internet every five minutes,
  90 days of daily bars — whether last night's update finished, stopped at a
  ceiling or was cut off, and when an article was last read. A stretch with no
  checks counts as downtime for every address and is named a restart when the
  machine booted inside it, so the page cannot report its best day on the day the
  server was off. An operator adds explanations with `tracker status note`. English
  and Chinese, light and dark, never indexed; the reader docs link it as
  `{{status}}`.

- **A hostname the server does not serve is sent to the console**
  (`tracker/webui/server.py`, `tests/test_public_sites.py`,
  `docs/console-and-export.md`). A public map ran on its own hostname for a day
  before moving into the console (below); its DNS record still reaches the server,
  and was being answered as the console — the sign-in page, and its cookie, under
  a name that is not the console's. Any name that is not one of the server's sites
  now gets a temporary redirect to the same page on the console. Addresses and
  `localhost` are left alone, so the deployer's own check is unaffected.

- **Admins switch API access on or off per account** (`tracker/migrations/0037_api_allowed.sql`,
  `tracker/models.py`, `tracker/accounts.py`, `tracker/apikeys.py`,
  `tracker/webui/server.py`, `tracker/cli/people.py`,
  `tracker/webui/static/views-account.js`). The admin page's account editor has a
  **May use the API** switch and the accounts table an API column; `tracker users
  edit --api/--no-api` does the same at the terminal. Switched off, the person's keys
  stop working at once — the API answers `403 api_access_off`, saying why — and
  they cannot make new ones, but nothing is revoked, so switching it back on
  restores the same keys. Sign-ups without an invite start with it off, like the AI
  panels; every existing account keeps the access it had.

- **A read-only public API, with keys readers make themselves** (`tracker/apikeys.py`,
  `tracker/migrations/0036_api_key.sql`, `tracker/models.py`,
  `tracker/webui/publicapi.py`, `tracker/webui/server.py`, `tracker/config.py`,
  `tracker/webui/static/views-account.js`, `tests/test_apikeys.py`,
  `tests/test_publicapi.py`). Programs can now read what a reader reads: campuses
  filtered, sorted and paged like the Projects table; one campus with every field's
  label, quote and source; its citations; a company; capex by buyer; and the key
  owner's watchlist news. It answers on `TRACKER_API_HOSTNAME` at `/v1/...` (and at
  `/api/v1/...` elsewhere), in JSON, with stable error codes and 60 requests a
  minute per key. A reader makes, names and revokes up to five keys on their Account
  page; a key is shown once and only its hash is stored, and disabling an account
  stops its keys at once. Nothing on the API writes. The reader docs gain an API
  section, in English and Chinese, with a reference for every endpoint.

- **A documentation site for the people who read the console, in English and
  Chinese, replaces the Help view** (`tracker/webui/docsite.py`,
  `tracker/webui/docs/`, `tracker/webui/static/docs/`,
  `tracker/webui/static/public/docs.html`, `tracker/webui/server.py`,
  `tracker/webui/assets.py`, `tracker/config.py`, `tests/test_docsite.py`). The old
  Help page was one screen, and half of it described pages and buttons that no longer
  exist. The new site has 26 pages in four sections: getting started, every page of the
  console, how to read the data (where a value came from, confidence, tiers, phases,
  numbers and dates, empty fields, duplicates), and methodology and reference (sources,
  the nightly update, a field dictionary, a glossary, known limitations, an FAQ and
  release notes). It has a sidebar, an on-page contents list, previous and next links,
  search across both languages, a language switch, light and dark themes, and works on
  a phone. It is public: no sign-in is needed. With `TRACKER_DOCS_HOSTNAME` set, that
  hostname serves only the docs; otherwise they are at `/docs/`. `/help`, the
  console's **Help** button and a link on the front page all lead there. Pages are
  Markdown files edited in the repo and shipped by the usual push; the browser renders
  them, so the Python side only serves files. See `docs/console-and-export.md`.

- **Every company has a page, and names across the console lead to it**
  (`tracker/company.py`, `tracker/company_logo.py`, `tracker/dedup.py`,
  `tracker/webui/server.py`, `tracker/webui/static/app.js`,
  `tracker/webui/static/views-monitor.js`, `tests/test_company_logo.py`,
  `tests/test_webui.py`). A watchlist entry like "Microsoft" (twenty campuses) led
  nowhere. `/companies/<slug>` now shows the company's mark, its website, what it
  builds and where it is a tenant, its campuses biggest first with their stage and
  capacity, which states and phases they are in, and what was reported about them
  in the last two months, with a Watch button. Campus and company names on the
  Monitor list, Monitor cards and a project's header link to their pages. Campuses
  are matched the way a watch on the same name matches, so the page and the watch
  cannot disagree. The logo is the company's own site icon: the website comes from
  the cited domain that carries the company's name (a short hand-kept list covers
  Meta, Amazon and the other big tenants, which are cited only through their
  landlords). The console's server fetches it once and caches it for 30 days, and
  the page shows initials when there is none.

- **A project's citations have their own page** (`/projects/<id>/sources`). The
  project page shows the first five and links to the rest. Fairwater cites 54
  articles, which had buried everything under them.

- **A public page for publishers who find the crawler in their logs**
  (`docs/crawler.md`, `.env.example`). It covers what dc-tracker requests, how often,
  how it behaves on a refusal or a challenge, what it keeps, and how to have it slowed
  or stopped. The User-Agent is meant to link to it. (The two gaps it first admitted,
  `robots.txt` only on the browser path and no `Crawl-delay`, were closed the same day; see below.)

### Changed

- **The nights read more: the queue, both enrich passes and the two re-reads each take
  half as much again** (`tracker/overnight.py` `Options`; `README.md`;
  `docs/workflows/enrich.md`; `tests/test_overnight.py`).
  - **Why:** Go's own usage put the account at 31% of its month with nine nights
    left. The nights were stopping at their fixed point with work done and ceiling
    unspent, ¥12–16 against ¥16.09, so a larger ceiling alone would buy nothing.
  - **New defaults:** 45 campuses on 180 articles for the pipeline pass, 75 rows on
    300 articles below T2, 1,350 queued articles, and 180 each to re-read and
    re-check.
- **The nightly money ceiling is read from OpenCode Go's own usage**
  (`tracker/spend.py` `read_go_usage`, `parse_go_usage`, `go_allowance`,
  `cycle_start`, `NIGHT_MAX_CNY`; `scripts/overnight.sh`; `README.md`;
  `tests/test_cost_controls.py`).
  - **Why:** the ledgers price calls exactly as Go does: $10.04 for the week Go put at
    25% of $40, measured 2026-10-31. But they cannot see other work on the same plan,
    and they spread the budget over a rolling 30 days, while Go's month resets and
    keeps nothing. A quiet first fortnight therefore left 69% of the month to lapse.
  - **What changed:** tonight's ceiling comes from Go's usage endpoint, through the
    same key. It is the smaller of two rooms, spread over the nights left before
    Go's month resets: what is left of the tracker's 85% by its own ledgers, and
    what is left of 95% of the whole account in the month and in the week.
  - **Limits and fallback:**
    - The per-night cap rises from ¥24 to ¥45, a sanity bound now that the week and
      the five hours come from Go itself.
    - When Go cannot be read, the ledger-only ceiling stands in as before.
    - The night's log opens with the ceiling and where it came from.
- **The nightly loop's money ceiling follows OpenCode Go's $100 month**
  (`tracker/spend.py` `GO_MONTHLY_USD`, `NIGHT_MAX_CNY`; `tracker/overnight.py`;
  `README.md`; `tests/test_cost_controls.py`).
  - **What changed:** the flash plan's allowance rose from $80 to $100 a month on
    2026-10-31. The tracker still keeps to 85% of it, now ¥603.50 over a rolling 30
    days (was ¥482.80), so a night gets ¥20.12 (was ¥16.09), less a seventh of any
    overspend.
  - **The per-night cap:** it rises from ¥20 to ¥24. Otherwise it would have trimmed
    the new share, and seven nights at ¥24 still sit inside 85% of Go's weekly cap
    as it stood on 10-18.
- **The nightly loop's decisions are now tested Python** (`tracker/overnight.py`,
  `tests/test_overnight.py`). The round loop, the stop rules, the ceilings, the
  counts and the morning report had no test that ran them; each now has one, and
  the log lines the public status page reads are constants that page imports, so
  rewording one can no longer break the page silently. `scripts/overnight.sh` keeps
  what must stay a shell process: the lock (the deployer recognises a running night
  by a process named `overnight.sh`), `--status`, the wait for a deploy, the spend
  ledger and the log. It passes a stop signal on, so a killed night is logged as
  cut off. The order of the phases is unchanged.
- **A crash or kill part way through a paid pass no longer throws away the answers
  already paid for** (`tracker/judged.py`). The obstacle and tranche passes held
  one transaction across 20-40 model calls, so a failure lost every answer and every
  record of what had been asked, and the next night paid again; they also kept the
  database locked the whole time. All six paid passes (duplicates, audit, risks,
  logic, tranches, enrich's settle and agent steps) now run through one shared loop
  that saves after each item, rolls back only the item that failed and carries on.
- **The paid passes ask several questions at once**, never two about the same row,
  so a night's model work finishes sooner for the same spend. With one worker (the
  local model, and the tests) it is the old one-at-a-time loop exactly.
- **A failed model call is held back for the rest of the night in every pass.** Four
  passes asked again at once, and two held an unusable reply for a month.
- **A contradiction the agent cannot settle stays open, asked again when its evidence
  changes or after a month.** It was written into the row as settled, which hid it
  for good, even after an article that settles it arrived. Rulings are still
  recorded on the row; existing notes are untouched. The night's open-findings count
  therefore no longer falls when the agent gives up on one.
- **An obstacle with no article to read is not re-asked every round**; it is asked
  again when the article arrives. The obstacle pass also stopped loading every
  citation and reading every candidate's article to choose its batch.
- **`tracker ingest crawl` is four commands, one per way of choosing what to read.**
  `ingest crawl --urls/--url` reads links you name; `ingest queue` reads what
  `discover` queued (was `--from-queue`); `ingest reread` re-reads what an older
  prompt extracted (was `--stale-prompt`); `ingest recheck` re-reads what the gate
  refused before its revision (was `--refused-before-gate`). Each takes only its own
  flags, where before another job's flags were accepted and silently ignored. The
  old spellings stop with exit 2 and name the command to run. What is chosen, in
  what order, and what is written are unchanged.
- **`sync` and the nightly queue read tidy the queue with one function**
  (`discover.prepare_queue`), committed before the queue is read, so a rule changed
  for one can no longer miss the other.
- **The free steps of each nightly round take about half the time** (on production's
  copy: a whole-table `backfill derive` 27 s to 17 s, `clean --snapshot` 21 s to 9 s,
  the round's three counts 22 s to 9 s; one round's free work about 150 s to 85 s).
  The database each step leaves and everything it prints are unchanged, checked by a
  full-table dump. Rows are read once per sweep instead of once per pass, each
  source's claims are parsed once instead of once per field, and company and fact
  lookups no longer repeat. The loop takes its counts from `quality.night_counts`,
  which loads the rows once for all three.
- **The first round places new rows on the map once instead of twice**, and the
  night's snapshot is verified and taken by the same code as `scripts/sync_db.py`
  (`tracker/db.py` `take_snapshot`). The counts and the snapshot read the configured
  database rather than always `data/tracker.db`.
- **Every model call is recorded, the console's and hand-run commands' included, and
  the month's share counts them** (`tracker/cli/_shared.py` `_daytime_ledger`;
  `tracker/spend.py` `monthly_budget`; README; `scripts/overnight.sh`;
  `tests/test_cost_controls.py`). Only the nightly loop kept a spend ledger. A command
  run by hand and the console's AI panels recorded nothing, so the tracker's 85% of
  the OpenCode Go month held back ¥1 a day for them on a guess. Each such process now
  appends to `data/runs/daytime-YYYYMM.spend` beside the nights' ledgers, never over
  a ledger the loop has named, and the nightly allowance reads them all. A busy day
  comes out of the next nights, and the guess is gone: ¥482.80 a rolling month,
  ¥16.09 a night.
- **The nightly loop spends a fixed share of the month, and reads more to fill it**
  (`tracker/spend.py` `allowance`, `monthly_budget`, `read_all`, `allowance` command;
  `scripts/overnight.sh`; README; `tests/test_cost_controls.py`,
  `tests/test_overnight.py`). OpenCode Go allows $80 a month on the flash model, and
  other work shares the plan, so the tracker keeps to 85% of it: ¥452.80 over a
  rolling 30 days, after ¥1 a day held back for the console and hand-run commands,
  which no ledger records. Each night's ceiling is a thirtieth of that, ¥15.09, less a
  seventh of whatever the last 29 days spent over their share. It used to be a flat
  ¥15 that no night reached: from 10-19 to 10-25 the loop spent ¥9.47-12.86 a night,
  about 60% of the allowance, and stopped with seven hours to spare. So it now:
  - enriches 80 campuses on 320 articles a night (69% of campuses still lacked a
    basic field);
  - reads 900 queued articles;
  - re-reads and re-checks 120 each.

  Unspent money is not carried over. Tried on the real ledgers, that ran four weeks
  above the share on October's savings, then left two nights with nothing to spend.
  Simulated over 120 nights on the 10-25 ledgers, no 30 days exceed ¥452.80 (85% of
  $80 with the daytime allowance), and no night falls below ¥15.09. More enriching
  means more web searches, from the prepaid credit (31,902 left on 10-25, about 24
  nights at the new rate).
- **Where a figure came from is now read from the master data table, so the download
  and the page cannot disagree** (`tracker/facts.py` `Statements`, `follow`,
  `drifted`; migration 0048 `fact_claim`; `tracker/export.py` `to_json_object`,
  `fetch_projects`; `tracker/gaps.py` `Said`, `FromCitations`; `tracker/webui/
  dataset.py`, `query.py`; `tests/test_facts.py`). Step 4.5 of the client plan, its
  second half. Each field's label and sentence, the list of every other claim and why
  one was kept, the 待确认 reasons, the API's `fields`, the export's evidence and the
  table's "quoted only" filter all read the statements `tracker export facts` and
  `/v1/projects/{id}/facts` download, instead of re-reading each citation's notes.
  Nothing a reader sees changed: on the 10-22 copy of production, all 780 campuses'
  API answers and project pages are identical before and after. To make that possible
  a campus statement now keeps its value exactly as written (300 stays 300, 300.0
  stays 300.0) and whether its citation listed it as quoted, as 待确认, or both (a
  ruling takes a quoted claim out without unquoting it). And because a page reading a
  copy is wrong whenever a write forgets to refresh it — six kinds of write did: a
  role ended or resumed, a company spelling folded or unfolded, a publication date
  learned, a backfill rewriting a claim's scope or a gate's verdict, an obstacle or a
  milestone refiled by hand — the copy no longer depends on each write remembering:
  every campus a transaction touched is rebuilt when it commits. The citations' own
  notes stay, and `tracker show` and the nightly checks still read them, until the
  last step of the plan retires them.
- **The tranche rules, the drift check and Capex read the campus's tranche tree**
  (`tracker/logic.py`, `tracker/capex.py`, `tracker/invariants.py`, workflow page
  *logic*). `blocks_may_double_count` no longer reports a pair the structure relates,
  and a phase a ruling placed is not `block_label_ambiguous`; the drift check and the
  stored-against-evidence rule read the same tree `reconcile` fills a campus from.
  Capex credits buyers up the tree — a tranche naming a buyer holds its own quoted
  figure, less what tranches inside it credit to buyers of their own — so a
  campus-wide lease and the buildings inside it are credited once between them, and a
  buyer named on another name for a tranche carries over only with that name's own
  figure (Fermi's 222 MW lease naming AMD is not AMD's gigawatt). The invariants'
  remedies name the review and the rulings. Export schema `tracker/11` adds
  `sections[].within`, `.relation`, `.ruled_by`, `.ruling`, `.tranche`,
  `accounting.by_state` and three residual reasons; the tranche bar reads
  `accounting.by_state`, so the browser never sums tranches itself.

- **Capacity by tranche follows the project page's new layout** (`tracker/webui/static/app.js`,
  `tracker/webui/static/app.css`, reader docs *A project's page*, *Release notes*). Left
  out of the rewrite the same day and pointed out by the user: it was still a 30px
  headline over a five-column table whose rows ran to three lines with their notes,
  then seven reconciliation rows and two paragraphs. Now one card holds the headline and
  the state bar at the summary's size and one line per section, like the obstacles —
  state, name under its facility, what it delivers of what it holds, customer, *since*
  or amber *was due* — with "· N notes" opening the other names, an unsettled section,
  a figure two sources disagree on or an unquoted 待确认 capacity, and the arithmetic
  ("How the 1,200 MW adds up") and the utility's plant folded underneath. The figures
  are untouched: every one still comes from the server's accounting. Abilene's section
  goes from 1,496 to 843 px at 1,456 px wide, and its page from 4,190 to 3,540.

- **The test suite runs in parallel: about 70 seconds instead of five and a half
  minutes** (`pyproject.toml`, `requirements.lock`, `README.md`). Asked for on
  2026-10-21. Profiled first: 4,646 tests took 319 s in one process, 12 s of it
  importing and collecting, and no test dominated — the slowest is 5 s (every catalog
  command through the parser), the next are lock-contention and timeout tests at 3-5 s,
  and the console and terminal-interface files lead only by their size (`test_webui.py`
  51 s over 249 slow tests, `test_tui.py` 37 s over 30). So the saving is in running
  them side by side: `pytest -n auto` with pytest-xdist, now a dev dependency, passed
  twice on all 16 cores of the dev machine (74 s and 67 s) with nothing written to the
  checkout. It is not made the default in `addopts`, because a single test would then
  wait for sixteen workers to start.

- **A running campus with capacity still to come is read for delay risk on its
  evidence** (`tracker/supply.py`, reader docs *Company pages*, *A project's page*).
  Every operating campus used to read *low*, so Abilene — 421 of 1,200 MW running, two
  recorded slips and five open obstacles a source says moved the schedule — was low on
  its company's supply table. It is now read like any other while planned exceeds
  running, counting only slips to this year or later (a slip "to 2020" on a campus that
  has since gone live is history, not a forecast) and open, quoted obstacles; with
  nothing left to deliver it is low, as are paused and cancelled campuses. On a copy of
  production 16 operating campuses move: four to high (Colossus, Stargate Abilene, Riot
  Corsicana, Fairwater) and twelve to elevated.

- **The projects table fits the window and keeps its column names in view**
  (`tracker/webui/static/app.js`, `tracker/webui/static/app.css`, reader docs
  *Projects*). Reported 2026-10-21: on a 1,456-pixel screen the table ran 1,538 pixels
  wide inside a 1,387-pixel card, so a reader scrolled sideways, and because the card
  was a sideways scroller its header could not stay pinned either — the column names
  were gone a screen down. The default table now fits: fixed column widths measured
  against each column's widest header and value, the two names sharing what is left
  and cut with "…", town and state in one **Location** column, and the columns in
  reading order (who, where, how far along, how big, when) rather than ranked by how
  well filled they are, which had put State before Phase and Running before Planned.
  Its header now stays under the console's own as the page scrolls. On a narrower
  window the track strip, then the filled count, then the dates make room for the
  names; below about 1,070 pixels the table scrolls sideways in its own box again.
  The **All fields** view, twenty-two columns, keeps scrolling sideways with each
  row's number and name pinned.

- **The companies on a project page are names, not paragraphs, and new ones stand
  out; every tracked field is named in words** (`tracker/webui/static/app.js`,
  `tracker/parties.py`, `tracker/export.py`, reader docs *The project page*). From
  the client's review on 2026-10-21. *Who is involved* printed every party's full
  sentence under its name — Abilene carried 34 rows and some 1,170 words — when what
  a reader wanted was who builds, owns, occupies and supplies the site. It is now
  one line per role with each company as a name; hover or tap shows the sentence
  and the date a source first named it. A company first named in the last 30 days
  is marked *new* and listed again at the top under *Newly mentioned*, because a new
  contractor or tenant on a known campus is news. The inference rules are unchanged:
  a role nobody stated keeps a dashed outline, and one a sentence would not support
  stays amber with its reason. The twelve tracked fields were headed by their stored
  names (`mw_planned`); each now reads "Planned · MW" with "规划容量" beneath it, and
  the stored name in small type for whoever needs it.

- **A company page's megawatts are the Capex page's** (`tracker/company.py`,
  `tracker/capex.py`, `tracker/webui/server.py`, `tracker/webui/publicapi.py`,
  `tracker/webui/mapsummary.py`, `tracker/webui/static/app.js`,
  `tracker/webui/docs/`, `docs/console-and-export.md`). The page's planned and running
  figures were a raw sum that counted a campus stored twice twice, kept cancelled
  campuses in and credited the tenant of one building with the whole campus, so one
  company had different totals on different pages: on the 2026-10-21 copy Amazon read
  21,314 MW on its page against 29,614 MW on Capex, Microsoft 16,415 against 14,263,
  Meta 13,829 against 12,754. They are now the Capex page's own division of each
  campus, and those three equal their Capex rows exactly. A builder is also credited
  with the campuses it builds that name no buyer, which Capex files under "(no named
  customer)", so NTT, which has no Capex row, reads 1,444 MW where it read 1,844. Every
  megawatt is on exactly one company's page and the pages add up to the Capex total,
  271,716 MW; the map reads 263,696 MW, lower only by the buildings that, listed by
  buyer, sum past their campus. A line under the figures says which rule they follow,
  each campus that does not count in full says why, and a campus Capex credits to the
  company because a source names it the tenant is now listed — Fermi America's 11 GW
  Amarillo campus, which Capex credits to Amazon, is on Amazon's page for that reason.

- **A company reads as one company on every page** (`tracker/company.py`,
  `tracker/capex.py`, `tracker/feed.py`, `tracker/watchfor.py`,
  `tracker/webui/dataset.py`, `tracker/webui/query.py`, `tracker/webui/static/app.js`,
  `tracker/webui/static/views-map.js`, `tracker/webui/docs/`,
  `docs/console-and-export.md`). Every list printed a company the way its row's source
  spelled it, so one company read as several: on the 2026-10-21 copy 31 operators sat
  under 78 spellings — NTT under eight, Amazon under six — Capex named Amazon's row
  "Amazon Web Services" and Google's "Alphabet", and the watch picker offered NTT eight
  times, each entry covering a fraction of its campuses. Each company now has one name,
  the roster's when it is on it (`seed/operators.toml`), else the spelling most rows
  use, and the Projects table and cards, a project's header (with the source's own
  spelling beside it where that differs), the company page, the map, Capex, Updates
  and Monitor all print it. The watch picker offers each company once and still finds
  it by any of its spellings, and the table's search finds a campus by the name it
  shows: "amazon" finds the rows filed as "AWS".

- **A read about one campus lands on it, however the article spells it**
  (`tracker/ingest/enrich.py`, `tracker/keys.py`, `tracker/cli/ingest.py`,
  `docs/workflows/enrich.md`). Enrich reads for one row at a time and refuses to
  create rows, and where a reading landed was decided by an exact key — so on 10-19
  nine reads fetched for their own rows were thrown away ("laporte" against "La
  Porte", "boxminer io" three times, "poolside ai"), and the nightly re-reads refused
  ten more articles their own rows already cite. A record naming the same operator in
  the same state, at a matching town or county once spaces are ignored or at none,
  now goes to that row; a record naming any other campus is still refused.

- **A question is paid for once a night** (`tracker/declines.py`,
  `tracker/riskcheck.py`, `docs/workflows/duplicates.md`, `docs/workflows/logic.md`).
  An undecided pair, finding or obstacle is held back while the evidence it was
  judged on is unchanged — but rows gain citations all evening, so the evidence hash
  moved between rounds and the same question was asked again: Stargate Abilene's pair
  with its "Phase 2" twin three times on 10-19, four other pairs twice. Any look now
  holds for the rest of the night; changed evidence reopens it the next night as
  before. An obstacle check whose call failed outright (one came back empty four
  times, each a 10,000-token prompt) is held for the night instead of retried every
  round.

- **The news watch no longer queues a page no campus story can be in, nor local news
  about something else** (`tracker/ingest/watch.py`, `tracker/ingest/screen.py`,
  `docs/workflows/sync.md`). By 2026-10-19 the watch's first look had queued 125 such
  pages — 45 stock-chatter pages, 34 PDFs, 16 directory ZIP-code pages, 15 on sites
  that refuse every read — and the 42 tried produced one citation; the queue's address
  rules now refuse them before a result is judged. A result kept only because it names
  the campus is dropped when it reads as a game, an obituary, a killing or a restaurant
  and carries no data-center term: a New Albany football recap, a taqueria near MIT's
  Cambridge lab and a Tesla diner in Palo Alto had all been queued.

- **A page answered with a 429 waits for a later night instead of climbing the fetch
  ladder** (`tracker/ingest/fetch.py`, `docs/crawler.md`, `docs/design-decisions.md`).
  A 429 sent the page to the browser-like client, the headless browser and DeepSeek's
  paid fetch in turn, each one more request to a site that had asked for fewer: of 116
  pages that climbed on a 429, one was read. It is now a fetch error with no backoff
  and no climb, which the automatic retries take up on a later night.

- **Enrich reads the archives discovery walked that night instead of walking them
  again** (`tracker/ingest/discover.py`, `tracker/ingest/enrich.py`,
  `scripts/render_workflow_diagrams.py`, `docs/workflows/enrich.md`,
  `docs/workflows/sync.md`). The nightly loop's enrich walked all 28 archives an hour
  after discovery had: 101 requests on 2026-10-19 for the same bytes. Discovery now
  keeps each sitemap it fetched, and an archive sweep within twelve hours reads that
  copy, fetching only what discovery could not.

- **Applied Digital is read from its investor-relations press releases, not its
  newsroom's summary cards** (`tracker/seed/feeds.toml`, `docs/sources-and-feeds.md`).
  Its /insights/ pages are a headline, two sentences and a link to another outlet: of
  52 ever read none produced a citation, and on 2026-10-19 all 27 read were refused as
  "not an article". The press-release feed is dated, allowed by robots.txt, and every
  release on that host has read with the plain client.

- **SemiAnalysis is followed to its newsletter's feed** (`tracker/seed/feeds.toml`).
  The old feed has said nothing new since 2025-09-16, when the newsletter moved;
  newsletter.semianalysis.com/feed carries the twenty newest posts with their text up
  to the paywall. The feed keeps its name, so what discovery remembers of it carries on.

- **The night measures its progress from after the news, and folds duplicates before
  paying to read rows** (`scripts/overnight.sh`). The news adds rows and findings by
  design, so measured against the counts from before it the second round looked like
  no progress although it lowered all three: 10-19 declared a fixed point after two
  rounds with 7.4 hours and ¥5 unused. The counts are re-taken after the news and its
  twin check. And the per-round duplicate pass now runs before audit, risks and
  logic, which each pay to read one row: 12 of the 14 first-round logic findings were
  on rows created that evening, two of them merged away minutes later.

- **Every model call goes to OpenCode Go; DeepSeek's own key pays only for page
  fetches** (`tracker/config.py`, `tracker/llm.py`, `.env.example`,
  `docs/ingesting.md`, `README.md`, `tracker/spend.py`). DeepSeek's Fetch tool, the last rung of the fetch ladder, is
  billed to the DeepSeek account, so that balance is kept for it: the default for
  `TRACKER_RESERVE_WHEN` is now `always`, a Go key alone is enough to run model
  calls, and with no Go key a model call refuses rather than spend DeepSeek's
  balance. `low_balance` restores asking DeepSeek's balance first.

- **The night reads 600 queued articles, not 150** (`scripts/overnight.sh`). The
  news watch's first look and the first walk of the builders' archives left about
  6,600 articles in the queue on 2026-10-19. A read costs about ¥0.0075 and 40 took
  48 seconds on 10-18, so at 150 a night the backlog would have taken two months to
  clear, and at 600 it costs about ¥4.5 a night and takes about two weeks, inside
  the ¥15 ceiling.

- **A builder's post about a campus the database does not hold is read alongside
  the news watch's finds** (`tracker/ingest/discover.py`, `docs/workflows/sync.md`).
  The watch's first look at every campus queued about 5,000 results on 2026-10-19,
  about 350 of them recent enough to count as news, and the queue read them ahead of
  the 703 posts from builders' own sites about campuses the database has never held
  -- what Meta's "Hello Tulsa" is: none of those would have been read for two weeks.
  The feeds' news still goes first; then the watch's results, whatever their date,
  and the builders' posts take turns, each newest first.

- **The keyword filter matches whole words, and its bank is rebuilt to keep the
  news** (`tracker/ingest/discover.py`, `tracker/seed/feeds.toml`,
  `tracker/ingest/search.py`, `tracker/ingest/wiki.py`, `tracker/dedup.py`,
  `tests/fixtures/keyword_cases.json`, `docs/sources-and-feeds.md`). Every term was a
  plain substring, which threw news away both ways: "jobs" dropped "creating 100
  jobs", "stock" dropped Stockton, "summit" Summit County, "bitcoin" every
  crypto-mine-to-AI conversion. A term now matches whole words, and one ending in `*`
  the start of a word ("announc*"). The bank grew from about 90 terms to about 1,900,
  built and checked against production's own rows: of headlines that produced a
  project it keeps 604 of 614 (the old bank, 533), of URL-only pages that did, 1,938
  of 2,965 (old, 866), including every "Hello X" and "we are online" post Meta
  writes. A headline that names a tracked campus is kept even with no keyword;
  "county" no longer counts as a distinctive campus name (Meta's Utah County post
  matched Newton County), nor does a company's other name ("Facebook" in "Facebook
  Prineville Campus", filed under Meta, made 100 old Facebook posts news of
  Prineville). 345 headlines with their verdicts pin the bank in the tests. A
  `feeds.toml` from elsewhere needs its stems marked with `*`.

- **The night reads the news first, reads more, and may spend ¥15**
  (`scripts/overnight.sh`, `tracker/ingest/discover.py`, `.env.example`). Discovery
  ran last, so a host reset at 19:32 on 10-16 meant no discovery that day; it now
  runs first — feeds and archives, then the news watch, then the read — and the read
  is 150 articles, not 40, with the news watch's results and the newsrooms' posts
  read straight after the last two months' news and before the backlog, and the news
  itself read in turn across its sources, so one site that re-dates 60 pages cannot
  take 60 of the night's first reads. A date more than a day in the future no longer
  puts a page first. The model ceiling rises from ¥12 to ¥15 (OpenCode Go's DeepSeek
  V4.1 Flash allowance became $80 a month, about ¥18 a day), and the night may send
  2,000 web searches (`--search-cap`), all but 500 of them available to the news
  watch, so the research that runs later still has some.

- **The ledger prices the night at OpenCode Go's rates, and web searches have a
  cap of their own** (`tracker/spend.py`, `tracker/llm.py`,
  `tracker/ingest/search.py`, `tracker/config.py`, `tracker/agent.py`,
  `tracker/gapfill.py`, `.env.example`, `docs/ingesting.md`,
  `docs/workflows/enrich.md`). Since October every night's calls have
  gone to OpenCode Go, whose allowance is metered in dollars at its own rates, about
  6% above DeepSeek's: the ledger now prices at those, so the ceiling overcounts
  either bill and never undercounts. Web searches are prepaid credit, another bill:
  each is now a line in the same ledger, left out of the model ceiling and counted
  against `TRACKER_SEARCH_CAP`, which holds for the whole night rather than one
  command. A search the cap refuses is not a search that found nothing, so the
  research no longer records a field it was refused as looked for and unpublished.
  Daytime runs on OpenCode Go are now held at peak hours like DeepSeek's: the guard
  let them through on the belief that Go did not double its price, and it does, in
  the same hours.

- **A sitemap read as a feed keeps its newest entries**
  (`tracker/ingest/discover.py`). It kept the first 60 in file order, so the 1,234
  campus pages morethanjustparks changed on 10-14 were all past the cut. A day on
  which more than 25 of a sitemap's pages changed is a site-wide edit, not news:
  those pages keep only a date their address carries, so a directory's index pages
  (a state, a ZIP code) are not read first as news, as 60 of them were in a
  rehearsal.

- **The Map view is redrawn: national and state figures, stage toggles, and dots
  sized by capacity** (`tracker/webui/static/views-map.js`,
  `tracker/webui/mapsummary.py`, `tracker/webui/server.py`,
  `tracker/webui/static/app.js`, `tracker/webui/static/app.css`,
  `tracker/webui/docs/{en,zh}/map.md`, `tests/test_public_sites.py`,
  `tests/test_webui.py`). The design built for the public map replaces the old one
  and the public map is gone. The page now leads with the campuses, planned and
  operating capacity and states, counted the way the Capex page counts — paused,
  cancelled and suspected duplicates left out, which the old map's own counts did
  not do — and puts every state's figures in a table beside the map, whose card
  keeps the old one's 600px height. Each dot is coloured by
  stage and sized by one of five capacity bands, with a hollow ring where no size
  is published; a stage can be hidden, the map zooms to 10× with dots that keep
  their size, and a click still opens the campus. A suspected duplicate is drawn
  once. Removed with the old map: the 3D relief view (and three.js with it), the
  confidence and operator colourings, operator rings, and the campus list beside
  the map, whose rows are all in Projects.

- **Queued articles nobody can read are taken out of the queue instead of waiting
  at the back of it** (`tracker/ingest/discover.py`, `tracker/cli/ingest.py`,
  `tracker/cli/sync.py`, `docs/workflows/sync.md`). A page on a publisher that
  refuses every client, with no copy saved, can only fail; sorting such pages last
  stopped them taking crawl slots but left them queued for good: 627 of 1,893 on
  2026-10-14, inflating every queue count. The nightly crawl and `sync` now mark
  them skipped before reading the queue, and `tracker queue unreadable [--drop]`
  shows or does the same on demand. Nothing is deleted: when a publisher's weekly
  check finds it open again, its pages go back in the queue.

- **Every request asks the site's robots.txt first, and honours Crawl-delay**
  (`tracker/robots.py`, `tracker/ingest/fetch.py`, `tracker/ingest/discover.py`,
  `tracker/webui/article.py`, `tracker/company_logo.py`, `tracker/seed/feeds.toml`,
  `tests/test_robots.py`, `docs/crawler.md`, `docs/workflows/sync.md`). Only the
  headless-browser fallback used to ask. The plain clients, which make almost every
  request, relied on a hand-kept site list, and the crawler's public page had to say
  so in the same email that asks DCD and DCF for access. Now articles, feeds,
  sitemaps, the date check, the reader view and the logo fetch all ask first, read
  the RFC 9309 way: a 4xx means no file, and a 5xx or no answer means wait half an
  hour. A refused page costs no request and is neither retried nor escalated.
  `Crawl-delay` stretches the per-site gap, up to 60 seconds. Checked on
  2026-10-11: 43 of the 45 open feeds and sitemaps are permitted. The two refused
  are the Google News searches that carried DCD and DCF headlines, because
  `news.google.com` disallows `/rss/search`. Those two feeds now ask Serper's news
  API instead (`news_search` in `seed/feeds.toml`, `SerperProvider.news`,
  `discover.news_headlines`). That's a paid API, not a crawled page, at about $0.007 a
  night. It runs two searches over the past week: the news endpoint by the
  publisher's name, and the web endpoint on `site:datacenterdynamics.com/en/news`,
  which found 11 on-topic stories the news index had skipped. Each headline is
  still looked up once, and only readable copies are queued. Measured on
  2026-10-11: 22 on-topic DCD headlines and about 15 real copies from 20 lookups.
  DCF is thin in Google's index, with nothing on topic that week. Sponsored pieces,
  studio segments and job lists are dropped. A lead must share two words with the
  headline in its own title, not just its snippet. Company-profile stubs are
  skipped.

- **The relief map reads at a glance instead of being three towers.** Columns
  are flat-topped, one width band, and grow with the square root of capacity
  against the 95th percentile, capped a third above it. States are shaded by how
  many projects they hold, and the camera starts closer. The first version scaled
  against a fixed 1,200 MW, and with 5-10 GW campuses in the database a few columns
  stood ninety units tall over the other five hundred.

- **"Watch for" is now "Monitor", and the watchlist is edited there**
  (`tracker/webui/static/views-monitor.js`, `tracker/webui/static/app.js`,
  `tracker/webui/server.py`, `tracker/notify.py`, `docs/console-and-export.md`).
  The list editor sat at the top of Updates and pushed the changes below the fold.
  Monitor now opens on the list — one row per entry, with what kind it is and how
  many projects it reaches — above the obstacles; Updates keeps the entries as
  filter chips. `/watch-for` and `/api/watch-for` redirect or answer as before, so
  links in emails already sent still work.

- **The nightly loop does about three times as much** (`scripts/overnight.sh`,
  `tracker/seed/feeds.toml`, `tests/test_overnight.py`, `README.md`). After the cost
  fixes nights cost ¥1.76-2.75 against a ¥12 ceiling, so it was using a fifth of
  what it was allowed while 419 rows below T2 still had something worth searching
  for and 1,659 readable articles waited in the queue. Now it enriches 40 rows on a
  160-article budget (was 15 on 60), reads 40 queued articles for new campuses (was
  10), and takes 60 logic findings and 40 duplicate pairs a round (was 40 and 25).
  Three feeds the database nominated were added — colocationscout's permit reports,
  morethanjustparks' campus pages and GlobeNewswire's "data center" releases — each
  measured on one poll before it went in. Expected about ¥7 a night; the ¥12 ceiling
  is unchanged.

- **T2 no longer waits for facts nobody publishes** (`tracker/gaps.py`,
  `tracker/clean.py`, `tracker/ingest/enrich.py`, `tracker/cli/quality.py`,
  `tests/test_clean.py`, `tests/test_gaps.py`, `tests/test_enrich.py`,
  `docs/design-decisions.md`, `docs/workflows/enrich.md`). On 2026-10-05, 439 rows
  sat one tier short of T2 for nothing but an empty field, and the nightly enrich
  lifted about one a night: on 10-04 it read 60 articles for 15 rows and 0 gained a
  field T2 counts, because what they lacked — a campus's investment, its built
  megawatts — had not been published. Two changes, chosen by the operator:
  - **Built capacity is not asked of a site still under construction.** It is what
    is energized today, and a row merges to operational as soon as any source says
    any part is live, so a `construction` row has no figure anyone could print.
  - **A field searched twice with nothing published counts as answered** for T2. It
    reopens as soon as the row gains a citation, and every card still names it under
    the new reported condition `fields_published`. T2 now means complete as far as
    anything has been published.
  On a copy of production, rows at T2 or above went from 44 to 102. The tier, `enrich
  --t2`'s choice of rows and the coverage report share one definition
  (`gaps.t2_gaps`), so the loop stops paying to search for those facts again. No
  stored value changes.

- **One building's or one phase's figure no longer stands as the campus's while the
  campus's own is known** (`tracker/vocab.py`, `tracker/ingest/crawl.py`,
  `tracker/backfill.py`, `tracker/gapfill.py`, `tracker/upsert.py`,
  `tracker/logic.py`, `tracker/export.py`, `tests/test_building_figures.py`,
  `docs/data-quality.md`, `docs/workflows/sync.md`, `docs/workflows/enrich.md`).
  "The 36MW Hillsboro 3 data center", "initially offering 75MW" and "VA-2, a $225
  million two-story data center" were stored as campus totals, and because
  `mw_planned` and `investment_usd` take one claim, such a figure could displace the
  total outright; the 2026-10-01 audit found a building's $150M as a campus's
  investment. The stored sentence is now read for a building's name, number or code,
  or a phase word, next to that figure — never asked of the model — and wording
  about the whole site nearer to it wins, as does a building the row is named
  after. Such a claim is labelled scope `building` and fills the campus column only
  when nothing describes the whole site. It runs at extraction, on the agent's
  facts, and over stored claims in `tracker backfill scope`. On a copy of production
  it labelled 16 stored claims and moved two values; its use is mostly ahead. Exports
  mark the claim (`part`, schema `tracker/9`) and the console says "one building".

- **A directory, wiki or digest now only fills a field nothing first-hand states**
  (`tracker/confidence.py`, `tracker/upsert.py`, `tracker/blocks.py`,
  `tracker/conflicts.py`, `tracker/logic.py`, `tracker/export.py`,
  `tests/test_directory_sources.py`, `docs/design-decisions.md`,
  `docs/workflows/logic.md`). Facility directories such as servercountry.org,
  dchub.cloud and epoch.ai were weighted like any local paper, tied with one, and
  won on recency because a listing is re-crawled whenever anyone looks; the
  2026-10-01 audit traced a wrong campus capacity to a directory page giving one
  building's figures for the whole site. Some forty sites join Wikipedia on the
  tertiary list: their claims never displace a first-hand one, never corroborate it
  and never count as a dispute with it, so the conflict solver no longer spends a
  call on that contest. On a copy of production it moved 20 values on 19 rows
  (Project Rainier back to the 2.2 GW four reports give) and 37 confidence scores
  in both directions. The cost: six phases now follow an older "announced" or
  "construction" report over a directory's "operational", some plausibly wrongly.
  Exports carry the flag per claim (schema `tracker/8`) and the console marks such
  a claim "directory".

### Removed

- `scripts/settle.sh` and `scripts/resolve.sh`, earlier versions of the nightly loop
  that nothing called.

### Fixed

- **A campus that moved on after a pause is no longer held at the pause**
  (`tracker/upsert.py` `_resolve_ladder`, `_moving_again`, `_STOP_SAID`, `_Claim.quote`;
  `tracker/facts.py`; `tracker/logic.py` `_decided_by`, `why_decided`;
  `docs/workflows/logic.md` and `logic.svg`, `docs/data-quality.md`;
  `tests/test_upsert.py`).
  - **Why:** any report that a campus stopped beat every report that it progressed,
    whatever the dates. Joliet Technology Center (#2051) was pulled from a February
    agenda. Its annexation was approved in March and its rezoning in May, yet the
    night's recompute would have moved it from permitting back to announced.
  - **What changed:** a stop still beats older progress, and progress reported the
    same day. It gives way only when at least two publishers report a later stage than
    "announced" after the latest stop, in quoted first-hand sentences that do not
    themselves report a stop. The second publisher matters: #1529's one newer report
    said its approvals "have not been overturned", beside two stop-work orders.
    Tranche statuses keep the old rule. A conflict note now says when newer progress
    outranked a stop.
  - **Replayed on the 10-31 copy:** one stage moves against the old rule. #2051 stays
    at permitting, and #1529 stays paused. #48's note changes to the new reason, with
    its stage unchanged.
- **A campus reported halted twice is no longer lifted back to "construction" by a
  roundup published between the two reports** (`tracker/blocks.py` `lifting_blocks`;
  `docs/workflows/logic.md`; `tests/test_phase_lift_rulings.py`).
  - **Why:** the 10-30 rule compared a tranche with the *first* report that the campus
    had stopped. Sulphur Springs (#1449) was reported halted on 02-10. A roundup on
    02-19 still listed its first building as under construction, and the halt was
    reported again on 04-22 and 09-24. The roundup counted as newer news and kept the
    campus at construction.
  - **What changed:** a tranche is compared with the latest report of the stop.
    Replayed on the 10-31 copy, one row moves: Sulphur Springs becomes paused, as the
    draft answer key has it, and its $18B and 3 GW leave the capex totals.
- **A candidate twin the county check raised no longer takes its rows out of
  "complete"** (`tracker/clean.py` `twins_judged`, `_Shared.asked`, `_shared`; reader
  docs *Tiers*, en and zh; `tests/test_duplicate_detection.py`).
  - **Why:** the county pass keeps an unjudged pair out of no total — both rows still
    count — yet the tier check counted the pair at T1, "a possible duplicate nobody
    has ruled on", which drops a row to T0. Shipped on 10-30, it took 36 rows out of
    complete in one night, and the daily watcher read that as the data getting worse.
  - **What changed:** such a pair is an open question at T3 (`twins_judged`) and is
    settled when the nightly duplicate agent judges it; a row in one can be sound and
    complete. A pair that does hold a row out of a total still counts at T1. On
    production this returns 31 rows to complete, and at most 7 settled rows step down
    to complete.
- **One campus filed in two towns of a county under two companies is now compared,
  and Project Jupiter is no longer counted twice** (`tracker/capex.py`
  `suspected_duplicates` county pass, `_counties`, `_shared_figures`,
  `DuplicatePair.holds_rows_out`, `rollup`, `counting`; `tracker/dupresolve.py`
  `evidence_blocks_merge`; `tracker/prompts/duplicates-resolve-v3.txt`;
  `docs/workflows/duplicates.md` + `duplicates.svg`;
  `tests/test_duplicate_detection.py`, `tests/test_clean.py`).
  - **Why:** every pass compared rows sharing a town, a company, a tranche or a name.
    Project Jupiter was Oracle's row under Las Cruces and BorderPlex's under Santa
    Teresa — the same 2,450 MW and $165B in Doña Ana County — so it was never asked
    about, and capex counted it twice. Berry Hill ($100B) was missed the same way,
    one row's county reading "Danville and Pittsylvania".
  - **What changed:** rows of one county are compared when they also state the same
    investment ($100M or more), the same capacity (50 MW or more) or a distinctive
    name word; a county text naming several counts as each. On the 10-30 copy this
    raised 55 pairs. The 5 that also share a party, Jupiter among them, count against
    the totals at once: capex fell from $2,986B to $2,806B. The other 50 rest on
    place alone, so they go to the nightly duplicate agent but hold no row out of a
    total until judged, and only the agent that reads the articles may merge on them.
- **A dismissed plausibility check reopens when the figure it was given to changes**
  (`tracker/audit.py` `_dismiss`, `DISMISSED`, `JUDGED_TOLERANCE`, `judged_figures`,
  `settled_codes`; `docs/data-quality.md`; `tests/test_audit_resolve.py`).
  - **Why:** "the figure is right as it stands" settled its check forever, whatever
    replaced the figure. Astra North was dismissed on 09-30 for $475M of land, and the
    check stayed silent when a $20M community fund became the 2 GW campus's
    investment. 30 rows had a check silenced like that on 10-30.
  - **What changed:** a dismissal records the figures it was given to and settles the
    check only while they stay within 10%, so a campus judged genuinely enormous at
    9,000 MW is not asked again at 9,500. Dismissals recorded before this name no
    figures; each is asked once more, about 30 audit calls on the next night.
- **A tranche from an article ruled a misread no longer sets a campus's stage, and a
  cancelled campus is lifted only by a running building or newer news**
  (`tracker/blocks.py` `lifting_blocks`, `settled_phase`, `reconcile`;
  `tracker/gaps.py` `_phase_from_blocks`; `tracker/invariants.py`
  `_phase_not_behind_tranches`; `docs/workflows/logic.md`;
  `tests/test_phase_lift_rulings.py`).
  - **Why:** Digital Gateway read "under construction" over seven articles saying QTS
    had cancelled it. A 2018 article about QTS's separate Manassas campus had its stage
    ruled a misread, but the "under construction" powered shell it named stayed on the
    row and lifted the campus back up — a ruling strikes one field, and the tranche
    was another.
  - **What changed:** a planned or half-built tranche whose article's stage was
    ruled a misread lifts nothing (a running one still does, and `logic rule-out ID
    blocks` still takes a wrong article's tranches off outright); a campus the sources
    call cancelled or paused is lifted only by a serving building or by a tranche
    reported after the stop. A stage ruled *superseded* still
    lets its tranches lift — the article was right in its day, and counting those
    lowered five running campuses in the replay. On the 10-30 copy 11 campuses change:
    4 to cancelled (King of Prussia, Digital Gateway, Project Nova, AWS Calvert County),
    4 to paused, 3 down a step; with the county pass, capex goes to $2,772B and
    358.3 GW.
- **The test of where an installed `tracker` keeps its data now holds on macOS, where
  production runs** (`tests/test_config.py`
  `test_without_a_checkout_it_is_the_platform_data_directory`). It redirected the
  Windows and Linux data folders but not the macOS one, which hangs off the home
  directory. On a Mac it therefore read the real home, and it had only ever run on
  Windows. The suite's first run on the host found it. The code was right; the test
  now redirects the home directory as well.
- **A cancelled campus is no longer asked for an online date** (`tracker/gaps.py`
  `for_project`, `measure`; `docs/design-decisions.md`, `docs/workflows/enrich.md`,
  reader docs *Where a value came from*, en and zh; `tests/test_clean.py`,
  `tests/test_enrich.py`). A campus that will not open has no date to publish, yet all
  28 cancelled rows without one counted it as missing, the nightly research kept it on
  its list of things to search for, and the console showed it as missing rather than
  n/a. It is now not applicable, as built capacity is before anything is energized. A
  paused campus is still asked, since it may resume. On a copy of production no row
  reached T2 by this alone — every cancelled row still lacks another fact — so the
  complete count does not move; what changes is what the night spends searches on.
- **A database pull that fails part-way no longer leaves a copy of production behind on
  the host** (`scripts/sync_db.py` `pull`; `tests/test_sync_db.py`). The pull asks the
  host for a snapshot in its temp folder and copies it down; the snapshot was removed
  only after a successful copy, so every dropped connection left a whole one there —
  76 MB from 10-26 and 92 MB from 10-29 were found. It is now removed either way.
- **A season or a hedged year — "summer of 2025", "late 2028", "mid-2026" — is read
  as the whole year on every path, so a campus is never called late before that year
  is out** (`tracker/normalize.py` `_named_before`, `_HEDGE_THEN_YEAR`,
  `precision_in_quote`; `tracker/delays.py` `period_end`; reader docs *Numbers and
  dates* en/zh; `docs/workflows/sync.md`; `tests/test_date_precision.py`). A model
  writes such a date as one day inside the year: ECL TerraSite-TX1's "Phase 1 … will
  be complete by summer of 2025" came back from the overnight research agent as 1
  June 2025 with no precision recorded, which reads as June and is late on 1 July.
  The sentence beside the date now decides: a season or "early", "mid", "late",
  "the end of" before the year records the year, on the article reader's path and
  the agent's alike. A year now always ends on 31 December, wherever inside it the
  date sits; it used to run twelve months from the stored day, which for 1 October
  would have meant the next September. On the 10-28 copy `tracker backfill precision
  --apply` corrects 15 stored claims and 8 campuses' dates. The suspected delays stay
  the same three, and one campus whose "mid-2026" was read as July no longer awaits a
  go-live search before the year is out.
- **A campus no longer reads "delayed" because its date was stated more precisely, and
  a campus that has not opened can no longer read as fully running unchallenged**
  (`tracker/upsert.py` `_record_slippage`; `tracker/delays.py` `restates`;
  `tracker/logic.py` rules `restatement_recorded_as_delay` and
  `built_without_running_evidence`, `_drop_restated_delays`; `tracker/supply.py`
  `slips`; `docs/workflows/logic.md` and its diagram; `tests/test_upsert.py`,
  `tests/test_logic.py`). Microsoft SAT82 in Castroville (#1533) showed as both
  delayed and fully running on 2026-10-28; its own sources put construction in 2026
  and completion in June 2028.
  - **The delay** was a date moving from "2028" to "June 2028": a narrowing, which the
    milestone writer recorded as a delay worded "may be a more precise restatement".
    Only the delay-risk reader skipped it, by its wording; the project page, the
    table's delayed filter, Capex and the email all showed a delay. The writer now
    reads the old date at its recorded precision and records a delay only when the new
    date falls after the period the old one promised. March becoming September of one
    year still counts.
  - **The 16 such milestones** left on the 10-28 copy are found by a new check and
    removed for free in the nightly logic pass.
  - **The "running" capacity** was a directory page's "IT Load 51.54 MW", taken as
    built. A new check (an error) reports every planned megawatt recorded as running
    on a campus still due online, or only announced or permitted, with nothing else
    saying it runs; the nightly model reads the source and rules a misread figure out.
    On the 10-28 copy that was 6 campuses, SAT82 among them.
  - **Part of a plan running under a lagging stage** is deliberately not asked about.
    It was 14 of 20 such rows (Microsoft Cheyenne, Goodyear, Red Oak), and offering
    their running figures to a model to strike would remove correct data.
- **A row is no longer held below the "sound" tier for two tellings of one figure,
  which no command could ever clear** (`tracker/quality.py` `recency_inversions`;
  `docs/data-quality.md`; `tests/test_quality.py`). The same check as below also
  failed a row when an older article's 260 MW was kept over a newer one's 262 MW.
  Everywhere else the tool treats figures within 20% of each other as one figure
  told twice — the row's own conflict notes do, and so does the step that settles
  disagreements — so the check's remedy, `logic conflicts`, found nothing to settle and
  the row stayed failed for good. It now asks the same question they do. On the
  2026-10-28 copy that was 23 of the 60 remaining cases; rows at or above T2 go from
  343 to 359 and rows failing the check from 56 to 33, with no stored value moved.
- **A field nobody has published stays answered when the news watch attaches an old
  article, so the row keeps its T2 and the night stops paying to search for it again**
  (`tracker/attempts.py` `exhausted`, `published_since`, `Attempt.day`;
  `tracker/gaps.py` `unpublished`; `tracker/ingest/enrich.py`; `tracker/clean.py`;
  `docs/workflows/enrich.md` + `enrich.svg`; `docs/design-decisions.md`;
  `tests/test_attempts.py`, `tests/test_clean.py`, `tests/test_enrich.py`). A field the
  agent has looked for twice and not found counts as answered, until the row has
  something new — and "new" meant any citation the row gained. The news watch attaches
  articles every night, a year of them on its first look at a campus, so on the
  2026-10-28 copy of production 85 such fields had been reopened: 46 by articles
  published before the search that gave up on them, 13 by citations fetched no later
  than that search. The extractor had read every one and found the figure in none. Each
  reopened row fell out of T2, and because it was then a field or two short, the next
  night's T2 pass chose it first and paid for the same search: 18 of the 50 rows it
  would have chosen. A field now reopens only on an article published on or after the
  day of the last search, or an undated page fetched after it, which still covers the
  17 and 9 of the 85 that this kept open. On that copy, rows at or above T2 go from 319
  to 343, the re-asks among the night's 50 fall from 18 to 6, and their places go to
  rows nobody has asked about — 22 of the 50 are a week old or less, against 18.
  No model is asked anything to get there.
- **173 rows were held below the "sound" tier for a contest that never happened, and
  68 of them are complete** (`tracker/quality.py` `recency_inversions`;
  `tracker/clean.py` `REMEDIES`, `CONDITION_LABELS`; `tests/test_quality.py`).
  `tracker clean` fails a row when a value was chosen by the order the crawler read
  two articles rather than the order they were published. It read the `blocker`
  claims on citations as such a contest, but a row's obstacle is never chosen between
  claims: it is the most severe open obstacle on the row, and those claims are written
  and never read. That was 199 of the 259 cases on the 2026-10-28 copy of production.
  The check now skips `blocker` and `notes`, as the settle step always has. On that
  copy, rows at or above T1 go from 799 to 962 and rows at or above T2 from 251 to
  319, with no stored value moved. Each obstacle article the news watch attached could
  start one: over the three nights to 10-28 these false contests alone pushed 16 rows
  out of T2. The check's advice was wrong too: it named `logic resolve --auto`, which
  only re-derives a value its own sources no longer support, while an inverted value
  is exactly what they support. It now names `logic conflicts <id> --apply`, where a
  model rules which claim is the superseded one.
- **`tracker point` reads a page through the whole fetch ladder, like every other
  reading command** (`tracker/cli/enrich.py` `_point_ladder`; `tests/test_cli.py`). It
  read with the plain client alone, so a page the browser-like client or the browser
  gets past — a press release behind a firewall that fingerprints the connection — was
  recorded as unreadable. A refusal recorded now counts against its publisher when the
  nightly read decides which publishers refuse every read, so it has to be the ladder's
  last word.
- **A go-live check reads a late campus's listing pages again**
  (`tracker/ingest/watch.py` `relist`, `LISTING_STALE`; `tracker/ingest/discover.py`
  `deciding`; `docs/workflows/sync.md` + `sync.svg`; `tests/test_news_watch.py`).
  - The problem: a directory's page about one building changes as the building
    does, but a citation keeps what the page said the day it was read. NTT's VA10
    page on datacenterHawk said "under construction" on 09-15 and "Commissioned" by
    10-26. NTT Gainesville stayed a suspected delay on the old reading, because
    nothing read a cited page twice.
  - The fix: each go-live check queues the campus's own directory pages that are
    more than 30 days old, and they are read first, beside the search's results.
    What they now say counts as news of going live.
  - Searches still skip directories. Their listings disagree with the record often
    enough that only a page already cited for the campus is read. One listed DC
    Blox's first Conyers building as running in 2025, while the county said in May
    2026 it was being built.
- **A filing is dated by the day SEC filed it** (`tracker/ingest/edgar.py` `FilingDates`,
  `dates_of`, `parse_filing_url`; `tracker/ingest/crawl.py` `run`; `tracker/upsert.py`
  `upsert_record` `read_dates`; `tracker/dates.py` `_ask_sec`; `tracker backfill dates`;
  `docs/workflows/sync.md`; `docs/data-quality.md`; `tests/test_edgar.py`,
  `tests/test_dates.py`, `tests/test_ingest_crawl.py`, `tests/test_upsert.py`). A filing's
  page states no publication date, so none was ever found: on the 10-26 copy of
  production 172 of the 173 citations of sec.gov had none, and a citation with none is
  ranked as if it were published the day it was read. A 2019 10-K passed for this
  month's evidence in every rule that weighs evidence by its date — a claim a year older
  than a rival of the same standing losing on weight, "newly named" parties, the Updates
  page, the merge tiebreak if it is ever switched on. SEC does say when each was filed, and
  one request to it covers every filing a company has made, so the 172 (90 filings by 24
  companies) are 24 requests and a few more for older filings. The crawl now asks after
  the fetch and before the write, so the model's `ARTICLE_DATE`, the queue row and the
  citation carry the date from the first read; `tracker backfill dates --refetch` asks for
  the citations already stored, and never downloads a filing to look for a date it cannot
  hold. That is how the 172 are dated on the first night after this ships, and a value
  that rested on an old filing counting as current can move when it is re-derived. A page
  that states its own date, or a queue row that already holds one, is left alone, and a
  news-watch estimate gives way to SEC's. A lookup that fails, a filing SEC does not list
  or SEC being down leaves the date empty and the read unharmed; three failures in a row
  stop that run's asking, and the dates job asks again the next night. Checked live on
  five of the 172: Meta's 10-Q 2026-07-30, Digital Realty's 2005 exhibit 2005-06-08 and
  its operating partnership's 10-Q 2025-08-01, Switch's 2017 10-K 2018-04-02 and a Riot
  8-K exhibit 2024-07-31.
- **A quarter or half the source names is no longer stored as the whole year**
  (`tracker/normalize.py` `period_named_in_quote`, `precision_in_quote`;
  `tracker/ingest/crawl.py` `build_records`; `tracker/backfill.py`
  `derive_date_precision`; reader docs *Numbers and dates* en/zh;
  `docs/workflows/sync.md`; `tests/test_date_precision.py`). NTT Gainesville's first
  building was due "in the second quarter of 2024" and was stored as 1 January 2024 at
  year precision, so it counted as late only from 2025 instead of from July 2024;
  DataBank's ATL3 ("the second quarter of 2027") and DC Blox Conyers ("4Q 2025") were
  stored the same way. Read as a year, a quarter is due on 31 December, so a slip is
  flagged up to nine months late, and the Capex quarter view files the capacity under
  the first quarter. The model writes a bare year as 1 January and does the same to a
  quarter, and the quote check did it to quarters the model got right: it reads
  "Q2 2027" but not "the second quarter of 2027", so it kept the bare year. As for a
  month already, the sentence beside the date now decides. When the year appears once
  and the words before it name a quarter ("Q2 2027", "2Q 2027", "the second quarter of
  2027") or a half ("H2 2026", "2H 2026", "the second half of 2026"), the date moves to
  that period's first day at that precision, at extraction and, for stored claims, in
  `tracker backfill precision --apply`. Seasons and "early", "mid", "late" or "end of"
  a year stay the year: they name no calendar period, and a narrower guess could call
  a campus late while the period it was promised is still running. Where the year
  appears twice and the date cannot move, 1 January no longer reads as "a quarter" —
  the first, due in March — but as the year. On the 10-26 copy 37 claims move, and with
  them 14 campuses' online dates and one announcement date. NTT Gainesville stays a
  suspected delay, now due 30 June 2024; DFW3 Expansion ("the third quarter of 2026")
  is past its date and gets its go-live search; 5,231 MW of planned capacity leaves the
  first quarter of its year in the Capex quarter view. Nebius Independence moves from
  October 2027 to the second quarter: the source the merge ranks first says the second
  quarter, and read as the whole year it had let a lower-ranked source's October stand
  in.
- **Savvis and Csquare are known as Centersquare** (`tracker/seed/operators.toml`;
  `tests/test_news_watch.py`). Savvis's data centers went to CenturyLink, then
  Cyxtera, then Centersquare, whose site now reads Csquare. Savvis MP2 in Shakopee
  opened in May 2014 and is Csquare's Shakopee MSP1 today, but its row stayed a 2013
  announcement: the news watch searched only "Savvis". It now searches
  `("Savvis" OR "Centersquare")`, and the company pages read the row as Centersquare's.
- **Only a date a source states in its own words can make a campus a suspected
  delay** (`tracker/facts.py` `stated`; `tracker/delays.py` `assess`, `suspected`,
  `suspected_delay`; reader docs *Numbers and dates* en/zh; `docs/workflows/sync.md`;
  `tests/test_delays.py`). On 10-24 five of the ten campuses past their date rested
  on a date nobody had verified. Four were records to fix, not delays:
  - Carter's Store (AWS, Spotsylvania) had a directory page's March 2026, though the
    campus is only rezoned.
  - Compass Hoffman Estates had a June 2026 no article gave; the source's "2026" was
    the substation's power date.
  - NTT Gainesville had a directory's copy of a misread.
  - Savvis MP2 had a 2013 announcement for a building that opened in May 2014.

  The fifth, DC Blox Conyers, is a real slip whose date had been taken without a
  quote. A 待确认 date, or a directory's, now shows on the page as before but raises
  no flag and costs no search; a re-read that quotes it brings a real delay back. The
  rule reads the tier from the campus's citations, with the same function the
  statement table uses, so the table, the page and the API agree.
- **A source listing a campus as operational counts as news of it going live,
  a directory included** (`tracker/delays.py` `listed_running`; `tracker/facts.py`
  `stated(tiers=)`; `tests/test_delays.py`). The flag says nothing reported shows the
  campus running. Aligned's Sterling building (IAD-03), due in fall 2023, has been
  listed as operational by three directories since 2023, with no press release, and
  was flagged. A directory's word still does not set the phase the page shows. A
  listing read before the date, or a model's unquoted reading, does not count.
- **A flagged campus is searched for again every 30 days** (`tracker/delays.py`
  `awaiting_search`, `GOLIVE_RECHECK`; `tracker news` report line; `docs/workflows/sync.md`;
  reader docs en/zh; `tests/test_delays.py`). The client's rule is that a search
  *still* finds no news. Each campus was searched once, so Tesla's Dojo, shut down in
  August 2025, stayed flagged on a query that could not find it, and nothing asked
  again. Campuses never searched go first, then the longest-unsearched. The flag
  stands while its repeat waits, so it does not flicker.
- **A campus is searched for by its site code, or by a short name that is its whole
  name** (`tracker/ingest/watch.py` `_names`, `_SITE_CODE`; `tests/test_news_watch.py`).
  The news watch and the go-live search dropped every campus name of four letters or
  fewer, to keep words like "One" in "Houston One" out of the query. That also dropped
  how the trade press names a building ("IAD3", "MP2", "AZ15") and campuses whose
  whole name is short: Tesla's go-live search never said "Dojo", so it could not find
  the news that Dojo was shut down. A site code, or a short name that is the campus's
  entire name, is now searched; a short word inside a longer name still is not. 73 of
  832 campuses' nightly queries gain the term, 66 of them a site code; none costs an
  extra search.
- **A late campus's search results are read before anything else in the queue**
  (`tracker/ingest/discover.py` `deciding`, `pending`; `docs/workflows/sync.md` +
  `sync.svg`; `tests/test_news_watch.py`). A campus past its date is flagged once its
  go-live search has run, but the search only queues what it found. The first searches
  after the 10-22 deploy queued 19 results for 13 campuses, a crawl in the backlog's
  order read one of them, and all 13 were flagged with their answers unread, Savvis
  MP2 (due in 2014) among them. The news watch's finds about a campus that is late by
  the record now lead every queue order, so the night that searches a campus also
  reads what the search found. They are a few dozen a night at most.
- **A campus is called a suspected delay only after a search finds no news of it going
  live** (`tracker/delays.py` `searched_since_due`, `awaiting_search`;
  `tracker/ingest/watch.py` `golive_query`; `tracker news --golive`; migration 0047
  `project.golive_checked_at`; `tests/test_delays.py`, `tests/test_news_watch.py`). The
  client's rule is "past its date, and a search still finds no news of it going live";
  the flag skipped the search and read only what we held, and the news watch's first
  look reaches back a year. Of the 14 flagged on 10-22 about half had simply opened years
  earlier without an article we read — Savvis MP2 (2014), CH3 (2018), NTT Mesa (2022) —
  and Tesla's Dojo had been shut down. Each night the watch now searches every campus
  past its date, from 120 days before it to today, for the words of opening, slipping or
  stopping, and reads what it finds that night; a campus is flagged only once such a
  search, made after its date passed, has run.
- **A builder's company page shows what it builds** (`tracker/company.py` `_built`,
  `_builds`; the console's company page; `tests/test_surfaces_agree.py`). Company figures
  credit each campus to its buyer, as Capex does, so a builder that leases out what it
  builds read as nothing: xAI "0 MW" beside Colossus and MACROHARDRR at 2 GW each,
  SoftBank 0 of 10.7 GW, IREN 0 of 2.75 GW — 9 of the 40 largest builders showed under
  half of what they build. The page can now read every campus it builds, whole, beside
  the Capex reading, and opens on it when the buyer reading is under half of it. Capex
  and its totals are unchanged.
- **An operating campus with no running figure has nothing known "still to come"**
  (`tracker/supply.py` `running_unknown`; `tracker/company.py` `_by_stage`). Planned less
  "nothing" read as the whole plan: Englewood showed "18 MW still to come" beside "in
  service since 2022", and 34 such campuses put 3,647 MW into their companies' future
  supply. What is left there is unknown; the summary says so, the company page counts
  it apart, and delay risk does not read it as capacity to come.
- **The tranche bar no longer contradicts the headline** (the console's *Capacity by
  tranche*). Drawn as the sources describe them, Abilene's bar showed 2,006 MW serving
  or energised and 13,329 MW in all under a headline of 421 of 1,200 MW — the client's
  first example, moved one line down. When the tranches describe more than the campus,
  the bar draws the campus's own figures and a fold gives the sources' breakdown with
  why it does not add up, until the nightly tranche review has nested them.
- **One buyer story per page** (`tracker/webui/dataset.py` `_name_buyers`; the console's
  header and fields). Stargate Abilene's header and Buyer field said "Oracle" while its
  summary named Microsoft, OpenAI and Oracle and said Capex credits none. With several
  buyers named, the header, the field, the table row and the summary all name them all.
- **A company is listed once on a campus, and a list of companies is no longer one
  company** (`tracker/parties.py` `split_names`, `same_company_names`, `known_keys`,
  `parties_by_key`, `first_cited`; `tracker/dedup.py` `_COMPANY_ALIASES`;
  `tracker/webui/dataset.py` `project_payload`; `tests/test_party_identity.py`). The
  client found one company shown as several: on Stargate Abilene "DPR" and "DPR
  Construction" were two contractors, "Blue Owl" and "Blue Owl Capital" two owners, and
  "Oracle, OpenAI" one customer. A party named as a list — "A, B", "A and B", "A & B",
  "A / B" — is now one party per company when every part is a company the tracker
  already knows, so "Johnson & Johnson" and "Black & Veatch" stay whole; and two names
  in one role on one campus that differ only by corporate words (Construction, Capital,
  Inc, Group…) are one party, printed under the company's one name with the source's
  spelling in its popover. Applied Digital and Applied Partners, or Prime Data Centers
  and Prime Group, stay apart — and "Prime Group" no longer reads as Prime Data Centers
  anywhere. The venture "Yondr Group and Cerberus" is filed under Yondr; the other
  venture names stay as written, because filing them under their first partner would
  give "EdgeConneX and TA Realty" the key of EdgeConneX's own Atlanta row, a different
  campus. On the 10-22 copy of production 23 campuses change, with 21 party rows fewer
  (32 folded or split away, 11 parts added); one campus key moves, Yondr's Manassas
  row, which already answered to it; the Capex total (275,509 MW) and the 19 suspected
  duplicate pairs are unchanged.
- **The master data table no longer misses a milestone or obstacle written in the same
  run as the campus** (`tracker/facts.py` `rebuild`). It listed them from the campus's
  copy loaded earlier in the run, which a milestone added afterwards is not in; one
  campus on the 10-22 copy of production had a milestone the table did not. They are
  read from the database now.
- **A tenant of one part of a campus is no longer credited with all of it**
  (`tracker/capex.py` `tenant_of_part`, `attribute`; `tests/test_capex.py`). The Capex
  page credited a campus with one named customer wholly to that customer, so
  DreamHost — "the first tenant" of a 3.6 MW first phase at NTT's Ashburn campus in
  2012 — held all 224 MW of it. When every source naming a buyer also says which
  tranches it takes, and they add up to under half the campus, the buyer holds those
  tranches and the rest has no named customer; one source naming it for the campus
  keeps the campus with it. Read off each citation, since the party table keeps one
  source per buyer. On the 10-22 copy five campuses move, 10,535 MW, the total
  unchanged: BluSky AI's 50 MW at the 10 GW Delta Gigasite, DreamHost, Galaxy at
  Project Kati 2, an unnamed financial firm at North Ashburn, Cyxtera at Elk Grove.
- **A ruling that changed nothing is no longer asked again every round**
  (`tracker/cli/quality.py` `_held_back_as`; `tracker/cli/logic.py` resolve;
  `tests/test_audit_resolve.py`). When the model struck a citation and the value
  stayed where it was — another citation states it, or the figure comes from tranches
  no citation ruling reaches — the finding stayed open and the next round paid for the
  same answer: QTS Richmond 5 was ruled six times on 10-21, "1434 -> 1434" each time.
  Such a ruling is now remembered like a decline, against the evidence it was shown,
  so it is asked again only once that evidence changes.
- **Three more listing sites count as directories** (`tracker/confidence.py`
  `TERTIARY_DOMAINS`: dcatlas.io, electricchoice.com, metrocoloadvisory.com;
  `tests/test_directory_sources.py`). A state listing's "CoreWeave announced more than
  $6 billion for a data center in Lancaster County" was the one first-hand phase claim
  on CoreWeave Lancaster, which therefore read *announced* beside a directory and a
  tracker that both said under construction. It now reads under construction.
- **`overnight.sh --status` lists the latest run only.** It printed the last twenty
  timestamped lines of a log appended night after night, so a run with fewer lines
  than that opened with the night before's "overnight complete" and read as if the
  previous night had been the last.
- **An old press release no longer outranks this year's reporting** (`tracker/upsert.py`
  `stale_claims`, `STALE_AFTER`, `_Claim.as_of`; `tests/test_merge_recency.py`). The
  merge ranks quoted, whole-site, first-hand claims by source weight before date, so
  a builder's own release (weight 3) beat trade press (weight 2) however old it was.
  Harmless while articles arrived as news; since 10-19 the loop reads builders' whole
  newsrooms, and on 2026-10-21 it read 99 of Aligned's posts back to 2015. Aligned
  DFW-02 went to 30 MW, a 2017 tenant and a 2015 opening; Northlake to 84 MW; Sabey's
  Round Rock to 72 MW. A claim dated (by its own `as_of`, else its article) more than a
  year before a rival of the same standing now no longer wins on weight; undated
  claims and claims within a year are ranked as before, the cases `logic conflicts`
  exists for. With the three fixes below, the 10-21 evening copy moves 37 stored
  figures and dates and 21 phases — the night's stale winners back, and older figures
  elsewhere: NTT Ashburn 21 -> 224 MW (a 2012 figure for the campus), NTT Mesa 240 ->
  324, STACK PHXL2 230 -> 150, Digital Realty Santa Clara 6 -> 48 MW. Some are
  scope questions a date cannot settle and are listed in the plan for a person: Meta
  Stanton Springs $1.5B -> $750M (a 2025 article quoting 2018's figure), CoreSite DE3
  18 -> 60 MW (the expansion, not the building).
- **Quoted money that is not spending on the site is kept out of Capex** (`tracker/
  ingest/crawl.py` `money_kind`; `tracker/backfill.py` `regate_scope`; reasons
  `speculative`, `contract_value` in `vocab.UNCONFIRMED_REASONS`; `tests/
  test_investment_kind.py`). Riot Corsicana's "extrapolated total capital expenditure
  … potentially ranging from $8.3 billion" replaced a quoted $333M, and IREN
  Childress took "IREN's $9.7 billion AI cloud agreement with Microsoft" as its
  investment. The verified sentence is read for the claimed figure: an
  extrapolation or projection, or a service contract's value, is marked 待确认 with
  that reason and left out of Capex like a programme total. "Could reach" and "could
  top" are deliberately not enough — marking Fermi's own "costs could top $60
  billion" handed the field to a $300 billion total that includes its power plants.
  Re-run over stored claims by the nightly `backfill scope`: 6 figures on production.
  A figure a ruling set aside no longer counts as confirming the project's money
  either (`capex._demoted_investment`): a superseded claim still listed among a
  citation's quoted fields kept Riot's $8.3 billion in Capex.
- **A citation is dated by its article, not by when the news watch found it**
  (`tracker/upsert.py` `upsert_record`; `tracker/dates.py` `_propagate`;
  `tests/test_dates.py`). The watch dates a URL by its search hit; the page's own
  date, learned on reading it, replaced that on the queue row but never reached a
  citation already written ("only ever filled"). DCK's 2017 article on Digital
  Realty's Santa Clara "6MW of new capacity" read as 2026-10-12, won the capacity
  field on recency, and its 48 MW campus showed 6. A citation now takes the earliest
  date known for its URL — never a later one; `backfill dates` corrects stored ones
  (6 more than a year off on the copy, 228 citations dated in all).
- **A campus's phase is never below a permit approved or ground broken**
  (`tracker/blocks.py` `MILESTONE_PHASE`, `phase_after_milestones`, `settled_phase`;
  `tracker/logic.py` drift check; `tests/test_phase_milestones.py`). The phase ladder
  takes the furthest claim the merge's filters keep, and on 10-21 a filter removed
  every claim holding three campuses up: Google's Clydesdale fell to `announced`
  beside its October 2025 groundbreaking, Niagara to `announced` beside two approved
  permits. A quoted, dated, past `permit_approved` now floors the phase at
  permitting, a `groundbreaking` or `equipment_install` at construction; paused and
  cancelled stay. `energized` and `first_customer` are left out on purpose — power on
  is as often a construction feed or the site's own plant, and mapped to operational
  they lifted 45 campuses on the copy, Fermi's Matador among them. 21 phases rise.
  The write path and the nightly drift check read the same function.
- **A month the model wrote as 1 January takes the sentence's month**
  (`tracker/normalize.py` `month_named_in_quote`, `_MONTH_THEN_YEAR`;
  `tracker/backfill.py` `derive_date_precision`; `tests/test_date_precision.py`).
  Aligned SLC02's "completion projected in December of 2021" was stored as
  2021-01-01, year-precise: "December of 2021" was not read as a month, and nothing
  corrected the model's January. Corrected at extraction and by `backfill precision`;
  3 stored claims on the copy.
- **Capex no longer credits buyers past the campus they buy** (`tracker/capex.py`,
  reader docs *Capex*, `tests/test_capex.py`). A campus's tranches that name buyers were
  summed as though they divided the campus, but where they describe it more than once
  — the campus and its buildings both listed — buyers were credited every description:
  7,870 MW across nine campuses on the 10-21 copy, Doña Ana's 2,500 MW campus crediting
  Oracle 4,500 and Abilene's 1,200 MW crediting OpenAI, Microsoft and Oracle 3,872.
  Found by the new invariant that a company is the sum of its campuses. Now one buyer
  named across overlapping tranches gets the campus and no more, and several are not
  told apart — the campus is credited whole, as `attribute` credits one without
  tranches. Capex planned capacity falls from 272,402 to 264,532 MW: OpenAI −3,100 MW,
  Oracle −2,460, Fluidstack −1,446, Microsoft −672, CoreWeave −666, Core42 −221,
  Cerebras −105, the stray "OpenAI, Oracle" row −1,000, and *(no named customer)*
  +1,800.

- **A campus's own power plant is no longer added into its capacity arithmetic**
  (`tracker/blocks.py`, `tracker/webui/static/app.js`). The reconciliation under the
  tranches counted the utility's plant — the gas, solar and substations built to serve
  a campus — among the lines that make up the campus total, so on seven campuses the
  column did not add up: Newark read 279 MW of cogeneration plus 279 MW unitemised as
  "accounted for" 279 MW, Hyperion 5,962 MW over. Found by measuring, for Batch 4 of the
  client plan, which of the data's relationships close across the whole database. The
  plant is now named beside the total, under *Not part of the total* with any
  out-of-scale tranche, and every campus's lines add up to it.

- **The AI overview asks again when the model provider refuses, and says why when it
  still cannot** (`tracker/llm.py`, `tracker/overview.py`, `tracker/webui/server.py`,
  reader docs *A project's page*). On 2026-10-21 OpenCode Go answered 503 "Endpoint is
  unavailable" for minutes at a time; a request two seconds later usually went through,
  and the night's calls, which retry, carried on — but the briefing's streaming call
  retried nothing, so the panel failed three times running and called it "the model
  returned nothing". The stream now retries a refusal the provider may lift, or a
  dropped connection, up to three times before its first token (never after, which
  would restart a paragraph mid-sentence), and a briefing that still fails raises
  `overview.BriefingFailed` with the reason in a reader's words — *OpenCode Go, the
  model provider, is not answering right now (HTTP 503). It usually comes back within
  minutes — try again shortly.* — which the console shows in place of the old message,
  for the capex hover card too.

- **A campus whose sources name several buyers is no longer credited to whichever
  name sorts first, and the spellings that still split one company fold**
  (`tracker/capex.py`, `tracker/parties.py`, `tracker/dedup.py`, `tracker/company.py`,
  `tracker/webui/dataset.py`, `tracker/webui/static/app.js`, reader docs *Capex* and
  *Companies*). Found checking company totals for the client on 2026-10-21. Capex
  credited a campus to its first confirmed customer party, and the parties are sorted
  by name: Fermi America's 11 GW Amarillo campus — a signed 222 MW first-phase lease
  with TensorWave, credit support from AMD, Amazon reported in talks — was Amazon's,
  11 of its 29.6 GW, because "amazon" sorts before "amd". Thirteen campuses name
  several buyers and divide them nothing (Stargate sites name both Oracle and OpenAI;
  colocation halls name several tenants). None is now credited with the whole campus:
  a tranche that names its buyer still counts for it, the rest is filed with no named
  customer, and the Capex page lists each such campus with the buyers its sources name.
  On a production copy: Amazon 29,614 → 18,614 MW, AMD 3,432 → 1,270, OpenAI
  20,030 → 18,630. And nine spellings that kept one company as two now fold — Facebook/
  Meta and Meta/Facebook (a separate 250 MW buyer, the client's own example), Advanced
  Micro Devices, TensorWave's lease vehicle, NTT Global, "RagingWire Data Centers -
  NTT", Riot Blockchain (renamed Riot Platforms), Soluna Computing, SoftBank / SB
  Energy — and "hyperscale cloud providers" and "a leading frontier AI lab" name
  nobody. The folding raised two twins nobody had seen: Riot's Corsicana campus stored
  as #139 and #1228, and Soluna's Project Dorothy as #1384 and #1385; until they are
  merged the duplicate rule counts each once.

- **Planned and running capacity now agree with each other on every page**
  (`tracker/upsert.py`, `tracker/logic.py`, `tracker/blocks.py`, `tracker/export.py`,
  `tracker/webui/static/app.js`, `docs/workflows/logic.md`, reader docs *Numbers and
  dates* and *The project page*). From the client's review on 2026-10-21, three faults:
  - *Kilowatts read as megawatts.* Englewood showed "18 MW planned, 6,750 MW running":
    a digest wrote Flexential's kilowatts as megawatts, and running capacity takes
    the largest figure. A figure of a gigawatt or more, about a thousand times one a
    quoted source gives for the same campus and quoted by nothing itself, now stops
    counting, with a note naming its source. A quoted 1,200 MW campus is never
    touched by a small pilot figure beside it.
  - *Running above planned.* Twelve rows ran more than they planned, and one of
    the two figures is then about something else; the better supported one (a
    quote, a first-hand source) decides which. When the running figure is at least
    as well supported, the plan described a phase and gives way to the smallest
    stated figure covering what runs — IREN Childress 600 → 750 MW, beside 650 MW
    running in the same 10-K; Sweetwater 600 → 2,000 MW. When the plan is better
    supported, the running figure describes a bigger site and gives way: NVA05's
    420 MW came from a directory line about STACK's NVA02, and is gone. A plan
    stated as a minimum ("more than 20 megawatts", Meta Kuna) is never contradicted
    by more running. A running figure filled in from tranches alone is capped at
    the plan, because past it the tranches count something twice (ORD read 552 MW
    running against 300 planned). Rehearsed on a copy of production: rows with
    running above planned 12 → 0, and none reads as drifted afterwards; total
    running 54,025 → 23,935 MW, of which 29,250 MW is two misread kilowatt figures
    (Denver–Parker 22,500 on a 22.5 MW campus, Englewood 6,750).
  - *Two running figures on one page.* Abilene's cards said 240 MW running while
    the tranche panel said "1,600 MW delivering of 1,200 MW": it summed every tranche
    marked live, and the sources describe the campus once whole and again building
    by building. The headline is now the campus's running figure, the same as the
    card. When the tranches add up to more than the campus — Abilene's legend still
    reads "Energised 1,400 MW", because that is what its sources describe — a line
    under the bar gives both figures and says why, instead of leaving two numbers
    side by side without a word.
  The nightly drift check applies the same two rules before it compares, so it does
  not "repair" these rows back.

- **A tranche is "was due" only once its whole stated period is over, and never when
  paused or cancelled** (`tracker/export.py`, `tracker/logic.py`,
  `tracker/webui/static/app.js`, the reader docs). The page compared the stored day
  itself, so a tranche dated "2026" was overdue on 2 January 2026, and a paused or
  cancelled one stayed amber forever; `logic check` compared the day too, by a rule of
  its own. Both now ask one function, `delays.tranche_state`, which also counts a
  tranche with an energisation date as not late. On a production copy on 2026-10-20
  the tranche findings went from 116 to 93.

- **A campus is no longer moved backwards by a sentence about growing it, or by
  wording the phase check could not read** (`tracker/ingest/crawl.py`,
  `tracker/backfill.py`, `tracker backfill phase`, `tracker/vocab.py`,
  `tracker/cli/logic.py`). Cyxtera's Santa Clara campus (#49) went from operational to
  construction on 2026-10-20 in three steps: "Cyxtera announced 1.6-megawatt and
  2-megawatt capacity expansions in its existing Silicon Valley (SFO1) and Chicago
  facilities" was stored as the campus being `announced`; quoted claims outrank a
  directory's, so that beat the listing's "Operating"; and a 2021 tranche of Prime's
  building lifted it to construction. A sentence about expanding a facility it says
  already exists no longer puts that facility at `announced` or `permitting`, and
  `backfill phase` refiles the three stored claims of that shape (one row moved,
  Evoque/Archer Nashville, to construction). The same night showed the phase wording
  missing plain past and present tense — 73 of 312 confirmed `operational` claims and
  44 of 729 `construction` ones would be refused by a fresh read, and each nightly
  re-read that refuses one can move its row back: "has been operating since April
  2023", "is now online", "announced the completion of", "has broken ground",
  "breaks ground", "is currently building" are entries now, forecasts still read
  nothing ("once construction is complete", "an estimated completion of Mar 2027"),
  and five sentences newly pass a second phase, all real completions. Two display and
  tool faults on the same row: a phase printed as `≤construction`, because the hedge
  reader for figures read "under construction" as "under", now only reads numbers;
  and `logic rule-out ID phase` crashed, because `phase` is NOT NULL and the command
  emptied it first.

- **An obstacle stated in plain words is confirmed** (`tracker/ingest/crawl.py`,
  `tracker/riskcheck.py`, `docs/analysis.md`, `docs/design-decisions.md`). With word
  forms fixed, the night of 2026-10-20 still confirmed 5 of 40 obstacles: in 31 the
  model had found the sentence and the category check refused it, because the press
  says "grid connection delays", "the administrative pause", "the Planning Board", "the
  County Commissioners", "a Notice of Violation", "an annexation agreement", "ERCOT",
  "peak winter demand", "companies to occupy the buildings", "a single counterparty",
  "opponents" and "a ballot", "a lack of gas pipeline" — and the table knew none of
  them. They are entries now, as pairs wherever one word alone would read too much
  ("gas pipeline", not a sales pipeline; "public utility commission", not
  "commissioning"; "occupy … building", not "certificates of occupancy"). Re-asked,
  that night's model offered 27 sentences: 21 now pass, and the six that do not say
  the obstacle ("because of the Dominion situation", "needs both") are still refused.
  All 733 confirmed obstacles that passed before still pass; sentences that also pass
  a second category went from 460 to 506 of 754, nearly all genuinely about two things.
  Every obstacle the old table refused this way is read once more by the nightly check.

- **The night runs on one version of the code** (`scripts/overnight.sh`, `CLAUDE.md`).
  A deploy resets the host's checkout and runs `tracker init`; one that lands while
  the nightly loop runs swaps the code under the phases it has not reached yet, and on
  2026-10-19 two did (v4.0.9 and v4.1.1), so the night's later phases ran different code
  from its first. The host's deployer, which lives outside the repo, now holds any
  commit while the loop's lock is live and takes it at the first poll after the loop
  ends. The remaining gap was a deploy already under way when the loop starts — a push
  made just before 18:01 to catch the night lands in exactly that minute — so the loop
  now waits, up to 30 minutes, for a running deployer to finish before it runs any
  tracker code. Each side raises its own flag before it looks at the other's, so the
  two can never both go ahead. Only a shell running the poll script counts as a
  deploy: matched loosely, an ssh command that merely quoted its path read as one.

- **The headless browser reads robots.txt the way every other client does, once per
  site per run** (`tracker/ingest/fetch.py`, `tracker/robots.py`, `docs/crawler.md`,
  `docs/workflows/sync.md`). It kept a stricter reading of its own, counting any answer
  but a 200 as a refusal, while every other rung reads a 4xx as no file (RFC 9309): on
  2026-10-19 it refused pages on 58 sites whose robots.txt answered 403 or 429. Its
  refusal also came back looking like an ordinary failure, so it was retried after a
  backoff about 81 times that night. It now uses the shared reading and returns the
  same robots refusal as every rung, never retried and never escalated.

- **A fetch that gets a file back fails instead of handing the model the file's
  bytes** (`tracker/ingest/fetch.py`, `docs/workflows/sync.md`). The plain clients
  decoded whatever came back as text: one Nevada tax-abatement PDF became 107,617
  characters and went to the model as an article. Of 384 PDFs read since August none
  produced a citation, at 352 model calls. A PDF, image, video, audio, archive or
  office document is now a failed fetch that says what it was.

- **An obstacle's wording is read as words, in the whole sentence it was quoted
  from** (`tracker/ingest/crawl.py`, `tracker/riskcheck.py`, `docs/analysis.md`,
  `docs/design-decisions.md`). The check that a quote states the kind of obstacle it is
  filed under compared raw substrings against the fragment the model copied, so
  "approval" never matched "approved" and "power constraint" never matched "the
  binding constraint is firm power". On 2026-10-19 the nightly check confirmed 2 of 26
  obstacles: twenty times the model had found the sentence and the check refused it,
  and 131 of the 159 obstacles it was holding back as undecided were such refusals. It
  also matched inside other words — "sue" in "issue", "epa" in "ratepayers", "loan"
  in "Sloan" — and 19 of 701 confirmed obstacles on a copy of production had passed
  only that way. Each wording entry is now a dictionary form whose inflections are
  generated, a phrase's words may sit a couple of words apart in either order, and the
  check reads the article's own sentence around the quote. Of the twenty refused that
  night, nine now pass; the rest do not say that kind of obstacle. Obstacles the old
  check overruled are offered to the nightly check once more (about 118 calls, under
  ¥1); the model's own "unclear" answers still hold.

- **A quote widened to its sentence no longer takes the next sentence with it**
  (`tracker/ingest/crawl.py`, `docs/design-decisions.md`). A quote copied whole, full
  stop included, came back with the following sentence attached, and a status line
  with no full stop ran on into the paragraph below — and the obstacle and milestone
  checks read that sentence for what it says. Widening now stops at the quote's own
  sentence and never crosses a paragraph break.

- **An announcement is no longer filed as a forecast for saying "will build"**
  (`tracker/ingest/crawl.py`, `tracker/cli/ingest.py`, `docs/data-quality.md`). The
  tense check is meant for completion milestones but ran on every type, and an
  announcement's own sentence says "plans to" because that is what announcing is. On
  2026-10-19 it filed 29 announcements, expansions, filings and delays as forecasts;
  46 sat in the database, 31 of them announcements, each dropped from its project's
  track with its quote thrown away. The check now reads completion milestones only,
  and the nightly recheck re-reads those 46 articles first — one night's 60 takes them
  all — so each milestone the model quotes again is confirmed.

- **A directory's listing date is no longer an announcement date**
  (`tracker/ingest/crawl.py`, `tracker/vocab.py`, `tracker/backfill.py`,
  `tracker/cli/quality.py`, `tracker/webui/dataset.py`, `tracker/webui/static/app.js`,
  `docs/data-quality.md`, `docs/design-decisions.md`). Tracker pages print dates of
  their own — "Canceled · first reported Oct 7, 2026", "Data updated Oct 2026" — and
  the model read them as the day a project was announced: 17 new rows on 2026-10-19,
  8 of them projects already cancelled or paused, so a dead project read as fresh
  news, and 9 announcement milestones. Such a date is now kept as 待确认 with a new
  reason, `listing_date`, which the console explains; a newspaper's "was first
  reported on", a byline and a dated "Announced" line are unaffected. `tracker backfill
  events` also files the 15 listing-dated announcements already stored; stored
  announcement dates change when their article is next read. The matching prompt
  wording was written and held back: it would move the prompt's version stamp and put
  every stored reading back in the re-read queue (about 3,400 articles), and the code
  gate already refuses these dates.

- **A reply cut off inside its JSON is retried as a different request**
  (`tracker/llm.py`, `tracker/ingest/crawl.py`, `docs/workflows/enrich.md`). On
  2026-10-19 four long replies about several projects began `{"projects": [` and
  stopped short with the provider reporting nothing wrong; each was retried with the
  identical request, and one article failed twice and ended as a parse error. An
  answer that begins as JSON and does not parse is now called cut off, and the retry
  switches reasoning off (or raises the budget) and says why.

- **An obstacle keeps its wording with its sentence** (`tracker/upsert.py`). A
  quoted obstacle that a later, unquoted reading of the same kind reached kept its
  quote but took the new reading's summary, severity and citation, so it paired one
  article's event with another's sentence under the second's address: on 10-19 #5
  read "A recent fire at the property…" over a sentence about cooling-fan noise.
  A quoted reading is now kept whole against an unquoted one; a quoted one still
  replaces it.

- **The morning report traces each changed value to what set it**
  (`tracker/changes.py`, `tracker/blocks.py`, `docs/data-quality.md`). The line under
  each change looked for the new value among the citations' claims and nowhere else,
  but a blocker is never a citation's claim: it is the summary of an open obstacle,
  and the obstacle carries the sentence. On 2026-10-19 the report printed NOTHING
  against the blockers of #5, #183 and #1328 and "no quote" against seventeen more,
  when sixteen of those twenty obstacles had a sentence — #183's was confirmed that
  same night — and NOTHING against #1608's 3 MW built, which the row took from its
  one quoted tranche. A blocker is now traced to its open obstacle, a capacity or
  customer filled from tranches to the tranche (or every tranche of a sum), a customer
  named by a party to the party, a phase lifted by named tranches to their status, and
  a county or coordinate to the Census lookup, shown as a derivation rather than as a
  missing quote. "no quote" now carries the gate's reason, NOTHING is printed only
  when nothing states the value, and a quote stays on one line.

- **The settle step shows where a re-derived value changed** (`tracker/derive.py`). It
  listed each moved value with both sides cut at their first 47 characters, and a
  row's notes change far from their start, so twenty of the twenty-two lines on
  2026-10-19 read the same text on both sides of the arrow. Notes are now reported by
  the lines they gained and lost — one line replaced by one other is shown side by
  side, cut where the two differ — and any other text is cut around its first
  difference.

- **How the news came in counts the reads that failed and the ones set aside**
  (`tracker/ingest/desk.py`, `tracker/cli/sync.py`, `docs/workflows/sync.md`). The
  table counted only reads that reached the model, so a source whose articles mostly
  would not load looked whole: on 2026-10-19 the news watch showed 146 reads and 62
  finds, and nothing of the 115 more that failed (66 refused with HTTP 403, 32 whose
  robots.txt did not answer) or the 410 taken out of the queue unread, as second
  copies of a story or pages on publishers closed to us. Each source now has "failed"
  and "aside" columns, and one line totals the three.

- **A ruling that left the value as it was is no longer counted as a ruling**
  (`tracker/audit.py`, `tracker/cli/logic.py`, `tracker/cli/quality.py`,
  `tracker/changes.py`, `docs/workflows/logic.md`). A ruling can strike the citation
  stating a row's value while another citation states it too, so the re-derivation
  puts the same value back. On 2026-10-19 three of the night's nine logic rulings were
  that shape — "mw_built 750 -> 750", "phase construction -> construction" twice —
  and each was counted as a fix of a row a reader would find unchanged. `logic
  resolve` now reports them as "struck a citation and left the value as it was",
  `audit resolve` leaves them out of what it settled and says which settlements
  changed the row and which judged the figure right, and the morning report marks such
  a decision "(value unchanged)". The findings stay open, as they already did.

- **The night closes on both bills** (`tracker/spend.py`, `tracker/ingest/desk.py`,
  `scripts/overnight.sh`, `README.md`, `docs/workflows/sync.md`). Searches are prepaid
  Serper credit and stay outside the night's money ceiling by design, but nothing
  priced them, so 2026-10-19 closed on "¥9.89" while its 780 searches had spent about
  ¥5.54 more — over a third of the night's money. The closing line, the spend report
  and the news report now price them at about ¥0.007 each (Serper's $50 for 50,000)
  and DeepSeek's fetched pages at ¥5 per 1,000; the ceiling still reads the model bill
  alone.

- **Enrich's batch table counts what the agent pass found** (`tracker/ingest/enrich.py`,
  `tracker/cli/enrich.py`, `docs/workflows/enrich.md`). The table and its "projects at
  >=9 of 12" line were measured when the harvest ended, before the agent pass ran: on
  2026-10-19 the table listed 13 rows gaining 15 fields while the agent pass had
  filled six more on six rows, none of which the table showed. Rows are now measured
  again after the agent pass, the harvest's gains and the agent's have separate
  columns, and the closing line says how many fields the agent filled.

- **The dates step counts undated citations apart from undated queued articles**
  (`tracker/dates.py`, `docs/data-quality.md`). Its single "undated at start" added
  URLs behind a stored citation to articles still queued to be read, and the queue
  swings with what discovery finds: the news watch's first look took the figure from
  1,596 to 5,611 overnight, which read as the database losing dates, while the undated
  citations went from 924 to 951. The two now have rows of their own.

- **A year-only date no longer erases a precise one in the same year**
  (`tracker/upsert.py`). "2023" is stored as 2023-01-01 at year precision, so the
  earliest-date rule read it as earlier than Fairwater's announcement on 2023-03-30,
  and a heavier source's "2025" replaced Stargate Abilene's "September 2025": eight
  rows lost their day or month on 10-19 as old archive posts and re-reads arrived.
  The two claims do not disagree — one says when within the year — so the chosen
  date is now narrowed to the finest claim inside its own span, and never moved
  outside it. On a copy of production 13 dates regain their precision.

- **A forecast changing hands is no longer reported as a delay** (`tracker/upsert.py`,
  `tracker/logic.py`, `docs/workflows/logic.md`). Every time the stored expected
  date moved later — a heavier source winning, a re-read dropping a claim, a 2021
  post read tonight — a sourceless `delayed` milestone was written: 113 of them, 54
  on campuses already operating (Council Bluffs "delayed +1827 days"). A delay is
  now recorded only when a report at least as new as every earlier-dated one states
  the later date, and never on an operating campus; a new free rule,
  `delay_on_an_operating_campus`, clears the ones already standing.

- **Thirteen more directories are second-hand, and a citation that only named the
  campus no longer corroborates it** (`tracker/confidence.py`). datacenterindex.ai,
  kadoa.com, savrn.com, usdatacenterprojects.com and others reached by the news
  watch and the archive walks counted as first-hand reports, so a list page that
  tags a whole planned figure "operational" won the largest-value rule for built
  capacity — Polaris Forge 1 went from 175 to 400 MW. And 818 of 4,782 citations
  confirmed only identity fields, which the evidence gate never checks, yet counted
  as an independent second source. On a copy of production the re-derive restores
  Polaris Forge 1 to 175 MW and AWS Mesa to construction, and 22 confidence scores
  move — mostly 2 to 1, rows that turn out to rest on one real report.

- **Hedged tenants stop counting as named ones** (`tracker/dedup.py`). "Fortune 50",
  "AA-rated hyperscaler" and "a leading global tech company" each counted as a
  distinct buyer.

- **A campus already held no longer comes back as a new row because its company was
  spelled another way** (`tracker/dedup.py`, `tracker/seed/operators.toml`,
  `docs/workflows/duplicates.md`). The 2026-10-19 night created 96 rows and about 16
  were campuses the database already held — 21% of the capacity it added. Five were
  a known company under a new spelling ("Novva Data Centers", "Crusoe Energy",
  "EdgeCore Digital Infrastructure"), and 29 real companies sat under 69 keys, NTT
  alone under nine. The company key now strips the industry's own trailing words,
  parentheticals ("Amazon (AWS)") and dotted initialisms ("Prologis, L.P."), and reads
  the operator roster's renames and acquisitions (RagingWire is NTT, DuPont Fabros is
  Digital Realty), which until now only the coverage report used. On a copy of
  production 286 spellings fold to 232 keys instead of 260. The roster's "Related
  Digital" alias for PowerHouse was wrong — it is the Related Companies' arm,
  Stargate Michigan's developer — and is removed before it could route anything.

- **Every campus stays reachable by the key it would be filed under today**
  (new `tracker/keys.py`; `tracker/upsert.py`, `tracker/merge.py`,
  `tracker/derive.py`, `tracker/cli/quality.py`). A row's key is written once, so a
  row that later learned its town — Hyperion keyed by its parish while its town is
  Rayville; 21 such rows — or a spelling the company rules have since learned no
  longer matched what an arriving article computed, which paid for an identity check
  or created a twin. Each row's current key is now recorded as an alias on every
  write, on `tracker init` and on every `backfill derive` (134 rows on the 10-19
  copy); a merge records the folded row's current key too; and a routing the
  identity check makes is remembered, so the next article spelled that way goes
  straight to the row — on 10-19 the same key was routed at insert and then refused
  by a re-read two hours later.

- **The twin check sees the new rows' places, looks back three days and is capped**
  (`scripts/overnight.sh`, `tracker/capex.py`, `tracker/cli/duplicates.py`,
  `docs/workflows/duplicates.md`). It ran before the Census lookup that gives a new
  row its county and coordinates, so a campus filed under its town met its twin
  filed under the county and saw nothing in common; it looked at tonight's rows only,
  so a night it missed was never revisited; it had no cap; and a pair of two new
  rows was asked twice. The place lookup now runs first, the pass covers the last
  three days (a pair asked on the same evidence is still held back), takes at most 60
  pairs strongest-first, and asks each pair once. It also now considers one
  operator's rows within reach, and, where neither row could be placed, one
  operator's same project name. On the 10-19 copy it raises 23 pairs instead of 13,
  among them Novva, EdgeCore SV01, Edged Columbus, AMP Z, Galaxy Helios and
  TeraWulf's Muskie and Chesapeake.

- **A town's centre is no longer read as a site, so true twins between two towns can
  merge** (`tracker/dupresolve.py`, `scripts/render_workflow_diagrams.py`). Most
  stored coordinates are a town's Census centre, and the 25 km rule refused four
  pairs the agent had judged one campus at 0.88-0.95 — Crusoe's campus under Amarillo
  and under Claude is 44 km of centroid from itself. The rule now allows 20 km more
  for each row whose coordinates are a town centre, and the judge is told what the
  number measures instead of that it is decisive.

- **One operator naming one project is enough for a judge that read the articles**
  (`tracker/dupresolve.py`, `tracker/dedup.py`). "Muskie" on two TeraWulf rows in
  Kentucky, "AMP Z" and "AMP Z Champion Data Center Holdings LLC" on one parcel in
  Lufkin: judged the same at 0.85-0.93 and refused as "only a shared name word".
  Between two companies a shared word still carries nothing.

- **A shared utility or contractor no longer counts as evidence of one campus**
  (`tracker/parties.py`). Party evidence is trusted to carry a merge, and a utility
  serves every site in its territory — Dominion is on ten rows, Oncor on seven. The
  twin check offered AWS's Project Rainier and Microsoft's La Porte campus, 50 km
  apart, on that alone. A shared tenant still counts.

- **Census place names with accents match again** (`tracker/ingest/geo.py`). The
  reference files are UTF-8 and were read as Latin-1, so "Doña Ana County" became
  "DoÃ±a Ana County" and matched nothing.

- **The article client's shared connection pool goes through the proxy too**
  (`tracker/ingest/fetch.py`). A run shares one connection pool across its
  requests, and httpx looks the proxy up only for a pool it builds itself, so every
  article request on the production host connected directly -- around the proxy its
  poisoned DNS makes necessary. On 2026-10-19 robots.txt "could not be read" for
  Reuters, the BBC, Business Wire and MassLive, 44 times in one night, each a site
  left alone for 30 minutes; the same requests through the proxy answered in a
  fifth of a second.

- **The browser-like client goes through the machine's proxy**
  (`tracker/ingest/fetch.py`, `tracker/webui/article.py`). The production host reaches
  the web through a proxy named only in its macOS network settings, and its own DNS
  answers are poisoned. httpx reads those settings; curl_cffi does not, so the rung
  meant to get past firewalls that check a client's TLS fingerprint connected
  directly and timed out on google.com, axios.com and wric.com. It last read a page
  on 10-17, 12 since October against httpx's 1,322. It also read robots.txt for the
  headless browser, so a timeout there closed the site to every client for 30
  minutes: "robots.txt could not be read" all evening, and 753 "the browser was not
  used" in the nightly log. It now gets the same proxy httpx finds.

- **A campus looked at after midnight is followed up that evening**
  (`tracker/ingest/watch.py`, `docs/workflows/sync.md`). The first look at all 634
  campuses ran by hand from 00:11 on 2026-10-19, and a daily campus was due again
  only 18 hours later, at 18:11: seven minutes after that night's watch started, so
  every follow-up would have waited a night. A daily look is now due 16 hours after
  the last, not 18: one taken in the small hours is followed up that evening, a
  second run the same day still repeats nothing, and from one night to the next
  nothing changes.

- **An archive page listed late is a catch-up, not news**
  (`tracker/ingest/discover.py`, `docs/workflows/sync.md`). On the first nightly walk
  in production, Utility Dive's archive answered six of its monthly sitemaps with a
  Cloudflare challenge. The night they answer, their 2024 articles are new to the
  walk, and would have been judged as that night's news. An entry first seen more
  than 45 days after its own date is now judged as a first walk's would be: a trade
  archive's only if it names a tracked campus, a builder's by the keyword filter.

- **"robots.txt could not be read" is no longer reported as a refusal**
  (`tracker/robots.py`, `tracker/ingest/fetch.py`, `tracker/webui/article.py`). A
  site that did not answer for its `robots.txt` is left alone for 30 minutes, as
  before, but the failure said "robots.txt does not permit this crawler" — the words
  for a site that forbids us, and the two call for opposite responses: a refusal is
  a reason to close a source, no answer a reason to wait a night. OpenAI's feed,
  whose file allows everything, was nearly closed over a timeout.

- **Three faults found checking the 2026-10-16 night** (`scripts/overnight.sh`,
  `tracker/config.py`, `tracker/ingest/fetch.py`, `tracker/ingest/edgar.py`,
  `tracker/ingest/discover.py`, `tracker/webui/article.py`, `tracker/ingest/crawl.py`,
  `tracker/models.py`, `tracker/migrations/0038_ingest_url_read_by.sql`,
  `tests/test_overnight.py`, `tests/test_robots.py`, `tests/test_cli.py`,
  `docs/crawler.md`, `docs/data-quality.md`).
  - *A crash stopped every later night.* The host was reset at 19:32 mid-run, the
    run never removed its lock, and a held lock refused every later start — no
    night would have run again until somebody deleted it by hand. A lock whose pid
    is not a live overnight run is now taken over, and the log says so.
  - *SEC refused every request since 2026-10-11.* SEC answers 403 to a User-Agent
    carrying a link, and the link to the crawler page was added that day: 33 filings
    and every EDGAR search failed from then on. SEC now gets the same name and
    contact without the link; every other site still gets the link.
  - *The prompt re-read read the same articles every night.* A re-read that wrote no
    citation — no single campus named, not English, not an article — re-stamped
    nothing, so the URL stayed first in line: 45 of the nightly 60 had been read the
    night before, some 20 to 84 times, while 1,543 others waited. Each URL now
    records which prompt last read it (`ingest_url.read_by`), and the re-read skips
    what the current prompt has already read.

- **Real quotes were being refused, and sentences that state a value read as not
  stating it** (`tracker/ingest/crawl.py`, `tracker/normalize.py`,
  `tracker/ingest/edgar.py`, `tracker/agent.py`, `tracker/triage.py`,
  `tests/test_quote_repair.py`, `docs/design-decisions.md`). Measured on a replay of
  40 articles: the model's quotes were almost all exact copies, and the losses were
  the checker's.
  - *Short exact quotes.* Milestones, companies involved, the nightly agent and the
    obstacle re-check refused any quote under 40 characters, even an exact copy —
    a dateline, a table row, a legal name. 208 milestones and 75 companies are
    marked unverified today, mostly for this. An exact copy now counts from five
    characters, stored as its whole sentence or line.
  - *Quotes with one slip.* One changed word in a long sentence was refused about
    half the time, and an edited table line always. A quote whose matching pieces
    cover 85% of it now counts, as long as every number in it is in the article's
    sentence. One changed word: 54% → 97% accepted; against unrelated articles,
    2 wrong matches in about 2,500 tries.
  - *What the checker could not read.* "A 60-megawatt campus" and "a $2-billion
    project" (the hyphen); any year before 2020 ("since breaking ground in 2017");
    and a date the sentence states less precisely than the model wrote it
    ("announced in 2021" against 2021-06-01), which is now kept as the year. 12 of
    the replay's 51 "the sentence does not state this value" refusals were these.
  - *Rows already stored* are re-judged by a new nightly step, `recheck`
    (`tracker ingest crawl --refused-before-gate`, `scripts/overnight.sh
    --recheck`): 60 cached articles a night holding a refusal from before the
    change, most refusals first, each read once. 1,293 cached, readable articles
    qualified, so about 22 nights at about ¥1.2 a night; then the step finds nothing and costs
    nothing. The prompt re-read could not do this, because a gate change does not
    change the prompt.
  - *Not changed:* words like "operates", "planned" and "completed" as evidence of
    a stage. Measured on 1,800 quotes already confirmed for a stage, they would
    have supported a *different* stage in roughly half the quotes they appear in
    ("9 planned data centers, with 5 operational"), and a campus's stage is the
    furthest any source confirms.

- **Three things the console told readers that were not true**
  (`tracker/webui/static/app.js`, `tracker/webui/server.py`, `tests/test_webui.py`).
  The AI panels said "this console was started with --no-ai" whenever they were off,
  including for a reader whose own account simply had them switched off; the page now
  receives which switch is off and says so, pointing the second case at an
  administrator. The biggest-obstacle row's **see all N** on a project's page did
  nothing, because the page never passed it a target; it now jumps to Obstacles. And
  Capex told readers to "review them below to fold them for real", and its review card
  named two command-line tools: readers cannot merge rows, so both now say merging is
  done by whoever maintains the tracker. Its drill-down hint said a click opens a
  site's citations when it opens the site's page.

- **A date that names a period is no longer called overdue the day the period
  starts, and the nightly loop stopped deleting correct dates for it**
  (`tracker/logic.py`, `tracker/gapfill.py`). "The second half of 2026" is stored
  as 2026-07-01 and "2026" as 2026-01-01, so the overdue check flagged both in
  October, and its one remedy clears the date: on 2026-10-13 the resolver removed
  Vantage Frontier's and Novva Mesa's. The check now waits for the end of the month,
  quarter, half or year the source gave; on the production copy that takes 5 of 13
  findings off the list. Dates the gap-filling agent finds now record how precisely
  the sentence gave them, as the article reader's always did, so its "in 2027" is a
  year and not a promised New Year's Day.

- **Five pages a night the browser could have read failed with "bound to a
  different event loop"** (`tracker/ingest/fetch.py`). Enrich builds its fetchers
  once and runs every row's crawl separately; the browser's robots.txt lock belonged
  to the first of those, so the next row's simultaneous pages died unread. The lock
  is now made per run.

- **A duplicate ruling no longer fails with HTTP 400 midway through**
  (`tracker/llm.py`, `tracker/agent.py`). DeepSeek's thinking mode requires a
  tool-calling turn to be sent back with its reasoning, and the agent loop dropped
  it, so the next turn was refused and the answer already paid for was lost.

- **The nightly re-read spent 40% of its slots on articles it then refused**
  (`tracker/ingest/crawl.py`, `tracker/cli/ingest.py`). It took the 60 oldest and
  only afterwards skipped those with no cached copy, on an ignored publisher, or not
  in English; a skipped article stays oldest, so the same 24 were taken and refused
  every night from 2026-10-11. The selection now skips them before counting.

- **The morning report stopped printing "NOTHING" beside values that have a
  source** (`tracker/changes.py`). A county spelled out by the merge ("Madison" to
  "Madison County") and a tenant copied up from a building's record were reported as
  backed by nothing; they now name the citation they came from.

- **GlobeNewswire's feed is closed** (`tracker/seed/feeds.toml`). It has answered
  "Access Denied" to the feed, its articles and its robots.txt since 2026-10-10,
  from two networks, so it is counted with the other closed feeds and re-asked
  weekly instead of failing every night.

- **The console's reader view identifies itself, and leaves closed publishers
  alone** (`tracker/webui/article.py`). Opening a cited article fetched it with a
  Chrome User-Agent, the one request a publisher could not attribute to this
  project. It also ignored the list of publishers that challenge every client, so
  one click on an old DCD citation knocked on a door the crawl had agreed to leave
  shut. It now sends the configured User-Agent, and on a closed publisher it shows
  the stored text without a request.

- **The nightly loop dates articles by asking their publishers, and re-reads what
  older prompts extracted** (`scripts/overnight.sh`, `tracker/dates.py`, migration
  `0035_date_probe`, `tests/test_dates.py`, `tests/test_overnight.py`, `README.md`,
  `docs/data-quality.md`). The 10-10 night showed two steps the loop never took.
  1,836 citations stayed undated night after night because the date step only read
  dates written in URL paths; the date is what decides whether an article is news.
  And 2,320 citations, behind 374 rows, were last read by a superseded extraction
  prompt, so gate improvements never reached them. The first round now asks
  publishers for up to 150 dates (one plain request each, no model; each page asked
  once per 90 days, newest first, closed publishers skipped) and re-reads up to 60
  cached articles under the current prompt, oldest vintage first, existing rows only
  (about ¥0.8). On a production copy 5 of 40 pages came back dated; 3 re-read articles
  updated 7 values for ¥0.04.

- **DCD and DCF stories reach the queue again, through other outlets**
  (`tracker/ingest/discover.py`, `tracker/seed/feeds.toml`, `tracker/cli/sync.py`,
  `tests/test_discover.py`, `docs/workflows/sync.md`, `docs/ingesting.md`). The two
  most-cited trade publishers have answered every page with a Cloudflare challenge
  since 2026-10-02 — re-measured from two networks and a browser — so their stories
  stopped arriving. Their headlines are read from Google News's RSS search; each new
  one is looked up once (about $0.001, at most 40 a night) with the closed
  publishers excluded, and the operator's release or another outlet's report of the
  same story is queued, dated like the headline. Reposts of the blocked article are
  skipped. On 12 headlines: 10 readable copies for 7 stories. A headline must name
  the topic or state a capacity, and surveys and polls are dropped: on the first
  night that leaves 17 of 39, the rest being telecom, chips and quantum.

- **Every closed feed and archive is asked again once a week**
  (`tracker/ingest/discover.py`, migration `0034_feed_probe`, `tracker/cli/sync.py`).
  Fourteen were closed by hand on 2026-10-02 and nothing would have noticed one
  reopening. `tracker discover` now requests each one's own URL weekly; one that
  answers with a real feed is polled again that night and closed again the first
  night it fails. `--probe-closed` asks all of them now.

- **Follow one project with a button: ☆ on every Projects row and *Watch* on a
  project's page** (`tracker/watchlist.py`, `tracker/merge.py`, `tracker/models.py`,
  migration `0033_watch_project`, `tracker/webui/server.py`,
  `tracker/webui/static/app.js`, `tests/test_watchlist.py`, `tests/test_webui.py`).
  Following a campus used to mean typing it into a box on another page, and the
  typed form matches names loosely, so "xAI | Colossus" also follows "Colossus 2".
  The button follows exactly that row, by id, and a merge carries it to the
  surviving row instead of deleting it. A row already covered by a company watch
  shows a dimmed star that says which one.

- **The nightly loop adds campuses again, through the identity check**
  (`scripts/overnight.sh`, `tracker/ingest/discover.py`, `tracker/cli/ingest.py`,
  `tests/test_discover.py`, `tests/test_overnight.py`, `README.md`,
  `docs/workflows/sync.md`). Since enrich began reading for one row only
  (2026-09-30), nothing in the loop created a row; the old loop's ~13 a night had
  come from unfocused reads. The campuses a one-row read turns away were not the
  answer: on 10-01 all five were rows already held under other names. The first round
  now polls the feeds, which costs nothing, and reads `--discover` (default 10) queued
  articles naming no tracked campus, newest first (`ingest crawl --from-queue
  --new-first`), through the ordinary crawl and its identity arbiter. About ¥0.3 a
  night; the queue held 2,133 such articles.

- **A dropped proxy no longer hangs a nightly run for hours** (`tracker/llm.py`,
  `tests/test_llm_timeout.py`, `tests/conftest.py`). On 2026-10-07 the proxy failed
  at 18:53 mid-enrich; the connection pool was left with its connections leaked,
  and because waiting for a connection shared the ten-minute read timeout, every
  later call waited ten minutes three times. Enrich wrote nothing for three hours
  and was killed by hand at 22:05. Now a request waits at most 30 seconds for a
  connection; a connection-level failure rebuilds the pool before the retry; and
  after 6 calls in a row fail on the network, calls fail at once for five minutes,
  then one tries again — so an outage costs a run minutes of failures, and a
  network that comes back is used again.

- **An old article the crawler only just found no longer shows up as news**
  (`tracker/feed.py`, `tracker/notify.py`, `tracker/watchfor.py`,
  `tracker/cli/people.py`, `README.md`, `docs/analysis.md`, `tests/test_feed.py`,
  `tests/test_notify.py`). Updates decided what was new by when *we* stored a fact,
  so an article from 2015 read last night was listed as yesterday's news. Of 582
  milestones stored in thirty days, only 92 came from an article published in the
  previous two months. Updates, Monitor and the morning email now keep only what
  was *reported* in the last two months: the article's publish date, else the fact's
  own date, else the day we stored it. A milestone more than a year older than the
  article reporting it is treated as background and dropped. The email's 45-day
  limit on the event's own date became this same rule, so the page and the email
  agree; an email still carries only what reached us since the last one or was
  reported in the last two weeks. A report date is never later than the day we
  stored the fact, since a later citation is a re-report. Monitor counts older open obstacles instead of listing them: 231 of 339
  had not been reported in two months. Four tests pinned to August dates had
  started failing as those dates aged out; the suite is now relative to today.

- **Every campus the nightly loop adds gets one attempt to fold into a twin**
  (`tracker/capex.py`, `tracker/triage.py`, `tracker/cli/duplicates.py`,
  `scripts/overnight.sh`, `tests/test_duplicate_detection.py`,
  `tests/test_overnight.py`, `docs/workflows/duplicates.md`,
  `docs/workflows/duplicates.svg`, `scripts/render_workflow_diagrams.py`). The
  10-05 run added eight campuses and one was a duplicate the detector could not
  see: "SoftBank / SB Energy — PORTS Technology Campus" in Piketon beside "SB Energy —
  PORTS-Pike Technology Campus" in Pike County, the same 10 GW site, compared by no
  pass because one row named the town and the other the county, under two company
  names. `duplicates resolve --created-since T` now puts each row created since `T`
  to its likeliest twin wherever it is filed — a shared town or county at either
  granularity, or within 25 km, plus the usual evidence — and the loop runs it after
  the discover crawl, with the moment the night began: one attempt per new row with
  a candidate, under the usual rails. On that night it would have asked about the
  PORTS pair and nothing else.

- **The email reports news days old, not weeks, and says when it was reported**
  (`tracker/ingest/discover.py`, `tracker/feed.py`, `tracker/notify.py`,
  `tracker/webui/static/app.js`, `scripts/overnight.sh`, `tests/test_discover.py`,
  `tests/test_feed.py`, `README.md`, `docs/workflows/sync.md`). The 10-04 email
  carried a lawsuit against Project Camellia as "undated · learned 2026-10-03"; the
  article was published 09-21 and queued the next day. It waited 11 days because the
  nightly crawl read articles about *untracked* campuses first and this one was about
  a tracked campus, behind a backlog of 1,600. Three changes:
  - **The nightly crawl reads the news first:** everything published within the
    email's 45-day window, newest first, whatever campus it names; then untracked
    campuses as before. Tonight's 40 reads are all news, the three about tracked
    campuses at positions 1, 2 and 11.
  - **A card with no date of its own shows its article's** — "reported 2026-09-21"
    instead of "undated" — in the email, its plain-text part and the console.
  - **An undated fact is as old as the article that reported it**, for deciding
    whether it may interrupt anybody: reading archive articles must not mail
    months-old obstacles as news, now that the loop reads 40 a night.

- **A project's number is never handed to another campus**
  (`tracker/migrations/0032_project_autoincrement.sql`, `tracker/db.py`,
  `tracker/models.py`, `tests/test_db.py`, `docs/design-decisions.md`). SQLite gave
  each new row one more than the largest id left, so when the newest rows were
  merged away their numbers went to the next campus created: #1557 named three
  different campuses in a week and #1556 two, and the merge notes on #404, #552,
  #1299 and #1311 pointed at whichever unrelated row held the number. `project.id`
  is now AUTOINCREMENT, and the count starts above #1560, the highest number any
  note had used. The table is rebuilt with foreign keys switched off by the
  migration runner, which a migration now asks for with `-- tracker: foreign_keys
  off` and which commits only if `PRAGMA foreign_key_check` is clean. Rehearsed on a
  copy of production: every row of every table identical afterwards. The first
  version, with foreign keys on, emptied all eight child tables on that copy.

- **The crawls no longer spend their slots on pages nothing can read**
  (`tracker/ingest/discover.py`, `tracker/ingest/crawl.py`, `tracker/ingest/enrich.py`,
  `tracker/cli/ingest.py`, `tracker/cli/sync.py`, `tracker/seed/feeds.toml`,
  `tests/test_discover.py`, `tests/test_ingest_crawl.py`, `tests/test_enrich.py`,
  `docs/workflows/sync.md`, `docs/workflows/sync.svg`, `docs/workflows/enrich.md`,
  `docs/workflows/enrich.svg`, `scripts/render_workflow_diagrams.py`). The publishers
  closed on 2026-10-02 left 650 articles in the queue, and only 22 had a body cached;
  the other 628 answer a challenge whatever fetches them. Measured on production
  that day, they held six of the nightly crawl's next ten slots, and all fifteen of a
  `tracker sync` extract, because `seed/sources.toml` ranks datacenterfrontier and
  datacenterdynamics `priority`. Every crawl that cuts a list to a limit — the queue
  crawl, sync's extract, retry fill and refresh, and each round of enrich — now moves
  a page on a closed publisher with nothing cached behind every page it can read, and
  only then cuts. Nothing is deleted: the rows stay queued, a cached one keeps its
  place, and the rest are tried when nothing readable is left, which is how a block
  that lifts would be noticed. `seed/sources.toml` is unchanged.

- **Half the feeds `tracker discover` polls were failing every night; they are now
  closed, replaced or fixed, and the report says which is which**
  (`tracker/seed/feeds.toml`, `tracker/ingest/discover.py`, `tracker/cli/sync.py`,
  `tests/test_discover.py`, `tests/test_probe.py`, `docs/workflows/sync.md`,
  `docs/workflows/sync.svg`, `scripts/render_workflow_diagrams.py`,
  `docs/ingesting.md`, `docs/sources-and-feeds.md`, `docs/design-decisions.md`,
  `README.md`, `tracker/ingest/fetch.py`). On 2026-10-02, the nightly loop's first
  discover phase, 14 of 28 feeds failed. Thirteen — datacenterdynamics,
  datacenterfrontier and all eleven States Newsroom sites — now answer every page
  with a Cloudflare challenge that only a client running the site's script gets
  past: the same for our User-Agent, a browser's, a feed reader's and httpx's own,
  the same through curl and through a browser's TLS fingerprint, and the same from a
  second network. That is the publisher's bot detection rather than a misfiring rule, so the
  project does not try to pass it. Those entries, and the datacenterfrontier archive,
  are marked `closed = "<date>: <what was measured>"`: not requested, counted as
  `feeds closed` apart from `feeds failed`, and still listed — deleted, the most-cited
  publisher in the database would head `tracker feeds`' list of feeds to add. A
  challenge met in future is named in the failure line (`HTTP 403 (Cloudflare
  challenge: …)`) instead of a bare 403 that reads as a header problem. The
  fourteenth, Bisnow's data-center feed, went away when Bisnow rebuilt its site, and
  is replaced by the one feed it still serves (`bisnow-latest`, its nine newest
  stories across all markets). About 640 rows these publishers queued before the
  block are still queued and mostly cannot be read; the entry above is what keeps
  them from taking the crawls' slots.

- **The nightly loop's audit and settle decisions run at `high` effort again**
  (`scripts/overnight.sh`, `tests/test_overnight.py`, `docs/data-quality.md`). They ran
  at `low` for one night, 2026-09-30, and two of the audit's three model decisions
  were wrong in ways that move published totals: a campus's $600M was replaced by a
  statewide "$20 billion+ in Ohio", and a land price was kept as a campus's build
  investment by a model whose own reason said it was the land price. The step cost
  ¥0.18 that night; `high` costs tenths of a yuan more.

- **Under `enrich --t2` the agent is asked only about the gaps that hold a row below
  T2** (`tracker/cli/enrich.py`, `tests/test_enrich.py`). It was asked about every
  empty field of a row chosen for one gap, and wrote a self-built Meta campus's
  operator in as its customer — a field T2 deliberately does not demand.

- **A fact enrich's agent "found" but that never reached the row is no longer
  reported as a gain** (`tracker/cli/enrich.py`, `tests/test_enrich.py`). Attached to
  a citation whose claim an earlier ruling had struck, COL4's $150M stayed struck, was
  counted as found on two nights, and was asked about again each time. The pass now
  checks the field afterwards, says when a fact did not land, and records it as an
  attempt.

- **A read enrich makes for one row no longer creates another**
  (`tracker/ingest/enrich.py`, `tests/test_enrich.py`, `docs/workflows/enrich.md`).
  Asked about one project, the model wrote it under the article's own name, which
  matched no row: "Highridge Business Park" beside #1299 and "Skybox Datacenters
  Austin" beside #552, each counted twice in the totals. A focused read now lands on
  an existing row or, logged by name, nowhere.

- **A run starts on the OpenCode Go reserve when DeepSeek cannot pay, instead of
  failing onto it** (`tracker/llm.py`, `tracker/config.py`, `scripts/probe_effort.py`,
  `docs/ingesting.md`, `tests/test_llm_reserve.py`). The reserve was reached only by a
  refused request: every command asked DeepSeek first and moved on its 402, so on an
  empty balance each command of a night began with a failure, and a low balance
  answered until it ran out part-way through. Each command now asks DeepSeek's free
  balance endpoint once and starts on Go below `TRACKER_DEEPSEEK_MIN_BALANCE` (¥1); a
  402 mid-command still moves it. `TRACKER_RESERVE_WHEN` picks the rule (`empty` is the
  old one, `always` sends everything to Go). A run Go will answer is not held for
  DeepSeek's peak hours. `probe_effort.py --route` measures the effort dial on each.

- **The nightly loop no longer pays to re-read articles that have not changed**
  (`tracker/ingest/enrich.py`, `tracker/ingest/crawl.py`, `tracker/cli/enrich.py`,
  `docs/workflows/enrich.md`, `tests/test_enrich.py`). Enrich put every article it
  harvested to the model, including a row's own citations served unchanged from the
  local cache: on 2026-09-29, 359 of the 420 articles it read were those, and enrich
  was 86% of a night's bill. A page whose text hashes the same as its last read under
  the same prompt is now skipped for free, the check the sync refresh phase already
  made, and does not use up the article budget. `--reread` asks anyway.

- **Enrich no longer spends its nights on rows it cannot improve**
  (`tracker/ingest/enrich.py`, `docs/workflows/enrich.md`, `tests/test_enrich.py`).
  A row short of the twelve fields only by `blocker` or `city` — fields the agent is
  never asked about — was chosen again every round: twelve of the fifteen rows the
  loop picked on 2026-09-29 were that shape, already at 11 of 12, each re-reading four
  articles to gain nothing. Such a row is passed over now, as a row whose fields have
  all been looked for already was; `--max-attempts 0` still takes it.

- **The reasoning-effort setting is sent where DeepSeek documents it**
  (`tracker/llm.py`, `scripts/probe_effort.py`, `tests/test_stream.py`). It went
  inside the `thinking` object, where DeepSeek's guide does not put it and nothing
  ever checked the API read it — so every tier may have been answering at the
  provider's default effort whatever `.env` said, and the reply is about 93% of the
  bill. It is now the top-level `reasoning_effort` field. `scripts/probe_effort.py`
  measures whether `low` is really cheaper than `high` (a few calls, under ¥0.05).

- **A reply that runs out of room while reasoning is retried without reasoning, not
  with a bigger budget** (`tracker/llm.py`, `tracker/ingest/crawl.py`,
  `tracker/agent.py`, `tests/test_ingest_crawl.py`, `tests/test_agent.py`). A model
  told "do not deliberate" with reasoning still on deliberated anyway: 31 calls hit
  the 32,768-token ceiling in four nights, most of them twice, and an agent turn cut
  off at 20,000 was retried at 50,000 and reached that too. The retry is now the same
  model with reasoning switched off, at the ordinary ceiling.

- **An agent run is told to answer before it runs out of steps, and has a ration of
  reads** (`tracker/agent.py`, `docs/workflows/enrich.md`, `docs/workflows/logic.md`,
  `docs/workflows/duplicates.md`, `tests/test_agent.py`). Running out of steps threw
  away everything the run had spent — the enrich agent did it twelve times on
  2026-09-29 and found one fact — and one logic finding read seventeen articles for
  ~360,000 tokens. With two turns left the model is now told to answer, "could not
  decide" included, and each question may read eight articles and run four searches.

- **A disagreement enrich's settle step refused is not asked again on the same
  claims** (`tracker/ingest/enrich.py`, `tracker/declines.py`, `tracker/models.py`,
  migration `0031_settle_declines`, `tests/test_enrich.py`). A refusal writes nothing
  to the row, so the same question came back every round the row was chosen. It is
  remembered against a hash of the claims the model was shown, like the other paid
  phases' declines, and asked again when those change or after thirty days.

- **A campus is no longer marked operational on the strength of an unnamed
  building** (`tracker/blocks.py`, `tracker/logic.py`, `docs/workflows/logic.md`,
  `tests/test_phase_evidence.py`). After the claims are merged, a campus is lifted
  to its furthest building, and no building's status carries a quote. An unnamed one
  ("Phase 1") could lift it too, though the row already left its megawatts out for
  not saying which facility it was. Switch's The Rock read `operational` over four
  quotes saying `announced`: a city page listing several operators had put Sabey's
  finished building on Switch's campus as two unnamed "serving" phases. Only a
  building that names itself lifts a campus now; 11 campuses move back to what their
  quoted citations say.

- **A forecast is no longer counted as a finished milestone** (`tracker/ingest/crawl.py`,
  `tracker/tracks.py`, `tracker/vocab.py`, `tracker/backfill.py`,
  `tracker/cli/quality.py`, `docs/data-quality.md`). "Switch Round Rock expected to
  begin operations", filed as `energized` for late 2024, counted as a finished
  energisation once 2024 had passed; 73 confirmed energisations and groundbreakings
  on the live database were forecasts like it. The event gate files forward-looking
  wording as `forecast` — in the quote, as before, and now in the milestone's own
  description, where the model often says it plainly — and progress tracks leave
  forecasts out. `tracker backfill events` applies the rule to what is stored (free;
  a preview until `--apply`).

- **A project's panel no longer shows another claim's sentence as the evidence for
  a value** (`tracker/gaps.py`, `tracker/export.py`, `tracker/webui/static/app.js`).
  When no quoted claim held the stored value, the panel credited the strongest
  source that mentioned the field and printed its sentence under the value marked
  "quoted" — "operational" over "Switch has unveiled plans". It now says what set
  the value (a campus's named buildings) or that nothing quoted backs it, flags a
  stored value that differs from what the quoted claims say, and no longer calls
  claims that disagree "different scopes" when they were only left out for having
  no usable quote.

- **The Watch for page works for anyone the morning email has reached**
  (`tracker/webui/server.py`, `tests/test_webui.py`). It read the time of the
  reader's last email after its database session had closed, and a closed read
  session has already emptied the rows it loaded, so the page answered "internal
  error" — only for people who had been emailed, which is why it went unnoticed
  until the first daily emails went out. It reads the time while the session is
  open now.

- **The sign-in page shows its own typefaces** (`tracker/webui/static/public/`).
  They never loaded: they were embedded in a form the console's own security policy
  refuses (`data:` URIs, against `font-src 'self'`), so the page showed Georgia and
  the system monospace. They are ordinary files now, the console's own, so a reader
  who signs in already has them.

- **Fonts inside the console's stylesheets are versioned, so they are cached instead
  of downloaded again on every page load** (`tracker/webui/assets.py`). Every other
  asset URL carried its file's version; a font named inside a stylesheet was
  rewritten to a bare address, answered `no-cache`, and fetched again each time. A
  stylesheet's own version now changes when a font it names does.

- **The console's own code and styles are marked private, so a cache in front of a
  published console cannot keep a copy and hand it to someone who is not signed in**
  (`tracker/webui/server.py`). Every static file was answered `public` for a year,
  which tells an edge cache it may store the app bundle and serve it to anyone who
  asks for that URL. Only the five files the public pages use are `public` now.

- **Signing out always clears the cookie, even when the session had already ended**
  (`tracker/webui/server.py`, `tracker/webui/static/app.js`). Sign-out sat behind the
  sign-in check, so a session whose account could not be read at that moment was
  refused, stayed alive and kept its cookie, while the page moved on as if it had
  worked. It is answered before that check now, and the button says "Retry sign-out"
  when the request did not arrive.

- **The console's top bar stays on one row on an ordinary laptop screen**
  (`tracker/webui/static/app.js`, `tracker/webui/static/app.css`). With every item
  in it the bar needs about 1,535px, and the new Watch for tab pushed it past a
  common 1,510px window, so the counts, Admin, account and Sign out dropped to a
  second row under the logo. The least useful items now give way first as the
  window narrows: the states and citations counts, then the project count, then
  the tabs' padding and the account name's width. The bar wraps only below about
  1,150px, and then keeps the account group on the right. The "what is this?"
  link under each page heading also sat centred rather than under the heading's
  first word; it is left-aligned again.

- **The model settling a contradiction can see which citations are already ruled
  out, so it stops naming them** (`tracker/agent.py`, `tracker/triage.py`,
  `tracker/cli/logic.py`, `tests/test_agent.py`, `tests/test_triage.py`,
  `docs/workflows/logic.md`). The list of citations it reads showed each one's
  link and excerpt but not what it claims, nor whether that claim had already been
  taken out of the merge. So it chose citations by reading them, often named ones
  already filed as misread, and the answer was refused as changing nothing — after
  the call was paid for. On the night of 2026-09-25, 7 of the 10 findings it read
  came back unusable that way, for about 2.75M tokens. Each citation now lists its
  figures and dates, marked "ruled out" where they are, and the instructions say a
  ruled-out claim cannot be ruled out again. A finding whose every claim is
  already out is now skipped before any call is made.

- **Updates are no longer lost because they were written after their article was
  fetched** (`tracker/migrations/0029_notify_ledger.sql`, `tracker/models.py`,
  `tracker/upsert.py`, `tracker/feed.py`, `tests/test_feed.py`). A milestone or
  obstacle was dated by when its article was *fetched*, and enrichment re-reads saved
  articles, so a fact written today could carry a date three weeks old and land in a
  window that had already been shown and mailed — never new on the page, never sent.
  Between 2026-08-31 and 09-25 that happened to 46 of 246 new milestones and 21 of
  50 new obstacles; a quoted, material permitting obstacle on a client's watchlist
  was one of them. Every row now records when it was written (`recorded_at`, with a
  lower-bound backfill) and when an obstacle closed (`closed_at`), and the page, the
  digest and the email all read those.

- **A slip to a future date counts as news** (`tracker/feed.py`). A `delayed` event
  is dated by the date the project slipped *to*, so it read as a schedule and could
  never be emailed — 56 of 146 slips on the live database. It now counts as having
  happened when we recorded it.

- **`tracker users notify --new-password` can no longer email a password the account
  never got** (`tracker/cli/people.py`). The password was saved only after the email
  had gone, so a busy database at that moment left the email naming a password that
  did not work. It is now written first, and a failure stops before anything is sent.

- **A model call that reasons for more than two minutes is no longer cut off, and
  a timeout says it is one** (`tracker/llm.py`, `tracker/config.py`, `.env.example`,
  `tests/test_llm_timeout.py`). Every API call had a fixed 120-second timeout, and
  a reply that is not streamed arrives only when it is finished, so the judgement
  tier's longest answers — past 30,000 tokens — were abandoned, and every retry
  reasoned as long again and was abandoned the same way. On one `logic conflicts`
  run 52 of 197 fields failed like that, and 24 of the 54 retried failed again, the
  same fields each time. The log read "LLM request error:" with nothing after it,
  because a timeout's message is empty, so it looked like a flaky network. The
  timeout is now `TRACKER_DEEPSEEK_TIMEOUT_S`, ten minutes by default, and every
  failure is logged with its type.

- **A row flagged as a possible duplicate keeps one confidence, whichever path last
  wrote it** (`tracker/upsert.py`, `tests/test_upsert.py`,
  `docs/design-decisions.md`). An ingest that found a likely twin capped the row's
  confidence at 1, and the two re-derivations — nightly `backfill derive` and the
  `tracker init` every deploy runs — computed it without the cap. So a flagged row
  read 1 after every article and its full score again after every night, while its
  notes said "possible duplicate" throughout: one re-read of 37 articles moved four
  rows from 3 or 2 to 1. Both re-derivations now apply the cap wherever the warning
  stands, and drop a warning whose question has been answered. On production 24 of
  62 warnings pointed at a row since merged away and 8 at a pair already ruled out.

- **`tracker users show` prints its own styling instead of the raw markup**
  (`tracker/cli/people.py`, `tests/test_user_admin.py`). Every field was escaped
  before printing, including the `[dim]…[/dim]` tags the detail view wrapped
  around itself, so an account with no name read `[dim]none[/dim]` on screen
  instead of the word in dim gray. Only the underlying values are escaped now.

- **A page not in English is no longer paid for and read into a row**
  (`tracker/ingest/crawl.py`, `tracker/ingest/records.py`, `tracker/funnel.py`,
  `tests/test_ingest_crawl.py`, `docs/workflows/sync.md`). Search filtered
  non-English hits, but a feed or an archive could still hand the crawl a
  translated repost, and what the gate let through from one was its identity: of 70
  stored citations from Chinese-language pages, 68 carried a "confirmed" city —
  "孟菲斯" for Memphis, "Salien" for Saline — and seven rows rested on nothing else,
  each a garbled duplicate of a campus already held under its English name. Such a
  page is now marked `skipped` before the model is called, counted as "not in
  English" in the run summary, and not retried.

- **The nightly quality loop runs again, and its token ceiling sees what it spends**
  (`scripts/overnight.sh`, `tracker/llm.py`, `tracker/config.py`,
  `tests/test_overnight.py`).

  From 2026-09-03 the loop did nothing. Every night at 18:00 it started, printed its
  counts, took its snapshot and stopped. There was no round, no phase and no error
  line. The counts it printed at each start only moved when something else changed
  the data, and ingest kept adding to them: duplicate groups went from 4 to 24. The
  token tally was `grep -o '~N tokens'` over the log, piped onward, under
  `set -euo pipefail`. A commit that day moved the first tally to the top of round
  one, before any phase had printed a line for it to match. A grep that matches
  nothing exits 1, and pipefail plus `set -e` made that the end of the script.
  Twenty-one nights passed that way.

  The ceiling was also blind when the loop did run. Only three commands print a
  `~N tokens` line, and five paid phases printed none: duplicate pairs, audit,
  risks, and enrich's article reads and settle step. The ceiling was checked once a
  round, so a single round could overshoot it by millions. Now every paid call
  appends a line to a spend ledger at the one place such calls are made
  (`DeepSeekExtractor._post` → `record_spend`). The script names a fresh ledger
  each night (`TRACKER_SPEND_LEDGER`), sums it with awk alone rather than a
  pipeline, and checks it before every paid phase. The morning report breaks the
  night down by command. The regression tests lift the shell functions out of the
  script and run them under its own `set -euo pipefail`, since what failed was
  whether calling the tally could kill its caller.

- **A logic repair now survives the next re-derive, and one that changed nothing is
  refused** (`tracker/logic.py`, `tracker/triage.py`, `tracker/audit.py`,
  `tracker/blocks.py`, `tracker/cli/logic.py`, `docs/workflows/logic.md` + `.svg`,
  `tests/test_logic.py`, `tests/test_triage.py`).

  Twenty rows said in their notes that a figure had been cleared while still holding
  it. The worst was #72, Flexential Englewood. Its notes read `mw_built 6750 -> empty`
  above a stored 6,750 MW on an 11 MW campus. That one row was a quarter of every
  built megawatt in the database and 5.2M of the H200 estimate. Four menu actions
  (`built_exceeds_planned`, `online_before_announced`, `past_its_own_date`) assigned a
  column. A column is a cache of the citations, and the next `backfill derive` put
  the old value back. The note stayed, and the settled-finding reader saw a revert,
  so the finding came back. Each action now rules out the citations stating the
  value and lets the merge policy re-derive, as `audit` and the agent already did.
  "Raise planned to built" became "rule out the planned figures below what is
  built": a planned figure no source states is not one this database can hold.

  #72 had a second fault. The agent wrote that nothing supported 6,750 MW, then named
  the citation stating **18 MW**. The right figure was ruled out and the wrong one
  stood. The sentence recorded `6750 -> 6750`, which read as a repair that still
  held, so the finding was never asked again. Twenty-eight recorded rulings on the
  snapshot changed nothing. `apply_rule_out` now refuses, before writing, a ruling
  none of whose citations states the value the row holds, and the agent is told the
  rule. `settled_codes` no longer counts `X -> X` as an answer, which reopens the
  rulings recorded before the rail.

  Two smaller faults on the same path. `logic resolve --auto` reported and
  "repaired" 48 rows every night and changed none of them. Drift was checked against
  the claims alone, while the write path then raises `phase` to the furthest live
  tranche. The check now asks the same question the write path answers
  (`blocks.raise_phase`): 0 of 48 on the production copy. And the drift repairs and
  free answers shared the agent loop's transaction, so the first refused ruling
  rolled them back after they had been printed as done. They are now committed
  before any model is asked.

- **A figure no citation states any more is cleared, not kept** (`tracker/upsert.py`,
  `tracker/logic.py`, `tracker/capex.py`, `docs/data-quality.md`,
  `docs/design-decisions.md`, `docs/workflows/logic.md`, `tests/test_unstated.py`).

  The merge handed back whatever the row held whenever no claim on a field took
  part. For the identity fields that is the policy, since a name is never
  overwritten, and for the derived ones it is harmless. For the facts a reader sums
  it was a leak: a value outlived every claim that ever stated it. A re-extraction
  by a better prompt dropped a figure the old one had misread. A ruling took out the
  last claim. A merge moved a citation. In each case the figure stayed, uncited,
  reported as fact and counted in every total. On a production copy, 68 values stood
  this way: $487B of investment, 6,699 MW planned and 812 MW built. Among them was
  $450B on one Michigan campus whose only article gives that figure for the whole
  Stargate programme. `#98` held 15.5 MW built with both of its claims ruled out,
  although `resolve`'s own docstring said a ruling "has to hold even when it is the
  only claim left".

  For the seven claim-owned fields (`CLAIM_OWNED_FIELDS`: customer, both
  capacities, investment, phase and the two dates), no live claim now means no
  value. Phase falls back to `announced`, as it always has. The tranche and party
  reconciles still run afterwards and may refill a field from their own citations.
  Each value cleared this way gets a rule's decision line in the row's notes, so the
  history stays readable, and `value_without_evidence` now fires only until the next
  re-derive. The deploy's `tracker init` applies it. Total investment across the
  database moves from $3.01T to $2.52T.

  On the same path, `logic check` no longer names one citation as both the kept and
  the losing side of a disagreement. On an identity field the kept value need not be
  any claim's, so the fallback winner and the first rival could be the same claim.
  That happened in 74 of 1,183 reported disagreements and now happens in 0.

- **A question a model could not answer is no longer paid for again every round**
  (`tracker/declines.py`, migration `0025_model_decline`, `tracker/models.py`,
  `tracker/triage.py`, `tracker/riskcheck.py`, `tracker/audit.py`,
  `tracker/cli/duplicates.py`, `tracker/cli/logic.py`, `tracker/cli/quality.py`,
  `docs/workflows/{duplicates,logic}.md` + `.svg`, `docs/analysis.md`,
  `tests/test_declines.py`).

  The overnight loop picks its work the same way each round. Only logic's "left
  alone" left any record, so four paid phases asked the same undecided questions
  again. A duplicate pair the agent left alone was asked again, and so was one it
  rated below the floor, one a rail refused, or one where it could not quote a
  sentence. So were a logic ruling the rails refused, an audit finding the model
  declined (with its search, four fetches and second call), and an obstacle judged
  unclear. Each came back in the same order at the same price until two rounds in
  a row failed to move a count. Measured on the snapshot: 31 eligible pairs against
  a per-round limit of 25, at ~45,000-260,000 tokens a pair. 141 open unquoted
  obstacles, 2 ever refuted.

  Each undecided answer is now recorded in `model_decline` with a hash of what the
  model was shown: both rows' citations, the evidence block, the article text. The
  item is held back before `--limit` is applied, so the limit buys fresh questions.
  It comes back when that evidence changes, or after 30 days, because the agent
  phases search the web and the web changes while the row does not. `--again` on
  every command asks anyway. A failed call, a broken search and "same site, but
  merging needs `--merge`" are deliberately not recorded. The enrich agent's
  version of this waste, fields nobody has published, is `tracker.attempts`,
  which landed on `main` alongside and keeps its record in the row's notes. These
  four stay out of the notes: a pair belongs to two rows, and ruling a claim out
  changes what the model would be shown without adding the citation that reopens
  an attempt.

  `duplicates resolve` also commits after every pair now. It was one transaction
  for the whole run, which held SQLite's write lock across every agent call while a
  console sign-in timed out against it.

- **Duplicates filed under a misspelt town, a second spelling of a county, or no
  shared place at all are now found** (`tracker/capex.py` — `suspected_duplicates`,
  `_locality_buckets`, `_locality_word`, `_one_edit_apart`,
  `docs/workflows/duplicates.md` + `.svg`, `tests/test_duplicate_detection.py`).

  Stargate Michigan was stored six times. Two of the rows spelt Saline as "Salien",
  so pass one, which buckets on the raw lowercased town, never compared them with
  the four that did not. Project Jupiter sat under "Doña Ana" and "Doña Ana County",
  Yondr under "Loudoun and Prince William" and "... counties". xAI's Colossus was
  filed under `Memphis` and `孟菲斯`, TeraWulf's Lake Mariner under its real county
  and under a town in it, Polaris Forge 1 under Ellendale and under McLean County.
  None of them was ever reported, so each was counted twice in every total.

  Pass one now folds accents, case and the words that say what kind of place a
  locality is. Within a state it joins two localities of five or more letters that
  are one edit apart. That only decides which rows are compared: a pair still needs
  a signal from the evidence. A fourth pass compares rows that carry one
  distinctive name in one state, whatever their places say. The name must hold a
  word that is neither a place, nor industry vocabulary, nor the state, because a
  false pair holds a real campus out of the buyer table. On a production copy this
  raised 22 pairs never reported before, all of them real duplicates on inspection,
  and lost none. Suspected groups went from 33 to 39.

- **An obstacle is only "on a finished track" if it was reported before the track
  finished, and a free repair no longer hides the next one** (`tracker/logic.py` —
  `_reported_after_finish`, `_resolve_finished_obstacles`, `FREE_CODES`,
  `tracker/audit.py` — `settled_codes`, `tracker/cli/logic.py`,
  `docs/workflows/logic.md`, `tests/test_logic.py`).

  The free repair for `obstacle_on_a_finished_track` closes an open obstacle when
  its track's last milestone is reached. Its premise is that a finished track
  cannot still be blocked. That holds for an obstacle reported before the milestone
  and fails for one reported after, which is about the expansion or the turbines
  behind power already on. Colossus has been energised since 2024 and carries a
  2026 lawsuit over those turbines. Stargate Abilene is energised and carries a
  2026 report that grid delays capped it at 1.2 GW. Both were flagged, and the free
  pass would have closed both along with 84 others, taking them out of every
  exposure figure. The check and the repair now both skip an obstacle reported
  after its track finished. An implied milestone is dated by the reported one that
  implies it, since a site energised in January 2024 had its permit by then. On a
  production copy the finding went from 36 to 6, and the free pass closed 9
  obstacles, each reported before the milestone that answers it.

  The muzzle was the other half. A past answer ("closed 3 obstacle(s)") marked the
  code settled for good, so when a new article added another obstacle, the finding
  was filtered out before the free path could see it. The three free-answered codes
  are now never settled by a past answer; the free path re-answers them whenever
  they fire, once per row. The second finding of a code on one row used to be
  "answered" again by an action with nothing left to do, which wrote
  `closed 0 obstacle(s)`.

- **"Online in 2027" no longer reads as 1 January 2027** (`tracker/normalize.py` —
  `precision_in_quote`, `tracker/ingest/crawl.py` — `_claim_axes`,
  `tracker/backfill.py` — `derive_date_precision`, `tracker/cli/quality.py` —
  `backfill precision`, `docs/known-limitations.md`, `docs/data-quality.md`,
  `tests/test_date_precision.py`).

  The precision columns meant to show which dates are vague showed almost nothing:
  2 of 482 rows, 4 of 1,455 date claims. Meanwhile 110 of 203 stored online dates
  fell on 1 January. The extraction prompt asks for ISO dates and tells the model
  to write a bare year as `YYYY-01-01`, so the parser saw a full day and recorded
  none. The article's own words were still on disk in the stored quote. The
  precision is now read from them: the words directly before the year give a day,
  a month, a quarter, a half or a bare year. A sentence that does not narrow the
  date, or names a period the stored date does not start, records nothing rather
  than a guess. New extractions get it at once. `tracker backfill precision
  [--apply]` does the same, for free, for claims already stored. On a production
  copy 444 of 661 quoted date claims gained a precision (248 year, 130 month, 43
  quarter, 27 half), and 153 projects' cached columns moved.

- **Deleting an account, or changing its password, ends that person's console
  sessions within seconds, on every route** (`tracker/webui/auth.py`,
  `tracker/webui/server.py`, `tracker/accounts.py`, `tracker/cli/people.py`,
  `tests/test_webui.py`, `docs/architecture.md`, `docs/console-and-export.md`).

  Sessions live in the console's memory and `tracker users` runs in another
  process, so only `/api/dataset` ever looked the account row up. Measured on a
  copy of production: after `tracker users rm`, the deleted account's cookie kept
  getting 200 from `/api/projects`, `/api/project`, `/api/claims`, `/api/updates`
  and `/api/articles` for the rest of its twelve-hour session. `tracker users
  passwd` did not sign old sessions out at all, and because `account.id` is a plain
  `INTEGER PRIMARY KEY`, SQLite hands a deleted id to the next account created — an
  old cookie would then have read as that stranger.

  A session now remembers a digest of the password hash it was granted on, and
  every request confirms it against the account row at most once every five
  seconds (`auth.SESSION_CONFIRM_S`, one primary-key read). A missing row or a
  changed credential drops the session; a moment the database cannot answer
  refuses the request and keeps it.

- **An anonymous request can no longer tie the console up with its body or its
  silence** (`tracker/webui/server.py`, `tests/test_webui.py`,
  `docs/architecture.md`).

  The request body was read whole before the origin check and the sign-in, with no
  cap: one 64 MiB POST to `/api/login` peaked at 132 MiB allocated.
  `Content-Length: -1` reached `rfile.read(-1)` and held a thread until the client
  let go, a chunked body was treated as empty and its chunks then parsed as the next
  request, and with no socket timeout a connection that opened and said nothing held
  its thread forever. Bodies are now judged on their headers first — over 64 KB
  (sized from the largest registration any route accepts), a length that is not a
  plain number, or a chunked body is answered 413, 400 or 411 and the connection
  closed — and every connection has a 30-second socket timeout, which bounds each
  wait rather than a whole response, so a streaming briefing is unaffected.

- **Deleting the last account no longer opens a published console to the internet**
  (`tracker/webui/server.py`, `tracker/cli/serve.py`, `tracker/cli/people.py`,
  `tracker/accounts.py`, `tests/test_webui.py`, `docs/architecture.md`,
  `docs/console-and-export.md`).

  Whether a sign-in was needed was re-read every five seconds from "does any
  account exist", and the refusal to publish with no accounts ran only at startup —
  so `tracker users rm` of the last account put the whole dataset on the tunnel's
  public URL within seconds, and the CLI announced "the console is open again". A
  console started with `tracker cloudflare` or `serve --tunnel` now requires a
  sign-in for as long as it runs; with no accounts it refuses everyone, and the
  sign-in form says `tracker users add` is the fix. On loopback nothing changes.
  Deleting the last account still needs no extra flag — it can now only lock a
  published console, not open it, and the command already confirms — but the prompt
  says it is the last account and the message after says what that did.

- **A console on a network address keeps its gate when its last account goes, too**
  (`tracker/cli/serve.py`, `tests/test_webui.py`). The fail-closed rule above was
  wired to the tunnel only, so `serve --host 0.0.0.0 --allow-remote` started with
  accounts opened to everyone on the network once the last one was deleted. It is
  now treated as published when it starts gated. One started open, with no
  accounts, was an explicit `--allow-remote` choice and stays open.

- **The sign-in form's timing no longer says which email addresses have accounts**
  (`tracker/accounts.py`, `tracker/webui/server.py`, `tests/test_accounts.py`).

  "Wrong email or password" is one message on purpose, but the response time was
  not: an unknown address took ~109 ms against ~56 ms for a real one on a copy of
  production, because a miss hashed a fresh random password and then verified
  against it — two scrypts for one. A miss now checks against a decoy hash made
  once per process (`accounts.decoy_hash`), so every path costs one: 44.7 ms against
  43.3 ms after, best of seven. The test counts scrypt calls per path rather than
  timing them.

- **Signing in as yourself no longer buys unlimited guesses at other people's
  passwords** (`tracker/webui/auth.py`, `tracker/accounts.py`,
  `tests/test_webui.py`, `docs/architecture.md`, `docs/console-and-export.md`).

  A correct password reset the global failure counter along with the client's
  own, so anybody with an account could guess seven times, sign in, and repeat —
  never reaching the per-client limit of eight, and resetting the global forty each
  round. A success now forgets only that client's failures. The global count is a
  fifteen-minute window instead, which keeps what the reset stood in for (one
  person's typos never closing the gate on everybody) and makes the documented
  rate — forty attempts per fifteen minutes — the one enforced. The global lockout
  itself is unchanged.

- **People can sign in while a command is writing to the database**
  (`tracker/webui/server.py`, `tests/test_webui.py`, `docs/architecture.md`).

  Sign-in stamped `last_seen_at` inside its own transaction under the five-second
  busy timeout and did not catch "database is locked", so whenever a CLI command
  held SQLite's write lock — every transaction of a crawl — the right password
  waited five seconds and got a 500. The password check now reads through the
  console's read-only session, which a WAL writer never blocks, and the stamp is
  written afterwards with a quarter-second wait, and skipped (and logged) if the
  database is still busy.

- **The console no longer tells every reader where the database lives on the host**
  (`tracker/webui/dataset.py`, `tracker/webui/server.py`, `tests/test_webui.py`).

  `/api/dataset` carried `db`, the database's absolute path — the host's directory
  layout and user name — to every signed-in reader of the published console, and
  nothing in the page read it. `dataset.build` keeps it for the terminal interface,
  which runs on the machine the path describes.

- **A closed browser tab no longer prints a traceback in the console's log**
  (`tracker/webui/server.py`, `tests/test_webui.py`).

  A client that reset a keep-alive connection between requests made socketserver
  print "Exception occurred during processing of request" with a full
  `ConnectionResetError` traceback: the stdlib reads the next request line before
  any handler of ours runs. A dropped connection is now the end of the
  conversation, the way the stdlib already treats a timeout.

- **Only one writing run can hold the database, even when several start in the same
  instant** (`tracker/db.py`, `tests/test_db.py`, `docs/architecture.md`).

  The single-writer lock checked whether its file existed and then wrote it, so
  every process that checked before any had written went on to write its own. Two
  writers at once is what the lock exists to prevent: the second dies on "database
  is locked" partway through, after paying for its model calls. Reclaiming a dead
  run's lock was the same check-then-act again, so a stale lock let several through
  too, each logging that it had reclaimed the same dead pid.

  | six processes released together | before | after |
  |---|---|---|
  | lock free | 6 holders, in 5 trials of 5 | 1, in 15 of 15 |
  | a dead run's lock in place | 3–6 holders | 1, in 15 of 15 |

  The file is now created with `O_CREAT | O_EXCL`, which the operating system
  performs as one step. A dead holder's lock is still reclaimed with the same
  `reclaiming a stale lock from pid N` warning. The check that it is still the same
  lock, and the delete, now happen under an operating-system lock on a guard file
  beside it (`flock` / `msvcrt.locking`). The kernel releases that lock however its
  holder exits, where a second lock *file* would need its own staleness rule and
  bring back the same race. The guard file is created once and never deleted, by
  design.

  Three smaller holes in the same place. A release deleted the lock unconditionally,
  and `sync` releases twice (explicitly, then from `atexit`), so the second call
  could delete the next run's lock; a release now removes only its own. An empty
  lock file is now treated as a lock whose holder is still being written, not an
  abandoned one, until it is ten seconds old. A lock file the user may not create is
  reported as that at once, instead of after ten seconds of retrying and a message
  blaming another run. `db.write_lock`, an unused copy of the old logic, is gone.

- **A migration that fails partway now leaves nothing behind** (`tracker/db.py`,
  `tests/test_db.py`).

  Python's sqlite3 driver opens a transaction only before INSERT, UPDATE and DELETE.
  A migration's CREATE TABLE or ALTER TABLE therefore ran in autocommit inside what
  looked like a transaction. One whose second statement failed left its first
  applied with no version row. Every later `tracker init` then died on "already
  exists", and the console, which refuses a database behind on migrations, stayed
  down until somebody undid the half by hand. Migrations now use SQLAlchemy's
  documented pysqlite recipe on their own connection: the driver in autocommit, and
  an explicit `BEGIN IMMEDIATE` … `COMMIT` around the statements and the version
  row. The transaction also re-reads `schema_version` once it holds the write lock,
  so two processes that find the same migration pending no longer both try to apply
  it.

- **`enrich --budget 0` and `sync --enrich-budget 0` no longer walk every sitemap
  first** (`tracker/ingest/enrich.py`, `tests/test_enrich.py`). A zero budget reads
  nothing, but the archive sweep, about 30 requests, ran before that check. `run_many`
  now skips it and reports "not swept — the article budget is zero".

- **A test no longer leaves a cached page in the checkout for later runs to be
  served** (`tests/conftest.py`, `tests/test_db.py`, `tests/test_webui.py`). With
  an editable install `home()` is the repository, and every cache lives under it,
  so a test that fetched through the reader left the page in `.cache/`, where the
  next run found it instead of that test's stub: a result that depended on what had
  run before. Every test now gets a temporary home of its own. The two tests about
  where home resolves ask for the real one (`real_home`), and the health check
  clears the commit it cached for the life of the process, which an earlier test
  had answered from a home with no checkout in it.

- **An article naming one site twice keeps both projects' claims on its citation**
  (`tracker/upsert.py`, `tracker/ingest/crawl.py`, `tests/test_upsert.py`,
  `tests/test_ingest_crawl.py`).

  When two projects from one article landed on one row — the same company and town
  twice, or the identity arbiter routing a county record onto the town row its
  sibling had just made — the second reading replaced the first's claims, quotes,
  blocks and parties. Reproduced on a copy of production: the row kept 1000 MW and
  $3.3B while its only citation claimed `expected_online` alone.

  The citation is now the union of the two readings (`upsert.fold_reading`). Where
  both state a figure the first stands: a quoted value beats an unquoted one, a
  `superseded`/`misread` decision is never overturned, and the rival is named in the
  notes. Records sharing a dedup key are folded before the write, so re-reading such
  an article reports `unchanged`. Pairs only the database can make fold at the
  write, through `upsert_record(reading=...)`.

- **The gap-filling agent no longer erases what an article it re-cites already
  said** (`tracker/gapfill.py`, `tests/test_gapfill.py`,
  `docs/workflows/enrich.md`).

  The agent reports only the gaps it came for, and its citation was written as a
  re-read of the whole article: on a URL the row already cited, every other claim
  that citation made was replaced by the agent's one or two. With the purity rule
  above, each figure those claims were the only evidence for would then have been
  cleared. Its facts now fold into the existing citation by the same rule. Latent on
  the snapshot — its 4 agent citations are on URLs no crawl read — but the agent
  searches for articles about rows that already cite some of them.

- **Two seed-file records for one site and one URL keep both**
  (`tracker/ingest/manual.py`, `tests/test_upsert.py`). A seed file is now one
  reading, as one article is to the crawl: the second record adds to the citation
  instead of replacing the first's claims, which the purity rule would otherwise
  have cleared from the row. A second run of the file starts afresh, so
  re-ingesting it is still exact.

- **`tracker merge` keeps what only the folded row's citation said, and keeps the
  quoted milestone** (`tracker/merge.py`, `tracker/upsert.py`, `tests/test_merge.py`,
  `docs/workflows/duplicates.md`).

  The folded row's copy of a URL the survivor also cited was deleted outright.
  Across the suspected pairs on a copy of production, 9 of 25 shared URLs held
  claims only that copy had (13 fields). Collapsing two copies of one milestone kept
  the survivor's even when only the other was quoted (3 of 26 collisions). The
  survivor's copy now absorbs the other by the same rule as above, and a milestone
  or obstacle keeps whichever copy has a verified sentence. Folding every non-weak
  suspected pair on the copy carried 18 claims that were previously deleted.

- **Crawls, enrich and ISO loads no longer hold the write lock through a model or
  network call** (`tracker/ingest/crawl.py`, `tracker/ingest/enrich.py`,
  `tracker/ingest/pjm.py`, `tests/test_ingest_crawl.py`, `tests/test_enrich.py`,
  `tests/test_ingest_pjm.py`, `docs/workflows/sync.md`, `docs/ingesting.md`).

  SQLite takes one writer, and the console's sign-in waits five seconds for it. The
  identity arbiter for an article's second project ran with the first project's
  writes uncommitted; every `--dry-run` crawl held one transaction from its first
  URL to its last; enrich asked the model about each contested field with the
  previous answer's writes still open, and kept its Census writes open through the
  first searches; `ingest pjm` held the lock ~28 s per 1,000-row chunk. Each record
  and each settle answer is now committed before the next call. A dry run rolls each
  article back and no longer pays for identity verdicts. A PJM chunk also ends after
  two seconds: 1,000 rows now commit seven times, the longest hold 2.1 s.

- **Enrich's paid-for settle decisions survive the agent pass rolling back**
  (`tracker/ingest/enrich.py`, `tests/test_enrich.py`, `docs/workflows/enrich.md`).
  Settle answers were flushed but not committed, and `sync` hands the same session
  to the agent pass, which rolls back on its first error. On a copy of production,
  project #1 went from 36 superseded marks to 39 and back to 36. Answers are now
  committed as applied; the same run ends at 39.

- **Sync's refresh rotates through every stale page instead of re-reading the same
  fifteen** (`tracker/ingest/crawl.py`, `tracker/cli/sync.py`,
  `tracker/ingest/records.py`, `tests/test_ingest_crawl.py`,
  `docs/workflows/sync.md`, `docs/workflows/sync.svg`,
  `scripts/render_workflow_diagrams.py`, `docs/ingesting.md`).

  Refresh picked URLs by their oldest citation row, which only a fully successful
  re-read moves. On a copy of production the fifteen picked every run were 11
  `llm_error`, 3 `fetch_error` and 1 `ok`, tried 4–24 times each, and 1,945 others
  were never reached. The Census reference file (365 derived citations) was fetched
  and sent through extraction every run. Refresh now goes by when a URL was last
  tried, doubles the wait after each failed re-read in a row (up to sixteen
  intervals), and considers only citations produced by reading an article. A page
  that hashes the same as its last good read under today's prompt is no longer sent
  to the model; it is recorded as tried and reported as "page unchanged, not
  re-read".

- **A failed re-read no longer pushes a cited URL into the retry pool**
  (`tracker/ingest/crawl.py`, `tests/test_ingest_crawl.py`). A later failure
  overwrote a URL's `ok`, and on a copy of production 35 cited URLs sat in the pool
  `--retry-failed` spends a try on every run. A URL that was read successfully now
  keeps its status, HTTP status and content hash, with the failure recorded beside
  them.

- **Automatic retries stop after three identical failures**
  (`tracker/ingest/discover.py`, `tracker/ingest/enrich.py`, `tracker/prospect.py`,
  `tracker/cli/sync.py`, `tracker/ingest/crawl.py`, `tracker/config.py`,
  `tests/test_discover.py`, `tests/test_enrich.py`, `tests/test_prospect.py`,
  `tests/test_cli.py`, `tests/test_ingest_crawl.py`, `docs/workflows/sync.md`,
  `docs/workflows/enrich.md`).

  On a copy of production, 9 URLs failing "reply truncated" had been tried 66
  times, and 14 failing with one SSL error 190 times, still retried on 2026-09-22.
  After `MAX_SAME_FAILURES` = 3 same-way failures in a row, a URL leaves the
  automatic retries — `--retry-failed`, enrich's retry harvester and the queued
  leads `--prospect` crawls — but stays in the unread list. Sync's summary and
  `queue --failed` say how many were given up, and `tracker ingest crawl --url`
  still reads one. The retry after a starved reply no longer doubles past the
  configured ceiling; one article could cost ~98,000 output tokens and still fail.

- **An ISO queue load reported as failed has written nothing**
  (`tracker/ingest/pjm.py`, `tests/test_ingest_pjm.py`, `docs/design-decisions.md`).
  The quality gate ran after every chunk had committed: 30 of 40 rows were written
  in the case that found it. The file is now read and judged before anything is
  written, then written in chunks. Its encoding is decided from the whole file, not
  the first 4 KB, so a Windows-1252 dash further down no longer stops a load
  halfway. Operators match as whole words, so "Shawsville Solar" is no longer Amazon
  and "Solar Advantage" no longer Vantage; each had been turned into a data center.

- **`enrich --budget` is a ceiling, and each search query is sent once a run**
  (`tracker/ingest/enrich.py`, `tests/test_enrich.py`, `docs/workflows/enrich.md`,
  `docs/workflows/enrich.svg`). The per-project share applied per round and the
  budget was checked only between projects: `--budget 120` over ten projects read
  144 articles and reached two. A project's share is now a total across its rounds,
  recomputed from what is left; the same case reads 120 and reaches all ten. Queries
  were re-sent every round (22 sent, 14 distinct over four rounds of one project);
  they are now answered from a per-run memo, which also keeps offering hits an
  earlier round had no room to read.

- **One bad search reply, feed URL or DNS hiccup no longer costs a whole run's
  work** (`tracker/ingest/search.py`, `tracker/ingest/fetch.py`,
  `tracker/ingest/discover.py`, `tracker/cli/sync.py`, `tests/test_search.py`,
  `tests/test_discover.py`, `tests/test_queue_maintenance.py`,
  `tests/test_ingest_crawl.py`, `docs/backfill-and-gaps.md`). A search backend
  answering 200 with an error page lost every hit found so far. A mistyped feed URL
  raised `InvalidURL`, which escaped the fetcher and stopped discovery for every
  other feed; any error from a fetcher is now that URL's failed result. `queue
  check --drop` treated a failed name lookup as "gone", so during a DNS outage it
  deleted whatever it checked; a lookup failure now counts only when another URL in
  the same check got an HTTP answer.

- **"4.1 billion" is stored as $4,100,000,000, not $4,099,999,999**
  (`tracker/normalize.py`, `tests/test_normalize.py`, `tests/test_ingest_crawl.py`).
  Money was scaled as a float and truncated, leaving 32 of 1,998 one-decimal amounts
  a dollar short, and the evidence gate uses the same parse, so a correctly quoted
  "$4.1 billion" could not confirm the model's 4,100,000,000. Amounts are now exact
  decimals rounded to the dollar, and NaN or Infinity is refused. Megawatts are
  exact too (16.1 GW had been 16,100.000000000002 MW). No stored claim on the
  snapshot sat at an affected figure.

- **One article is cited and queued once, whatever the spelling of its URL**
  (`tracker/normalize.py`, `tracker/upsert.py`, `tracker/merge.py`,
  `tracker/ingest/discover.py`, `tracker/ingest/search.py`,
  `tracker/ingest/crawl.py`, `tracker/cli/ingest.py`, tests,
  `docs/workflows/sync.md`). On a copy of production, 19 projects cited one article
  twice: nine differing only in Google's `srsltid`, four in a trailing slash, three
  in `www.`, one in the scheme, and two in a `?p=` that may select a different page;
  69 queued URLs had another spelling already stored. URLs are now stored without
  tracking parameters (`canonical_url`), and the queue, citations, milestones,
  obstacles and merges match by `url_identity`. Existing rows are not rewritten.

- **A fetch records the requests it really made** (`tracker/ingest/fetch.py`,
  `tests/test_ingest_crawl.py`). A 404, which is not retried, was recorded as three
  attempts.

- **One busy host no longer holds the fetch slots every other host needs, and a run
  reuses connections** (`tracker/ingest/fetch.py`, `tests/test_ingest_crawl.py`).
  The global slot was held while waiting on a busy host, through the politeness
  sleep and through retry backoff, and 115 of the first 200 queued URLs are one
  host. The same queue order now runs in 20.1 s instead of 24.1 s. A run shares one
  connection pool, with a fresh client and cookie jar per request: cookies set
  within a redirect still work, none carry to the next article, and six pages from
  a local server used one connection instead of six.

- **Sync's enrich phase no longer bills the agent pass for rows its harvest never
  reached** (`tracker/cli/sync.py`, `tests/test_cli.py`, `docs/workflows/sync.md`).
  The fix `tracker enrich` got earlier never reached `sync`, which still handed the
  ~77,000-token agent every chosen row; even `--enrich-budget 0` paid for one call
  per chosen row. It now sees only the rows the harvest reached.

- **`tracker init` no longer reports rebuilding rows it left alone**
  (`tracker/upsert.py`, `tests/test_blocks.py`). Every run, including the one each
  deploy makes, printed "rebuilt capacity blocks on 187 project(s)" and "rebuilt
  parties on 160 project(s)" on a copy of production where not one row or value
  moved. It counted the projects whose rebuild had a disclosure to make, and a
  disclosure comes back whenever the rows warrant one, so a deploy log that always
  claimed work could not show when a deploy really moved something. A project now
  counts only when a row was rewritten or a figure filled.

- **A recorded decision is written where the next re-derive keeps it**
  (`tracker/logic.py`, `tests/test_unstated.py`). A decision — a model's ruling, a
  rule's repair, a cleared figure — was appended after the notes' generated and
  per-source lines, and the next re-derive moved it up among the other decisions.
  The lines were the same but the row counted as changed: the second `backfill
  derive` after this round's deploy reported 58 rows whose notes differed only in
  order. Each decision now goes in after the last line of prose, which is where a
  re-derive puts it, so one derive is a fixed point.

### Changed

- **The overnight loop is bounded in yuan, enriches once a night, and stops when
  nothing new is gained** (`scripts/overnight.sh`, `tracker/spend.py`,
  `tests/test_overnight.py`, `README.md`). The six nights to 2026-09-29 cost ¥9–34,
  ¥23 on average, and the 25M-token ceiling never fired: nine tokens in ten are
  cached prompt at a fiftieth of the price, so a token count said almost nothing
  about the bill. Now:
  - `--cny` (default ¥12) is checked before every paid phase, pricing the spend
    ledger at the rate for the hour each call was made; `--tokens` still applies.
    No single phase has cost more than ¥2.76, so a night ends under ¥15.
  - enrich runs in the first round only (`--enrich-rounds`) and chooses rows below
    T2, fewest missing fields first (`enrich --t2`), where `--target 0` had ranked
    the fullest rows first;
  - a round is progress only when a count falls below the lowest it has been that
    night — counts that wobbled back down had kept 2026-09-29 going for seven rounds
    that moved nothing;
  - the per-item judgements run at `low` effort (`--judgement-effort`);
  - the morning report shows yuan per command and stage, and the peak-rate share.

- **Enrich asks the model about the row it is enriching only**
  (`tracker/ingest/crawl.py`, `tracker/ingest/enrich.py`, `tracker/cli/enrich.py`).
  A roundup page names eight or twenty-eight campuses; the model wrote all of them
  and all but five were thrown away, and those replies were the dearest calls a night
  made. A note appended to the message — not to the prompt file, whose hash stamps
  every citation — asks for this project alone. `--no-focus` reads the whole article.

- **Enrich and the agents reuse a search result for a week**
  (`tracker/ingest/search.py`, `tracker/ingest/enrich.py`, `tracker/agent.py`,
  `tracker/config.py`). Each overnight round is a new process, so the per-run memo
  forgot every query and one night sent 487, mostly repeats. `TRACKER_SEARCH_CACHE_DAYS`
  (default 7, 0 is off); discovery never reads the cache.

- **The spend ledger names the stage inside a command** (`tracker/llm.py`,
  `tracker/ingest/enrich.py`, `tracker/cli/enrich.py`). A ninth column — `extract`,
  `settle`, `agent` — so the report can say which part of enrich spent the money.

- **The console's address now opens on a short front page, and signing in, asking
  for an account and resetting a password are pages of their own** (`/signin`,
  `/register`, `/forgot`). The old single page grew when you switched to creating an
  account, which knocked its whole layout off balance. Now each form starts at the
  same place on its own page, and nothing on a form appears or disappears while you
  fill it in. The site-plan drawing moved to the front page as its one illustration.

  A console link you open while signed out now brings you back to that page after
  you sign in. That covers the links in the morning email, the one an admin is sent
  when a sign-up is waiting, and any tab a deploy signed out. Before, you landed on
  Updates. Signing out goes to the sign-in page and says so. Signed-in readers still
  get the console at `/`. The approval email and `tracker users notify` link the
  sign-in page rather than the console's address, which is now the front page.

  Creating an account and choosing a new password no longer ask for the password
  twice: the field has Show, and a mistyped one is recovered at `/forgot`. A
  confirmation link now waits for a click instead of confirming when opened, so a
  mail filter that opens links cannot confirm an address for someone.

  Files: `tracker/webui/static/public/`, `tracker/webui/server.py`,
  `tracker/webui/assets.py`, `tracker/webui/static/app.js`, `tracker/account_mail.py`,
  `tracker/account_notice.py`, `tracker/accounts.py`, `tracker/cli/people.py`,
  `tracker/cli/serve.py`, `tests/test_webui.py`, `tests/test_self_signup.py`,
  `tests/test_user_admin.py`, `README.md`, `docs/README.md`,
  `docs/console-and-export.md`, `docs/architecture.md`, `docs/analysis.md`,
  `.env.example`; `tracker/webui/static/login.html` deleted.

- **The morning email goes to each person once a day, remembers what it sent, and
  never sends anything twice** (`tracker/notify.py`, `tracker/cli/people.py`,
  `tracker/migrations/0029_notify_ledger.sql`, `tracker/models.py`,
  `tests/test_notify.py`, `tests/test_cli.py`, `docs/analysis.md`, `.env.example`).
  It used to choose by the clock — "whatever we learned in the last N days" — and on
  production eight runs over three weeks sent one email. A failed or missed run lost
  its updates for good, a reboot reset the timer, the window's midnight was read in
  the wrong time zone, a re-run sent everything again, and the first address the
  provider refused stopped everyone after it. Now an update goes in if the person has
  not had it, it is worth interrupting them for, and either it was recorded since
  their last email and happened within 45 days, or it happened within the last two
  weeks (the catch-up for a new watch or a failed morning). Each message is retried
  through rate limits and provider errors with an idempotency key so a retry cannot
  deliver twice; a person still not reached is recorded as failed and owed those
  updates the next morning, while everyone else is still sent and the administrators
  are emailed. The age limit on anything emailed is now 45 days, down from 90.
  Disabled accounts are no longer emailed. `notify send --days` is accepted and
  ignored, so an existing schedule keeps working.

- **The Updates page leads with what needs attention** (`tracker/webui/static/app.js`,
  `tracker/webui/static/app.css`, `tracker/webui/server.py`, `tests/test_webui.py`,
  `docs/console-and-export.md`). Four tiles — new since your last email, needing
  attention, good news, still open — then what is new since your last email, then the
  rest of the window grouped by day for anyone who skipped an email, then a
  per-company table of how each watch's window went and what is still holding it.
  Each update says whether it was emailed to you, from the mailer's own record.

- **Picking from a short menu no longer pays the deepest reasoning rate**
  (`tracker/llm.py` — `judgement_extractor`, `tracker/config.py` —
  `deepseek_judgement_effort`, `tracker/cli/quality.py`, `tracker/cli/logic.py`,
  `tracker/cli/duplicates.py`, `tracker/ingest/enrich.py`, `.env.example`,
  `docs/ingesting.md`, `tests/test_stream.py`).

  `risks confirm`, `audit resolve`, `logic conflicts`, enrich's settle step,
  `logic resolve --llm` and `duplicates resolve --no-agent` each make one call per
  item. Each picks from a closed set of answers against evidence already in the
  prompt. All six reused the factory built for `infer`, whose case for `max` effort
  is "one call per project". Overnight that is up to a hundred `max` calls a round.
  This is the same inherited-`max` mistake the agent tier was split out to fix,
  measured then at 264,000 tokens a finding against an estimated 45,000. At `max`
  on a 6,000-token reply budget, `risks confirm` also ran out of room and came back
  unusable. They now use a judgement tier at `high` effort, the setting extraction
  already answers this kind of question at. `infer`, `point`'s identification and
  `logic check --read/--audit` keep `max`, because each really is one call per
  project. `TRACKER_DEEPSEEK_JUDGEMENT_EFFORT=max` restores the old cost for anyone
  who measures it doing better.

- **The agent reads an article's close as well as its lead, and every call reports
  its cache hits** (`tracker/agent.py`, `tracker/llm.py`, `scripts/overnight.sh`,
  `tests/test_agent.py`, `tests/test_overnight.py`).

  Every tool result is clipped from the front to 8,000 characters. For an article
  that kept the headline, the lead and the site navigation, and dropped the close,
  which is where a news piece puts its timeline and its objections. Extraction has
  always read articles through `crawl.truncate`, which keeps the head and the tail.
  The agent's `read_article` now does the same, within the same budget, and its
  quote is still checked against exactly what it was shown.

  `complete` is the most frequent call in the tool, a ~10,000-token system prompt on
  every article extracted, and it never read the provider's cache counts, so a broken
  prompt prefix on that path would have gone unnoticed. It reads them now, as does
  the agent loop's retry of a truncated turn, which had dropped them. The overnight
  morning report prints each command's cache hit rate beside its spend.

- **The capex view costs half what it did, and reads the database 21 times rather
  than 2,031** (`tracker/capex.py`, `tracker/webui/dataset.py`,
  `tracker/webui/server.py`, `tests/test_capex.py`, `tests/test_webui.py`,
  `docs/console-and-export.md`).

  Three kinds of repeated work: the duplicate finder ran twice per request (once in
  the payload, again inside `capex.rollup`); each of ~70 buyers re-scanned every
  open risk for its worst one; and each helper's own `select(Project)` found the
  previous helper's rows already freed — a session holds them weakly — so every
  project's tranches, parties and citations were lazy-loaded again, one query per
  project per helper. The finder now runs once and its pairs are handed to
  `rollup`, one scan answers every buyer (`capex.blocking_risks`), and
  `capex.working_set` holds the rows with their relationships for the whole
  payload; the rollup side also memoises the pure company/customer key functions.
  The duplicate finder's own logic is untouched.

  | on a copy of production, at the route | before | after |
  |---|---|---|
  | `GET /api/capex` | 1,001 ms, 2,031 statements | 393 ms, 21 |
  | hover-card briefing, uncached | 625 ms, 1,230 statements | 384 ms, 26 |

  The payload is byte-identical to the old code's on the production copy, and the
  tests hold each change to the code it replaced and the statement count to a
  constant as the database grows.

- **The console stops shipping data nothing on the page reads**
  (`tracker/webui/dataset.py`, `tracker/webui/server.py`, `tests/test_webui.py`,
  `docs/console-and-export.md`).

  Every projects-table row carried the project's `notes` audit log — 4.4 KB at the
  median, never read by `app.js` — and `/api/dataset` carried `queue`, `failed`,
  `feeds`, `required` and `exposure` (113 KB raw), views the console once had. The
  rows now omit `notes` (the project's own page keeps it) and the shell payload the
  five keys (`dataset.build` keeps them for the terminal interface). A 200-row page
  is 198 KB gzipped rather than 433, and `/api/dataset` 67 KB rather than 88.

- **The console opens the database once, and serves its heavy answers from a cache
  until something commits** (`tracker/webui/reads.py`, `tracker/webui/server.py`,
  `tracker/webui/dataset.py`, `tracker/cli/serve.py`, `tests/test_webui.py`,
  `tests/test_capex.py`, `docs/architecture.md`, `docs/console-and-export.md`).

  Every request built a fresh engine — three metadata queries and a re-read of all
  24 migration files — and never disposed it: 41 new SQLite connections for forty
  requests. A console now holds one read-only engine, reopened only when the file
  at the path is a different file (`scripts/sync_db.py` renames a new one over the
  old). The shell index, the capex rollup, the publisher survey and the citations
  list are cached until SQLite's `PRAGMA data_version` says another connection has
  committed — the right key because the console is not the writer — and the hover
  card shares the capex answer. Who is reading is never cached, and Updates is not
  cached at all. Cache hits on the production copy: `/api/dataset` 7 ms (was 118),
  `/api/capex` 2 ms, `/api/publishers` 1 ms, the hover card 5 ms; the first request
  after a commit costs what it did.

- **The publisher survey reads every citation once, not once per project**
  (`tracker/sources.py`, `tests/test_webui.py`).

  The Sources view and `tracker sources` asked for each project's citations
  separately: 483 queries, ~285 ms on the production copy. One ordered pass now,
  2 queries and ~185 ms, in exactly the per-project order the old queries returned
  — which matters, because equally strong claims are ranked by arrival — and the
  survey is identical, host for host.

- **The Updates page resolves the reader's watchlist once, not twice**
  (`tracker/feed.py`, `tracker/webui/server.py`, `tests/test_webui.py`).

  The route resolved it inside `feed.digest` and again to draw the list, 35-85 ms
  each. `feed.digest` now takes the resolved list as an optional `entities`
  argument; `tracker digest` is unchanged. `/api/updates` best 170 ms and 11
  statements, from ~245 ms and 14-17.

- **A publisher's refusal is remembered instead of waited on at every open**
  (`tracker/webui/article.py`, `tracker/webui/server.py`, `tests/test_webui.py`,
  `docs/architecture.md`).

  Opening a citation from a site that refuses the reader fetch waited on the
  network each time — up to the 25-second timeout — before showing the stored text
  it was always going to show. The refusal is now kept beside the reader cache for
  thirty minutes (`article.REFUSAL_TTL_S`), so it survives restarts and every
  process agrees; a success clears it.

- **`tracker capex` does the capex view's work once, as the console now does**
  (`tracker/cli/capacity.py`). The command ran the duplicate finder twice and
  re-scanned every open obstacle once per buyer; it now holds the rows for the
  block, hands the one set of pairs to the rollup and answers every buyer's worst
  obstacle in one scan. The JSON output is byte-identical on a production copy.

- **`enrich --select` and `sync` pass over rows with nothing left to ask**
  (`tracker/ingest/enrich.py` — `select_projects`, `tracker/cli/enrich.py`,
  `docs/workflows/enrich.md` + `.svg`, `tests/test_enrich.py`).

  Closest-first selection is stable, so the same rows came back every round: the
  ones a field or two short whose missing fields nobody has published. The agent
  pass had already stopped asking about those fields (`tracker.attempts`), but the
  harvest ran first. It re-read each row's own citations at full extraction cost,
  every overnight round, to find the same nothing. A row whose every empty fillable
  field is exhausted, asked `--max-attempts` times with no citation gained since, is
  now passed over, and the limit goes to the next row. A new citation brings it back,
  exactly as it reopens its fields.

- **`backfill dates` chooses what to fetch in 6.5 ms instead of 909**
  (`tracker/migrations/0026_source_url_index.sql`, `tracker/models.py`,
  `tests/test_db.py`). For each of the 5,535 undated queue rows it asks whether any
  citation quotes that URL, and `source` had no index a URL alone can seek on: the
  only one holding the column belongs to the UNIQUE (project_id, url) constraint and
  leads with `project_id`, so every question scanned all 3,421 citations. Migration
  0026 adds `ix_source_url`. The console's article reader for one URL goes from
  4.6 ms to 0.1 ms.

- **The test suite runs in two and a half minutes instead of nine and a half**
  (`tests/conftest.py`, `tests/test_cli.py`, `tests/test_webui.py`,
  `tests/test_tui.py`, `tests/test_ollama.py`).

  | cause | before | after |
  |---|---|---|
  | two `sync` tests walking every configured sitemap for real | 222 s | 0.25 s |
  | 1,390 setups each migrating a fresh database (~93 ms) | 179 s | 56 s: one template per run, copied per test |
  | typer rebuilding the Click tree on every `CliRunner.invoke` | `test_cli.py` 43 s | 15 s |
  | 90 test servers waiting out `serve_forever`'s 0.5 s poll to stop | 40.5 s | 1.2 s |

  The template is checkpointed before anything copies it, and the setup asserts
  this, because a WAL-mode main file on its own can be missing committed pages
  (`CLAUDE.md` §3). Every test still gets a file of its own, and tests about
  migrating still build from nothing.

### Added

- **The public front page carries a `websitelaunches-verification` meta tag**
  (`tracker/webui/static/public/home.html`), so that directory can confirm the
  console's domain is ours. It is a fixed string in a page that was already public.

- **`tracker changes --against <snapshot>` lists every value a run changed, beside
  the sentence now behind it** (`tracker/changes.py`, `tracker/cli/quality.py`,
  `scripts/overnight.sh`, `tests/test_changes.py`, `docs/data-quality.md`). The quality
  counts cannot see a wrong value that has a real quote — on 2026-09-30 they held
  steady while four went wrong — so the overnight loop's morning report now ends with
  the night's changes, rows created and removed, and decisions noted, against the
  snapshot it takes before round 1. An id SQLite reused after a merge reads as a new
  row, not an edit.

- **`tracker logic rule-out` takes back one claim a person finds wrong**
  (`tracker/cli/logic.py`, `tests/test_changes.py`, `docs/workflows/logic.md`). The
  audit's own repair, by hand: the citation's claim is marked decided-against
  (`misread` by default), the field re-derived from what still stands, and the
  decision recorded as the operator's with `--why`. It never types a value in.
  `logic resolve` needs a keyboard; this takes the citation by URL or id.

- **A command that spends will not start in DeepSeek's peak hours**
  (`tracker/llm.py`, `tracker/spend.py`, `tracker/cli/_shared.py`,
  `tracker/config.py`, `docs/ingesting.md`, `tests/test_cost_controls.py`). Every call
  between 09:00 and 12:00 and 14:00 and 18:00 Beijing time, Monday to Friday, costs
  double, and five runs started by hand on 2026-09-25 paid ¥18 for ¥9 of work. The
  hour is refused the way a missing key is, before anything is fetched or paid for.
  `TRACKER_PEAK_GUARD=off` pays the peak rate on purpose, `warn` only logs; a local
  model and the console are never refused.

- **`tracker/spend.py` prices a spend ledger** in yuan, from DeepSeek's published
  table and the hour of each call. `python -m tracker.spend report <ledger>` prints a
  night's spend by phase; `total` prints the sum the overnight ceiling reads.

- **The judgement tier alone can run on the local model** (`tracker/llm.py`,
  `tracker/config.py`, `scripts/overnight.sh`). `TRACKER_JUDGEMENT_PROVIDER=ollama`,
  or `overnight.sh --local-judgement` for a night, sends `risks confirm`,
  `audit resolve`, `logic conflicts` and enrich's settle step to Ollama while
  extraction and the agents stay on the API. Unmeasured here: read the rulings.

- **Anyone can ask for an account on `/register`, and an admin decides who gets
  one** (`tracker/accounts.py`, `tracker/account_mail.py`,
  `tracker/migrations/0030_self_signup.sql`, `tracker/models.py`,
  `tracker/webui/server.py`, `tracker/webui/auth.py`,
  `tracker/webui/static/views-account.js`, `tracker/cli/people.py`, `tracker/notify.py`,
  `tests/test_self_signup.py`, `docs/console-and-export.md`, `docs/architecture.md`,
  `.env.example`). Accounts could only be made at the host or by an invite code.
  **Create an account** now takes an email and a password: the address is confirmed
  by a mailed link, every admin is emailed, and the account waits on the admin page
  (or `tracker users approve`) until an admin lets it in, which emails them. It
  starts without the AI panels, which spend tokens on every click; an admin switches
  them on, per account, in the same step or later. An invite code on the same form
  still signs somebody straight in, with the panels. **Forgot password?** emails a
  one-hour, single-use link. The forms answer the same whether or not an address has
  an account, links are built only from the configured console address and stored
  hashed, a guessed link counts toward the sign-in lockout, and mail is budgeted per
  visitor, overall and per address. Every existing account keeps full access,
  panels included, and the morning email skips accounts not yet approved.

- **When DeepSeek's balance runs out, the night carries on on a reserve**
  (`tracker/llm.py`, `tracker/config.py`, `.env.example`, `docs/ingesting.md`,
  `tests/test_llm_reserve.py`). An empty balance used to end the loop where it
  happened: every later call failed the same way, and a night that had spent half
  its budget stopped with half its work undone. With `TRACKER_OPENCODE_GO_API_KEY`
  set, DeepSeek's "balance empty" answer (HTTP 402) sends the same request to
  OpenCode Go, which serves the same DeepSeek models, and the rest of that command
  stays there. Nothing else triggers it, the two never bounce between each other,
  and each new command asks DeepSeek first, so a top-up takes effect by itself.
  The spend ledger names the model that answered. Go refuses a request without
  a session ID, so the tool sends one per command and names itself as
  `dc-tracker`; Go says it is meant for coding agents, which is a known risk
  to the operator's Go account (`docs/ingesting.md`).

- **A day with no news still gets an email: what to watch for on each project**
  (`tracker/watchfor.py`, `tracker/notify.py`, `tests/test_notify.py`). Every open
  obstacle on every followed project, however old, with how long it has been open
  and the milestone that would clear it. A day with news carries a short version
  under the news. Both link to the full list and to the week on the Updates page.

- **A Watch for page in the console** (`tracker/webui/static/views-watchfor.js`,
  `tracker/webui/server.py` — `/api/watch-for`, `tests/test_webui.py`). The full
  list the email links to: each followed project's open obstacles, most obstructed
  first, with the track each one holds, its source and quote, the milestone that
  would clear it, and unconfirmed obstacles kept apart. Filters by severity and by
  company.

- **`tracker notify status`** (`tracker/cli/people.py`, `tracker/webui/catalog.py`).
  Every run and every email sent or failed, per person, from the mailer's own
  record: the answer to "did they get Tuesday's email?".

- **A real headless browser reads pages that only exist once their JavaScript
  runs** (`tracker/ingest/fetch.py`, `pyproject.toml`, `tracker/cli/_shared.py`,
  `tracker/cli/sync.py`, `tracker/cli/enrich.py`, `tracker/cli/ingest.py`,
  `tests/test_browser_fetch.py`, `README.md`, `docs/design-decisions.md`,
  `docs/ingesting.md`). Of the 1,340 URLs the crawl could not read, 180 came back
  as empty shells — an Applied Digital campus update is 74 characters of prose over
  HTTP. The new `[browser]` extra drives Chrome's headless shell through plain
  Playwright as the top escalation rung: the same page reads 4,090 characters. It
  runs only for pages both cheaper rungs fell short on, and it is used
  automatically once installed rather than behind `--browser`. It disguises
  nothing — it sends the crawler's own user agent — and it asks `robots.txt` first,
  treating a file it cannot read as a refusal, so a site that refuses crawlers
  (DataCenterDynamics) stays refused. Crawl4AI remains a fallback where it is the
  one installed; it now bundles Patchright, a fork built to hide automation, which
  this project will not use.

- **An admin can manage every account from the console as well as the terminal,
  and anyone can change their own password there** (`tracker/accounts.py`,
  `tracker/webui/server.py`, `tracker/webui/auth.py`,
  `tracker/webui/static/views-account.js`, `tracker/webui/static/app.js`,
  `tracker/cli/people.py`, `tracker/account_notice.py`,
  `tracker/migrations/0028_account_admin.sql`, `tracker/webui/catalog.py`,
  `tests/test_user_admin.py`, `docs/console-and-export.md`, `docs/architecture.md`).

  Accounts could be added, re-passworded and deleted at the terminal, and nothing
  else: an address could not be corrected, an account could not be locked without
  deleting its watchlist, and nobody could end somebody's sessions or change their
  own password. Now `tracker users` also has `show`, `edit` (email, name, whether
  it sees the whole database), `disable`/`enable`, `signout` and `admin`, and an
  admin gets the same controls on a new admin page (`/admin`). Granting admin is
  terminal-only, so a stolen admin session cannot make itself permanent, and an
  admin cannot lock or delete their own account from the page. A signed-in person
  changes their own password at `/account` with no current password asked; every
  other session of the account ends and theirs stays signed in.
  `tracker users notify --to <address>` emails an account's current settings to an
  address you type — after an address change, usually the old one — with an
  optional subject, message and old address. It carries a password only when given
  `--new-password` or `--ask-password`, which also set it on the account, so the
  email and the account cannot disagree; a failed send undoes the change.

- **A test that reaches for the network fails, and names the host**
  (`tests/conftest.py`, `tests/test_cli.py`, `README.md`). "A fresh clone with no
  network produces a green run" was stated but never checked: the two `sync` tests
  above passed while walking live sitemaps, because the code treats a failed fetch
  as just a failed fetch. An autouse fixture now refuses any DNS lookup or connection
  past loopback at once and fails the test at teardown, whether or not the code
  swallowed the error; tests marked `network` or `llm` are exempt. It also clears
  the proxy variables per test, which is what made it work: the dev machine reaches
  the internet through a proxy on loopback, so httpx's traffic went to 127.0.0.1 and
  the proxy made the outside connection out of sight. asyncio's `sock_connect` is
  hooked too, because the Windows event loop connects without calling
  `socket.connect`.

- **Each queued URL records how many tries in a row it has failed the same way**
  (`tracker/migrations/0027_url_failure_streak.sql`, `tracker/models.py`,
  `tracker/ingest/crawl.py`). `attempts` counts every request over a URL's life and
  `error` holds only the latest failure, so nothing could tell a URL that failed
  once from one failing identically for a month. `ingest_url.failures` is the
  length of the current streak: the same failure extends it, anything else restarts
  it (`crawl.failure_reason` ignores the digits and reply text that vary between
  tries of one failure). On a URL that was read successfully it counts consecutive
  failed re-reads. It is backfilled so every URL failing today gets exactly one more
  automatic try.

- **`tracker backfill urls` repairs what ingest stored before it compared URLs by
  identity** (`tracker/backfill.py`, `tracker/cli/quality.py`,
  `tests/test_url_repair.py`, `docs/workflows/sync.md`). The fixes above stop one
  article being cited twice and a read article being queued for retries, but
  neither reaches rows already stored. On the snapshot, 17 rows held 23 extra
  citations of an article they already cited — one market report five times over,
  each Google result carrying its own `srsltid` — and 36 articles a citation shows
  were read sat in the retry pool, each costing a fetch and often a model call per
  run. It previews by default. `--apply` folds each extra copy into the earliest by
  `tracker merge`'s rule for a shared citation (10 claims only a copy held were
  carried) and puts the read articles back to `ok`. No figure moved on the
  snapshot, and a second pass finds nothing.

### Removed

- **The console routines, and the runner code only the console used**
  (`tracker/webui/workflows.py`, `tracker/webui/runner.py`, `tracker/webui/runs.py`,
  `tests/test_workflows.py`, `docs/console-and-export.md`, `docs/architecture.md`).
  When the console stopped running commands these stayed behind with nothing
  reaching them but their own tests: the six named routines (342 lines),
  `Runner.start_workflow` / `_execute_workflow`, `Runner.snapshot`, and
  `runs.history` / `runs.read_log`. The runner and the runs module stay, because
  `tracker tui` runs its command pane through them.

### Fixed

- **The agent pass no longer bills the expensive rung for rows the harvest never
  opened** (`tracker/cli/enrich.py`, `tests/test_enrich.py`,
  `docs/workflows/enrich.md`, `docs/workflows/enrich.svg`,
  `scripts/render_workflow_diagrams.py`).

  `run_many` divides the article budget across every selected row and stops when it
  runs out, leaving the tail of the list untouched. The agent pass was handed every
  id that had been *selected*, not the ids that were actually worked. On the shape
  that exposed it — `--all` over 403 rows at the default `--budget 200` —
  `fair_share` is `max(1, 200 // 403)`, so each row gets **one article a round**, the
  budget is gone after roughly fifty rows, and the ~77,000-token agent then ran on
  all 403.

  | | before | after |
  |---|---|---|
  | rows the harvest reached | ~50 | ~50 |
  | rows billed the agent pass | **403** | **~50** |
  | share of ~31M tokens spent on unharvested rows | **~85%** | 0 |

  The command even printed "article budget spent before every project was reached"
  a few lines after having paid for those rows.

### Added

- **`enrich --basics`, and a free `clean` condition that sizes the job first**
  (`tracker/clean.py`, `tracker/attempts.py`, `tracker/cli/enrich.py`,
  `tracker/ingest/enrich.py`, `tracker/gapfill.py`, `tracker/gaps.py`,
  `tests/test_attempts.py`, `tests/test_clean.py`, `tests/test_enrich.py`,
  `tests/test_cli.py`, `docs/workflows/enrich.md`, `docs/workflows/enrich.svg`).

  A mode that chases only the eight fields which say what a project *is* — `name`,
  `company`, `state`, `country`, `phase`, `mw_planned`, `mw_built`,
  `expected_online` — and a `basics_defined` condition on `tracker clean` that
  reports the same question for free, so the size of the job is visible before
  anything is spent.

  **Presence alone could not be the check.** Five of the eight are `NOT NULL` and
  `ck_project_locality` forces a city or a county, so a scan for *missing* basics
  returns zero rows. The condition also asks whether a value rests on a citation:
  a row whose `phase` nobody ever stated reads `announced` and presents it as
  though a source had said so. `gaps.provenance` has returned `DEFAULTED` for
  exactly that all along and nothing acted on it. `country` is exempt — no article
  about a campus in Ohio says it is in the United States, so demanding a citation
  would fail the whole database for being right, which the hand-cleaned reference
  row caught immediately.

  `basics_defined` is reported but is **not** a tier condition, following
  `capex.suspected_duplicates`: adding one moves every row's tier in a single commit
  and buries the signal it exists to raise.

- **Three rails that decide what the agent is never asked** (`tracker/attempts.py`,
  `tracker/cli/enrich.py`, `tracker/ingest/enrich.py`, `tracker/gapfill.py`).

  All three save by not making a call, which is the only saving worth the name at
  ~77,000 tokens a row.

  `--fields a,b` narrows the question. `gapfill.fill` has taken a `gaps=` list all
  along — its docstring says "Passing it narrows the run — `enrich` knows which
  fields it cares about" — and **no production caller ever passed one**, so every
  run asked about all eight fillable fields whatever it wanted. `--basics` is its
  first real user, asking about four.

  `--max-attempts` (default 2) stops re-asking a field nobody has published.
  `tracker/attempts.py` records a fruitless asking in `project.notes`, the prose
  channel `upsert._merge_notes` never regenerates, for the reason
  `audit.settled_codes` gives for having no `audit_decision` table. It is a cap and
  not a verdict: each record carries the citation count at the time, and a row that
  gains evidence reopens every field — `audit.settled_codes` also documents what a
  decision that never expires costs, on the row where the muzzled detector had most
  recently been right. `Filled.missed` exposes what `apply_facts` already computed
  and threw away.

  `--token-budget N` stops the agent pass **between** rows, using what rows have
  actually cost this run rather than a constant. Never mid-row: aborting a call in
  flight spends the tokens and stores nothing, which is the waste it exists to
  prevent rather than a way to prevent it. A budget too small for a single row
  attempts nothing and says so.

  The same narrowing reaches one rung earlier: `search_queries` skips exhausted and
  unwanted fields, because each query is an API call and every hit it returns is an
  article to read.

### Added

- **The console's version number is derived from the commit count**
  (`tracker/release.py`, `tracker/cli/quality.py`, `tests/test_release.py`).

  The header read `v0.1.0` on a repository with 190 commits — a number nobody had
  touched since the first commit, sitting in the most-read place on the page. It
  is now the commit count with dots before the last two digits: 190 becomes
  `1.9.0`, 7 becomes `0.0.7`, 1,234 becomes `12.3.4`.

  `tracker version --stamp` writes it into `tracker/__init__.py` and
  `pyproject.toml`; `--number X.Y.Z` overrides the derivation for a real release.
  Both files, always — a reader who finds them disagreeing cannot tell which one
  is the version.

  **Derived rather than typed, and stamped into source rather than stored.** The
  number is a fact about the repository, so asking a person to retype it each
  deploy only creates a deploy where they forget. And it goes through GitHub like
  code: a version written on the host is reverted by the next poll, and one kept
  in the database would be a label that can disagree with the code actually
  running — which is the confusion the health endpoint's commit readout exists to
  prevent. Stamped into the source, the number in the header is necessarily the
  number of the commit serving it.

  It trails its own repository by one, because stamping is itself a commit.
  Closing that would mean writing the file from a commit hook or amending after
  the fact, both worse than a label one behind.

  Two faults worth keeping in the tests. The pattern that finds the version in
  `pyproject.toml` first carried the DOTALL flag, so `.` matched newlines and the
  walk from `[project]` backtracked catastrophically — measured at 0.65s over 24
  lines and effectively never over a real file. It did not fail, it **hung**,
  which is the worst way for a regex to be wrong. And the writer wrote as it went,
  so a miss on the second file left the first stamped and the two disagreeing;
  both rewrites are now computed before either is performed.

### Changed

- **Four publishers the database nominated itself** (`tracker/seed/feeds.toml`).
  `tracker feeds` ranks hosts whose claims already decide stored values against
  what this file lists, and four of its candidates are now configured:
  servercountry, American RE Partners, Industrial Info and Epoch. Measured by
  walking them: **240 matching URLs** on the next `--deep`.

  **They are `[[sitemap]]` entries, and that is the whole decision.** `parse_feed`
  truncates to the first 60 entries in document order and never sorts — right for
  RSS, and right for datacenterfrontier's article sitemap, which is ordered
  newest-first. None of these is, and six of the eight candidates carry no
  `lastmod` at all, so there is nothing to sort by. As feeds the same four would
  have yielded 9 URLs instead of 240, and American RE Partners would have yielded
  **zero for ever** while looking configured: all 30 of its matches sit past
  position 60.

  Four candidates were declined and the reasons are in the file: two answer HTTP
  403 to the feed fetcher (one of them to every rung), one is PR Newswire's Israel
  locale rather than its US wire, and one matches a single URL in 105.

  These rows arrive with no `published_at`, which is what the merge tiebreak ranks
  on — `tracker backfill dates` is the remedy. And with no date the age cutoff
  cannot apply, so the first `--deep` queues the whole archive at once: budget
  `--limit`, because each queued row is an LLM call.

- **Web search now looks for a place and an event, not for a project it already
  knows the name of** (`tracker/ingest/search.py`, `tracker/funnel.py`,
  `tracker/cli/sync.py`, `tracker/normalize.py`, `docs/workflows/sync.md`,
  `tests/test_search.py`, `tests/test_funnel.py`).

  Search was the one discovery path meant to reach past the configured feeds, and
  it could not. It asked a model to **name projects** to search for, which reaches
  only projects somebody already wrote enough about for a model to have learned
  them — the ones already stored. It also hard-coded twenty-five operator names,
  Nebius not among them, and told the model to avoid 60 of the ~300 projects held,
  so it re-proposed the other 240 and paid a search each to be told we had them.

  A query now names a place and an event — *"Loudoun County Virginia data center
  rezoning application"* — and so needs neither the operator nor the campus. That
  is the whole difference: a county votes on a rezoning before anybody announces
  anything and publishes the agenda either way, so this can surface a site nobody
  here has heard of. Ten events, each carrying a term the discovery filter already
  recognises; places ranked out of the database, clusters first because campuses
  cluster. No model anywhere in it.

  **And it can finally be judged.** Every other source here is measured on what it
  produced, and search was the exception: it recorded the whole query text as its
  provenance, and a planned query is never issued twice, so the funnel held
  hundreds of groups of one. A row now records `search:<template>:<place>` and the
  funnel rolls the place up, so a template gets one line with a real call count —
  and a query that crossed the ten-call threshold can no longer be formally
  proposed for retirement with advice to drop a query that will never be issued
  again.

  Four things worth knowing before reading the numbers:

  - **A place the filter cannot accept is named, not skipped.** `exclude` is a
    substring test, so `summit` (there for conference write-ups) and `stock`
    (finance coverage) make Summit County in CO, OH and UT plus Stockton,
    Woodstock and Comstock unsearchable for any query at all. Left in the plan
    such a place spends a slot every run and returns silence.
  - **Each run walks the diagonal of the cross product**, preferring pairs that
    have produced nothing. Rank order alone spends a whole run on one county and
    re-runs the identical queries the next night, which is the problem this
    replaces wearing a new hat.
  - **A template that queues nothing is invisible to the funnel**, which is
    derived from `ingest_url` and so cannot tell "ran and everything was filtered"
    from "never ran". The run itself now prints per-template counts, because that
    is the only place the distinction exists. It is not hypothetical: `abatement`
    behaved exactly this way, which is why "abatement" joined `risk_signal`.
  - **`already_known` will go up.** Overlapping templates re-find the same URLs
    and that is healthy. The number that should fall is `no_project`.

  `--from-llm` stays, labelled separately. It is circular, but it is the one path
  that can name an operator in a place holding no rows — and running both is what
  lets the funnel say which is worth the quota instead of leaving it asserted.

- **`--search N` means N queries** (`tracker/cli/sync.py`). It used to mean "ask a
  model for N", while the number actually issued was capped separately inside the
  run, so `--search 25` announced 25 and sent 10.

- **"(no feed)" means `enrich`, and three places said otherwise** (`tracker/funnel.py`,
  `tracker/cli/sync.py`, `docs/sources-and-feeds.md`). A comment, a docstring and
  the sentence the report prints all attributed the 2,148 wasted calls with no feed
  to "search and archive sweeps" — and both of those record a feed, search a
  `search:` label and an archive sweep the sitemap's own name. Left alone, a reader
  would now see a `search:rezoning` row in the table and a line underneath saying
  search has no feed.

- **A queue drop can name a whole search template** (`tracker/ingest/discover.py`).
  `--feed` ending in a colon matches every label beneath it, which is the only way
  to clear a retired template's pending rows — the funnel reports a rolled-up group
  name that no stored row holds. No existing feed name ends in a colon, so nothing
  that matched exactly before can start matching more.

- **"abatement" is a risk-signal term** (`tracker/seed/feeds.toml`). A county
  granting or refusing a tax abatement is the public decision that most often
  precedes a campus, and the vote gets reported where the announcement does not.
  This widens the queue for every feed and sitemap, not only for search; the topic
  tier is what bounds it, and "Ohio steel mill wins tax abatement" is still
  dropped.

- **Every DeepSeek tier runs one model, named in one place**
  (`tracker/config.py`, `.env.example`, `docs/data-quality.md`,
  `docs/console-and-export.md`, `tests/test_config.py`).

  **The id is `deepseek-flash`, with no version in it.** That is DeepSeek's
  naming: the versioned `deepseek-v4-flash` is deprecated and still routed to the
  current flash model, which is why the old value here kept working long after the
  model behind it changed. A versioned id matching the model's *name* rather than
  its id — `deepseek-v4.1-flash` — is routed nowhere and fails every call, which is
  exactly what shipped for one deploy before this. The published id is in the
  pricing page, and that is where to read it rather than deriving it from a release
  note.

  The three model settings held the same string written three times, and the
  reasoning tier held a fourth. A provider that renames its models faster than this
  project releases will eventually have two of them updated and one forgotten,
  which surfaces as a 404 on whichever path is least exercised. They now share one
  constant, `DEEPSEEK_MODEL`, and that is the whole edit next time.

  `TRACKER_DEEPSEEK_MODEL_ALL` moves every tier from the environment, so the host
  can follow a rename without a deploy. A tier set explicitly by its own variable
  wins over it — otherwise the override would silently overwrite a deliberate pin,
  which is the opposite of what an override is for.

  **The judgement tier came off the heavier model, and that part is not measured.**
  `deepseek_reasoning_model` ran `deepseek-v4-pro` on the argument that `infer` and
  `logic conflicts` are one call per project or per contested field, so depth was
  affordable there in a way it is not on the path that reads every article. That
  held while the two were a generation apart. The current flash model is a later
  one than `v4-pro`, so paying the pro rate now buys an older model — and the agent
  loop
  behind `logic resolve`, at nine to twelve calls per finding, is where a per-token
  premium is felt hardest.

  Nothing about this has been measured on this corpus, and the config, the
  `.env.example` and `docs/data-quality.md` all say so rather than presenting it as
  settled. If judgement gets visibly worse, pin `TRACKER_DEEPSEEK_REASONING_MODEL`
  back to a pro model for one overnight round and compare.

  Effort is untouched: extraction `high`, infer `max`, agent `high`. The tiers now
  differ by reasoning effort alone, which is what they always differed by on
  DeepSeek — the model name was the second lever, and it is now idle.

- **The drawer's AI overview is an analytical briefing, and the console renders
  full markdown for it** (`tracker/prompts/overview-v3.txt`, `tracker/overview.py`,
  `tracker/webui/static/app.js`, `tracker/webui/static/app.css`,
  `tracker/webui/static/views-help.js`, `tests/test_overview.py`,
  `tests/test_webui.py`).

  The panel used to be one sentence and two bullets, capped at 110 words. That was
  the right size for a summary and the wrong size for the question a reader
  actually has in front of an open row: they can already see the table, so what
  they want is the reasoning over it.

  **This length rule has now been reversed once, and the reason it was imposed
  still stands.** A 231-word briefing was measured as scrolled past, so it was cut
  to 110 — but the fault recorded at the time was that it rendered as "one grey
  slab", which is a structure problem wearing a length problem's clothes. Nothing
  in the old panel could break 231 words into anything a reader could skim: no
  headings, no tables, no nested lists. The renderer is the half of this change
  that makes the other half safe, and `test_stream.py` carries the history so the
  next person to find this long does not simply cut it again.

  `overview-v3` asks for 220 to 400 words in three fixed sections — a read of the
  build, what would move it, and how far to trust the row — with the analysis
  named as analysis. The middle section has to name observable events specific
  enough to go and look for: a signed interconnection agreement, a
  planning-commission vote, a transformer order. "Further announcements" is
  explicitly not an answer.

  **The honesty rules did not get more relaxed; they got a paragraph of their
  own.** A longer answer is a larger surface for the failure this panel has always
  been able to produce — fluent sector commentary about a two-field row, which
  reads exactly like knowledge. So the prompt says that in as many words: more room
  is room to reason, never room to supply facts, and a short section is the correct
  output for a thin row. The rule about reading the five tracks one line at a time
  is carried over unchanged, because grouping two tracks into one claim is still
  the most damaging mistake available here.

  **The renderer grew to match, and grew the way it had to.** It now handles
  headings, ordered and nested lists, tables with alignment, block quotes, fenced
  code, rules and strikethrough. The easy way to do that is to hand the string to a
  markdown library and assign the result as HTML — and that is the one shape this
  panel must never have, because the string is written by a model out of articles
  fetched from the open web. It is the least trustworthy text on the page. Every
  branch emits a React element or a string, so a `<script>` in a briefing is
  characters on the screen; links are still flattened to their text, because a
  clickable destination chosen from an untrusted page is a phishing surface and the
  citations below the panel are the real links. `test_webui.py` now fails the build
  if the raw-markup escape hatch appears anywhere in `app.js`, comments included.

  The parser is exercised where it runs — the tests lift it out of the shipped
  `app.js` and drive it under node, skipping when node is absent, because a second
  copy of the rules written in Python would pass while the shipped one was wrong.

  **Two layout findings, both measured rather than guessed.** Table cells wrap:
  `nowrap` bought a horizontal scrollbar on essentially every table in a 420px
  drawer, and a row you have to drag to read is worse than a row two lines tall.
  And the collapsed height went to 12em rather than up: at 19em the fade landed
  inside the first table, so the panel showed a header row with nothing under it,
  which reads as a table that failed to load rather than as text that continues.
  Cutting inside a paragraph is unambiguous.

  `MAX_TOKENS` is 8192, up from 4096, which was sized against the old shape. It is
  a ceiling, not a target — the capex hover card shares it and still asks for 35 to
  60 words.

  **The panel keeps the no-thinking model tier, and that is the cost of this
  change.** The briefing generates when a row is opened, so the model's speed is
  the page's speed; a reasoning model would spend most of its budget before the
  first visible word and leave the card blank for as long as it took. So a longer
  briefing is a longer stream from a model that does not deliberate, and the
  quality of the analysis is bounded by that. Streaming is what makes it readable:
  the opening prose, which is the part somebody needs, arrives first and the
  sections fill in under it while they read.

  The runaway sentinel is kept exactly as it was. It cuts the stream when a model
  finishes and starts over, it matches on line starts, and a 400-word briefing
  offers it many more line starts than three lines did — so a test now streams a
  full analytical briefing through it and fails if it cuts, alongside one that
  fails if it stops cutting a model that restarts.

### Fixed

- **A `sync --full` run died after the search phase had been paid for**
  (`tracker/cli/sync.py`, `tests/test_cli.py`). The search block named its list of
  planned queries `plan` — which is also the name of the phase list built at the
  top of the run and read by `step()` for every phase afterwards. Prospect raised
  `ValueError: 'prospect' is not in list` and took extract, refresh, enrich and
  settle down with it, on a live host, after sixty searches had already been
  spent.

  **The suite missed it because every `sync` test runs keyless**, so `--search`
  resolves to 0 and the search block never executes. 2,954 tests passed over code
  that could not complete a single `--full` run. The regression test therefore
  configures a search key and stubs the backend, and it was checked by
  reintroducing the bug and watching it reproduce the same `ValueError`.

- **A preview no longer says it repaired something** (`tracker/cli/logic.py`).

  `logic resolve --auto` without `--apply` writes nothing — it is the dry-run half
  of an explicit pair in `scripts/settle.sh` and `scripts/resolve.sh`, one of which
  says so in its own comment. It printed `repaired #14 …` anyway, for rows it had
  not touched.

  `resolve_drift` computes the same list either way, deliberately, so the preview
  and the change come from identical code — but the label was unconditional. It now
  reads `would repair`, followed by the same line `logic conflicts` already prints
  when it is proposing rather than writing.

- **The console reports its commit from inside a worktree** (`tracker/webui/server.py`,
  `tests/test_webui.py`).

  `GET /api/health` answers "is my fix live yet?", and it reads `.git` directly
  rather than shelling out to `git` because it answers on every health check. That
  read assumed `.git` is a directory. In a git worktree it is a *file* holding
  `gitdir: <path>`, so `.git/HEAD` raised `NotADirectoryError` and the commit came
  back as unknown.

  Harmless in production, which is an ordinary checkout — and corrosive everywhere
  else. This project is worked on in worktrees, so `test_health_reports_the_commit_
  it_is_serving` failed on every single run and the deploy runbook had to name it as
  an expected failure. A suite that is always one red is a suite nobody reads, and
  the next real failure hides behind the one everybody has learned to skip.

  **HEAD is per-worktree; refs are shared**, which is the half a naive fix misses.
  A worktree's gitdir carries its own `HEAD`, but `refs/heads/*` and `packed-refs`
  live in the common directory its `commondir` file points at — so following the
  pointer and then resolving the branch beside `HEAD` finds nothing, and falls
  through to a packed-refs scan that also finds nothing. Measured against the three
  implementations: the old one raises, pointer-following alone returns None, and
  splitting the two directories returns the commit. All three are pinned.

- **A finding the model settled is now recognised as settled** (`tracker/triage.py`,
  `tracker/audit.py`, `tests/test_triage.py`).

  The open-findings count could not fall through this path, and the reason was a
  sentence shape. Decisions are recorded as prose in the row's notes and parsed back
  by `audit.settled_codes`, which asks whether the edit still holds before it treats
  a code as answered. It recognises the word `empty`. `apply_rule_out` interpolated
  the raw value and wrote `-> None`, which the reader takes for a value that was
  reverted — so it re-opened the finding.

  Only the *emptying* rulings were lost, which is the case this whole module exists
  for: rule out every wrong claim and let the field go empty rather than invent a
  number. A ruling that left a surviving figure recorded a number and settled
  correctly, and a decline writes no arrow at all and settled correctly too. So the
  model's refusals were remembered and its answers were not, and the overnight loop
  was sized on the opposite assumption — "a finding the agent answered *or declined*
  is recorded and never re-offered". Every successful ruling was re-offered, and
  re-paid for at ~45,000-260,000 tokens, on every later run.

  `audit._fmt` is now public as `fmt_value` and both sides use it, for the reason
  `logic.one_line` is public: the module that writes a sentence and the module that
  reads it back a day later must not each have their own idea of what "empty" looks
  like. A test walks the round trip — rule, record, read back — for an emptied field,
  a surviving figure and a date.

  Second hole closed with it: `conflicts.supersede` is idempotent, so re-ruling an
  already-ruled claim marked nothing while still reporting a repair — the exact
  failure `apply_rule_out`'s own guard exists to stop, which covered "no citation
  claims this field" and not "already ruled out". It is refused now, but only against
  *its own* reason, so relabelling a `superseded` claim as a `misread` still counts
  as the real change it is.

- **`logic resolve` no longer pays a model to answer questions it cannot answer**
  (`tracker/triage.py`, `tracker/cli/logic.py`, `tests/test_triage.py`).

  "An agent rules claims out of the merge, which is available on every code" was the
  justification for making it the default, and it was wrong. Superseding a claim
  moves a **project scalar**; it cannot delete a milestone, close an obstacle,
  relabel a tranche or edit a quote.

  The six tranche rules each declare a project-level field — `mw_built`,
  `mw_planned`, `expected_online` — so each one looks answerable, and ~250 of them
  are in the backlog. Every one was handed to a model that read whole articles and
  then said the only thing available to it. `value_without_evidence` is worse: it
  fires *because* no citation claims the field, so `apply_rule_out` refuses it by
  construction, after the reading is paid for.

  `triage.can_rule_on` withholds those before a model is called and the CLI prints
  the held-back codes in one line — the shape `_triage_by_model` already used, since
  a finding that silently vanishes reads as a finding that was fine. It removes spend
  and no outcome: every finding it holds back could only ever have ended in
  `leave_alone`.

  `--limit` now applies *after* that filter rather than before, for the reason the
  menu path already documented: the limit is a budget for calls, and slicing first
  spent it on findings that never reach a model.

  The list is hand-written because nothing in a finding betrays that its subject is a
  tranche, so a new rule about tranches needs a new entry in
  `UNANSWERABLE_BY_RULING`; a test pins each member against the rule that raises it.
  The honest ceiling is unchanged — those findings need an edit to a `capacity_block`
  row, and no such command exists.

- **The agent is told what the finding is about** (`tracker/cli/logic.py`).

  `Finding.subjects` names the specific obstacle, milestone or track a finding
  concerns. It exists because without it the model was handed a quote about something
  else and declined, correctly, looking stubborn. The question built for the agent
  read the attribute in the singular; the field is plural, and `getattr` with a
  default swallowed the miss. The `About:` line was never emitted once, while the
  comment above it said the opposite.

- **The code counts in the docs matched no version of the code**
  (`docs/workflows/logic.md`, `tracker/logic.py`, `tracker/triage.py`,
  `tracker/cli/logic.py`, `tests/test_logic.py`, `scripts/render_workflow_diagrams.py`).

  Four modules and the workflow page all said "11 of 16 codes have no action". There
  are 22 codes in circulation and 6 carry an action. Nine of the sixteen without one
  sit in `ACTIONS` as a deliberate empty tuple with a comment saying why; the other
  seven are not in the table at all and reach the same answer through `.get`'s
  default. The behaviour is identical and the record is not — an empty entry is a
  decision somebody wrote down, a missing one is a rule added without anybody asking
  the question. One of the seven, `value_above_its_evidence`, is worth asking about:
  a claim exists there and is too low, which is exactly the shape `triage` repairs.

### Added

- **The server answers the table's questions; the browser stops downloading the
  database** (`tracker/webui/query.py`, `tracker/webui/dataset.py`,
  `tracker/webui/server.py`, `tracker/webui/static/app.js`,
  `tracker/webui/static/app.css`, `tests/test_webui.py`).

  Every view was drawn from one response holding every project with every
  citation, milestone, tranche and provenance record, and the browser did the
  searching, filtering, sorting and paging itself. At 437 projects that is
  **4,825 KB of JSON built in 551 ms**, all of which had to land and parse before
  the first row could be drawn — and it grows with the database, which is a
  dataset that teaches its reader to open it less.

  `GET /api/projects?q=&state=&phase=&conf=&risk=&severity=&quoted=&sort=&dir=&offset=&limit=`
  returns thirty rows and a `total` for the whole filter; scrolling asks for the
  next thirty. `/api/dataset` keeps a **light index** of every project — identity,
  the headline figures, open obstacles — which is not optional: both vendored map
  components plot every project at once and `dc-map3d.js` reads
  `window.DCTRACKER.projects` directly rather than taking props, and all three
  call `p.risks.some(...)` unguarded, so a row without that array is a blank map
  and no error. A test pins it. `/api/capex` and `/api/articles` are their own
  routes, fetched when their view opens; the rollup alone was 304 ms of the old
  payload's 406 ms, charged to five views that never draw it.

  | | before | after |
  |---|---|---|
  | first screen, 437 projects | 4,825 KB raw / 114 KB gz | **390 KB raw / 17 KB gz** |
  | server time for it | 551 ms | **73 ms** |
  | `/api/articles` | (in every payload) | 1 KB at rest, ~40 KB per publisher opened |

  A table row is `dataset.project_payload` **minus a named list** rather than a
  second builder, so the row and the project page cannot describe a project
  differently; the test asserts the subtraction in both directions. Sorting
  refetches from the first page rather than reordering what is loaded — sorting
  thirty of four hundred rows and presenting it as the ranking is a lie with
  nothing on screen to catch it. "Quoted only" is the one filter that cannot be a
  `WHERE` clause, because a value's tier is derived from its sources rather than
  stored; it is computed once and memoised against a fingerprint of the data.

  The terminal UI keeps the full payload: `tracker/tui/data.py` calls
  `dataset.build` in-process with the database beside it, so it pays no wire cost
  and starving it would be a cost with no saving. The file export is untouched.

- **The console says it is waiting instead of looking like an answer**
  (`tracker/webui/static/app.js`, `tracker/webui/static/app.css`).

  Now that the table asks the server, there is a real gap between a keystroke and
  its answer, and an empty table during it reads as "no results" — a reader who
  sees that once stops trusting the filter. Three states, each saying something
  different: skeleton rows in the real column widths mean "not told yet", dimmed
  rows mean "this is last second's answer, still readable and still clickable",
  and a two-pixel indeterminate bar on the filter card means a request is in
  flight. The bar starts at the keystroke rather than at the request, so the
  250 ms search debounce is visibly deliberate rather than a dead control —
  measured at 7.7 ms to appear and 319 ms to clear. Under `prefers-reduced-motion`
  the sweep becomes a flat tint rather than a faster sweep.

### Fixed

- **The citations view grouped publishers by a different rule than the record it
  showed beside them** (`tracker/webui/dataset.py`). The browser grouped articles
  by "strip `www.`, keep the last two labels" while the per-publisher decision
  count was keyed by the CLI's `confidence.registrable_domain`, under a comment
  claiming the two matched. They do not for any publisher under a two-part suffix
  — `bbc.co.uk` grouped as `co.uk` — so that host's measured record was attached
  to the wrong row. The grouping moved to the server and uses the one definition.

### Removed

- `ProjectSearch` (never rendered since the command runner was deleted),
  `matchesProject` (the table's search is `webui/query.py` now, and two
  definitions of "does this row match" would drift), `vendor/dc-campus.js`
  (vendored, never loaded), and `serving_blocks` from the project payload (the
  generation rows pulled out of `blocks`, carried in every response, read by
  nothing — the plant list is drawn from `serving`).

### Added

- **A page per project, replacing the drawer** (`tracker/webui/server.py`,
  `tracker/webui/dataset.py`, `tracker/webui/static/app.js`,
  `tracker/webui/static/app.css`, `tests/test_webui.py`).

  Project detail was a modal drawer, and the shape was wrong twice over. It could
  not hold the data — 1040px with four tabs, so most of what the database knows
  about a campus was behind a click and the visible part was squeezed into 330px
  columns, which is what left an empty column beside the twelve-field table. And
  it read as temporary, because it had no URL: `openId` was React state, so a
  project could not be linked, bookmarked, refreshed or reached with the back
  button, while all six views met the standard stated in their own test — *"a page
  you cannot link to, refresh or reach with the back button is a tab."*

  `GET /projects/<id>` serves the shell with the id stamped beside the view; `GET
  /api/project?id=<id>` serves one project whole, **including `claims_by_field`**,
  which is 48% of the list payload and deliberately absent from it — a page whose
  subject is one project should not be limited by a decision taken to keep a
  300-row table small. Both the page and the table go through one
  `dataset.project_payload`, so they cannot disagree about what a project is; a
  test asserts they differ by exactly that one key.

  The id is digits-only and parsed to `int` before it reaches the shell, because
  the shell interpolates it into a `<script>` unescaped. That was already true of
  the view name and safe because it came from a frozen set of six literals; a
  value from the URL is a different situation, so a test pins the injection case.

  Tabs became sections on one page with a sticky jump nav, so the capacity and the
  obstacle blocking it are on screen together, and the twelve-field table gets the
  page's width — three columns, with the sentence beside the value it evidences
  instead of wrapping under it.

- **A timeline that answers the question it is asked**
  (`tracker/webui/static/app.js`).

  Five tracks run in parallel, so *"which one is behind, and by how long"* is the
  question — and the gaps between dates are the whole signal while a list renders
  every gap the same height. Five lanes on one time axis now, with today and the
  expected-online date as dashed reference lines, a solid lane as far as the track
  has got and a dashed one beyond it.

  Colour carries state — reached, implied, blocked — and never track identity,
  which the lane labels already carry. Giving each track a hue would have spent
  the only free channel on information the labels repeat and left "which one is
  stuck" to be worked out.


- **Companies have roles, and one campus stops being four rows** (migration
  `0023`, `tracker/parties.py`, `tracker/vocab.py`, `tracker/ingest/records.py`,
  `tracker/ingest/crawl.py`, `tracker/capex.py`, `tracker/backfill.py`,
  `tests/test_parties.py`).

  The extraction prompt defined `company` as "who builds **and** operates the
  site". Two roles in one string, `customer` carrying a third, and no room at all
  for the utility or the landowner — so the Abilene campus was stored four times,
  as Crusoe, as Oracle, as OpenAI and as "OpenAI/Oracle", and Richland Parish
  twice, as Meta and as Entergy Louisiana. Each name is correct and each minted
  its own `dedup_key`.

  Measured cost, from `scripts/eval_pairs.py` replaying the 90 folds an operator
  performed by hand: **48 of them had no key-level signal connecting the two
  rows**, "because every key comparison holds the company fixed". The one party
  signal that existed, `dedup.shared_parties_across_companies`, compares tokens
  *inside* one company string — so it fires on "OpenAI/Oracle" against "Oracle"
  and cannot fire when four articles each name one party, which is the shape that
  actually dominates.

  `project_party` is `(project, party_key, role)` with a quote each, and the
  argument for a table is the one `0004_risk.sql` already made: a site has several
  parties at once, a party must be able to change, "how much does Crusoe build for
  somebody else" is a counting question free text cannot answer, and the sentence
  naming the tenant is not the sentence naming the builder. A cache, rebuilt
  wholesale from a new `source.parties` column — a sibling, never a key inside
  `claims`, for the reason `0009` spells out.

  **`project.company` is deliberately not derived from it.** That was the plan and
  it is wrong: `dedup_key` is `company|locality|state`, it is UNIQUE, and nothing
  re-keys it, so a `company` that moved after insert would leave the key naming a
  company the row does not. `customer` *is* filled when null, because it is
  nullable and nothing keys on it.

  A role has to be quotable or it rots — `severity` sat at `watch` on every risk
  in the database because no article states a severity. So `_ROLE_MARKERS` gates
  each role against the stored quote, and a party whose role no wording licenses is
  kept and marked 待确认 rather than dropped or silently re-roled: the company is
  named in the article, which is itself what raises a duplicate, and only the role
  is unevidenced. A party the article never names at all *is* dropped — unlike a
  risk's paraphrased `summary`, a party's name is the claim.

  `capex.attribute` reads the party set first and only trusts a confirmed one.
  `tracker backfill parties` seeds `operator` and `customer` from the two existing
  columns, free, and claims nothing else: `developer`, `owner` and `utility` live
  in article text and guessing one would manufacture a claim no source made.

- **Which kind of megawatt, and money that is not this site's** (migration
  `0024`, `tracker/vocab.py`, `tracker/ingest/crawl.py`, `tracker/ingest/pjm.py`,
  `tracker/capex.py`, `tracker/backfill.py`).

  `mw_planned` received three quantities that differ by 30% and more: the
  computing load, the whole facility's draw, and a generator's nameplate.
  `_industry.txt` explains the difference to the model and `ingest/pjm.py` refuses
  to put a queue row's nameplate in the column — and the schema discarded the
  distinction on every other path.

  `claim_meta` gains a `basis`, and **nothing asks the model for it.** That is the
  correction `0015`'s `scope` axis earned by failing its own pre-registered kill
  criterion: 96.9% `this_site`, with `programme` and `region` never produced once
  across the corpus, on the very case it was built for. `axis_gate` reads the
  sentence already stored beside the figure and looks for the words a publisher
  writes when they mean one quantity — "IT load", "critical load", "gross",
  "utility power", "nameplate". Nothing is inferred from the number itself.
  `unspecified` is therefore the majority answer and is the measurement rather
  than a gap in it; the share is disclosed in the `capex` footer, and deliberately
  not made a `tracker clean` tier condition, which would move every row's tier in
  one commit and bury the signal.

  That default is **counted and never stored**, which the neutrality rule in
  `_claim_axes` forced and which is the right answer anyway: `axis_census` decides
  whether these axes carry information, and an `unspecified` on nearly every
  capacity claim would report coverage none of them had earned. A quoted capacity
  claim with no stored basis therefore *means* "read, and the sentence did not
  say", because both paths evaluate every one of them.

  Unlike `0015`'s other axes this one **is** backfillable, and the difference is
  what it reads: the stored quote, already on disk. `tracker backfill basis` fills
  the table with no LLM call and no fetch. The ISO path asserts `nameplate` by
  construction, which is the one place a basis can be known without reading a
  sentence — the file format is the evidence.

  On the money side the `scope` axis has recorded whether a figure is this site's,
  a programme's, a region's or a portfolio's **since `0015`, and nothing read
  it**: `capex` excluded only `out_of_scale`, the `$/MW` ratio ceiling, so a figure
  the gate had already labelled `programme` still counted in a buyer's position
  whenever the ratio happened not to fire. Now excluded and disclosed as
  `investment_out_of_scope_usd`. `unnamed` still counts and must — it is the
  envelope's default, so excluding it would drop most of the database's capex
  because nobody wrote a qualifier.

  And because the `programme` label itself never fired, `capex.programme_figures`
  supplies the mechanism that plan asked for instead: the same rounded figure, for
  the same operator, standing as the winning `investment_usd` on two or more
  distinct sites. A site's own cost cannot be identical to another site's. Its
  docstring carries a pre-registered kill criterion — if it flags nothing on
  production it is decoration and must not become load-bearing.

- **`docs/known-limitations.md` — what the database gets wrong, with dates**
  (`docs/known-limitations.md`, `docs/README.md`).

  Most of these had been found more than once: measured, written into a plan, then
  re-derived months later by somebody reading the same rows. One register with a
  date on every line is cheaper than that. Committed, unlike the plans and reviews
  `CLAUDE.md` §6 keeps local, because it is a standing statement about the dataset
  rather than a snapshot of a decision in progress — the same class as
  `government-sources.md`.

  Nine entries open, four closed. The one worth naming here: the live database's
  drop from 1,189 rows to 300 on 2026-08-12, which `HANDOFF.md` carried as
  "unexplained" for eight consecutive daily entries, **was deliberate** — a purge
  of rows that were one data center stored repeatedly, or a single building inside
  one stored as its own campus. Problem 1 above is its structural cause, and the
  reason it was manual work rather than a merge the tool could perform.

### Fixed

- **A long list ran to fifteen screens with no hint how much was left**
  (`tracker/webui/static/app.js`).

  Measured on a stress fixture — 70 sources, 40 events, 12 obstacles, 9 tranches —
  the project page rendered **23.4 screens**, and the citation list alone was
  14,660px: two thirds of the page, with nothing telling a reader how far it went.

  Long lists are capped at a dozen rows with an exact count and an in-place "show
  N more". 23.4 screens → 11.5; citations 14,660px → 2,650px. Not the tabs
  returning: a tab hides a category and gives no hint what is in it, while this
  shows the start of the list and says exactly how many more there are.

  One layout bug found by measuring the rendered SVG rather than looking at it:
  the track labels carry a Chinese gloss, and `customer & finance (客户/资金)` is
  153 units wide in a gutter that had been set to 132 by eye — so the longest
  label sat on top of its own lane. The gutter is measured now.


- **The console showed the data without letting a reader compare it**
  (`tracker/webui/static/app.js`).

  Found by opening the console against a 25-project fixture rather than by reading
  the code. Five defects of one shape — the numbers were present and the
  comparison that makes a number mean something was not.

  Column headings were database field names (`mw_planned`, `first_announced`) with
  the unit left to be inferred from the values; they are words now, with the unit
  under the label once rather than on every cell. Capacity figures did not say
  which kind of megawatt they were, so a column mixing computing load with
  whole-site draw looked uniform — figures that are *not* the column's own
  quantity now carry a mark, and the ones that are do not, because a label on all
  25 rows is unreadable. The capex table printed twelve buyers' capacities and
  left the reader to divide; each row now carries a share bar, one hue and uniform
  rather than a value-ramp, which would double-encode length as lightness. The
  obstacle column printed `grid_capacity/blocking` and now reads "Grid capacity ·
  blocking". And Sources was an accordion ordered by decided values, which answers
  "which is biggest" when the question is "how much rests on one outlet" — it
  opens with the concentration figure now, which on the fixture immediately
  surfaced an inversion the old view hid.

  The capex table's five qualifications were paragraphs stacked underneath it,
  each about a specific column, so a reader held all five in their head while
  scanning upward. They are numbered notes now, anchored by a marker in each
  column heading they apply to, built from one array so a marker and its note
  cannot disagree about the numbering.

  Also: the updates window opens with its own shape instead of 25 near-identical
  cards, and the "0 worth telling you about" button — the one control on the page,
  inviting a click that empties it — is only offered when it would leave something
  on screen.


- **The new axes reached one write path out of five, and no rendering surface at
  all** (`tracker/parties.py`, `tracker/gapfill.py`, `tracker/export.py`,
  `tracker/webui/dataset.py`, `tracker/webui/static/app.js`, `tracker/gaps.py`).

  Parties and the capacity basis were built into the article reader and stopped
  there. Five places create a citation — the reader, the enrichment agent, the
  hand-curated seed, the ISO loader, the Census geocoder — so `enrich`'s
  harvesters carried both axes and its `--agent` pass carried neither. Same field,
  different behaviour depending on which command wrote it.

  Derived in one place rather than four: `parties._inferred_parties` reads any
  citation's own `company`/`customer` claims as an operator/customer party, marked
  `role_inferred` with no quote, because nobody asserted the role — it is what the
  column means. Covers every path including the next one added. `capex` will not
  attribute on an inferred role, and `reconcile` does not disclose one as a
  refusal, because every project has a company and that line would then be on
  every row.

  **`tracker backfill parties` is gone**, subsumed and slightly wrong: it marked a
  party confirmed when the *company name* was quote-backed, and a quote for a name
  is not evidence of a role. `gapfill` derives the basis itself from the quote it
  has already verified.

  **And none of it was visible.** The CLI showed all three new facts; the console
  and the export showed none — the worst arrangement, since buyer totals would
  have moved with nothing on the page saying why. `parties` and the two
  `mw_*_basis` columns are now in the shared JSON shape (schema `tracker/7`) and
  in the CSV, and the console renders the roles with their sentences, the
  out-of-scope money, the programme-figure warning, and the share of capacities
  whose kind is unrecorded.

  Two things only looking at the rendered page could have found. The drawer
  labelled **both** capacity cards "IT capacity" — what the column is defined as,
  not what the article measured — so a campus quoted at 1,200 MW of IT load beside
  200 MW gross presented two different quantities as the same one; each card now
  takes its label from that figure's own basis. And a `customer` filled from a
  party read as 待确认, whose own wording is "a source gave this figure and we
  could not find a sentence proving it", when the party's sentence was right
  there — `gaps.provenance` now reports those as `derived` and shows the quote.


- **A role, and a capacity basis, were licensed by wording anywhere in the
  sentence** (`tracker/ingest/crawl.py`, `tracker/vocab.py`,
  `tracker/backfill.py`, `docs/known-limitations.md`).

  Both checks added above asked whether the licensing wording was *present* in the
  quote, not whether it attached to the thing being qualified. Measured on the
  obvious cases, and wrong on half of each:

      "Crusoe is building the campus that Oracle will lease in Abilene, Texas."

  licensed **Crusoe as customer** and **Oracle as developer** exactly as readily
  as the two correct readings, because both names and both role words are present.

      "The 260 MW gross figure corresponds to roughly 200 MW of IT load."

  carries both basis phrases, so whichever way the tiebreak was ordered one of the
  two figures came out wrong. The first cut shipped an ordering that preferred the
  reading which cannot inflate a capacity total — a deliberate floor, and still
  wrong half the time.

  Both are comparative now. A role must sit strictly nearer its own company's name
  than any other party's in that sentence; a basis phrase must sit nearest the
  figure it qualifies, inside `BASIS_WINDOW`. Ties fail, which keeps the party or
  the figure and marks it unproven rather than guessing. Where a sentence names
  one company, presence is still enough — that is the ordinary case and making it
  harder would refuse correct roles for nothing.

  This is the third instance of one mistake, which is why it is in the register as
  #14 rather than only here. `vocab.bound_from_quote` was the first and has been
  positional since it was written; `basis_from_quote` now sits beside it sharing
  the window-and-distance machinery. That also removes the obstacle recorded
  against #11: `axis_gate` was never handed the figure, and now is, so the last
  presence test in there is a small change rather than a blocked one — left open
  deliberately, because it moves *stored* bounds and wants its own before-and-after.


- **A merge recorded the wrong decider on the identity it folded away**
  (`tracker/merge.py`, `tracker/dupresolve.py`, `tracker/triage.py`,
  `tests/test_merge.py`).

  `_record_alias` never wrote `decided_by`, so every `project_alias` row took the
  column's server default and an agent's merge was filed as `operator` — while the
  survivor's own notes said `agent (0.91)` about the same fold. The two halves of
  one decision disagreed about who made it.

  That is worse than untidy. The alias is the **only trace of a folded row that
  survives its deletion**, so it is what any later evaluation of these judgements
  has to read, and it was quietly labelling a model's answers as a person's.
  `merge_projects` now takes `by=` in `record_decision`'s vocabulary and both
  automated callers pass what they already print; `tracker merge` keeps the default,
  because that command is a person typing two ids.

  Chain-flattening deliberately does not take the new decider: repointing
  `oracle -> first` at `final` because `first` was folded follows a judgement rather
  than making one, and whoever decided `oracle` was `first` still decided it.
  Re-recording a key that was folded, re-created by a later crawl, and folded
  somewhere else *is* a second judgement, and that one does take it.

- **The agent's duplicate judge had drifted from the rails the docs promised**
  (`tracker/dupresolve.py`, `tracker/triage.py`, `tests/test_triage_pairs.py`,
  `docs/workflows/duplicates.md`).

  `pair_triage` restated `merge_blocked`'s rails by hand and kept two of six. Its
  own docstring said the market-sequence refusal stayed; the code never checked
  it, so an agent could fold Flexential's Hillsboro site into NTT's on
  `hillsboro-1`. With `--weak`, a pair raised by nothing but a shared name word
  could be folded, which `dupresolve` has refused since it was written. And a
  `different` verdict was parked at any confidence — the one-call path has refused
  a park under 0.6 from the start, because a park releases a row into a published
  total.

  The rails are now one function, `evidence_blocks_merge`, called by both judges
  with a single flag for the one refusal the agent is allowed past: a
  cross-granularity key match alone, because it read the articles. A rail is a
  fact about the pair rather than about the judge, and two copies of a fact are
  free to disagree — which is what they did.

  Also fixed in passing: `DuplicatePair` has no `label`, and the agent path read one
  with `getattr(..., "")`, so every line a `duplicates resolve` run printed showed
  its verdict against an empty string. Both paths now build the label from one
  helper.

- **`phase` was the one NOT NULL field the agent could rule on, and it cost three
  rounds of a ten-hour run** (`tracker/triage.py`, `tracker/cli.py`,
  `tests/test_triage.py`).

  `apply_rule_out` blanks a field before re-deriving it — `audit._rule_against`'s
  trick, and correct for every nullable column. `phase` is not nullable, so `= None`
  plus a flush raised `IntegrityError`, and the exception escaped mid-batch: the
  **entire logic phase of rounds 1, 2 and 3 died** after the first phase ruling. All
  the finding reduction in those rounds came from the duplicate half instead. Blank
  to `DEFAULT_PHASE`, which is what `recompute_from_sources` falls back to two lines
  from its own end.

  The runner now isolates each finding too: a database error while *applying* a
  ruling is reported against that row and rolled back rather than ending the batch.
  One bad finding at 3am must not cost the night.

### Added

- **`scripts/eval_pairs.py` — score duplicate detection against the answers
  somebody already gave** (`scripts/eval_pairs.py`, `docs/duplicate-shapes.md`,
  `docs/README.md`).

  The labels have been in the database all along and nothing had ever replayed
  them: every `project_alias` row is a recorded "this identity is that row" and
  every parked pair a recorded "these are different sites". So every change to
  detection had been argued from examples. This re-asks the questions and compares.

  Two properties of the label set shape it, and both are measurements. **A merge
  deletes a row**, so a positive is not a pair — all that survives is the folded
  `dedup_key` — and the only thing replayable against it is the question the write
  path asks, which exercises the *key* path and not the name path. The script says
  so rather than quoting its own number as recall. **Who wrote a label decides what
  it is worth**: on production all 90 aliases were written by `tracker merge` with
  a person at the keyboard, and all 38 parked pairs by a model during an unattended
  run, so every count is reported per `decided_by` and replaying a model against the
  negatives measures agreement rather than accuracy.

  It found two things worth acting on. Duplicates come in two shapes and neither
  dominates: **43 of 90** folded identities share a company stem with their survivor,
  so the locality is the only axis that disagrees, while the rest are one campus under
  several company names, which no key comparison can reach because every one of them
  holds the company fixed. And of the 38 pairs ruled `different`, **24 have no rail
  that refuses a merge**, so on nearly two thirds of that population the judgement is
  the entire decision and the rails contribute nothing.

  `docs/duplicate-shapes.md` records both, and carries a warning earned the hard way:
  these numbers were first taken from a development copy holding 300 projects against
  production's 437, and on that smaller corpus the headline conclusion came out
  backwards — "a derived county would connect 0 of 37 folds" became **11 of 90** when
  asked of the real database. A copy pulled weeks earlier is a different corpus, not a
  smaller view of the same one. The script is read-only and runs on the host.

- **The identity gate now rules from the article extraction already read, instead
  of fetching it again** (`tracker/gatekeeper.py`, `tracker/ingest/crawl.py`,
  `tests/test_gatekeeper.py`, `tests/test_ingest_crawl.py`).

  Extraction reads one article and knows nothing about the database; `upsert_record`
  then decides insert-versus-update from a `dedup_key` string. So the only party that
  had read the evidence was gone by the time the duplicate question was asked — and
  the arbiter's own instructions began by telling it to `read_article` the arriving
  URL, re-fetching, over a corpus that answers 403 often enough to matter, the page
  extraction had just finished reading.

  A successful extraction now carries an `ExtractionContext` — the article by
  reference, and the budget it was truncated to. `crawl.run` binds it into the
  arbiter per URL, so `upsert.py` still calls one opaque callable with the arguments
  it always used and stays free of any model. When the write path stops a row that
  resembles one we hold, that proposal is rejected back to a model in a single turn
  carrying the article, the arriving row named by company and locality rather than by
  position, the suspected row's own details, and which of `_find_duplicate_candidate`'s
  three branches matched. Three or four turns become one, and the whole "no quote from
  an article it read" refusal class disappears.

  Extraction and adjudication stay on different model tiers, which is right: they are
  different steps. What crosses between them is the evidence, not a conversation, so
  nothing here depends on a shared prompt prefix.

  Every rail is unchanged and now shared by one code path rather than copied: the 0.9
  floor, the 25 km geography check, the audit line, fail-open. The quote gate is
  checked against the text the model was *shown*, not the full stored article —
  extraction truncates head-marker-tail, and verifying against the whole thing would
  pass a sentence from the omitted middle and leave a gate that proved nothing. Had
  that not been fixed, the warm path would have refused every verdict while printing
  "0 duplicates prevented", which reads exactly like a careful model.

  Two latent bugs fixed in passing. A raising `on_decision` callback used to propagate
  into `upsert_record`, which inserts the row — leaving a note on the candidate
  claiming a route that never happened; telemetry can no longer reach the decision.
  And a multi-line `reason` defeated `record_decision`'s line dedupe, so the row's
  notes grew on every re-crawl; reasons are flattened and capped.

  `--verify-identity` had no end-to-end test at all, because the crawl suite's fake
  model only speaks `complete` and the arbiter needs `converse`. It has one now, with
  the control that proves it measures something.

- **`docs/workflows/` — a diagram per staged command, and a rule that keeps it
  true** (`docs/workflows/`, `scripts/render_workflow_diagrams.py`, `CLAUDE.md`
  §7, `docs/README.md`).

  Four commands here are pipelines wearing a single name: `enrich`, `sync`,
  `duplicates` and `logic`. What their code explains well is what a stage *does*;
  what it explains badly is the order, what each stage may write, and where a run
  stops — which is exactly what an operator is asking when a phase was skipped, a
  budget was consumed by the first five of thirty projects, or a merge was refused
  after the model said "same site". Each now has a page led by a full-page diagram,
  followed by the flags, the measured numbers, and a source map naming the
  functions the diagram was drawn from.

  The diagrams are generated by a stdlib-only script rather than drawn, because the
  rule attached to them only holds if editing one is cheap: a diagram is a
  declarative block of boxes and arrows, and `python
  scripts/render_workflow_diagrams.py <name>` re-renders it. Colour carries the
  distinction the whole tool is organised around — teal is free and deterministic,
  grey-blue is one fetch, orange costs a model call, red is a refusal or a rail.
  The palette is measured out of the project's existing pipeline diagram so a
  reader meets one house style.

  Not Mermaid, though GitHub renders it: it lays itself out, and cannot express
  sectioned bands, a dashed frame around a sub-loop, or annotation panels beside the
  flow. The `.svg` files are committed against the usual rule about build output,
  because GitHub renders `![](enrich.svg)` and runs no build step — an uncommitted
  diagram is one nobody reading the repo can see.

  `CLAUDE.md` §7 makes updating the matching page part of the same change as the
  code, with a table from touched module to page. A stale diagram of a command that
  spends money and deletes rows is not a neutral omission; it is read as the current
  design.

- **`tracker backfill scope` — re-gate 9,000 stored labels for nothing**
  (`tracker/backfill.py`, `tracker/cli.py`, `tests/test_backfill.py`).

  `axis_gate` is a pure function of the entry, the stored quote and the record's own
  block labels — and all three are already in the database. So every stored
  `this_site` can be rechecked without re-reading a single article and without one
  model call, exactly the way `backfill derive` recomputes derived values. The plan
  for this work assumed an agent would have to re-read the sources at ~77,000 tokens
  a row; it does not.

  Only `this_site` is re-gated, and that is the point: every other value was licensed
  by wording or by resolving against a tranche when it was written, so a stored
  `region` carries the information that it was checked. `this_site` was the value the
  gate could not refuse, so a stored one carries none.

  Measured on the live database, dry: **3,993 of 9,069 relabelled — 2,683 to
  `unnamed` and 1,310 to `block:*`.** Reports before it writes, and `--apply` writes.
  It cannot move a published figure today, because nothing reads the axis to choose a
  value yet; it makes the axis worth reading.

### Changed

- **The three duplicate judges now ask one question, and it is the other question**
  (`tracker/triage.py`, `tracker/dupresolve.py`, `tracker/gatekeeper.py`,
  `tracker/prompts/duplicates-resolve-v3.txt`, `docs/workflows/duplicates.md`).

  All three asked some form of "are these the same site". A model answering that
  compares two rows for resemblance, and two data centre rows in one town always
  resemble each other — same industry, same vocabulary, usually the same metro in
  the name. They now ask what would rule the match **out**, and permit `same` only
  when that search came back empty and one tie can be quoted.

  The framing is borrowed, not invented: OpenSanctions Pairs (arXiv 2603.11051)
  measured it over 755,540 labelled pairs, and instructing a model to hunt
  contradictions took an open 14B model from a 91.3% rule baseline to 98.2% F1.

  It is worth changing here because of what `scripts/eval_pairs.py` found on the
  live labels: of the pairs a judge has ruled `different`, **24 of 38 have no rail
  in `evidence_blocks_merge` that refuses them**. On that population the rails
  contribute nothing and the wording of the question is the entire decision — which
  is also why further work on the rails would have had nowhere to land.

  `triage.CONTRADICTIONS` is one copy of the checklist, shared verbatim by the agent
  judge, the v3 prompt file and the ingest-time arbiter, with a test pinning the
  three together. Three copies of a prompt are three prompts, and they drift: that
  is how v1's "answer unclear on granularity" outlived the change that made
  granularity answerable. v2 is kept, unreferenced, so the two wordings can be run
  against each other on the same pairs — `pair_triage` takes a `system=` override
  for exactly that, so the baseline arm is not a stale duplicate string.

  Each judge also reports **what it checked**, as a short phrase per check, and it
  travels into the park reason and the merge note. `duplicates parked` now answers
  "what was already ruled out" rather than only "different sites". The field is
  optional and its absence changes no verdict: the rails decide what may happen, and
  this records the account. `logic.one_line` is the flattener that keeps such a note
  on one line — `gatekeeper` had grown a private copy after the row's notes started
  growing on every re-crawl, and it now delegates to the module whose dedupe depends
  on it.

  Deliberately **not** shipped alongside it: telling the *judge* whether the Census
  places one row's town inside the other's county. It reads like free evidence and is
  double-edged — Stargate is filed under Abilene and under Shackelford County, is
  genuinely one campus, and a containment fact would argue against the true answer.
  Unmeasured and able to cut the wrong way is not a change worth making. Using the
  same table at the *write path*, where it is a lookup rather than an argument, is a
  separate and measured question: 11 of 90 folds, and not yet built.

- **`tracker` installs and runs from anywhere** (`tracker/config.py`,
  `tracker/db.py`, `tracker/migrations/`, `tracker/seed/`, `pyproject.toml`,
  `tests/test_config.py`, `tests/test_install.py`, `README.md`, `CLAUDE.md` §5).

  A wheel contains the package and nothing else. `migrations/` and `seed/` sat at the
  repository root, *outside* it, so a non-editable install carried neither — and
  every command, `tracker init` first, died in `discover_migrations` with
  "migrations directory not found". The database was no better: it resolved against
  the current directory, so an installed CLI made a fresh empty one wherever it was
  standing, or silently adopted an unrelated project's `data/` because that project
  had a `pyproject.toml` above it.

  One function was doing both jobs. `install_root()` meant "the directory containing
  the package" — the repository root in an editable install, `site-packages/` in a
  wheel — so it was simultaneously where the shipped data lives and where the user's
  data lives, and those are only the same directory by accident.

  They are now two. **`package_root()`** is the package itself, and everything that
  ships moved inside it: `tracker/migrations/`, `tracker/seed/`, beside the prompts
  and static assets that were already there. **`home()`** is what this installation
  owns — database, caches, `.env`, backups — resolved in four steps: `TRACKER_HOME`;
  else the checkout the package was installed from; else the nearest checkout above
  the current directory; else the platform's user-data directory.

  **Nothing moves for anybody already running this.** Rule two is the whole reason it
  is written that way: an editable install leaves the package inside the repository,
  so `home()` returns exactly the directory `install_root()` did. The production
  host's deployer installs editable inside its checkout, and `ssh $PROD 'tracker
  paths'` says so in one line.

  Falling out of the split: the article cache moves under `home()` instead of being
  written into `site-packages` and shared by every database on the machine; the seed
  files become defaults an installation can override in `<home>/seed/` without
  editing the package, which is also where `sources apply` now writes; `ingest
  manual --json sample-projects.json` resolves a bare seed name to the packaged copy,
  so the README quick start works from any directory; and `tracker paths` prints all
  of it, including *which* of the four rules decided home.

  `tests/test_install.py` is the test that could have caught this and did not exist:
  it builds a real wheel, installs it into a throwaway virtualenv and runs the CLI
  from a directory that is not a checkout. Every other test runs from the repository,
  where the broken arrangement works. It is opt-in — `TRACKER_TEST_INSTALL=1` —
  because it costs about a minute, and anyone touching path resolution or
  `pyproject.toml` should run it.

  `install_root()` survives as a deprecated alias for `home()` for one release.

- **`tracker/cli.py` is a package** (`tracker/cli/`, `tests/test_cli_package.py`,
  `docs/workflows/*.md`).

  One module held 63 commands in 10,292 lines. A dependency graph of it — every
  top-level name, which commands reach it — showed the shape: about thirty names
  used by every command (the app and its sub-groups, the two consoles, `_fail`,
  `emit`, `json_mode`, the database openers, the lock, the formatters), a couple of
  dozen printers shared by everything that renders a project row, and otherwise
  families that touch nothing outside themselves.

  So: `_shared.py` is the kernel, `_render.py` the printers, and eleven family
  modules hold the commands — `ingest`, `sync`, `enrich`, `projects`, `capacity`,
  `quality`, `logic`, `duplicates`, `serve`, `people`. Nothing exceeds 1,900 lines.

  Mechanical: the split is driven by the AST so a comment block travels with the
  definition below it, function bodies are byte-identical, and imports are pruned
  to the names each module uses. Every one of the 63 commands is still registered
  and `from tracker.cli import app, main` still works, which is what `__main__`,
  the console script, the TUI and the web console rely on.

  What did change is the order `tracker --help` lists top-level commands, because
  Typer lists them in registration order and that is now the order the families are
  imported. It is chosen rather than inherited: set the database up, put data in
  it, read it, settle what is wrong with it, then publish it and say who may read
  it. The block is fenced from the import sorter so it stays that way.

  Three things are pinned by `tests/test_cli_package.py`, because all three fail
  silently: the full command tree (drop a line from the registration block and nine
  commands vanish from `--help` with nothing raising), the direction of the imports
  (a family importing `tracker.cli` back is a cycle whose outcome depends on which
  module Python reached first), and a size ceiling, so the split cannot quietly
  undo itself. A new command goes in the family that owns its subject, or starts
  one; the `__init__` docstring says so, and says it does not go there.

- **`overnight.sh` runs every phase, not two of them** (`scripts/overnight.sh`,
  `README.md`).

  It looped logic and duplicates and skipped the two biggest levers in the database.
  `audit_clear` is a **T1** gate failing 68 rows and the **sole** blocker on 54 — and
  it is cheap, one call per finding on the fixed-menu path. And every one of the 283
  rows sitting at T1 is held there by `fields_present` alone, which no amount of
  logic or duplicate work can move: those rows are not wrong, they are empty. Only
  `enrich` touches them.

  So the round is now the whole loop, ordered cheapest-and-most-blocking first: free
  phases (dates, geo, scope, derive, `logic --auto`), then `audit`, then `risks`,
  then the logic and duplicate agents, then `enrich` last with its own article
  budget because it is the most expensive rung at ~77,000 tokens a row.

  The convergence test now watches three numbers instead of two — findings,
  duplicate groups, and **rows below T2** — because the third is what the enrich
  phase moves and neither of the others can see it.

  Built for tmux: `--status` prints where a running one has got to from any other
  shell, and the header carries the two-line recipe. `caffeinate -i` is part of it,
  since a ten-hour job on a Mac needs the machine not to idle-sleep.



- **The agent stopped paying `max` reasoning effort on every turn of every loop**
  (`tracker/config.py`, `tracker/llm.py`, `tracker/cli.py`).

  `logic resolve --agent` reused `reasoning_extractor`, whose whole argument for
  `max` is that `infer` is **one call per project**. The agent makes nine to twelve
  calls per finding, so it inherited an effort tier chosen on the opposite premise.
  New `agent_extractor` and `Settings.deepseek_agent_effort`, defaulting to `high`;
  `--llm` is one call and keeps `max`.

- **The loop's history is append-only, and now says why** (`tracker/agent.py`,
  `tracker/llm.py`, `tests/test_agent.py`).

  Shortening stale tool results looks like the obvious saving — the conversation is
  re-sent every turn, so an article read on turn 3 goes over the wire again on turns
  4 through 10. It was implemented and then reverted, because it is wrong on this
  provider: DeepSeek bills on the message *prefix*, turn N's request is turn N-1's
  plus an append, and an edited prefix cannot hit the cache. The trim would have
  raised the bill it was written to lower.
  `test_the_history_is_append_only_so_the_prefix_stays_cacheable` asserts every
  request begins with the previous one byte for byte, so it cannot come back.

  `LLMReply.cache_hit_tokens` / `cache_miss_tokens` are read out of the provider's
  `usage` — several field spellings accepted, because they have not been stable and
  an unrecognised one is indistinguishable from a 0% cache rate — and totalled onto
  `AgentResult`. `logic resolve` prints the hit rate, so the next run measures what
  the cache is worth rather than assuming it.

### Changed

- **`this_site` has to be earned, and a misread is no longer filed as staleness**
  (`tracker/ingest/crawl.py`, `tracker/vocab.py`, `tracker/upsert.py`,
  `tracker/conflicts.py`, `tracker/triage.py`, `tracker/capex.py`,
  `tracker/audit.py`, `tracker/prompts/extract-v1.txt`).

  Two defects with one cause: the merge compares figures that are not figures of the
  same thing. A building's 19.2 MW and a campus's 230 MW are rival claims about one
  quantity as far as `recompute_from_sources` is concerned, so
  built-exceeds-planned is an obedient output of the policy rather than a bug in it.

  **The scope axis existed and could not work.** `axis_gate` licenses `programme`,
  `region` and `portfolio` by marker wording and `block:<label>` by resolving against
  the record's own blocks. `this_site` had no check at all — it fell through every
  branch and was written verbatim, making it the one value the gate could not refuse
  and therefore the model's cheapest safe answer. `docs/data-quality.md` had already
  failed the axis on exactly that number (`this_site` 96.9%, against a
  pre-registered "modal value over 95% is reporting a default") and deliberately
  built nothing on it. Measured again two months later: 96.96%.

  So `this_site` now has to be licensed like everything else. A sentence must name
  this campus — its name, city or county — or name one of the record's blocks, in
  which case it is that block's figure. Otherwise it degrades to `unnamed`, which the
  vocabulary already calls "the honest answer". Generic words are refused on purpose:
  an article about a programme says "the campus" too. **Replaying the gate over 9,226
  stored claims takes `this_site` from 98.30% to 55.02%, and `block:*` from 93 to
  1,403** — the campus-versus-building discrimination appearing for the first time.
  The prompt's promise that "each is checked against the quote" was false for
  precisely the dominant value, and now is not.

  Nothing reads the axis to choose a value yet. That gate stays shut until the stored
  labels are re-gated, and it is deliberately a separate change.

  **The second defect is one decision reason doing two jobs.** `superseded` is
  documented as "correct when written, and since restated" — staleness, a fact about
  the world that can change back. `triage.apply_rule_out` was recording *scope
  misreads* under it: project #14's source 2790 claims `mw_planned = 19.2`, which is
  Building K's figure, filed as though the campus had once planned 19.2 MW and grown.
  A misread is a fact about a *sentence* and cannot stop being true. Collapsing them
  is what made an agent's ruling look like it bound forever on a mutable question.

  `misread` joins `superseded` in `DECIDED_REASONS`, so both leave the merge and both
  survive a re-crawl — `_decided_against` and `_carried_reasons` were already keyed
  off that set "so a second decision reason added there is honoured here without a
  second edit". `supersede()` takes a `reason=`, defaulting to today's value so all
  three callers are unchanged, and re-labels rather than skipping when a claim was
  already ruled out for the other reason.

  Two things that would have broken quietly, both now tested: `capex`'s
  `_demoted_investment` classified any unrecognised reason into the excluded bucket by
  an `else`, so every future decision reason would silently join a published total —
  now a deliberate membership test on both sides. And `audit`'s claim detail hardcoded
  the word "superseded" for anything ruled against, so a reader could not tell the two
  apart; it reads the stored reason.

### Added

- **A duplicate is now stopped at the write path, not reported after it**
  (`tracker/gatekeeper.py`, `tracker/upsert.py`, `tracker/ingest/crawl.py`,
  `tracker/cli.py`, `tests/test_gatekeeper.py`).

  The arithmetic. A duplicate created at ingest costs a row nobody wanted, then one
  side of the pair held out of every `capex` total until somebody settles it, then
  either a person reading two sets of citations or a merge that deletes a row and
  cannot be undone. Measured here: **47 groups holding 22,012 MW twice**, and
  clearing most of them took a ten-hour agent run. The same judgement made *before*
  the insert costs one call and deletes nothing.

  `_find_duplicate_candidate` already finds the near-misses — the city row against
  its own county, the campus stored under its builder as well as its tenant. It
  simply ran *after* the insert, where all it could do was attach a warning.
  `upsert_record` now takes an `arbiter`, consulted only when a row would be
  created and a candidate exists; returning an id routes the citations onto that
  row instead. `upsert.py` itself stays free of any model — the arbiter is a
  callable the caller supplies, so the write path keeps one job.

  This answers `dedup.py`'s founding invariant on its own terms. It says a county
  row and a city row are never merged automatically because "no string comparison
  can tell whether 'Racine County' and 'Mount Pleasant' are one project" — which is
  true, and the evidence that *would* tell is in the article being ingested, and
  nothing was reading it.

  **It fails open, and every test is about that.** Unsure, errored, under
  0.9 confidence, or unable to quote the article it read: all of them insert, which
  is exactly today's behaviour, and the duplicate report still runs. The bar is
  higher than the 0.85 a merge of two stored rows needs, because two different
  campuses sharing one row cannot be un-merged whereas a duplicate can always be
  folded later. The routing is written into the row's notes, so it is auditable
  rather than invisible.

  On by default in `sync` and `ingest crawl` (`--no-verify-identity` to turn it
  off), because it fires only on ambiguous inserts — rare, bounded, and the case
  where it costs nothing is the overwhelming majority.

- **Every agent path is now the default, and `sync` reaches all of them**
  (`tracker/cli.py`).

  `logic resolve`, `duplicates resolve`, `enrich` and both of `sync`'s
  row-creating phases now use an agent unless told not to, each with a
  `--no-agent` or `--no-verify-identity` escape. `sync`'s enrich phase calls the
  same `_gapfill_batch` the `enrich` command does, so the two cannot drift into
  different rules about what the agent is pointed at.

  What that costs, stated plainly because the default now spends it: the gap-fill
  rung is ~77,000 tokens a row and runs only on rows the query templates left
  short, after they have run. The identity check is ~one call per *ambiguous*
  insert and nothing at all otherwise. `--no-agent` on `enrich` restores the cheap
  pass alone.

### Added

- **`enrich --agent`: a model that goes and finds the missing field, and cites it**
  (`tracker/gapfill.py`, `tracker/cli.py`, `tests/test_gapfill.py`).

  `fields_present` is the **sole** condition holding 283 of 437 rows at T1 — every
  other T2 condition passes on all of them. So after a night of settlement work,
  nothing in `logic resolve` or `duplicates resolve` can move a single one of those
  rows: they are not wrong, they are empty. That is a different job and it needed a
  different tool.

  `enrich`'s existing harvest searches from a fixed table: `_FIELD_QUERIES` maps
  `mw_planned` to the literal phrases "megawatts capacity" and "MW data center
  campus". That is the same fixed-menu shape that capped `logic.decide` at 94 of 526
  findings — it can only ask what somebody wrote down in advance. The agent looks at
  the actual row, picks its own searches, reads the pages and reports what it found.

  **The fact arrives as a citation, never as a column**, which is `triage`'s lesson
  reached from the other side: a scalar is a cache of the claim set, so an assignment
  is undone by the next `backfill derive`. The terminal tool reports a *sentence in a
  document at a URL*; `upsert_record` attaches it as a source whose `claims` carry the
  value and whose `quotes` carry the sentence, and the merge policy derives the field.
  That is also what makes it count: a quote-backed value is `reported` rather than
  `inferred`, and **`capex` does not sum `inferred`**.

  Five refusals, each with a test, because this must not become `infer` with a search
  engine bolted on: a quote that is not in the text, a quote from a URL the run never
  opened (a search snippet is not a document), a quote under 40 characters, a value
  that will not coerce, and a field that is not actually a gap. `existing_only=True`
  plus `route_to` mean a run can only ever add citations to the row it was asked
  about — never create one.

  `--agent` runs *after* the harvest rounds, on what they could not reach. The cheap
  rung costs a few hundred tokens and the agent costs ~77,000 a row, so pointing it
  only at the residue is the whole point.

### Added

- **A loop that runs until the backlogs stop moving** (`scripts/overnight.sh`,
  `README.md`).

  Neither backlog is a queue that drains, which is why every other script here
  does one pass and this one does rounds. Ruling a claim out re-derives the row and
  a re-derived row can raise a finding the old value hid — 52 resolutions took the
  total from 530 to 529. Merging changes the survivor's claim set, which can match
  a third row that did not match before — answering 13 pairs took the group count
  from 47 to 48. So the target is a fixed point, and the stop condition is two
  consecutive rounds with no reduction in either count.

  It steers on two numbers from one process — logic findings not yet answered, and
  duplicate *groups* rather than pairs, because nine rows for one campus make 36
  pairs and one group and a loop counting pairs would read a single merge as huge
  progress.

  **Sized against measurement, not hope.** The agent reads whole articles: ~45,000
  tokens per finding, 495 unanswered, so ~22M tokens and roughly ten hours for the
  first sweep. `--tokens` caps it at 25M by default and `--hours` at 8. Later
  rounds are far cheaper because a finding the agent answered *or declined* is
  recorded and never re-offered.

  Honest about its own ceiling: `block_label_ambiguous` and its relatives — ~250
  findings — are about tranche identity, and superseding a claim about a field
  cannot fix them. The agent will read the sources and decline, once each. The
  header says so, so a stubborn residue is not read as a failure.

- **`logic resolve` and `duplicates resolve` now settle by ruling on claims, and
  the agent is the default** (`tracker/triage.py`, `tracker/cli.py`,
  `tests/test_triage.py`, `tests/test_triage_pairs.py`).

  **The repair was never durable, and that is the headline.** A project scalar is a
  cache of the claim set. `recompute_from_sources` re-derives it on the next
  ingest, merge or `backfill derive` — and the deployer runs `tracker init`, so a
  recompute happens on **every deploy**. Every field-assigning action in `logic.py`
  is therefore transient: `_clear_built`, `_clear_expected_online`,
  `_clear_first_announced`, `_raise_planned_to_built`. Measured directly on the
  live database — clear `mw_built` on #14, commit, derive, and 230.0 comes back.
  That is why a run resolving `built_exceeds_planned` **18 times** left
  `no_inversions` at exactly 30 failures, and why 52 resolutions moved 2 rows.
  `audit.py` had already learned this and reshaped every action around
  `conflicts.supersede`; `logic.py` never did. `test_assigning_the_column_does_not_survive` pins the old behaviour so the new path cannot drift back into it.

  So the model is no longer asked what a field should be. It is asked **which
  citations are wrong about it** — a question about evidence it can answer from the
  article — and the claim is superseded, which survives every recompute because the
  merge policy then derives the field from what is left. The field is emptied
  before the recompute rather than assigned after, so a field whose every claim has
  been ruled out stays empty without this code ever choosing a number.

  **For duplicates, one rail is deliberately gone.** `merge_blocked` refuses a
  cross-granularity pair categorically because "a model is not a person with a
  map". True of a model shown two rows and nothing else — and 28 of 47 live groups
  are exactly that shape, with the model already reasoning containment unprompted
  (*"El Mirage is a city within that county"*, 0.80–0.85, all 45 left
  unactionable, holding **78 rows** out of T1). An agent that can read the articles
  and search can be given a map. The rails that are *fact checks* rather than menus
  all stay, each with a test: distance beyond `FAR_APART_KM`, ordinal siblings,
  a confidence floor, and a quote verbatim from something the run actually read.

  `--agent` is the default; `--auto`, `--llm` and `--no-llm` all suppress it, so a
  script pinned to the old behaviour keeps it. A bare `logic resolve` with no key
  falls back to the interactive walkthrough rather than failing, because making the
  agent the default must not take that away from somebody without one.

- **A model that can go and look, and say what it concluded** (`tracker/agent.py`,
  `tracker/llm.py`, `tests/test_agent.py`).

  Four commands ask a model to check a claim against the sources — `logic
  resolve`, `duplicates resolve`, `audit resolve`, `risks confirm` — and each was
  one `complete()` call with a hand-built context block and a hand-written menu of
  answers. Both halves of that shape were the ceiling, and both are measured.

  **The menu.** `logic.decide` returns "nothing to choose between" *before it calls
  the model at all* whenever `ACTIONS[code]` is empty, and it is empty for 11 of
  the 16 rule codes — **432 of 526 findings** on the live database, 334 of them
  block problems. Measured against that: of the 94 findings the model *was* shown,
  it acted on 52 and declined 10. It was never the cautious party; the list of
  things it was permitted to say was the constraint.

  **The context.** `_triage_context` shows a 280-character excerpt per field while
  the article behind it sits in the cache or one request away, and nothing asked
  for it.

  So this is one loop rather than a better prompt in four places. A caller passes
  tools and a terminal tool; the model reads articles, searches the web, pulls up
  neighbouring rows, and answers by calling the terminal tool with its own
  conclusion. `evidence_toolkit` ships the five reads every such caller wants, so
  `enrich` and the two `resolve` commands compose rather than each growing a
  context builder.

  `llm.ToolExtractor` is a **new protocol beside** `Extractor`, not a widening of
  it: a dozen fakes in the suite implement `complete` and none needed changing, and
  a provider without tool support now fails loudly instead of silently answering
  with the tools dropped — which would read as a cautious model and be a dropped
  request.

  **What it deliberately does not do is decide whether an answer is believed.**
  That bar differs per caller: a duplicate verdict wants a distance check, a field
  edit wants a quote. One policy serving four questions is exactly how
  `check_collisions` and `_resolve` came to disagree about `phase` and report 48
  repairs that never landed. `verbatim()` is offered for the quote half, because
  the evidence tier decides whether `capex` sums the value at all — an agent
  writing without quotes would do correct work that reaches no published total.

  **Budgets.** 20,000 tokens a turn, retried once at 50,000 on `finish_reason ==
  "length"`, and only when no tool call came back — a truncated reply that still
  produced a complete call is usable as it stands. The escalation does not carry
  into the next step, so one long deliberation does not reprice the run. The old
  8,000 was measured truncating replies mid-reasoning: one unusable answer in a
  63-finding run, and a duplicates verdict lost outright to "the reply was cut off
  while reasoning".

  **Articles are fetched lazily, not pre-warmed.** The cache holds 498 of 2,103
  cited urls, and filling the rest would be ~1,600 speculative requests at hosts
  that have already answered this database with 634 403s. `read_article` fetches
  what a run actually asks for and caches it, so every run makes the next cheaper.
  Measured on a 150-url tranche: 145 succeeded.

  One bug the tests caught before it shipped: `{}` is both what a failed argument
  parse falls back to *and* what a correct call to a no-argument tool looks like,
  so reading emptiness as failure broke every such tool. `ToolCall.parse_failed`
  now says which happened.

- **A console runner for the two families that need a judgement**
  (`scripts/resolve.sh`, `README.md`).

  Logic collisions and suspected duplicates are the two reports where the question
  is "which of these two claims is right", and the answer costs an LLM call.
  `settle.sh` runs them inside the whole loop; this runs only them, for when that
  is what you want answered.

  Ordered logic first, because a collision settled on a row changes the claim set
  the duplicate judgement is then made against, and duplicates last because it is
  the only step that deletes anything. It prints what is open before spending, asks
  once before folding when there is a terminal, declines to fold when there is not
  and `--yes` was not given, and takes a `VACUUM INTO` snapshot regardless.

  Two things it is honest about rather than quiet about. `logic resolve --auto
  --apply` is **currently a no-op**: it reports 48 rows whose `phase` drifted, then
  applies the repair via `recompute_from_sources`, which re-derives `phase` and
  lands back on the stored value — so it prints 48 repairs and writes none, every
  run. `check_collisions`'s winner and `_resolve`'s answer for `phase` disagree.
  Verified on the live database: #14 and #9 are still `operational` after a run
  that claimed to move both to `construction`, the phase histogram is unchanged,
  and a re-run reports the same 48. And of 47 suspected duplicate groups, 28 are
  city-vs-county and 8 are name-overlap, so `merge_blocked` will refuse roughly
  three quarters unattended — which is the rails working, not failing.

  One bug caught while writing it, worth recording because it would have been
  invisible: `set -o pipefail` plus `head` is a trap. `head` closes the pipe once
  it has its lines, `tracker` takes SIGPIPE, and the pipeline reports failure — so
  the preflight summary would have killed the script through its own ERR trap.
  Measured directly: the `head` form exits 1, the `sed -n '1,12p'` form exits 0.

- **One command that settles, because `sync` only recomputes**
  (`scripts/settle.sh`, `README.md`).

  `tracker sync` names its sixth phase `settle`, and that phase is `derive.run()`
  plus `recompute_confidence()` — two pure recomputations. Every command that
  actually settles an open question is a separate one, and nothing chained them.
  Measured on the live database: 471 projects, **27 at T2 COMPLETE and 0 at T3
  SETTLED**, with `warnings_settled` failing on 253 rows and `duplicates_answered`
  on 103.

  The automation was never the missing piece. `duplicates resolve` already defaults
  to `--llm` on and `--ask` off, `risks confirm` has no `--ask` at all, and `audit
  resolve` goes straight to the model when there is no terminal. What was missing
  was an order to run them in, and the order carries the whole argument: **dates
  before derive**, because 64% of queued URLs have no publication date and a merge
  tiebreak silently falls back to crawl order — settling collisions first records
  the wrong winner as settled; **geo before duplicates**, because a merge rail
  refuses a pair whose stored coordinates are over 25 km apart and coordinates
  exist on 39% of rows, so on most pairs that rail cannot fire at all; **duplicates
  last**, because it is the only step that deletes rows.

  `--refetch-dates` is its own flag rather than part of the free tier, because the
  free tier is cheap and this is not: 60 dates are readable out of the URL path and
  **965 need one HTTP request each**. Tranched and resumable, so repeated runs walk
  the backlog down.

  Three tiers, following the convention `sync` already sets: free by default,
  `--llm` for the model-decided phases, `--merge` for the folding. `--merge` takes
  a `VACUUM INTO` snapshot first — never a `cp`, for the WAL reason
  `scripts/sync_db.py` documents. Every model phase runs with stdin on
  `/dev/null`, so an unexpected prompt hits EOF and stops rather than hanging a
  scheduled run while holding the write lock. It closes on `tracker clean
  --snapshot --since 1`, which makes consecutive runs comparable instead of each
  one being a fresh opinion.

  Not in it: `tracker blocks` finds 110 mergeable tranche groups across 69
  projects and there is no `blocks fold` to run. That one needs code.

### Changed

- **An empty watchlist watches nothing** (`migrations/0022_watch_all.sql`,
  `tracker/feed.py`, `tracker/webui/`, `tracker/cli.py`).

  `feed.digest` read `watching_everything = not entities`: an account that had
  named nothing was shown every project. The argument for it was that a blank page
  teaches nobody what the console is for, and that argument is real — it lost to a
  worse one. "Watching" then depended on a row count nobody could see, so on the
  live database two accounts that had asked for nothing were both shown all 456
  projects, and the two pages were **indistinguishable from a watchlist that had
  leaked between them**. Reported as exactly that.

  Wanting the whole database is legitimate, so it stopped being a state people
  fall into and became one they choose: `account.watch_all`, off by default, with
  a toggle in the console's watchlist panel and `tracker watch all --on/--off` for
  the terminal. Per account, so turning it on touches nobody else's page.

  **`tracker digest` with no `--user` is unchanged**, and it is a different
  question rather than an exception: it asks for every account's entries and falls
  back to the whole database only when there are none anywhere. A console with no
  accounts behaves the same way, because there is nobody whose preference to read.
  In neither case has a person said "nothing" — there is no person.

  One consequence worth stating: `notify send` no longer needs to *refuse* an
  empty watchlist, because the digest is now genuinely empty and the run is quiet
  by arithmetic. The refusal stays for an account that has turned `watch_all` on,
  which is the case it was really written for — a page somebody opens deliberately
  is not mail that arrives uninvited.

  No CHECK constraint on the column, and that is a SQLite limitation rather than a
  preference: it cannot be added with ALTER, rebuilding `account` would drop the
  foreign key `watch.account_id` points at, and a trigger is not available either
  because the migration loader splits on semicolons and documents that it can do
  so as long as there are no procedural blocks. `Account.watch_all` is
  `Mapped[bool]`, so the type is the guarantee.

### Added

- **`tracker notify` sends each person one email carrying everything on their
  watchlist that moved** (`tracker/notify.py`, `tracker/prompts` untouched,
  `tracker/cli.py`, `tracker/config.py`).

  Delivery through Resend. The unit is **a person and a window, never a signal**:
  fourteen updates is one message with fourteen cards, because a channel that
  sends fourteen separate emails is one people filter into a folder, and a
  filtered channel protects nobody — the same argument `feed.notable` makes about
  the bar for interrupting somebody, one layer out.

  **The message is never truncated.** `digest --notify` caps its *terminal* output
  at `NOTIFY_MAX_ITEMS` and counts the rest, which suits a stream scrolling past.
  An email is a document somebody works, and one ending "…and 3 more, not listed"
  sends them somewhere else to find the remainder — so the email lists every
  update, however long that makes it. Measured on the template: a card is 2.2 KB,
  twenty-five render to 54.8 KB, and Gmail clips past ~102 KB, so the outside
  boundary is about **46 updates in one window**. A nightly run averages 4.3;
  a `--days 30` catch-up would cross it, which is an argument for nightly.

  **Rendering is pure and separate from sending.** `render` takes a digest and
  returns a string — no socket, no settings — so the whole template is tested
  offline and `notify preview` shows the exact bytes `send` would post, with no
  key configured and nothing leaving the machine.

  **Meridian, inlined rather than imported.** The design system is React 19 plus
  Tailwind v4 and an email client runs neither, so the token *values* are
  transcribed into `TOKENS` and applied inline — the one place in this codebase
  where a literal hex is correct rather than forbidden, with its source named so
  the two can be diffed. `good`/`bad`/`neutral` are keyed on `feed.EVENT_SIGN`, a
  closed vocabulary, so the palette cannot disagree with the digest about which
  way a signal cuts. Tables and inline styles throughout; no image, no script, no
  web font, because clients block remote content by default and a message that
  depends on it is broken on first open. There is always a plain-text part.

  **The same two refusals as `digest --notify`.** An account with no watchlist is
  skipped rather than mailed the whole database, and a quiet window sends nothing.
  Missing key or missing sender fails at construction, before a single message is
  built.

  `TRACKER_NOTIFY_FROM` has **no default**, deliberately: a sending address is a
  real domain, this repo is public, and the rule that keeps the production
  hostname out of tracked files (`CLAUDE.md` §6) applies to it too.

### Changed

- **A notification has to be about something that happened recently, not merely
  something we learned recently** (`tracker/feed.py`, `tracker/cli.py`).

  `notable` had three gates — quote-backed, not future-dated, material — and the
  second only ever excluded the *future*. Nothing excluded the deep past. The
  digest window is on `created_at`, and a crawl reads one article and imports a
  project's whole back-history, so every milestone in it arrived "today".

  Measured on the live database over thirty days, of 354 signals that would have
  notified: **107 described something more than three years old**, 162 more than
  one year. A nightly mailer would have paged somebody about a 2021 groundbreaking
  because an article mentioning it was read yesterday. This is the README's own
  "new means new to us" distinction, which the *page* honours by printing both
  dates and which a notification cannot honour by printing anything — an
  interruption is read after it has already interrupted.

  `feed.stale` is the fourth gate, at 90 days. Same thirty days: 354 signals
  become 129, the nightly average falls from 11.8 to 4.3, and the worst night — a
  large sync on 2026-08-11 — falls from **135 to 21**. An *undated* signal is kept,
  because `happened` is None for an obstacle nobody dated and an open obstacle is
  a statement about now.

  **`--notify` now refuses an empty watchlist.** `digest` shows the whole database
  when no list is set, which is right for a page — a blank page teaches nobody what
  it is for — and wrong for mail, which arrives uninvited. Measured: two accounts,
  zero watch rows, 193 projects that had moved. `--whole-database` says you meant
  it, so the capability survives as a choice rather than a default. The refusal
  writes to stderr and exits 2, so a cron piped into a mailer sends nothing rather
  than mailing its own error.

  **A burst is capped** at `NOTIFY_MAX_ITEMS` (20), with the remainder counted in a
  final line naming the command that shows them. Ingest arrives in bursts by
  nature and the recency gate reduces the worst night rather than flattening it; a
  cap that hid its own effect would read as "that was everything", which is the one
  thing a notification must not imply. `--json` is uncapped — a program can page,
  and truncating a payload is how a consumer silently under-reports.

### Changed

- **`tracker point` identifies each article after reading it, and acts on the
  answer** (`tracker/point.py`, `tracker/prompts/point-v2.txt`,
  `tracker/upsert.py`, `tracker/ingest/crawl.py`, `tracker/cli.py`).

  `point --url` asked which row a *typed name* looked like, printed the answer, and
  then discarded it — `_point_read` handed the links to `crawl.run` and let the
  dedup key decide alone, saying so on screen: *"expected to land on #1301; the
  dedup key decides, not this."*

  A dedup key cannot express **this town is in that county**. Measured live on the
  Nscale Monarch campus: the row already held `nscale|county:mason|WV`, the
  herald-dispatch article named Point Pleasant, the key came out
  `nscale|city:point pleasant|WV`, and one campus became rows #1301 and #1352 —
  plus a duplicate pair for somebody to settle by hand. The name-shaped question
  could not have caught it. The article names the operator *and* the place, which
  is the evidence that settles it.

  So the order is reversed: fetch → extract → identify from the record → route.
  `point.Identity` reads an `IngestRecord`, feeds both the prefilter and a new
  `point-v2` prompt built around place rather than name, and `crawl.run` gained a
  `route` hook it calls **per record** — one URL list can describe several campuses,
  and the question is only answerable once each article has been read. `--url` no
  longer pays for the up-front call at all.

  **The rails did not move**, because the asymmetry they protect has not changed.
  The shortlist is still deterministic, an id off it is still refused
  (`_read_match` is now shared by both entry points so the two prompts cannot drift
  apart on that), and anything below `MIN_CONFIDENCE` still builds a new row — the
  recoverable mistake. Every failure lands there too: no candidates, a dead
  provider, an unparseable reply.

  **Routing is not merging.** `upsert_record(route_to=...)` attaches the article's
  claims to that row and discloses it in the notes, in a sentence deliberately
  different from the `project_alias` one — nothing recorded this decision, so the
  note says the other identity is still unclaimed and names `tracker merge`. A
  stale id costs the run its merge, never its evidence. `route_to` with `force_new`
  raises rather than picking one.

  Batch ingestion is untouched and a test pins that: with no router the same
  article still splits, because `ingest crawl` and `sync` have nobody asking about
  a particular campus and the disclosed split is the right outcome there.

### Added

- **Extractions overlap, so a crawl is no longer paced by one LLM call at a time**
  (`tracker/parallel.py`, `tracker/llm.py`, `tracker/config.py`,
  `tracker/ingest/crawl.py`).

  `ingest/fetch.py` has run four requests abreast since it was written — a global
  semaphore, one gate per host, a politeness delay. The LLM layer beside it had
  none, and the model is most of a run's elapsed time: a fetch is seconds, an
  insert is milliseconds, and an extraction with reasoning on is tens of seconds.
  The serial half was the whole cost.

  `TRACKER_LLM_CONCURRENCY` (default 6) is how many extractions are in flight.
  Nothing about what gets stored changes, and the three reasons are the design:
  `extract_one` was already a pure function of a `FetchResult` with no session in
  sight; `upsert` recomputes every field from the full claim set, so it is
  order-independent and idempotent by construction; and the writes stay on one
  thread, keeping `crawl._checkpoint`'s commit-per-article — an interrupted run
  still resumes where it stopped rather than losing the batch.
  `test_concurrent_extraction_writes_the_same_rows_as_serial` runs the same input
  at 1 and at 3 into two databases and compares the rows.

  **Input order, not completion order.** `map_ordered` submits everything and
  yields results in the order they went in, so a run's log reads as it always did.
  Ordering by whichever call returned first would make two runs over one queue
  print different output and turn any test that pins it into an intermittent
  failure. It costs nothing: the pool runs `limit` tasks regardless of which one
  the consumer is waiting for, so head-of-line blocking delays a write —
  milliseconds — never a call.

  **Batching into one prompt was rejected, not overlooked.** It would be cheaper,
  and it breaks the evidence gate: with five articles in one call the model can
  attribute article 3's sentence to article 1's project, producing a quote that
  verifies against the batch and not against the citation it is filed under. That
  is a silent failure in the mechanism the whole dataset rests on. Concurrency
  spends exactly the same tokens on exactly the same prompts.

  **A local model gets 1 worker** (`TRACKER_OLLAMA_CONCURRENCY`), because local
  inference is compute-bound: a second request queues behind the first and competes
  for the same VRAM instead of halving the wall clock. `Settings.llm_workers()` is
  one resolver rather than each call site reading whichever field it remembers, and
  at 1 `map_ordered` runs inline with no pool at all — the serial path stays
  bit-for-bit the path it was, which is what lets a failure under concurrency be
  bisected against a serial run.

### Changed

- **One pooled HTTP client per destination, instead of a fresh connection per LLM
  call** (`tracker/llm.py`). Every call went through the module-level `httpx.post`,
  which opens a connection, completes a TLS handshake and discards both. Invisible
  while one call was in flight; not once several are.

  The `trust_env` guarantee moved with it, and is stronger for it. Keeping local
  inference off the system proxy used to mean passing `trust_env=False` on each
  individual call, which held only as long as every future call site remembered —
  and there are now five. It is a *constructor* argument on the local client, so a
  call site cannot forget. `test_ollama_traffic_never_transits_a_proxy` asserts it
  on the client, with a companion test proving no Ollama path can reach the API
  client instead.

- **LLM retry backoff is jittered** (`TRACKER_LLM_RETRY_JITTER`, default 0.25).
  With one call in flight the fixed `min(2**attempt, 30)` was fine. With several,
  workers rate-limited by the same response computed the same delay, slept in
  lockstep and retried in lockstep — a thundering herd aimed at the endpoint that
  had just asked for less traffic. A server's own `Retry-After` still wins on
  magnitude and gets the jitter too, since the point is that N workers told the
  same thing must not act in unison.

### Added

- **The console has accounts, and each one keeps its own watchlist**
  (`tracker/accounts.py`, `migrations/0020_accounts.sql`,
  `migrations/0021_watch_owner.sql`, `tracker/webui/auth.py`,
  `tracker/watchlist.py`).

  `TRACKER_CONSOLE_PASSWORD` was one shared secret for every reader, and the cost
  was not only authentication: **the landing page could only ever draw one
  watchlist**, because with no way to tell two people apart, "the things I am
  watching" was not a sentence the data could express. A `watch` row was a
  property of the database rather than of the reader — so everybody saw everybody
  else's interests, and any of them could delete yours.

  `tracker users add you@example.com` makes an account: an email, a password
  hashed with **`scrypt` from the standard library**, and nothing else. No new
  dependency, in a project that vendors its whole front end rather than take a
  CDN. The stored form is self-describing — `scrypt$n$r$p$salt$hash` — so the cost
  parameters can be raised later without a migration and rows written under the old
  ones keep verifying, which is the same reasoning `source.extractor` carries its
  own version for.

  **Zero accounts still means an open console**, exactly as an unset password did:
  `tracker serve` on loopback needs no setup, because reaching 127.0.0.1 already
  means having the machine. What refuses is publishing — `serve --tunnel` will not
  put a page with no way to gate it on the open internet. Creating the first
  account closes the gate on a *running* console within a few seconds: the server
  counts rows rather than reading a flag it was handed at startup, because
  `tracker users add` runs in a different process and a flag read once would leave
  a published console open until somebody noticed.

  **Invites, because there is no open registration.** Behind a tunnel the login
  page is a public URL, and an account can still read the whole dataset even
  though it can no longer run anything. `tracker users invite` mints a single-use
  code, prints it once, and stores only its sha256 — this database is copied
  between machines by `scripts/sync_db.py` and kept in `backups/`, where a
  plaintext code would be a live credential in every copy. The holder redeems it on
  the sign-in page and chooses their own email and password, which is the point:
  a password you picked and sent them is a password in a chat log. Every refusal —
  unknown code, expired, already spent — is the same sentence, because the
  difference is only useful to somebody probing.

  **The terminal reads across everybody and writes to one person.** Bare
  `tracker watch` lists every account's entries with an owner column, because a
  terminal on the host is looking at the database rather than at one person's slice
  of it; `--user` narrows it, and `tracker digest --user alice@example.com`
  reproduces exactly the page alice sees, which is the form to schedule if the
  nightly note is going to her. `watch add` and `watch rm` **require** `--user`:
  there is no shared list to fall back on, and writing without naming an owner
  would put an entry on somebody's page that they did not ask for.

  Details worth recording. Lockout is counted per client and globally but **never
  per email**, which would let anyone who knows an address lock its owner out. An
  unknown address and a wrong password produce the same message *and* the same
  work — a miss still spends one scrypt — so neither the wording nor the timing
  says which addresses have accounts. `redeem` creates the account before marking
  the code spent, so a typo costs a retry rather than the invite. And
  `allow_watch` on the wire answers "may *this reader* edit a watchlist" rather
  than "is the feature on", folding in both `--no-watch-edits` and whether anybody
  is signed in — sent identically by `/api/dataset` and `/api/updates`, because
  whichever the page happened to believe would otherwise decide.

### Removed

- **The console can no longer run commands** (`tracker/webui/server.py`,
  `tracker/webui/static/app.js`, `tracker/webui/static/ansi.js`).

  Gone: the `/dev` face and its Pipeline, Commands and Runs views; `GET
  /api/commands`, `/api/runs`, `/api/run/<id>`, `/api/run/<id>/stream`,
  `/api/discover`; `POST /api/run`, `/api/workflow`, `/api/run/cancel`; the
  `window.DC_MODE` split and roughly 900 lines of front end — the command form, the
  workflow panel, the command line, the run history and the terminal output pane.
  They 404 now rather than 403: there is no runner to refuse.

  **Not because it was broken.** It worked, and three doors stood in front of it: a
  typed-name confirmation for anything that spends money or deletes rows, a
  single-writer check because SQLite takes one, and the rule that the console
  assembles an argument list and never a command string. All three were correct.

  It went because **nobody used it**. The database is changed from the CLI, by one
  person, on the host — which `CLAUDE.md` has said all along — so the runner was
  three security properties that had to stay correct forever, behind a public URL,
  in exchange for a feature with no users. Deleting it removes the class of
  question rather than answering it again each time the page changes.

  `tracker tui` is where the buttons live now, and it is the better home: it runs
  in a terminal on the machine that owns the database, so "who may start this?" is
  answered by ssh rather than by a cookie. **`webui/catalog.py`, `runner.py`,
  `runs.py` and `workflows.py` survive** the deletion of their only HTTP caller,
  because the TUI imports them — the introspection and the process handling were
  never the problem, and `tests/test_tui.py` already covered the same mechanism the
  deleted route tests did.

  `help` moved from the `/dev` set into the reading console. It explains tiers,
  tracks and confidence — what a reader needs in order not to misread the data —
  and was only filed under the machinery because that is where the tab sat.

  The capex page keeps its suspected-duplicate panel and loses its merge button.
  The information is a read a reader wants — a duplicate is how a number gets
  counted twice, and the totals are right above it — while folding rows is a
  decision with no undo that belongs at a terminal.

- **`TRACKER_CONSOLE_PASSWORD`** (`tracker/config.py`, `.env.example`). Replaced by
  the `account` table. The two reasons it was an environment variable rather than a
  flag still hold and are why `tracker users add` prompts: a plain `str` leaks into
  any traceback Typer or Rich prints, and a `--password` flag lands in shell
  history and in `ps` for every user on the machine.

### Changed

- **`serve --no-run` and `cloudflare --no-run` are accepted and do nothing**, for
  one release. `deploy/serve.sh` on the host is outside the repo (`deploy/` is
  gitignored, per `CLAUDE.md` §5) so the poller does not update it, and it will keep
  passing `--no-run` after this lands. A flag that errored would turn the next
  launchd restart into an argument-parsing failure with nothing serving the console
  — an outage caused by a *removal*, which is the worst kind to debug. It warns and
  carries on, and is hidden from `--help` so nothing invites its use.

### Added

- **Duplicate detection reaches the cases it was structurally blind to, and every
  pair now carries all the evidence there is for it** (`tracker/dedup.py`,
  `tracker/capex.py`, `tracker/dupresolve.py`,
  `tracker/prompts/duplicates-resolve-v2.txt`, `scripts/measure_duplicates.py`).

  `tracker duplicates resolve` could settle at most 37% of its own backlog before
  the model was asked anything, and that ceiling was arithmetic rather than
  caution. Measured on the live database: of 49 pairs it would ask about, 31 carried
  `identity` — a city-versus-county key match — and nothing else, which
  `merge_blocked` refuses categorically. The evidence was not absent. `capex`'s
  second pass recorded the key match and discarded every other signal it had
  computed, so 12 of those pairs were silently sharing a distinctive name token, 8
  a real tranche key, and 6 a byte-identical company *and* name. The second pass
  now records all four signals, and `identity` became a qualifier rather than a
  verdict: `identity+tranche` is a question a model can answer, `identity` alone
  still is not.

  **A third pass, keyed on the tranche rather than on the locality.** Both existing
  passes start from a key — one compares rows filed under one locality, the other
  rows whose dedup keys describe one place at two granularities — so a campus stored
  as a city and as a county whose *names differ* was in neither.
  `is_cross_granularity_match` needs the locality names to agree once "County" is
  dropped, and "Abilene" is not "Shackelford". Stargate, stored as Crusoe's Abilene
  row and Oracle's Shackelford County row, was invisible to the report while both
  rows carried the tranche key `county.shackelford`. Seven pairs arrive this way,
  including Cipher's Stingray facility filed under both `andrews` and
  `andrews county`, DataBank's DFW3 stored as Plano and as Dallas, and the
  IREN/Iris Energy Sweetwater rename.

  **Rarity moved from the row to the pair.** `identifying_block_keys` kept a tranche
  key only when it appeared in exactly one locality — correct for two rows in one
  town, and exactly backwards for a cross-granularity duplicate, which is two
  localities by construction. `shared_identity_keys` asks instead whether the key
  appears in any locality *but these two*, which is the same rule for a
  same-locality pair and the opposite one for the case that matters.

  **`exact` is a new and strongest evidence class** — same company, same name, once
  normalized. Six suspected pairs held both and every one was reported under the
  weakest class the report has, because `distinctive_name_tokens` strips generic
  industry words and the locality: "Stafford Technology Campus" in Stafford reduces
  to nothing, so two identical names produced no name evidence at all. The
  strictness that stopped `centers` pairing Aligned with NTT is what hid them.

  **Three vocabulary rules, because widening recall reopens the hole precision
  closed.** A *facility number* (`iad-3`, `va-2`, `ord-1`) names a market and a
  sequence number: identity inside one market, an airport across two. A *market
  sequence* is the same thing spelled with the town (`hillsboro-1`, `chicago-2`,
  `sweetwater-1`) — reported, because it is the only thing connecting some real
  duplicates, and never merged on, because `hillsboro-1` is held by Flexential's
  Hillsboro site and NTT's. A key made only of *type words, digits and locality
  words* names a kind of tranche and not one: `capacity-1`, `permanent.plant.power`,
  and `expansion.houston`, which is the key that paired Element Critical's Houston
  One with Switch's Houston campus. `blocks.generic` and `TYPE_WORDS` are untouched
  — those govern whether megawatts are summed, and this governs pairing only.

  **A rail for the failure the widening would have introduced.** Applied Digital's
  `Polaris Forge 1` in Ellendale and `Polaris Forge 2` in Harwood are two real
  campuses that both hold `forge-2.polaris`, because one article listed the pair.
  Every signal agrees and one digit does not. `sibling_ordinals` refuses an
  unattended merge when two names reduce to the same stem and carry differing
  ordinals — which also catches Aligned's `SLC02` against `SLC-04`, and deliberately
  does not catch "Sweetwater Data Center" against "IREN Sweetwater 1", where only
  one name carries a number.

  `party` also had to be narrowed to stay worth trusting: `company_parts(a) &
  company_parts(b)` is non-empty for two rows of one company, and the second pass
  buckets *by* company, so recording it there would have handed every pair hard
  evidence and offered to fold NTT's Itasca campus into NTT's Chicago one, 31.7 km
  away. It now means what it was built for — one company string naming the *other's*
  operator, "OpenAI/Oracle" against "Oracle". No pair on the live database rested on
  it alone, so the narrowing costs nothing today.

  Measured before and after with the new `scripts/measure_duplicates.py`, which
  answers "what would `--merge` do" for free by putting a hypothetical confident
  verdict through the real rails — `resolve --dry-run` cannot, because it pays for
  every call it makes:

  | | before | after |
  | --- | --- | --- |
  | groups / pairs | 40 / 55 | 41 / 57 |
  | `identity` and nothing else | 31 | 20 |
  | pairs the rails would merge at 0.95 | 18 | 15 |
  | pairs found that the report could not previously see | — | 7 |
  | pairs dropped as vocabulary | — | 5 |

  Fewer merges and better ones: the 15 include Stargate, Cipher's Stingray, the
  IREN rename and all six exact-name pairs, while the false pairs that used to sit
  above them — `iad-3`, `va-2`, `expansion.houston` — are gone or demoted to
  report-only. The five dropped are every one of them a documented false pair:
  `expansion.houston` (Element Critical against Switch), `expansion.hillsboro`,
  `ashburn` and `douglasville` (locality names), and `permanent.plant.power`.

  **`capex` moves, and the direction is not uniform.** The buyer table sets aside
  16,796 MW against 15,202 before, because more rows are correctly held out pending
  a decision. Two positions change materially and both are corrections: Oracle
  loses 1,400 MW and $25B because its Shackelford County row is now grouped with
  Crusoe's Abilene one, and IREN drops from two projects to none — both of the rows
  that carried its own name are duplicates of a row leased to Microsoft, so that
  capacity was being counted under a second buyer.

- **Every command that spends LLM calls can choose its model: `--llm-provider
  deepseek|ollama`** (`tracker/llm.py`, `tracker/config.py`, `cli.py`,
  `.env.example`, `docs/ingesting.md`).

  A second implementation of the one `Extractor` protocol: `OllamaExtractor`
  speaks to a local Ollama server through its native `/api/chat`. Native rather
  than the OpenAI-compatible shim for two properties the shim does not expose,
  and one of them is load-bearing: `options.num_ctx` rides on every request
  (default 32768) because Ollama's own default context is a few thousand tokens
  and input beyond it is TRUNCATED SILENTLY — an extraction would quietly read
  half the article and the evidence gate would reject quotes the model never
  saw. The other is `think` as a first-class flag, so the no-think tier stays a
  request parameter on both providers.

  Everything provider-shaped stays in one file. The JSON contract, the thinking
  filter (Ollama's `thinking` field folds into the same `<think>` tags DeepSeek's
  `reasoning_content` does), the tier policy (extraction and `infer` reason, the
  drawer does not), and the retry discipline — including retrying the 503 a local
  server answers while 18 GB of weights map in — are identical whichever class
  answers. `reasoning_extractor` no longer leaks `deepseek-v4-pro` into a local
  call, where it would 404 on every `infer`.

  Fifteen commands take the flag, and that is measured rather than promised: a
  test walks `catalog.LLM_COMMANDS` and fails on any LLM command without it, so
  the sixteenth cannot arrive bare. The flag is `--llm-provider`, not `--llm`,
  because `--llm/--no-llm` already means "let a model decide at all" on the three
  resolve commands. The console and TUI render it as a dropdown, and completion
  offers both values.

  DeepSeek stays the default deliberately: stored values carry no record of which
  model produced them, so a model switch must be a decision — per run with the
  flag, per machine with `TRACKER_LLM_PROVIDER=ollama` — and never an accident.
  Failures grew a common parent for the same reason the protocol exists:
  `LLMUnavailable` covers "no key" and "no server / no model" both, every call
  site catches it, and each message says its own fix.

- **`tracker tui` — a full-screen terminal interface with every CLI command in
  it** (`tracker/tui/`, `cli.py`, `webui/catalog.py`, `docs/tui.md`).

  There were two interfaces and a gap between them. The CLI prints a snapshot and
  forgets it, so comparing two projects is two commands and a scroll and a filter
  worth keeping is a shell history entry. The console keeps state and draws
  properly, but it wants a browser, a password and a tunnel — and the machine that
  owns the database is reached by ssh, where a browser is not what you have.

  Six panes: **overview** (headline numbers, field coverage drawn as bars, open
  obstacles ranked by cited capacity), **projects** (the table filtered live across
  company, name, locality, phase and customer at once, with one project opened
  beside it), **coverage** (rostered operators against the rows we hold, absent
  first, with the unrostered tail), **capex** (end customer × year), **queue**
  (what is waiting, and what could not be read, grouped by host), and **run**.

  **The run pane offers every command the CLI has, structurally rather than by
  maintenance.** It reads `webui.catalog`, the same Typer introspection the
  console's palette uses, so a command added to `cli.py` appears with its real
  flags, types, defaults, choices and help on the next start. A test asserts the
  pane offers exactly the catalog's set, because "the TUI has all the CLI's
  functions" has to be a property of the code and not a promise in a changelog.

  Runs go through `webui.runner` rather than a new subprocess, so the TUI inherits
  its three properties instead of growing a second, laxer copy: no shell anywhere
  (`gaps; rm -rf /` is refused because `rm` is a word no command has), one writer
  at a time, and the command's own name typed back before anything that spends
  tokens or deletes rows. Output keeps its colour — the child gets `FORCE_COLOR`
  and the pane renders the escapes, because red-is-a-rejection is the CLI's own
  signalling and stripping it discards exactly what a reader is scanning for.

  Provenance travels with every value in the detail pane — `derived`,
  `unconfirmed`, `inferred` are marked rather than rendered as plain figures — and
  the five progress tracks are drawn side by side, which is the view that makes the
  model legible: site control and permits can be finished while power is years out.

  **Verifiable with nobody at the terminal.** `tracker tui --check` boots the real
  app against the real database headlessly, fills every pane and exits non-zero if
  any failed; `--screenshot` writes the frame it rendered as an SVG. That is how
  the interface gets confirmed working on a host reached only by ssh, and it fails
  on a renamed column rather than reporting a version string.

  `textual` joins the base dependencies — an interface behind an install flag is
  one nobody on the host has — but is imported lazily all the same, so a checkout
  whose dependency sync has not run yet still imports, and the deployer's refusal
  check still passes. `tui` is in the console's blocked list: a full-screen
  terminal app cannot render into a browser, and starting one there would hold the
  single run slot until the timeout while nothing appeared.

- **A roster of the operators this database is supposed to know about, and a
  command that goes and gets the ones it has none of** (`seed/operators.toml`,
  `tracker/roster.py`, `tracker/prospect.py`, `cli.py`, `webui/catalog.py`).

  Every discovery path here was source-driven — poll the feeds, sweep an archive,
  ask a model to brainstorm projects, read a filing — so all of them answered *what
  has been published* and none could answer *who are we missing*. An operator
  nobody wrote about last month was indistinguishable from one that does not exist.

  Measured on the live database: 300 projects, 102 distinct company spellings, and
  **zero rows for Nebius**, a top-five AI cloud running a Kansas City campus.
  CoreWeave had none under its own name either — it appeared only as a tenant
  inside two Core Scientific projects. `gaps`, `verify` and `stats` were all silent,
  because all three measure the rows that exist.

  `seed/operators.toml` is the expectation written down: 73 operators across
  `hyperscaler`, `ai_lab`, `neocloud` and `landlord`, with the aliases each files
  under. Hand-written rather than generated, because a model asked each run would
  answer differently and nothing would say what it forgot. Not
  `edgar-companies.toml`, because that list is scoped by CIK and structurally
  cannot hold Vantage, STACK, Aligned, Crusoe, Lambda or QTS. A test asserts every
  EDGAR company that owns campuses also appears here, so the two cannot drift.

  `tracker coverage` diffs it against the database — `absent`, `thin`, `covered`
  per operator — and prints the reverse gap too: companies with projects that no
  entry claims, which is how the file grows. It is a read and spends nothing.

  `tracker prospect` chases the gaps. Three lead sources per operator, cheapest
  first: candidates **already in the queue** that name the operator and were never
  read, then sitemap slugs naming it (both free, no key), then four templated
  searches plus one per US campus a model proposes. **Nothing the model says is
  stored** — the same asymmetry the search path rests on, asserted directly by
  `test_a_campus_the_model_invented_never_reaches_the_database`. The run ends by
  re-measuring coverage and printing `Nebius 0 -> 2 row(s)`, because "queued 40
  URLs" says what it spent and only the second number says what it got.

  The queue source is the one worth naming, because it was a starvation bug hiding
  behind a correct decision. The extract phase is depth-first on purpose — a call
  spent on an article about a tracked project buys a second source and lifts
  confidence — so an article about an operator with *no* rows matches no known
  project and sorts last behind a permanent supply of better candidates. A queue can
  therefore hold a Nebius URL indefinitely while the database holds no Nebius row.
  Inside `sync --prospect N` these URLs are moved to the front of the extract
  phase's list, and the run says how many of the batch got there that way.

  Matching folds the spellings one operator files under: both sides normalized
  through `dedup.company_key`, stripped of the words every data center company
  shares, then compared as token subsets — so "Nebius" finds "Nebius Group N.V."
  and "Aligned" finds "Aligned DataCenters" with no alias needed. The subset runs
  one way only, so "Cipher Mining" finds "Cipher Mining Inc." and never a bare
  "Cipher": a wrong fold credits one operator with another's capacity and nothing
  downstream detects it. Loose matches print with a `~`.

- **A `[[company]]` entry in `edgar-companies.toml` may carry its own `forms`**
  (`tracker/ingest/edgar.py`, `seed/edgar-companies.toml`).

  Nebius was on that list from the start and produced no filings at all, because
  every query asked for 10-K, 10-Q and 8-K and Nebius Group N.V. is a Dutch foreign
  private issuer: it files 20-F and 6-K. Not a reduced yield — zero. The override is
  per company rather than a wider shared list, which would have doubled the cost of
  every domestic filer to reach one foreign one. The second of two independent blind
  spots behind the same missing operator: one in what we looked for, one in where we
  looked.

### Fixed

- **Ollama calls no longer transit the machine's proxy** (`tracker/llm.py`).

  Deployed, verified, and the first live `--llm-provider ollama` check answered
  502 — from the proxy, not the model. httpx's default honours not only
  `HTTP_PROXY` but the OS's own proxy configuration (`urllib.request.getproxies()`
  reads macOS SystemConfiguration), so on a host running a system-wide proxy,
  requests to `127.0.0.1:11434` were routed to the proxy at 127.0.0.1:7897, which
  cannot reach the caller's loopback. curl succeeded on the same URL while
  `os.environ` showed no proxy anywhere, which is what made it worth writing
  down. Every Ollama call now sets `trust_env=False`: local inference never has a
  reason to leave the machine. The API provider keeps the default — reaching the
  API may be exactly what the proxy is for.

### Changed

- **The duplicates report leads with what a reader can act on, and names every
  class** (`tracker/capex.py`, `tracker/cli.py`, `tracker/webui/dataset.py`,
  `tracker/webui/static/app.js`).

  `EVIDENCE_ORDER` put `identity` first, on the stated grounds that a structural
  key match outranks a textual resemblance. The consequence was that the report
  opened with 31 of its 49 pairs in the one class no automated path can settle, and
  `_EVIDENCE_STYLE` had no entry for it — so the majority of the report printed a
  bare `?` where its reason belonged. Order is now `exact`, `tranche`, `party`,
  `identity`, `name`, and every class has a label.

  The console's duplicate review draws the same thing: a badge naming the group's
  class and, under it, one line per pair saying what raised it — `#3 + #182: both
  hold tranche county.shackelford`. The class and the sentence are both computed by
  `capex.strongest_evidence` and `DuplicatePair.why`, the functions the CLI's report
  calls, and `EVIDENCE_LABELS` is one table both read: ranking five unequal classes
  in the browser would be a second implementation of a rule with nothing to say when
  the two start to disagree, which is the objection `docs/architecture.md` opens
  with.

- **`duplicates resolve` settles a whole group in one run, and reads more of each
  row** (`tracker/dupresolve.py`, `tracker/prompts/duplicates-resolve-v2.txt`).

  Four rows for one campus produce six pairs, and the first merge deleted a row the
  other five named — so they reported "one of the rows is gone" and the operator
  ran the command again, paying for another set of calls. The live database has
  eight groups of three and two of four, including the Ashburn group where
  RagingWire and NTT hold `va-4`, `va-5` and `va-6` under four names. The run now
  carries its own merges forward and asks later pairs about the surviving row.

  Three changes to what the model is given, each a case where the block was
  actively misleading rather than merely thin. The **distance** now says what it
  measures: coordinates are Census *place centroids*, so two rows in one town read
  0.0 km apart whether they are one building or two miles apart — 245 pairs on the
  live database sit within 3 km of each other for that reason — and printing the
  number bare invited the rule backwards. **Both the city and the county** are
  printed, where before it was `city or county`, so the one question being asked —
  is this town inside that county — had to be recovered from a raw dedup key. And
  the **citation window** takes eight quotes at two per publisher, newest first,
  rather than four sorted longest-first: the sentence that settles identity is
  usually short, and length-first regularly filled the window with one press
  release while the median row holds seven sources.

  `duplicates-resolve-v2` follows. Its rule 6 told the model to answer "unclear"
  whenever granularity was the tie, on the grounds that the tool would refuse the
  merge anyway — true when a cross-granularity pair could carry no other evidence,
  and now an instruction to decline the very pairs this change made answerable. The
  sibling rule and the centroid caveat are stated there too, so the model reasons
  about them rather than being silently overruled.

- **The TUI's run pane completes what you are typing, and gives the screen back to
  the output** (`tracker/tui/completion.py`, `tui/commands.py`, `tui/app.py`,
  `webui/catalog.py`).

  Reported as unhealthy to work with, and correctly. The pane answered "what can
  this command take" with a table of every flag — twenty rows on `sync` — which sat
  in the top half of the screen permanently and left the output a quarter of it.
  Reading output is what the pane is for.

  Typing is now completed: command names while the first words are going in (whole
  names, so `ing` offers `ingest crawl` rather than a group that cannot run), then
  that command's flags with type and default and minus the ones already in the
  line, then a closed vocabulary's values, then **project ids and operator names
  read out of this database** — `enrich ` offers `430  Fermi America — Project
  Matador`, biggest campus first, and `prospect ` offers the rostered operators with
  no rows first, quoted when the name has a space in it. Tab takes the highlighted
  candidate, up and down move, escape dismisses and then leaves the box for the pane
  keys. Nothing is run or stored by completing; the line still goes through
  `parse_command_line` and `build_argv`.

  That is what let the table go. The flags are one wrapped line ending in `+8 more`,
  the full help appears for whichever flag is being typed, and the log takes
  everything left over — 20 rows of output on a 34-row terminal against 8 before. A
  test asserts the output area is taller than the reference block, so a stray
  `height:` cannot hand the screen back.

  Two fixes fell out of building it. `catalog._enum_hints` can now key a vocabulary
  by `(command, flag)` as well as by flag name, because `--kind` means operator
  classes on `coverage` and filer classes on `ingest edgar` — the EDGAR list
  includes `utility`, which `coverage` refuses, so one shared list would have
  offered a value that fails. **The console gets those dropdowns too**, where both
  flags were free-text boxes. And a default of `0` no longer renders as no default
  at all: the membership test `flag.default in (None, False, "")` swallowed it,
  because `0 == False`, which hid the defaults of `--prospect`, `--enrich` and
  `--select` — flags whose entire meaning is "off unless you pass a number".

- **The TUI's output pane behaves like a terminal** (`tracker/tui/commands.py`,
  `webui/runner.py`).

  Reported after a real run: the output looked shredded. Two causes, one visible.

  **Every long line was wrapped twice.** `_child_env` hardcoded `COLUMNS=160` and
  the pane wrapped what came back to its own width, so a line arrived broken at 160
  and was broken again mid-sentence, with the continuation starting at column zero.
  `Runner.start` now takes the width, the TUI passes its log's — less the
  scrollbar, which appears once output overflows and therefore *after* the width is
  measured, which is how a table sized to the full width lost its last column — and
  the pane no longer reflows anything. A line still too wide scrolls sideways. The
  console reached the same conclusion in CSS first; its stylesheet already said
  there is no width but `COLUMNS` at which wrapping works.

  **And scrollback now exists.** `pageup`/`pagedown`, `shift+up`/`shift+down` and
  `shift+home`/`shift+end` scroll the output without leaving the prompt, and the
  output stops chasing its tail the moment you scroll back — a terminal does not
  yank you off what you are reading when the next line lands. `shift+end` returns
  to the tail and re-arms the pinning. `ctrl+l` clears.

  The finished-run summary is written to the log once and the status line now says
  what to do next instead of repeating it; the same sentence in both, a row apart,
  read as a stutter.

  **And `tracker tui --check` was passing before it had checked anything.** The
  panes fill from a worker thread, so the walk found no exceptions and reported
  "every pane filled" — true only because nothing had been filled yet. It waits for
  the read now and fails with what went wrong if the wait runs out. The tests had
  the same hazard and were intermittently red for the same reason.

- **`--dry-run` no longer claims to spend nothing** (`cli.py`, `docs/ingesting.md`).

  It writes nothing, and that is all it ever promised: discover still polls and
  searches, prospect still searches and still asks the model for campus names, and
  refresh and enrich still fetch articles and put them through the extractor —
  "what would this change" cannot be answered without doing the reading. The old
  wording invited a free preview that was never free. The one phase a dry run
  genuinely does not spend on is extract, for a mechanical reason: the candidates
  discover found were rolled back with everything else, so there is nothing queued
  to read.

- **`tracker tui --screenshot` names fonts the reader has** (`tracker/tui/`).

  Rich's SVG template declares `@font-face` rules that fetch Fira Code from a CDN.
  A viewer that will not make that request falls through to its own default
  monospace, so frames exported from a terminal that looked right arrived looking
  wrong — reported exactly that way. The export now rewrites that CSS to a local
  stack (Cascadia, Consolas, SF Mono, Menlo, DejaVu, Noto) and drops the remote
  faces, which also means a screenshot of production is not a file that phones a CDN
  when somebody opens it.

- **`tracker sync` is the master command it was described as, not one job**
  (`cli.py`, `docs/ingesting.md`, `README.md`).

  It ran discover → extract → refresh → list, and the README claimed it ran
  "discover → crawl → enrich", which it never did. It now runs up to seven phases:
  discover, **prospect**, extract, refresh, **enrich**, **settle**, list.

  The two new spending phases are off unless asked for (`--prospect N`,
  `--enrich N`), so a bare `sync` is the same cheap keep-current run it always was,
  and `--full` turns everything on — the "bring the database up to date" button.
  `--full` does not overrule a number given beside it. `settle` is free and
  deterministic: derived values and confidence are both pure functions of a row's
  citations and are only recomputed when something writes to the row, so a run that
  added sources and stopped left them stale.

  Each phase keeps its own cap because they buy different things — breadth,
  currency, coverage, depth — and one shared budget would silently favour whichever
  ran first. Phases are numbered against the plan the run chose (`1/5` by default,
  `1/7` with `--full`); a phase not asked for is absent from the count rather than
  printed as skipped every time, which would only train a reader to ignore the
  labels.

  An ordinary run now ends by pointing at `tracker coverage`, because the gap it
  cannot see for itself is the one where a "0 failed, queue empty" report is
  perfectly true and an operator was never in the database at all.

### Added

- **The console's landing page now answers "what changed on what I care about"**
  (`tracker/feed.py`, `tracker/watchlist.py`, `migrations/0018`, `0019`,
  `webui/server.py`, `static/app.js`, `cli.py`).

  Asked for directly: the projects table already holds the inventory and holds it
  better, so a reader who wants to look something up goes there. What nothing
  answered was the question somebody actually arrives with — *which of the things
  I care about moved since I last looked, and was it good or bad.*

  Every example that came up was already a row type we store, which is the useful
  part of this change: 又搞定了一个电 is `event.interconnection_agreement`,
  那个社团又来干我了 is `risk.community_opposition`, 终于上线了 is `energized` /
  `first_customer`, 宣布追加投资 is `expanded`. So the sign is a lookup over closed
  enums rather than a model's opinion, and it cannot say something different
  tomorrow. **Updates** replaces **Overview** as the landing page and as `/`.

  **The one thing the schema could not answer was "since when".** Every existing
  date answers a different question — `event_date` is when a milestone happened,
  `risk.first_seen` is the date a source puts on an obstacle,
  `source.published_at` is when a publisher published — and none of them is when
  the row entered our database. That distinction is not academic here: stored
  event dates span 1997-01-01 to 2040-01-01, and the 2026-08-11 crawl batch
  inserted milestones dated 2021 and 2022, because a crawl reads one article and
  imports a project's whole back-history. A feed keyed on `event_date` shows the
  same old news every morning; one keyed on "recent" hides a 2023 fact we learned
  an hour ago that changes the picture.

  Migration 0018 adds `created_at` to `event` and `risk`, backfilled from each
  citation's `fetched_at` (2,749 of 2,825 events and 654 of 654 risks carry a
  `source_id`) and left NULL for the rest — nothing anywhere recorded when those
  were entered, and stamping them with the migration's own clock would assert that
  every one was discovered today. Same discipline as 0017's `no_quote` backfill.
  The window filters on that column and every line prints both dates.

  Migration 0019 adds `watch`: a company ("xAI") or one project of one company
  ("xAI | Colossus"), matched by `dedup.company_key` so "Microsoft Corporation"
  and "Microsoft" are one watch. A table rather than a seed file, because
  `seed/required-projects.txt` encodes the PRD's definition of done and belongs in
  a diff, while a watchlist is one reader's current interest and turns over
  monthly. A watch covers what that company is *building* and what others are
  building **for** it — `project.customer` and the per-block customers — because
  in this dataset the interesting news about a hyperscaler is routinely filed
  under a developer's name.

  Materiality is not a vibe. `feed.SCALE` puts the PRD's decisive milestones
  (interconnection agreement, energisation, first customer, a dated slip) above
  the ones that restate an intention, and a signal that reaches the awaited
  milestone on a **blocked** track outranks everything — that is
  `tracks.ProjectStanding.watch_for` arriving, which is the single most
  informative thing this dataset can say. Unconfirmed signals are ranked but held
  in their own tray: a model's answer is not a fact, and a briefing is the last
  place to abandon that.

  **Three faults found by running it, all fixed before shipping.** Pointed at
  the live 300-project copy, the page reported Meta's Hyperion as *energized, the
  blocker moved* — on the strength of two events reading "Partial energisation
  **expected** 2027" and "full Phase 1 **expected** online 2028", on a campus that
  has never drawn power. That is the exact trap `tracks.standing` filters with
  `as_of`, and the feed now makes the same call: a future-dated milestone is
  marked expected, scores lowest, and never counts as an advance. Second, the same
  moment reported by two articles produced two signals — Louisa County's withdrawn
  CUP application, twice, with two dates. `feed.fold` groups by (project, kind,
  label) and carries the rest as `restatements`, which is the discipline
  `export._timeline_json` already applies on the stored side. Third, on the page
  itself: a *resolved* `permitting` risk rendered as its category over its own
  summary sentence — "permitting" above "xAI is operating 27 gas turbines without a
  required air permit" — which reads as a live violation. A risk row stores the
  obstacle's description, so `kind` has to carry the other half of the fact;
  `Signal.headline` composes it ("permitting — cleared") in one place both the page
  and the CLI read.

  A fourth was in the route rather than the reading, and the comment two lines
  below it already said so: `POST /api/watch` called `self._body()` a second time
  after `do_POST` had already read the body, so every watchlist edit from the page
  hung until the browser gave up. `tests/test_webui.py` now asserts the route
  answers at all, which is the test that was missing.

- **A notification bar, higher than the page's** (`feed.notable`,
  `tracker digest --notify`). The page shows everything; a notification interrupts
  a person, and a channel that interrupts too often gets muted, at which point it
  protects nobody. So three gates, all of which must be cleared.

  *Checkable*: an unconfirmed signal never notifies, whatever it says — waking
  somebody over a sentence no quote stood up for is the fastest way to make the
  channel ignorable, and `tracker risks confirm` exists to settle those first.
  *Already happened*: a future-dated milestone is a schedule and schedules page
  nobody. *Material*, which admits exactly five things — the awaited milestone on a
  **blocked** track arriving, a decisive milestone (interconnection agreement,
  energisation, first customer), a dated slip, and an obstacle at `material`
  severity or worse opening or clearing.

  What it excludes is the point: an announcement, a filed permit, earthworks, an
  equipment delivery, land bought, a new row appearing. All on the page, none of
  them a reason to look up from something else.

  `OBSTACLE_OFFSET` is what puts a *material* obstacle level with a decisive
  milestone, and it is deliberate rather than a tuning artifact: an obstacle is
  actionable and a milestone is not. Without it only `blocking` obstacles crossed
  the bar, which would have dropped the case this was asked for — a local group
  opposing a site is recorded `material` far more often than `blocking`.

  Nothing remembers what it already sent, and nothing needs to: the window is on
  `created_at`, so a row falls inside exactly one `--days 1` window and a nightly
  job notifies about it once. Measured on the live copy with two companies watched,
  a one-day window: 29 updates on the page, 11 across the bar — energisations,
  interconnection agreements, community opposition, dated slips.

- **`tracker watch` and `tracker digest`** (`tracker/cli.py`). `watch` lists the
  entities and says how each project matched; `watch add` / `watch rm` edit it.
  `digest` prints the same reading the page renders, marks which lines would have
  notified, and `digest --notify --markdown --days 1` is the nightly note: only
  what crossed the bar, nothing at all when nothing did, and exit 1 on a quiet
  night so a shell can tell silence from a failure. That is what makes "tell me
  promptly" not depend on somebody opening a browser.

  `watch add`/`rm` deliberately do **not** take the single-writer file lock.
  That lock is right for a crawl or a backfill — it is held for hours and guards
  derived data — and wrong for one row of a table no derived value reads. Refusing
  a watchlist edit because tonight's ingest is halfway through would be the worse
  answer, so both the command and the console use a plain read-write engine and
  SQLite's own `busy_timeout`.

- **`--watch-edits/--no-watch-edits`** on `serve` and `cloudflare`
  (`tracker/cli.py`, `webui/server.py`). A third capability flag beside `--run`
  and `--ai`, for the reason there is a second one: these are different risks.
  `POST /api/watch` is the only write a `--no-run` console performs, and its
  blast radius is one row of `watch` — a statement about whose news to show, which
  nothing derives from and no ingest reads. It cannot touch a project, a citation
  or a figure, cannot start a run, cannot spend a token, and it is behind the
  password like every other route. The single-writer *file* lock is deliberately
  not taken: it is held for the hours a crawl runs, and a watchlist edit that
  failed because the nightly ingest was halfway through would be the worse answer.
  SQLite's `busy_timeout` covers a single-row insert, and real contention returns
  503 rather than a silent no-op.

### Fixed

- **The watchlist editor was a bare text box, which is a demand that you already
  know what the database calls things** (`static/app.js`, `app.css`). Reported as
  unusable, and correctly: nothing prompted you with the 300 projects, 90-odd
  operators and named tenants sitting in the payload the page was already holding,
  and this repo had a searchable picker for exactly that problem since the command
  palette replaced its 224-option dropdowns.

  It is now a picker over three kinds of candidate, because a watch has three
  shapes: an **operator** covers everything it builds, a **tenant** covers what
  others build for it, and a **project** narrows to one campus. The row says which,
  since "xAI" and "xAI | Colossus" are different subscriptions and the text alone
  does not show the difference. Ranking puts an exact hit above a prefix above a
  substring, and an operator above the twelve projects it contains — the operator
  is the subscription that covers all twelve. Arrow keys move, Enter takes, Escape
  closes, the highlight scrolls itself into view, and the resting state offers the
  largest operators and tenants so an empty box teaches what is in there.

  **Already-watched rows are computed from the server's own answer**, never
  re-derived: each entry ships the `project_ids` it resolved to, so a candidate is
  "watching" when its projects are already covered. Reimplementing
  `dedup.company_key` — legal-suffix stripping, the alias table — in JavaScript
  would have drifted from the Python that actually decides. Those rows sort last
  and the arrows skip them, because a highlighted row that Enter cannot take reads
  as a broken picker.

  Text matching nothing is still a legitimate watch — set one before the project is
  tracked and it starts reporting when the project appears — so Enter takes it
  verbatim and the empty state says so rather than refusing.

- **The editor did not exist until the digest arrived, and vanished on every
  window change** (`static/app.js`). It read `allow_watch` off `/api/updates`, so
  the input mounted only when that request landed, and `setPayload(null)` on each
  refetch unmounted it again — taking whatever was half-typed with it. It now reads
  `allow_watch` and its candidates from `/api/dataset`, which the shell holds at
  first paint, and a refetch dims the previous answer instead of blanking it.
  Errors land under the box that caused them rather than in a page-level banner.

- **The chips did nothing.** "xAI · 3 updates, 1 bad" invites a click, so clicking
  one now narrows the list to that watch. The tallies carry titles and accessible
  labels: a bare ▼ beside a number is a glyph, not a fact.

### Added

- **`tracker duplicates resolve` — a model settles the suspected duplicates, and
  the rails decide what it is allowed to do** (`tracker/dupresolve.py`,
  `prompts/duplicates-resolve-v1.txt`, `cli.py`, `webui/catalog.py`).

  `tracker duplicates` proposed and never disposed, which `merge.py` argues for
  directly: "a wrong merge destroys two projects and leaves no trace, while a wrong
  split is visible and recoverable." The cost of that caution was a report nobody
  answered — 30 pairs on the live database, 29 of them across genuinely different
  company names, so no alias table will ever fix them, each waiting on a person to
  open two rows and read their citations. This is that first pass.

  One call per pair. Three answers, trusted unequally because their consequences
  are not equally reversible:

  * **different** parks the pair with `decided_by = "model (0.87)"`. That string is
    not new — migration 0016 shipped it as the example value, with the comment "a
    model may park a pair; a reader must be able to tell that one did" — and
    `duplicates unpark` undoes it. It is also the half that pays: `capex.rollup`
    holds one row of every suspected group out of the buyer table, so a false pair
    keeps a real campus's capacity out of a published number until somebody rules
    it out.
  * **same** merges, but only with `--merge`, and only past every rail.
  * **unclear** leaves the pair in the report, which the prompt is explicit is a
    real answer rather than a failure.

  **`merge_blocked` is the safety argument and it refuses more than it allows.** No
  merge below 0.9 — far above the 0.6 a park needs, because unparking undoes a park
  and nothing undoes a merge. No merge on a pair whose only evidence is a shared
  name word, per `capex`'s own line that "a shared name word is a word". No merge on
  a pair whose only evidence is a cross-granularity key match, because that is
  `dedup.py`'s founding invariant — a county row and a city row are never merged
  automatically, since "Racine County, WI" and "Mount Pleasant, WI" may or may not
  be one project and nothing in the row can tell. And no merge between two rows
  whose stored coordinates are more than 25 km apart: geography outranks the model.
  A person at the keyboard (`--ask`) may still merge what the rails refuse a model,
  because the rails guard an *unattended* decision.

  **Which row survives is not the model's choice.** Most citations, then most fields
  filled, then the lower id — deterministic and reviewable, and nearly
  consequence-free because a merge recomputes every field from the combined claims.
  The model's whole output is one word from three, a confidence and a sentence: it
  cannot name a survivor, cannot edit a field, and cannot reach past the rails.

  Registered in the console under both gates it earns — `LLM_COMMANDS` because it
  spends a call per pair, and `DESTRUCTIVE` because with `--merge` it deletes rows —
  so the palette makes the name be typed back before it runs.

  `--dry-run` asks and reports without writing, and it holds a writable connection
  to do it: a `mode=ro` connection cannot even flush the park it is about to roll
  back. Its own test says so, because that is how it was found.

  **Two faults the first live run found.** `MAX_TOKENS` was 700, which read as a
  model that could not answer: five of six pairs came back "unusable reply" on the
  production database, and the one that answered was the pair with the least to
  think about. The budget covers the model's *reasoning*, not its three-field
  answer, so it is 8000 like `audit`'s. And reporting a truncated reply as
  "unusable" pointed at the prompt when the answer was the budget — the two failures
  now report separately, using `logic._ran_out_of_room`, which learned the same
  lesson the same way. The one decision that did land was worth the run: Fairwater
  against Project Nova, parked at 0.95 because the coordinates are 9.9 km apart in
  different municipalities and one of the two is a cancelled site.

- **A watch chip's tally counted restatements the card list folds** (`feed.py`).
  Measured live: the xAI chip read 134 updates over a list that showed 41 cards for
  the same watch, because the per-entity counts were taken before `fold` collapsed
  "one moment reported by three publishers" into one signal — the same double-count
  the card list was fixed for, left behind in the number above it. Counted from the
  folded lists now, and still before `--limit`, because the chip describes the
  window and the limit describes the page.

### Changed

- **`GET /api/landing` is now `GET /api/publishers`, and answers less**
  (`tracker/webui/server.py`, `static/app.js`). It was named for a page it no
  longer serves. Its evidence census and tier sweep — 3.5 seconds between them —
  existed for the trust bands on the old Overview; with that page gone, the route
  keeps only `sources.survey` (0.24s), which is what the Sources view actually
  reads it for. Nothing is lost: the census and the sweep are `tracker stats` and
  `tracker clean`, where they were computed from all along. The trust ramp
  (`--dc-trust-1..5`), the stacked tier bar and two rules that had already lost
  their last consumer (`.dc-magbar`, `.dc-attn`) go with it.

### Fixed

- **A published console refused the one thing it could safely do**
  (`tracker/webui/server.py`, `cli.py`, `static/app.js`).

  The AI overview, the inferred analysis and the capex overview all read
  "Unavailable on a read-only console" on the public console, because they were
  gated on `allow_write` — the same flag that stops the page spawning a CLI
  command. Those are different risks. Those panels *read* a row and spend tokens;
  `_infer`'s own docstring says `tracker infer` has never written its answer
  anywhere, and the briefing is cached by content fingerprint.

  So `--ai/--no-ai` is now its own switch, defaulting to whatever `--run` is —
  nothing changes for anyone who does not ask. A public console can be
  `--no-run --ai`: it answers a question with a model and still cannot mutate the
  database or run `ingest` from a browser.

  Half the old justification had also gone stale. The serve script's comment read
  "production has no reason to write: the development machine is the only writer",
  which inverted when `sync_db.py` replaced `ship_db.py` — the production host is
  the writer now. What stands is the other half: a public URL in front of a
  process that spawns commands is what `tunnel.py` warns about, and that is what
  `--no-run` keeps shut.


- **A corrected figure could not come down: `Policy.MAX` and `Policy.MIN` ignored the
  ratchet** (`tracker/upsert.py`, `logic.py`, `blocks.py`).

  `resolve` takes a `ratchet` flag and threaded it into the PHASE branch only, so MAX
  folded the stored value in as one of its own candidates and MIN did the same with
  the stored date. Both write paths pass `ratchet=False` — they re-derive from the
  complete claim set, so the value the row happens to be carrying gets no vote — and
  for two of the three scanning policies that argument did nothing at all.

  The visible cost: **superseding a claim demoted the citation and left the number
  alone.** `conflicts.apply_outcome` marks the losing claim and re-derives, on purpose,
  so that a value is never a thing somebody typed — and on `mw_built` the re-derivation
  resolved the stored figure straight back. Stargate Abilene (#3) held 1,200 MW against
  a single well-quoted 200; project #2 held 1,691 MW against citations supporting at
  most 1,000.

  `logic check` could not see it either, and for a sharper reason: it asked
  `resolve_field` with the ratchet on, which makes the comparison tautological. A
  wrong-high `mw_built` resolves to itself, so `stored_disagrees` was never True and
  `logic resolve` — the one repair a machine is allowed to make — had nothing to
  repair. `resolve_field` now takes `ratchet` and `check_collisions` passes `False`,
  while still passing the stored value, because FILL_ONLY consults it as policy rather
  than as a ratchet.

  Turning the ratchet off does not make a field clearable: with no candidate the policy
  can read, the stored value is returned exactly as before. That return is what
  `DERIVED_FIELDS` cites as the reason `blocker` cannot live in the merge loop, and
  only a rival the policy can actually compare may lower a MAX field.

  `blocks.reconcile` carried the other half of the same bug. It promises to fill a null
  and never overwrite a value, and the Hyperion fix made that true of `mw_planned` —
  while the next clause still raised `mw_built` to the tranche sum, three lines later,
  undoing the merge that had just lowered it. `mw_built` is now disclosed exactly as
  `mw_planned` is: a sum above the cited figure is a question about double-counting,
  not an answer. `phase` still climbs, because a ladder cannot double-count.

- **A claim a decision ruled against came back as a last resort** (`tracker/upsert.py`).

  `resolve` discards 待确认 claims only when a *confirmed* rival exists, because an
  unquoted value still beats nothing. `superseded` is a different question — it records
  that a human or the conflict solver ruled a figure out — and it was going through the
  same conditional filter. So superseding the only claim for a field handed the ruled-out
  figure straight back, and "no source we trust states this" resolved to the source
  nobody trusted. That is why `audit`'s clear-the-capacity answers were no-ops on
  single-source rows. Such claims now leave the merge outright, while staying visible
  and attributed in `export` and the console — which is the whole reason for superseding
  a claim rather than deleting it.

- **Every `tracker audit` repair was silently reverted by the next recompute**
  (`tracker/audit.py`, `blocks.py`, `prompts/audit-resolve-v1.txt`).

  Each action assigned a project scalar, and a scalar is a cache: `recompute_from_sources`
  re-derives it from the claim set on the next ingest, merge or `backfill derive`. The
  repair vanished and the finding came back, which is how the same 11,250 MW colocation
  expansion survived every run of the command. `audit`'s own remedy text for
  `investment_below_build_cost` had named the right mechanism all along — "mark the old
  claim `superseded` rather than editing the field" — and that finding was the one with
  no action at all.

  Every action now rules a *claim* out and lets the merge engine re-derive the field.
  `investment_below_build_cost` gained the two it describes. `same_figure_two_units`
  rules against claims a factor of ~100+ above the lowest, derived from the check's own
  `UNIT_RATIOS` so an action cannot rule against something the check would not have
  called a unit misread.

  `_divide_by_1000` is gone. Dividing the stored figure by 1000 was epistemically sound
  — a unit misread means the source said 36,000 and meant kilowatts — and durably
  impossible: the claim still says 36,000, so the corrected 36 has nowhere to live, and
  inventing a citation for it is the one thing the evidence model refuses. The claim is
  ruled out instead and the field empties, which is answerable: `gaps` reports a null as
  MISSING and routes the row back into enrichment, whereas a hand-divided figure looks
  cited and is not.

  Block repairs get the tier one level down, `blocks.mark_mw_unconfirmed`, because `mw`
  is not a `WRITABLE_FIELD` and `supersede` would drop it silently. The tranche's figure
  stays visible and stops being counted — which matters more than it looked, since
  `rollup` does not apply `account`'s out-of-scale filter and still feeds `reconcile`.
  And because `source.blocks` has no `DECIDED_REASONS` carry, `settled_codes` learned to
  check those decisions against the blocks: a block message names no Project column, so
  `_EDIT` never matched it and the code stayed settled forever — the same muzzling that
  function exists to prevent, in the one place it still happened.

  Also fixed: four `TypeError`s from `{was:g}` on a column an earlier action on the same
  project had already emptied, reachable because `cli` builds the whole pending list
  before applying anything. And `audit check` now ignores ruled-out claims, without
  which the finding count could never fall.

- **An overclaimed `phase` was stored as a confirmed fact whenever the model labelled
  its quote `"phase"`** (`tracker/ingest/crawl.py`, `normalize.py`).

  `_PHASE_EVIDENCE` exists because `phase` is a judgement, not a value copied out of the
  text — an article says "broke ground", never `phase: construction`. It was also
  unreachable half the time: `_SUMMARY_FIELDS` still listed `phase`, and that carve-out
  `continue`s before `_stated_in` runs, so any verified sentence filed under the label
  `"phase"` confirmed whatever phase came with it. Reproduced: `phase="operational"`
  beside the real sentence "Acme Corp announced plans to build…" was stored confirmed.
  `phase` is the worst field for that, because `_resolve_ladder` merges by taking the
  furthest-along value, so an overclaimed `operational` outranks every later correction.

  `phase` is out of `_SUMMARY_FIELDS`, which now holds only `notes`, on the same grounds
  `blocker` left it: a wording table is a strictly stronger form of the same carve-out,
  because the quote must be real *and* must contain wording for the label it is filed
  under. The language check moved with it, into `_stated_in`'s phase branch, and got
  stronger on the way — it used to see only the quote the model *labelled*, and now sees
  whichever quote is being tested, so a Chinese paragraph with one English lifecycle
  word left in it is refused too. A refusal reads `quote_off_target`, not `no_quote`:
  the article does have a sentence about the phase, and it says something else.

  The three fixture payloads come out byte-identical, phase included — their quote is
  "Microsoft has begun construction on Fairwater", which is what evidence for a phase is
  supposed to look like.

- **A cancelled project normalized to `construction`** (`tracker/normalize.py`,
  `vocab.py`).

  `norm_phase`'s substring fallback scanned the longest synonym first, and length is
  uncorrelated with meaning: every terminal synonym is short, so "construction paused",
  "construction halted", "cancelled after construction began", "permitting withdrawn"
  and "operational but suspended" all resolved to a *progression* phase. A stopped
  project recorded as advancing — and `capex` excludes `PHASE_TERMINAL` from the totals,
  so it kept counting one. `_resolve_ladder` and `blocks.furthest_status` both already
  read "a terminal state always wins"; this was the one place that did not.

  Terminal synonyms are scanned first now, longest-first within each group, and the whole
  order is derived from `_PHASE_SYNONYMS` and compiled once rather than written down
  twice. Reordering alone would have been a new bug — `dead` is inside "deadline" and
  `hold` inside "household" — so matching is on word boundaries, which also retires four
  misreads that were already live: "installed" read as `paused` via `stalled`, "delivery"
  as `operational` via `live`, "decommissioned" as `operational` via `commissioned`, and
  "inactive" as `permitting` via `active`. The boundary strands no synonym, asserted by a
  test over the whole table; the plural and nominalized forms a source actually uses as a
  status ("cancellation", "plans", "approvals", "operations", "announcement") are keys of
  their own, because losing "cancellation" would lose a terminal state.

  Nothing in the ISO path changes: `pjm` consults `iso_map.status_map` first and every
  real PJM/MISO status is an exact entry there. The comment defending longest-first had
  no test behind it either — "zoning approval", the table's only composite case, maps to
  `permitting` whichever key wins. "pre-construction work begins in May" now pins it.

- **A rejected duplicate pair was re-proposed on every crawl** (`tracker/upsert.py`).

  Only the *reports* consulted `not_duplicate`. `_find_duplicate_candidate` did not, so
  after an operator parked a pair the next ingest of either row rewrote the derived
  "possible duplicate of project #N" note and re-capped `confidence` at 1 — the ingest
  path quietly overruling a recorded decision, for as long as the row kept being read.

### Added

- **`tracker sources policy` — the measurement finally acts** (`tracker/policy.py`,
  `seed/sources.toml`, `tracker/cli.py`, `crawl.py`, `enrich.py`).

  `tracker sources` has ranked publishers by what they actually decide for a
  while, and ended every run by saying so: *"Nothing here changes a weight. This is
  the evidence for doing so."* `tracker feeds` said the same about retirement, and
  told the operator to go and comment a line out of a TOML file. Two commands that
  reached a verdict and handed it to a text editor.

  This writes `seed/sources.toml`, and `sync`, `enrich` and `ingest crawl` obey it:
  `priority` domains are offered first when a run is working to a budget, `ignore`
  domains are not queued or fetched again. On the live database it proposes **16
  priority and 1 ignore** out of 654 publishers.

  **It changes what gets read, never what a stored citation is worth.** Weight
  stays per `source_type` and hand-edited; applying the policy to 300 projects left
  every field byte-identical, and a test snapshots whole rows to keep it that way.

  Three things worth recording about the rules:

  * **The obvious threshold was useless.** `ignore` on "decides nothing" yields
    nine publishers at a sensible floor, one at a strict one. `priority` on
    `LOW_YIELD` promoted **75 of the 94** judgeable publishers — a priority list
    containing nearly everything is not an ordering. Priority is now measured
    against the fleet's own decisions-per-citation, which is 0.58 today, promotes
    16, and self-adjusts as the corpus grows.
  * **`ignore` fires on zero, never on thin.** `funnel.LOW_YIELD` is documented
    there as reported and never proposed, and that discipline carries down: thin is
    a prompt to look, zero is a proposal.
  * **The refusals carry more than the proposals.** A publisher we mostly cannot
    *fetch* looks identical to a worthless one from the citation count alone, so
    "cannot read" is checked before anything can propose ignoring it. Also refused:
    a domain still configured as a feed (retire it there, or discovery keeps
    polling and discarding) and an operator's own newsroom.

  The one resolver delegates to `confidence.registrable_domain`, so what the
  ranking prints is directly pasteable into the file — there are five different
  URL→host normalisations in this codebase and a policy keyed on the wrong one
  would silently never fire. Matching is on label boundaries, with a regression
  test for the `x.com`-blocks-`equinix.com` bug `search.py` already records.

- **A sources page, and the article behind any citation** (`app.js`, `app.css`,
  `server.py`, `export.py`).

  1,928 article URLs across 683 publishers were in the database with no screen that
  listed them — the only way to see a source was to open one project's drawer and
  scroll. `fig. 06 — sources` lists every publisher ordered by what it decided,
  every article under it, and opens one in a large modal.

  Built almost entirely from data already being computed: the per-publisher record
  rides on `/api/landing`, which has shipped a `sources` block since `tracker
  sources` existed and **nothing ever rendered it**; the citations come from
  `projects[].sources[]`. The modal is the Meridian `Dialog`, vendored with the
  bundle and unused until now — Escape handling and body-scroll locking already in
  it. No new API route.

  `sources[].published_at` is now exposed (schema tag `tracker/6`). It was on the
  row and reachable only inside `claims_by_field`, so a page listing citations
  could show the crawl date and nothing else — the exact confusion `backfill dates`
  exists to remove.

- **`tracker enrich` settles what it just put into dispute** (`tracker/ingest/enrich.py`,
  `tracker/cli.py`, `.env.example`). Harvesting sources is what *creates*
  contested fields, and until now a run ended by handing that disagreement to a
  sort — quote-backed first, then source weight, then date — which cannot tell a
  superseded figure from a rival one. A new last stage sends every still-contested
  field (not only what the run itself added) through `conflicts.disputes`/`solve`,
  the same machinery `tracker logic conflicts` exposes standalone, and applies a
  resolution the same way. `--skip-settle` turns it off; `--dry-run` covers it like
  everything else; a missing reasoning-model API key degrades to a skipped stage
  rather than losing the articles the run already paid to read. Settlements and
  refusals both print — a refusal is the answer on a field two publishers
  genuinely disagree about, not silence.

  `deepseek_reasoning_model` defaults to `deepseek-v4-pro` (was
  `deepseek-v4-flash`) as part of this change: `infer` and this new settle step
  are both one call per project or per contested field, hundreds rather than the
  thousands extraction pays for, so the heavier model is affordable exactly where
  these two calls happen.

- **`tracker backfill derive` — the free repair pass** (`tracker/derive.py`).

  Every value on a project is a function of its citations, and the function is
  only *applied* when something writes to the row. So six months of fixes to the
  merge policy, the evidence gate and the block rollup never reached a stored
  project: `enrich`, the command actually reached for, only ever *adds* a source.
  `tracker init` recomputes confidence, accelerators and blocks and stops there.

  No LLM, no network, no migration — it re-reads `source.claims`, already on disk,
  and rewrites what they imply. On the live database it moves **322 values across
  213 of 300 projects**: 205 note blocks, **81 blockers**, 16 phases, 9 capacities,
  5 cities and 5 accelerator counts.

  The 81 blockers are the finding. `blocker` is derived from the risk rows and
  nothing re-derived it after a risk was resolved, so projects carried an obstacle
  that had been cleared — and several rows whose obstacles are *all* resolved were
  still showing one. Those go to empty, which the old free-text column could never
  do and the derived one had never actually been asked to. 76 of 300 rows now name
  a blocker.

  It also found a real ordering bug on its first run — see *Fixed* below. That is
  the command working: a repair pass whose second run is not a no-op is telling you
  the derivation is wrong, and it told us within a minute of existing.

  Running it twice changes nothing, and that is the test. `--dry-run` is a
  transaction that is never committed rather than a second code path, so the
  preview cannot be a preview of something else.

- **`tracker logic conflicts` — one model, every source, one contested field**
  (`tracker/conflicts.py`, `prompts/resolve-v1.txt`, `resolve-check-v1.txt`).

  Every other value here was extracted from one article *in isolation*, and the
  disagreements between articles are then settled by a sort. That cannot tell a
  superseded figure from a rival one: Hyperion held Meta's 2024 $10B over its 2026
  $50B because both come from weight-3 sources, both are quote-backed, and crawl
  order decided it.

  This is the one path where a model compares two contradicting sentences. It sees
  every quote-backed claim about one field at once — value, verbatim quote,
  publisher, and *when they published*. 492 fields on the live database qualify.

  Four rules it is built around, three of them departures from the obvious design.
  **It cannot type a value**: the options are figures publishers actually printed,
  already stored with their quotes, so a fabricated sentence has nowhere to enter.
  **Refusing is a first-class answer** — the flowchart this came from has no box
  for it, and two credible publishers with nothing to separate them is not a coin
  toss. **Two calls per field, hard**: one to decide, one adversarial call to knock
  it down, because a "go round again" arrow with no limit is unbounded spend. And
  **`--apply` never assigns the field** — it marks the losing claims `superseded`
  on their own citations and re-derives, so the row still equals what its citations
  imply and the 2024 article still says what it said.

  Identity fields are excluded outright: "Hyperion" against "Richland Parish Data
  Center" is two names for one campus, `FILL_ONLY` says churn there is worse than
  staleness, and ruling against a claim would not even move the value. That is 174
  of 666 candidates removed before a call is made.

- **`upsert.blocker_rationale` — why *this* obstacle out of twenty-seven.**

  `blocker` is one sentence chosen from every open risk a project carries, and the
  console showed the winner without ever saying the others were considered. It
  shares `choose_blocker` with the write path, so the explanation cannot name a
  different risk than the column holds — and when several ranked equally and the
  tie fell to the lowest row id, it says the choice was **arbitrary**, which is the
  case a confident-sounding sentence would hide. Shown in the drawer under
  `blocker` and printed by `tracker show`.

- **`upsert_record(..., existing_only=True)`, and `ingest crawl --existing-only`.**

  The guard a re-read needs, and the exact opposite of `force_new`. Re-reading
  Hyperion's own coverage also yields "Project Everest" — a real name in those
  articles and not a campus this database decided to track. When nothing matches
  and no merge alias routes the record, nothing at all is written, and the refusal
  is counted and logged so a genuinely new campus can be added deliberately.

- **`scripts/measure_reextraction.py`** — whether re-reading everything with
  today's instructions is worth ~2,000 calls, answered by re-reading 40 cached
  articles first. It reports values gained, lost and changed, and separately
  whether more values *lost* their quote than gained one — which is the outcome a
  bare "changes" count would dress up as progress.

- **Two consoles: `/` to read, `/dev` to work.** The eight tabs put the machinery
  on the same footing as the data — three of the eight top-level choices were
  about running the tool rather than about what it found. `/` now carries
  Overview, Projects, Map and Capex and nothing on it changes anything; `/dev`
  carries Pipeline, Commands and Help.

  One bundle serves both. The server sets `window.DC_MODE` on the shell and the
  front end picks its view set — splitting the file would reintroduce the serial
  round-trip per import that `assets.bundle_css` exists to remove, on the page we
  most want fast. The mode is a *display* choice: what `/dev` can do is still
  governed by `allow_write`, so `serve --no-run` renders it inert, and a test
  asserts that asking for `/dev` grants nothing.

- **`GET /api`** — a hand-written index of every route: what it answers, what it
  reads, whether it writes, what it costs. The console is driven from a terminal
  about as often as from a browser and "what can I ask this server?" had no answer
  short of reading `_route_get`. Hand-written for the reason `catalog.GROUPS` is,
  and a test compares it against the routes the handler actually dispatches — it
  caught six undocumented ones the first time it ran.

- **An Overview landing page for the console, and seven views instead of eight**
  (`webui/static/app.js`, `app.css`, `server.py`, `clean.attention`).

  The console landed on the projects table: caption, six-field filter card,
  coverage strip and eighteen columns at equal weight, before a number. Overview
  leads with what the dataset is *for* — 73.9% of 1,454 stored values carry a
  verbatim quote, 3 are presented as established with nothing behind them — then
  the tier mix as one bar, then what is holding rows back with the command that
  answers each. Portfolio second, pipeline reduced to a line.

  Split across two requests on purpose: the portfolio band paints from the dataset
  already in hand while the trust band arrives behind a skeleton from
  `/api/landing`, whose census and tier sweep cost ~2.5s. `/api/dataset` is
  refetched after every run, so putting the scan there would have slowed the whole
  console to answer one view's question.

  Queue, Coverage and Runs became sections of `Pipeline`; `goto` keeps their old
  keys working for the run-finished redirect. `Eyebrow` prose and the projects
  filter card now fold by default at every width.

  `clean.CONDITION_LABELS` and `clean.attention` are new, beside `REMEDIES` and by
  its logic: a scorecard naming a failure an operator cannot act on is a
  complaint, and `vintage_current` names it in this module's vocabulary rather
  than the reader's.

  Two defects found by looking rather than by reasoning. `_overview` silently
  shadowed the existing AI-overview POST handler — Python keeps the last
  definition, so every GET reached a handler expecting a body; the route is
  `/api/landing` now and a test asserts the two cannot collide again. And the
  first trust ramp ran the full lightness range, putting UNSOURCED — the worst
  tier, the one you most need to see — at 1.48:1 against the surface, where it
  read as a gap in the bar rather than a segment. Both ends are compressed now;
  the minimum is 1.81 light, 2.12 dark.

- **Validated chart colour, and a finding about the set we ship.** Meridian's
  `--chart-1..5` fails the palette validator in both modes: light has an adjacent
  pair at ΔE 2.7 under deuteranopia and **7.8 with normal colour vision** — below
  the 15 floor, so full-colour readers cannot separate it either, and secondary
  encoding does not excuse that one — plus two of five under the chroma floor.
  Dark is worse: all five outside the L 0.48–0.67 band. It must not carry adjacent
  categorical series.

  The console's own rule — *colour means trust, never category* — points at the
  answer: the clean tiers are **ordered**, so they take one hue in five steps
  (`--dc-trust-1..5`), and phase and customer are magnitude with a single accent.
  Dark is re-stepped against the dark surface rather than flipped, and the dark
  band is *darker* than light's, which is the opposite of the intuitive answer.

  If a categorical set is ever genuinely needed, these pass all six checks —
  light on `#faf6ef`: `#a86112 #1f5fd8 #b02246 #6d3fc4 #4f6b12`; dark on
  `#1b1410`: `#c47a1e #4a7fe8 #d24a63 #8f6ae0 #7a9426`. Tritan lands at 6.0–6.4,
  inside the floor band, so direct labels and a 2px gap are mandatory with them.

- **`tracker sources`** (`tracker/sources.py`, `tests/test_sources.py`). Which
  publishers actually decide a stored value, derived rather than asserted. The
  meeting asked for a hand-ranked 1–10 weight per host; that is `source_type`'s
  mistake at higher resolution — ten unverifiable numbers per publisher instead of
  three per category — so this counts what each host's claims *did* instead.
  `decided` is a value it won; **`contested` is the subset where a rival asserted
  something different, and is the only column that is evidence of anything.**

  Three things it learned the hard way. Ranking by decided-per-citation put eight
  `.gov` pages cited once apiece above every trade outlet, because an unopposed win
  on a single-source project is free — per-citation orderings now need five
  citations. Identity fields are excluded: `name`/`company`/`city`/`state` are
  `FILL_ONLY`, so a win there records crawl order, and counting them made `inert`
  come out as 0 across all 2,758 rows. And Census geography is not a publisher —
  ranking it produced `www2.census.gov: 184 cited, 184 inert, 0 decided`.

  Attribution asks `upsert.resolve_field`, not `claims[0]`: `mw_built` takes the
  MAX, `first_announced` the MIN and `phase` the furthest rung, so on four of the
  twelve fields the strongest source routinely loses. `scripts/measure_stages123.py`
  now calls the same function, which is what makes the two agree structurally
  instead of coincidentally — its own first version had the `claims[0]` bug and
  over-counted Hyperion at 8 decisive citations where the correct answer is 7.

  The finding: **Data Center Frontier and DataCenterDynamics are weight 2 and
  out-decide almost every weight-3 host.** Nothing here changes a weight.

- **Publication dates read from the page** (`fetch.published_date`,
  `fetch.date_from_url`, `fetch.parse_timestamp`). `published_at` was set for only
  **326 of 2,758 citations (11.8%)** because a feed was the only thing that ever
  supplied one, which left `upsert`'s recency tiebreak falling back to `fetched_at`
  — crawl order — on the rest. Measured properly, **506 stored values** have a
  same-weight rival that disagrees, not the six the old harness could see.

  The reference case is why this is fixed at the source rather than by refining
  authority: Hyperion's $10B and $50B are **the same publisher**
  (`opportunitylouisiana.gov`), both quote-backed, both weight 3, so no
  source-type subdivision can separate them. $50B published 2026-07-13, $10B
  published 2024-12-04, and $10B won on eighteen hours of crawl order.

  Read on the raw HTML **before** `html_to_text` discards it — the ordering is the
  point, since the article cache stores converted text and none of its 585 files
  contains `datePublished`, `article:published_time`, `<time` or a JSON-LD block.
  A ladder: JSON-LD, then `article:published_time`/`og:published_time` in either
  attribute order, then `<time datetime>`, then the URL path. 7 of 10 sampled live
  pages answer, both sides of the reference case resolve, and the free offline URL
  rung alone dates 175 more citations (11.8% → 18.2%; #10 from 6 to 15).

  **Returns `None` rather than guessing**, and refuses a date before 2000 or more
  than two days ahead — a copyright year and a scheduled-content placeholder being
  what that selector actually catches. `record_url` fills and never overwrites,
  which is load-bearing rather than tidy: a cached body reports no date by
  construction, so without the guard a re-extraction pass would erase every date
  the original fetch found. `discover._parse_date` now delegates to
  `fetch.parse_timestamp`, so a feed date and a page date cannot land in the same
  column under two conventions.

- **`tracker backfill dates`** (`tracker/dates.py`, `tests/test_dates.py`). The
  fetch-time capture above fixes every article read from now on and none of the
  2,432 already stored, because those were fetched by a version that discarded the
  metadata before caching. Two rungs, cheapest first: the URL path (free, offline,
  422 rows on the live database) then one GET each, no LLM.

  **It only considers URLs where a date changes something.** Two things read the
  column — `upsert._published_at`, for a URL backing a citation, and
  `crawl.published_dates`, for one still queued. Of 5,552 undated rows only 1,778
  are either; the remaining 3,774 are `no_project`, `fetch_error` and orphans, so
  the default scope cuts the crawl by 68%. `--all` widens it anyway.

  Report-only until `--apply`, and it does **not** go through `crawl.run`: that
  path consults `_split_cached` first, so a backfill routed through it would read
  the local text file, find no metadata, and conclude the publisher states no date.
  `--limit` bounds the fetching rather than the run — capping the free pass the way
  `backfill blocks` caps LLM calls throttled it to 25 of 5,552 rows and reported 5
  dated where the true answer is 422.

- **`tracker feeds`** (`tracker/ingest/probe.py`, `tests/test_probe.py`). Finds
  feeds for publishers the record already says are worth reading. Candidates come
  from `tracker sources` — hosts that decide values and are not in `feeds.toml` —
  rather than from a model, because the answer is in the database.

  Three rungs: `robots.txt` `Sitemap:` lines, well-known paths, then the homepage's
  `<link rel="alternate">`. A `<sitemapindex>` is followed one level, which is what
  makes it work at all: `datacenterfrontier.com/sitemap.xml` is an index, parses to
  zero entries, and reads as "not a feed" — following it rediscovers
  `sitemap/Article.xml`, the entry `feeds.toml` already carries for that reason.

  **Every hit is parsed and run through the real filter**, so the report says how
  many entries would have been *queued*, not that a URL responded. That is what
  keeps it honest: `sec.gov` decides 179 values and its sitemap queues 0%, because
  EDGAR is reached by `ingest edgar` and not by polling. Proposes TOML, never
  writes.

- **`tracker feeds` now proposes retirements too**, so one command does both
  halves of the rolling loop: widen where the record says a publisher is worth
  reading, converge where it says one is not. `--no-probe` skips the network half.

  **The obvious metric is wrong and the codebase already contains the
  counter-example.** "Found the most, used the least" makes three unlike things
  identical: `applied-digital-newsroom` (17 calls, 17 misses, nothing stored),
  `datacenterdynamics` (39 queued, 12 fetch failures, nothing read) and
  `utilitydive-archive` (73 queued, never read once). Only the first is a
  candidate — the second is behind Cloudflare and kept deliberately, with ten
  lines in `seed/feeds.toml` explaining that its headlines still say which
  projects exist, and a queued-versus-cited ratio puts it top of the kill list.
  So the split is on what happened *after* the fetch: `read == 0` is never a
  verdict, and `waste` already divides by `read` rather than by volume.

  A feed is proposed only after ten calls with no citation ever; anything that
  cites at all is reported as low-yield and never proposed. The reason quotes the
  queued count, not the calls already spent — those are sunk, and what retirement
  buys is not making the next ones. It prints the `queue --drop --feed` line and
  **does not edit `feeds.toml`**, which is mostly hand-written justification
  including the comment that prevents exactly this mistake.

  Every run prints the bound: **2,148 of 2,381 wasted calls came from URLs no feed
  found**, so feed retirement addresses about a tenth of the 49%. Without that
  line the report reads as though pruning feeds fixes it.

- **`tracker queue stats`** (`tracker/funnel.py`, `tests/test_funnel.py`) and
  **`/api/discover`**. Stage 1's funnel per feed, derived from `ingest_url` so
  there is no counter to drift. The headline: **2,381 of 4,854 URLs that reached an
  LLM call produced no project — 49%.** Per feed it is actionable rather than
  depressing — `applied-digital-newsroom` is 17 calls and 17 misses, which is the
  banner-card problem `MIN_PROSE_CHARS` documents, and `cologix-newsroom` is 83%.

- **A per-run ledger** (`tracker/runlog.py`, `tests/test_runlog.py`) at
  `data/runs/ingest.jsonl`, following the `clean.jsonl` precedent. `IngestReport`
  gained `llm_calls`/`prompt_tokens`/`completion_tokens`; `ExtractionOutcome` had
  carried the token counts per URL since it was written and nothing ever summed
  them, so "what did that run cost" had no answer short of the provider's
  dashboard. Best-effort by design — a ledger that can fail a paid crawl is worse
  than no ledger.

  **The silent-timeout audit came back negative**, which is worth recording. The
  2026-08-12 review warned about a default timeout swallowing a run unreported; of
  1,081 fetch failures, 625 are HTTP 403 and 198 are 429 — deliberate blocks, which
  is what the `curl_cffi` rung already exists for — plus ~23 TLS failures and a
  handful of 5xx. `tracker queue stats` prints the breakdown, because a timeout, a
  403 and a 404 have three different remedies that one `fetch_error` count cannot
  tell apart.

- **`scripts/measure_stages123.py`** — sizes the stage 1–3 populations
  `measure_extraction.py` cannot see: the 506 crawl-order decisions, 21 generation
  blocks carrying 15,091 MW, 155 block-key forks, the 58% of the event table that
  is one milestone retold, and per-project citation yield. Reads only, spends
  nothing, `--root`/`--db` to point at an install. Findings written up in
  `docs/review-stages-1-3.md`.

- **`tracker clean`** (`tracker/clean.py`, `tests/test_clean.py`). Four tiers —
  SOURCED, SOUND, COMPLETE, SETTLED — composed from the detectors that already
  exist, reimplementing none. T1 is the bar worth chasing: the numbers this tool
  publishes are sums, so an incomplete row makes a total smaller while a row with
  an implausible figure makes it wrong. `--project N` prints the exact command
  that fixes each failure; `--plan` orders the worklist closest-first;
  `--snapshot`/`--since` keep a time series in `data/runs/clean.jsonl`, because
  the one thing a column cannot be is a time series. About seven seconds over the
  whole database, which is why nothing is cached and no ledger table exists.

  Two definitional choices carry it. `NOT_APPLICABLE` counts as complete — a
  12-of-12 bar failed 97% of rows — and 待确认 counts as *backed*, since the gate
  declaring it could not confirm a value is the gate working. A calibration test
  says that if a fully-answered row cannot reach T3, the definition is wrong
  rather than the row.

- **`logic.free_answer`**, mirroring `audit.free_answer`. Three codes qualify —
  obstacles on a finished track, milestones dated in the future, and a county name
  in `city` — because each is a *read of stored data* rather than a judgement
  about which source to trust. On the live database it answered **285 findings
  with no model and no decision**. `logic resolve` also gained the settled-code
  skip `audit resolve` has always had, so it stops re-offering every finding
  every run, and `--again` to see them anyway.

- **`clean-free` and `clean-paid` console workflows**, split because
  `needs_confirmation` is per-workflow and the free routine must not demand a
  money confirmation. Each step's `because` records why the order is what it is —
  duplicates before enrichment, blocks before the rules that gate on them,
  re-extraction only after every prompt and code fix has landed.

- **Every prompt now knows what a data center is** (`tracker/prompts/_industry.txt`,
  prepended to all eleven system messages). Reading Hyperion — 59 sources, the
  most heavily cited row we have — found `mw_planned` at 15,962 MW, `phase` at
  `operational` on a site that has never been powered, and `investment_usd` at
  $10B against 5 GW. The prompts were not missing rules: `extract-v1` already said
  `mw_planned` "is NOT the capacity of a power plant, solar farm or substation
  built to serve it". Nothing told the model how big a campus can be or what a
  gigawatt costs, so no rule had anything to bite on.

  Eight sections of durable background: the campus/building/hall hierarchy; IT
  load versus generating capacity, with the vocabulary that marks which is which;
  the five other things a dollar figure in these articles is usually about; a
  plausibility envelope in orders of magnitude; operator versus utility versus EPC
  versus financier; the lifecycle phrases misread as "running"; how a project is
  restated upward over years; and what actually obstructs one.

  **Background for judgement, never a source of values** — stated in the block and
  again in extraction's first rule, because a model answering *from* it would fill
  capacity with industry averages and clear the evidence gate while doing so.
  Prepended rather than appended so per-prompt rules come last and win.

  Its bytes are folded into every prompt's SHA-1. `extract-v1@4ea77aad` has to
  identify the whole system message, and a shared file that could change
  underneath the hash would reintroduce exactly the failure the stamp exists to
  prevent. `available()` hides the partial; a missing one degrades to the old
  behaviour with a warning rather than taking down every command that loads a
  prompt. New `tests/test_prompts.py` covers all of it.

  Alongside it, the rule each defect actually needed: three things that are never
  capacity blocks (generation and grid assets, the campus itself, a milestone) and
  that phase figures are cumulative rather than additive; a definition of
  `mw_built` that distinguishes energized-and-in-service from built, powered,
  contracted or leased, and null from 0; `operational` requiring the site to be
  running; scheduled and expected future events not being milestones; a bar for
  what counts as an obstacle rather than a topic; and, in the evidence auditor and
  the contradiction checker, the three patterns behind most real failures —
  a lifecycle word meaning something earlier, generation quoted as the site's
  capacity, and a figure the source itself presents as superseded.

### Added

- **`CLAUDE.md`: the operating rules for a two-machine setup.** Which machine you
  are on now decides what you may do, and none of that is inferable from the
  code: code goes out through GitHub and never by hand, data is made on the
  production host and ingest here writes nothing that survives, the database moves only through
  `sync_db.py`, and the five paths outside the project are listed with what
  dictates each. `deploy/README.md` stays the runbook; this is the rules.

- **`/api/health` reports the commit it is serving** (`webui/server.py`).

  A question this pipeline created: code reaches the host by a poller rather than
  by a person, so "is my fix live yet?" has no answer at the keyboard, and a
  restart is not proof the restart picked up the commit you meant. Read from
  `.git` directly rather than by running `git` — it answers a health check, and a
  subprocess per request is a cost with no return.

- **The production host is the writer** (`scripts/sync_db.py`, replacing `ship_db.py`).

  It runs ingest and enrich now, not just the console — always-on is what a job
  measured in hours wants, and it serves the console from the same file it
  writes. SQLite takes one writer and any number of readers, so the console
  stays up through a crawl.

  That inverts the data flow. `ship_db.py` pushed dev to prod because prod held
  no keys and never wrote; once that host started ingesting, pushing meant
  overwriting the only copy of work that existed. `sync_db.py` pulls by default
  and refuses either direction when the destination holds rows the source does
  not — there is no merge here, a whole file replaces a whole file.

  Most of the CLI is unaffected and runs anywhere: `gaps`, `sources`, `overview`,
  `export` and `capex` only read.

- **Production deploys to an always-on host** (`deploy/` **new**, `scripts/ship_db.py`
  **new**).

  Code travels through GitHub; data goes straight over SSH. The development
  machine stays the only writer, so production runs `serve --no-run` and needs no
  API keys at all — the read-only decision is what makes that true.

  The host polls `origin/main` every two minutes rather than receiving a webhook:
  it is behind NAT, and a poller needs no inbound surface. A commit that does not
  import is refused and the checkout rolled back, so a bad push leaves the console
  serving the previous code instead of crash-looping under launchd.

  Published through a **named** Cloudflare tunnel at a stable hostname.
  Named tunnels are free — the same product as a `trycloudflare.com` URL, with a
  hostname that survives a restart, which the quick-tunnel URL does not. The three
  commands that create it stay with the operator: a browser sign-in, a credential
  written to a home directory, a record written to a DNS zone.

  **`ship_db.py` never copies the database file.** It runs `VACUUM INTO`. A
  WAL-mode database copied on its own opens cleanly and is silently out of date —
  measured here at 16.3 MB of main file against a 7.9 MB WAL — and that exact
  mistake has already produced wrong figures in this project once. The snapshot is
  verified before it is sent and renamed into place after, so a reader sees one
  database or the other, never half of one.

  The first version of that verification checked nothing: it counted tables named
  `projects`/`sources`, the real ones are singular, so the comparison ran over an
  empty dict and reported "verified". It now refuses outright when it recognises
  no table.

  The mini pulls with a read-only deploy key, and the running copy of the poller
  sits outside the repository — a deployer that deploys itself can be bricked by
  one bad commit, since the broken version is what runs next.

### Changed

- **Every view has its own URL, and the console loads in a quarter of the time**
  (`server.py`, `app.js`, `export.py`, `gaps.py`, `dataset.py`).

  `/overview`, `/projects`, `/sources`, `/map`, `/capex` (and `/dev/...`) are real
  paths now: linkable, refreshable, and the back button works. The server stamps
  which view the URL asked for so a deep link opens on it rather than painting the
  default and swapping; navigation is `pushState`, because the bundle and the data
  are already in memory and a real navigation would be slower than the tab switch
  it replaced. An unknown path 404s instead of silently serving Overview.

  **Routing was asked for to reduce loading time, and on its own it does nothing
  for that** — same bundle, same payload. Measuring found the actual costs:

  | | before | after |
  |---|---|---|
  | `/api/dataset` | 19.1 MB | **9.9 MB** |
  | `dataset.build` | 4.03s | **1.06s** |
  | over the wire, gzipped | — | 1.5 MB |

  Two independent findings:

  * **`claims_by_field` was 48% of the payload** — 9.2 MB shipped on every load
    for a table that renders one project at a time inside a drawer many visits
    never open. It moves to `GET /api/claims?project=<id>`, fetched when a drawer
    opens and kept for the session. `prov` and `sources` stay: the projects table
    and the sources page read them.
  * **`gaps.provenance` recomputed the whole claim map once per field.** 4,191
    calls across 300 projects, each re-parsing every source's JSON to answer about
    one field — a project with 61 sources and 12 fields parsed 732 blobs instead
    of 61. It now takes the map as an argument and `_provenance_json` computes it
    once. Pure memoisation, verified byte-identical against the old path on 40
    projects, and worth **2.3 of the 4.0 seconds**.

- **The sources modal renders a reader view of the article** (`webui/article.py`
  **new**, `server.py`, `app.js`, `pyproject.toml`).

  The modal framed the publisher's page. Measured across the fifteen most-cited
  publishers, **ten refuse to be framed** — `X-Frame-Options: SAMEORIGIN`/`DENY`
  or a `frame-ancestors` directive — and those ten carry **388 of their 689
  citations**. `datacenterdynamics.com`, the most-cited publisher in the database
  at 150 citations, is one of them. No header of ours overrides a publisher's, so
  the frame could never have been the default.

  Serving the pipeline's stored text instead was worse in a different way: the
  ingest path strips every tag before the model sees it, deliberately, so the
  evidence gate matches quotes against exactly what the extractor read. Correct
  for the gate, unreadable as a page.

  So the modal now does what every read-later tool does with this problem — the
  arc90/Mozilla readability algorithm over the publisher's own HTML, rendered
  under our stylesheet. Measured on eight publishers including all the
  frame-refusing ones:

  | | |
  |---|---|
  | first open | 430–1,400 ms |
  | reopen (cached) | ~10 ms |
  | paragraphs recovered | 12–26 (1,286 on a 10-Q) |
  | navigation, promo images, footers | dropped |

  **The stored quotes are marked in the article**, which is what the reader is
  actually there for: not "here is the page" but "here is the sentence this
  number rests on". Marking survives an inline tag splitting the sentence, and
  forgives only whitespace and case — a quote absent from the page is left
  unmarked rather than fitted to the nearest similar sentence, because a
  highlight asserts "this is the evidence" and the page may have changed.

  **Chrome is thrown away in two passes bracketing readability.** It ranks by
  text density, which finds the article and is indifferent to what shares a
  container with it. So containers *named* as furniture are removed before
  scoring — ad slots, share rails, nav, related lists, comment threads, cookie
  bars, FAQ accordions — and what survives is trimmed at its seams afterwards: a
  "Related:" line embedded in the prose, a press release's contact block, the
  "Sign up at…" a publisher ends every post with, a legal disclaimer. A stop
  heading (`Frequently Asked Questions`, `Related Stories`, `Comments`) ends the
  article, along with everything after it.

  **The kill criterion was fixed before the pass was written: it must not cost a
  single marked quote.** Over fifteen publishers it cuts 101 lines and keeps all
  25 — `prnewswire.com` 44 → 22, `stackinfra.com` 58 → 32, `yahoo.com` 48 → 38.
  It caught two failures that testing by eye would not have:

  * **A `<body class="… no-sidebar">` matched the `sidebar` rule** and the whole
    document was deleted — three publishers returned empty while the pass
    reported success. Structural elements are now exempt from name matching, and
    so is any container holding more than 40% of the page's prose, since chrome
    is never most of what a page says.
  * **Cutting a tail removed its own ancestors.** Walking up and deleting from
    each parent *inclusive* discarded the parent still holding everything kept so
    far. The ancestors are walked now, never removed.

  **Mojibake the publisher baked in is repaired.** `datacenterknowledge.com`
  serves "Cote dâ€™Ivoire" — and our decode is not the one at fault: the
  response says UTF-8, the bytes *are* valid UTF-8, and they encode those three
  characters literally. 36 instances on one page. The repair runs per damaged
  sequence rather than per document, because a single character outside
  Windows-1252 anywhere on the page makes a whole-document round trip raise and
  silently do nothing; and each run is kept only if it round-trips, so real
  accents, genuine curly quotes and CJK are provably untouched.

  Charset detection was wrong in both directions before this and is now decided
  by the bytes: **valid UTF-8 beats any declaration**, because a page that
  declares Latin-1 and serves UTF-8 decodes without error as Latin-1 — every byte
  is a valid character — so believing the page produces mojibake with no
  exception to fall through.

  Images appear when the article has them and not otherwise. Readability drops
  sidebar promos, which is it working: one `datacenterdynamics.com` page carries
  fourteen images, all furniture, and its `og:image` is an advertiser's logo — so
  no lead-image fallback, which would have shown a worse lie than nothing.

  **Three independent guards, because this renders somebody else's markup.** The
  HTML is sanitized to an attribute allowlist, so `on*` handlers and constructs
  nobody anticipated go together; the frame carries `sandbox` with no `allow-`
  tokens, giving the document an opaque origin and no script at all; and the
  response carries its own `default-src 'none'`. The endpoint also refuses any
  URL the database does not already cite — verified over HTTP, an uncited URL and
  `169.254.169.254` both 404 and `file:///` 400s before anything is opened.

  Two things that only showed up in a browser:

  * **`frame-src https:` silently forbade our own frame.** Naming `frame-src` at
    all replaces the fallback chain to `default-src 'self'`, so the same-origin
    reader was blocked with the only evidence in a console message. Now
    `frame-src 'self' https:`, asserted in the CSP test.
  * **A second CSP header would have blocked every image.** Browsers intersect
    multiple policies rather than merging them, so the reader's `img-src https:`
    against the console's `img-src 'self'` would have permitted nothing. `_send`
    takes a `csp` that replaces rather than appends.

- **The console's CSP allows framing, and nothing else moved** (`server.py`). The
  sources page opens a cited article in a modal, and `frame-src` falls back through
  `child-src` to `default-src 'self'` — so without this the browser refuses the
  frame outright. `frame-src https:` is the single directive added; scripts,
  styles, fonts, images and `connect-src` are all still same-origin, and a test
  pins that so the relaxation cannot creep.

  It buys less than it looks like, and the page says so rather than pretending
  otherwise: a publisher sending `X-Frame-Options` or its own `frame-ancestors`
  still refuses, and no header of ours overrides theirs. The browser gives no
  reliable signal for it either — `onload` fires for a refusal too — so the modal
  keeps the citation's quotes, excerpt and the projects resting on it permanently
  beside the frame. If the frame comes up blank, that panel is the answer.

### Fixed

- **Confidence was scored against the blocker a row arrived with, not the one it
  left with** (`tracker/upsert.py`). `blocker` is one of the twelve tracked
  fields, so it counts toward the `populated` figure scoring reads — and it was
  derived *after* the score in both `upsert_record` and `recompute_from_sources`.

  Invisible while nothing re-derived the whole table, and `backfill derive` found
  it on its first live run: a second pass moved #79 from confidence 2 to 1, having
  cleared its resolved blocker on the first. The derivation was not a pure function
  of what is stored, which is the one thing this path cannot be. Confidence is now
  computed last in both functions, with a test that clears a risk and asserts the
  second pass moves nothing.

- **A utility's gas plant was filed as a tranche of the campus it serves**
  (`webui/dataset.py`, `blockcheck.py`, `cli._print_blocks`, `app.js`).

  `blocks.is_generation` has kept generation out of every *sum* since it was
  written, so the figures were right — and the tranche list, the section table and
  the console's "delivering" headline all still counted Entergy's running gas units
  as Hyperion's own capacity. One name, two numbers, on the same screen.

  Split now, never dropped: Entergy building 2,262 MW *for this campus* is one of
  the most important facts about it, so it moves under power rather than out of the
  page. `blockcheck.scan` skips generation before grouping, which stops it
  proposing a merge of two combined-cycle units. And the reconciliation's
  `generation` line — which had no label in the browser and rendered as "Counted
  twice over" — now says what it is, in a colour that does not imply a defect.

  Measured on #10: **3 rows and 5,962 MW** move out of its 18 tranches, and the
  section table the drawer draws goes from 15 rows to 12. The plan called this six
  rows on the strength of the megawatt figure; the other three carry no capacity
  and name no generation word — `Waterford 5` and `Richland Parish Units 1-4` are
  almost certainly the utility's too, and recognising them would need a rule about
  plant *names*, which is a site list wearing a predicate's clothes. They stay
  where they are, and that is written down rather than quietly rounded off.

- **Publication dates filled, and the tiebreak measured and left off**
  (`tracker/config.py`). `tracker backfill dates` was built last change and never
  run. It has now run: the free URL-path rung dated 159 URLs, and the publisher
  rung asked 1,772 pages and got a date out of 1,083 of them. **Citation coverage
  went from 11.8% to 67.6%.**

  **And the measurement said not to flip the tiebreak**, which is the opposite of
  what was expected. 65 values are now visibly settled by crawl order; flipping
  fixes all 65 and gets many of them wrong — of the 40 numeric ones it raises 18
  figures and lowers 22. It fixes the reference case (#10 finally takes Meta's 2026
  $50B over its 2024 $10B) and it also restores #78's customer from "Meta" to the
  older "Facebook", and replaces #389's $86.5M site figure with a $40B programme
  total.

  The failure a date cannot see is a later article about a different *scope*: one
  building of a campus, one phase of a programme, is newer without being a
  restatement of the whole. So the dates stay, the flag stays off, and the thing
  that reads them is `logic conflicts`, which reads the sentences instead of
  ranking them.

- **A publication date could be discovered and never reach the merge that reads
  it** (`tracker/dates.py`). `backfill dates` filled `ingest_url.published_at`, and
  `claims_by_field` breaks its tie on `source.published_at`. `upsert_record`
  bridges the two, but only for a URL it is ingesting — so a date learned *after* a
  citation was written never arrived. 1,600 page requests spent on a column nothing
  consults would have been the most expensive kind of no-op. The date is now copied
  onto the citations that quote the URL, fill-only, in the same run.

- **A repaired figure could be reverted and the check that found it would stay
  quiet** (`tracker/audit.py`). `settled_codes` answered by finding *code*, but
  every action in `ACTIONS` writes a project scalar or a block row — and both are
  caches that `recompute_from_sources` and `recompute_blocks` re-derive from the
  claim set. So an answered question could come undone while remaining marked as
  answered.

  Observed on Hyperion (#10), the most heavily cited row we have: a model cleared
  `mw_planned` 13,620 as uncited on 2026-08-09, `blocks.reconcile` raised it back to
  14,462 from the tranche sum, and `campus_exceeds_worlds_largest` — which fires on
  that value — was skipped from then on. The worst row in the database had switched
  off the check that would have said so, using its own repair.

  A code is now settled only while the edit that settled it survives: the recorded
  value is parsed back out of the note and compared to the row. A **dismissal** is
  different and still settles forever — it records a judgement that the figure is
  right, not an edit that can be reverted. Conservative on anything it cannot
  parse, since re-opening every unparseable note would bury the real reverts.

  Also widened the decision regex from `[a-z_]+` to `[a-z0-9_-]+`. No code contains
  a digit today, which is exactly why this was free now and would have been
  undetectable later: the failure is silent and only in the skip path.

- **`enrich` threw away every article it read** (`tracker/cli.py`). It accepted
  `cache_dir`, forwarded it to `crawl.run`, and was the one caller of ten that never
  passed it. A 36-hour `--all` run read ~3,000 articles and cached none of them; the
  newest file in the cache predated the run by two days. Three later steps read that
  cache rather than the network — `ingest crawl --stale-prompt`, `backfill blocks`,
  and `riskcheck.article_for`, which settles nothing without it — so re-extraction
  and all 443 pending risk confirmations would have had to pay for the network again.

- **`[tracker] conflict …` claimed credibility settled fields that credibility had
  not** (`tracker/upsert.py`, `tracker/logic.py`). The note read "kept
  higher-weighted value" unconditionally, which is false whenever two claims carry
  the same weight — the common case, since `government_doc` and `company_filing` are
  both 3. Hyperion's notes asserted credibility chose $10B over $50B when both
  sources were weight 3 and the tiebreak was crawl order. `Collision.why`'s phrasing
  is now a shared `logic.why_decided`, with `logic.decision()` as the public pair, so
  the row's own notes and the collision report say the same true thing.

- **A merge left the folded rows' decisions behind** (`tracker/merge.py`). Sources,
  milestones, obstacles and the identity all move; the record of what a person or a
  model *decided* did not. Since `audit.settled_codes` reads that prose, folding a
  row silently re-opened every question it had answered — and Hyperion (#10) holds
  two model decisions among its 124 note lines. Operator prose is now carried to the
  survivor and marked `[carried from a merged row]`; generated `[tracker]` and
  `[source:…]` lines are not, because they assert something about the wrong row's
  citations.

### Added

- **`ingest crawl --cached-only`** (`tracker/ingest/crawl.py`, `tracker/cli.py`).
  Reads what is on disk and refuses to fetch the rest, counting them as `not cached`
  in the run summary. `--stale-prompt` picks URLs by prompt vintage and serves from
  the cache "by default", but a miss fell through to a fetch — silently — so a
  re-read became a crawl. On the live database three quarters of the stale URLs have
  no cached text: 113 cached pages would have come with 1,754 paid fetches. Mirrors
  `backfill.run`'s `refetch=False` discipline, including reporting the skip so a run
  that covered a quarter of its worklist does not read as one that covered it.

### Changed

- **Extraction reasons now** (`tracker/llm.py`, `tracker/config.py`,
  `tracker/infer.py`). Reasoning is ON for extraction at `high` effort and for
  `tracker infer` at `max`, OFF for the drawer's briefing — a request flag, not a
  model choice, so all three tiers still run `deepseek-v4-flash`.

  Two effort settings rather than one, because the tiers have opposite cost
  shapes. Extraction runs once per *article*, so effort there multiplies by the
  size of the corpus; `infer` runs once per *project* against a whole row, asking
  for the conclusion the database cannot look up, which makes it the most
  reasoning-shaped question in the tool and the cheapest place to pay for depth. A
  single shared number would have to be wrong for one of them.

  `DeepSeekExtractor` takes `effort: str | None` instead of a `thinking` flag
  beside it, and `thinking` is now a derived property. The two were never
  independent — an effort is meaningless with reasoning off, and reasoning on
  without one is a state the API cannot express — so collapsing them makes the
  invalid combination unconstructable. The effort settings are `Literal` types, so
  a typo in `.env` fails at config load rather than as an HTTP 400 three hundred
  articles into a paid crawl.

  Reading an article for twelve fields is not transcription. It is deciding which
  of three megawatt figures is the data center's rather than the utility's, which
  of four dollar figures is this site's rather than the programme's, and whether
  "since breaking ground" describes a building site or a running one. The
  `_industry.txt` block gives the model what it needs to make those calls;
  thinking is what lets it make them instead of matching the nearest number. It is
  also the path where a wrong value gets *stored*, which makes it the last place
  to economise — and the only accuracy comparison this project has measured runs
  against economising, since the no-think model inverted a track reading and
  invented a utility.

  The briefing keeps the role `M2-her` held on MiniMax, unchanged: it reads values
  already on the page, is labelled as a model's opinion, is never stored and
  cannot move confidence, so nothing it writes reaches the database and speed is
  worth more than depth. What improves is that the same behaviour is now a flag
  rather than a different and less accurate model.

- **`max_completion_tokens` defaults to 32768, up from 4096.** A ceiling, not a
  reservation — raising it costs nothing unless the model generates more. 4096 was
  sized for MiniMax, and reasoning is spent from the same budget as the reply,
  before a character of the answer appears. At 4096 both thinking tiers starve:
  extraction recovers by paying for a second call that tells the model *not* to
  deliberate, which suppresses the reasoning it was just given, and `infer` does
  not recover at all — it logs and returns an empty Analysis, so a starved panel
  is indistinguishable from a quiet one. 32768 rather than 16384 because `infer`
  runs at `max` effort, whose whole point is to deliberate at length and whose
  failure is the silent one; the headroom is free until it is used.
  `infer.analyse` also stops hardcoding 4096 and follows the setting.

- **The model provider is DeepSeek, not MiniMax** (`tracker/llm.py`,
  `tracker/config.py`, `.env.example`). `deepseek-v4-flash` on all three tiers,
  against the single host `https://api.deepseek.com`. Every `TRACKER_MINIMAX_*`
  setting is renamed to `TRACKER_DEEPSEEK_*` and **the old names are no longer
  read at all** — deliberately not aliased, because the two providers issue their
  own keys and silently accepting a stale MiniMax key would turn a config error
  into an HTTP 401 at ingest time. The 401 handler names the migration as the
  likely cause.

  Three wire-level differences, two of them reversals of what this code did:

  * the budget parameter is `max_tokens`, not `max_completion_tokens`;
  * **thinking is a request flag and is actually honoured** —
    `thinking={"type": "enabled"|"disabled"}` with `reasoning_effort`. MiniMax
    accepted `thinking`, `reasoning_effort` and `enable_thinking` and ignored all
    three, which is the only reason the fast tier had to be a *different and less
    accurate model* (`M2-her`, the sole no-think model in that roster). That
    workaround is gone: all three tiers now run one model, and only `tracker
    infer` turns reasoning on. The measured cost of the old default — a briefing
    that wrote "All tracks complete" over a construction track that had reached
    nothing — is gone with it;
  * reasoning may arrive in a `reasoning_content` field rather than inline
    `<think>` tags. Both are handled, and the field is folded back into the tag
    shape so `split_thinking` and the stream filter stay the one reader.

  `MODEL_TOKEN_CAP` is kept but empty — the v4 models take 384K, far above
  anything asked for here — because the hazard it guards (a model answering HTTP
  400 to the ordinary budget, so no reply at all rather than a shorter one) has
  happened once and cost a debugging session.

  **The JSON contract stays in code.** DeepSeek does support
  `response_format={"type": "json_object"}`, unlike MiniMax, but its docs require
  the literal word `json` in the prompt (ours say `JSON`) and warn the endpoint
  "has a probability of returning empty content" in that mode. An empty reply is
  the one failure the parse → repair → validate → retry reader cannot recover
  from, so the flag is available as `TRACKER_DEEPSEEK_JSON_MODE` and off by
  default.

### Added

- **The console has an identity mark** (`tracker/webui/static/index.html`,
  `login.html`, `app.js`). A citation bracket with a bar that starts at the source
  and stops where the evidence stops, so the empty half of the bracket states the
  rule the whole tool is built on: an unpublished figure stays null rather than
  guessed. It replaces the placeholder favicon — a honey square with two white
  bars, which said nothing and, having a background plate, showed as a lit tile in
  dark browser chrome. The mark has no plate for that reason: it inverts with
  whatever the tab strip is.

  168 bytes of inline SVG in three places rather than one file fetched from three,
  because a request costs more than the drawing and because filling from
  `currentColor` is what lets one copy serve both themes — `--primary` is
  `#a05e1c` on cream and `#dca75f` on espresso, so the mark re-skins with
  everything else and never needs a second asset or a media query.

  In the lockup it sits on the wordmark's baseline, not the centre of its line
  box. A block-level flex item has no baseline of its own, so flexbox aligns its
  bottom edge, which lands the mark exactly on the baseline; `dc-tracker` has no
  descenders, so centring instead drops the mark 3.5px and reads as a sag next to
  24px Instrument Serif. At 16px the brackets rasterise to 2px stems with open
  counters, and the interior bar is joined to the left spine so it cannot orphan.

- **Milestones now carry evidence, and say so when they carry none** (migration
  `0017`, `tracker/ingest/crawl.py`, `tracker/upsert.py`, the console's
  milestones card). `events[]` was the last extracted structure with no gate
  behind it at all: the prompt has said "Only milestones whose date you can
  quote" since v1 — a request with no mechanism — and every milestone fed the
  track strip on the model's say-so. Observed live on Fairwater (#1): a
  `groundbreaking` dated 2026-06-23 whose own description reads "Open house
  event held to announce opening", counted as breaking ground two years after
  the site actually did.

  Events get exactly what risks got in 0004+0012: a `quote` column verified
  verbatim against the fetched article (same recovery path), an `unconfirmed`
  reason when the gate cannot confirm it, demotion instead of deletion, and the
  article's own words stored rather than the model's edit. The description stays
  the model's one-line wording, for the same reason risk summaries do — demanding
  it be verbatim is what took the old `blocker` field to zero coverage.

  **The backfill deliberately differs from 0012.** Risks left pre-gate rows NULL
  because the old gate deleted whatever it refused, so survivors really were
  confirmed. No gate ever ran on an event, so NULL-means-confirmed would be a
  false statement about every existing row: all 843 are marked `no_quote`. A
  re-read under the new prompt upgrades them — a verified sentence replaces the
  flag, and never the reverse, because a later article that merely fails to
  quote a milestone is not evidence against the sentence one already did.

  On screen, an unverified milestone carries a `not cited` chip and a verified
  one carries the article's sentence on hover. Today that chip is on every
  event, which is the truth: none was ever checked. The prompt change moves the
  stamp, so `--stale-prompt` already knows which sources to re-read to start
  confirming them.

- **A live campus whose running tranches can cite no capacity is now a finding**
  (`tracker/logic.py`, `built_capacity_uncited_in_blocks`). Observed on Fairwater
  (#1): the console read "0 MW delivering of 350 MW" directly above an energized
  350, while the phase said operational and the events said the site came online
  in April. Nothing was wrong inside any one of those statements — the zero is
  honest, because only cited capacity is summed and the 350 is 待确认 — but the
  contradiction between the scalar, the blocks and the events had no rule naming
  it. Its sibling `live_block_without_cited_capacity` guards on `mw_built is
  None`, so a row with the scalar *set* was exactly the shape it could not see.
  Report-only like every block rule, because the fix is a citation for a running
  tranche and no automatic edit can find one. Live: 19 findings on 19 projects,
  including a 46,500 MW `mw_built` on #62 that is plainly a unit error.

  The console's blocks headline says why the zero is a zero instead of leaving
  the page to disagree with itself: "3 tranches are running with no cited MW —
  350 MW stated, 待确认". The number itself stays 0 — summing an unconfirmed
  figure to make a zero go away is the same mistake that once reported 36,000
  unconfirmed megawatts as running, in reverse.

- **`tracker enrich --all`: every project still below the target**
  (`tracker/cli.py`, `tracker/ingest/enrich.py`). `--select N` existed for "the N
  worth finishing"; there was no way to say "all of them" without first counting
  them. `--all` is `--select` with no cap — same query, same closest-first
  ordering, and projects already at the target are still excluded, so it never
  spends on finished rows. It is not unbounded spend: `--budget` remains the real
  ceiling, and the ordering is what decides who gets the articles before it runs
  dry. Exactly one of ids, `--select` or `--all` may be given — silently unioning
  them would let `enrich 90 --all` spend the whole budget while reading as though
  it targeted one project.
- **Wikipedia is a source now — cited under guard, and mined for its references**
  (`tracker/ingest/wiki.py`, `tracker/ingest/search.py`, `tracker/confidence.py`).
  Google's first result for a tracked campus is routinely its Wikipedia article,
  and the blocklist threw it away. It is now kept, with the two halves handled
  differently because they are different things:

  - **The article** is extracted like any page — the evidence gate applies
    unchanged — but `confidence.TERTIARY_DOMAINS` keeps a wikipedia.org citation
    out of domain independence, key-field agreement, and conflicts. Wikipedia's
    capacity figure IS the trade-press figure one step removed, so letting it
    corroborate would launder aggregation into independence; letting it *conflict*
    would dock rows for Wikipedia's staleness. It still floors the score at 1.
  - **Its references** are mined through the MediaWiki API (`action=parse`,
    `prop=externallinks`) — the cached article text has its hrefs stripped, so the
    API is the only honest way to read them. Measured on Hyperion: 50 external
    links, among them the investor.atmeta.com release behind the Blue Owl joint
    venture — the primary source for the $27B figure this database has held the
    superseded $10B against. Wayback wrappers are unwrapped to the URL they
    archived, the wikimedia tool family is dropped, and a keyword pass over the
    slug keeps a link when *any* tier fires (a reference cited by a data-center
    article has already had its relevance judged by an editor). Capped per page.
    Mining runs in `tracker search`, `sync`'s search phase, and `enrich`'s search
    harvester — from the raw hits, so an opaque wiki snippet failing the keyword
    filter does not cost the references.

- **Searching is on by default once a key is configured** (`tracker/cli.py`,
  `tracker/ingest/enrich.py`). `tracker sync` now runs its search phase
  automatically when any backend holds a key (`--search 0` still disables it;
  the count defaults to `TRACKER_SEARCH_MAX_QUERIES`). This closes the measured
  gap that prompted the change: after a sync, `enrich`'s queue/retry/archive
  harvesters draw from corpora sync already drained, so on a well-synced database
  the search harvester was the only one that could reach new ground — and it was
  silently skipped without a key. Verified live on Hyperion (#10) with Serper:
  queue 0, retry 0, **search 42** URLs, 25 of them Wikipedia references.
  The project's configured backend is Serper (`TRACKER_SERPER_API_KEY`).

- **Every harvest now says which search backend answered** (`tracker/cli.py`,
  `tracker/ingest/enrich.py`, `tracker/ingest/search.py`). `enrich` had been
  running its searches against **Bocha** — pinned by `TRACKER_SEARCH_PROVIDER`,
  and by this repo's own measurement an index that "does not index US data center
  trade press at article depth" — so the harvester was working exactly as built
  and returning almost nothing citable. Nothing on screen said which engine it
  asked, because `_render_enrich` assembled each harvester's `note` and then
  never printed it: the run reported a method that found nothing rather than one
  pointed at the wrong index.

  Providers now carry a `NAME`, the search harvest reads `3 quer(ies) run via
  serper; 24 wikipedia reference(s)`, every harvester's note is rendered under
  the round table, and `sync` names the backend when it turns searching on. A
  misconfigured index is now a visible fact rather than something you have to
  remember. The pin is `serper`.

- **`tracker/ingest/wiki.py` tests and live fixtures** (`tests/test_wiki.py`):
  the miner's fixtures are the Hyperion article's real external-links list as
  returned on 2026-08-08, so the branches the live data exercises stay pinned.

- **`tracker audit resolve`: the ladder that settles an impossible figure**
  (`tracker/audit.py`, `tracker/prompts/audit-resolve-v1.txt`, `tracker/cli.py`).
  `tracker audit` has reported the same 11,250 MW colocation expansion on every run
  since it was written, because the only repair it could offer was a sentence
  telling somebody to go and read an article. A report nobody can answer stops
  being read.

  Five rungs, each running only because the one above declined: **arithmetic**
  (free), **the person at the keyboard** (free), **a reasoning model** on what the
  row holds, **the open web** when the model says the row lacks the answer, and
  **the model again** with what the search found. That ordering is the cost
  control — most findings never reach a paid rung.

  Rung one is deliberately two cases and no more. `h200_equivalent` is a fixed
  ratio applied to capacity, so re-deriving it is not an opinion; and a tranche
  *labelled* "2.4 MW Lease" carrying 2400 on a 15 MW campus is that label read as
  kilowatts, where the correct figure is written down beside the wrong one. Rung
  two offers `?` beside the edits, which hands the question down: not knowing is
  the commonest honest answer and should cost one keystroke.

  A model's entire output is one key from a list a person wrote, a confidence and a
  sentence — it cannot type a capacity. Its fourth answer, `m`, means "the row does
  not contain the answer" and is what makes this a ladder rather than one call.
  Pages fetched at rung four are read and never stored: they inform one decision,
  and a page skimmed for one number is not a citation for anything. Every edit
  lands in the row's notes naming who made it, and a finding settled once is not
  asked again.

  `block_out_of_scale` gained two repairs in the process. It offered nothing, on
  the reasoning that an excluded tranche only needs a re-crawl — but five of the
  twenty-two live findings are one label stating its own capacity beside a stored
  value a thousand times larger, which is the same arithmetic the campus-level
  check already offered, applied one grain finer.

- **`tracker duplicates park`: recording that two rows are *not* one campus**
  (migration `0016`, `tracker/pairs.py`, `tracker/models.py`, `tracker/capex.py`).
  The duplicates report proposes and never merges, which left it with exactly one
  possible answer. A false pair came back on every run, ahead of the real ones —
  and not merely as clutter: `capex.rollup` reads the same pairs and holds one row
  of every suspected group out of the buyer table, so a wrong pair takes a real
  campus's capacity out of a number somebody quotes.

  Stored pairwise rather than per group, because a group is a closure computed at
  read time and "these three are separate" says nothing about a fourth row that
  appears next week. `decided_by` mirrors `project_alias`: a model may park a pair
  and a reader must be able to tell that one did.

- **`tracker risks confirm`: reading the article behind an unquoted obstacle**
  (`tracker/riskcheck.py`, `tracker/prompts/risk-confirm-v1.txt`). A third of the
  open obstacles are 待确认 — a source named them and the evidence gate could not
  find a sentence that says so. They are counted anyway, and nobody had ever gone
  back to check which reading was right.

  One model call per obstacle, with the **whole article** from the crawl cache
  rather than the excerpt the failed extraction chose, and with every other
  obstacle on the row beside it — half these rows are `quote_off_target`, a real
  sentence filed under the wrong category, which is invisible without seeing what
  the other categories already claim.

  What makes the answer trustworthy is not the model: a returned quote is accepted
  only if it is verbatim in the article, checked with `crawl._verbatim_run`, and
  only if the sentence carries wording for its category, checked with
  `crawl._risk_quote_supports`. A confirmation looser than the gate it overturns
  would be a way to launder a paraphrase into a citation. Refused quotes leave the
  obstacle exactly as it was, so the worst case is a call that changed nothing.

- **`tracker queue check` and `tracker queue prune`** (`tracker/ingest/discover.py`,
  `tracker/cli.py`). A queue is a promise that everything in it is worth an LLM
  call. `check` asks every queued URL whether it is still there — 404 and 410 are
  dead, **403 and 429 are not**, because a newsroom answering 403 to a non-browser
  is what `--browser` exists for and on the live queue that was 55 URLs across the
  seven best-defended publishers. `prune` re-applies the filter in
  `seed/feeds.toml` to rows queued under an earlier version of it, which nothing
  had ever done: 417 of 1,241 live candidates no longer qualify.

- **An inferred-analysis panel on every project in the console** (`/api/infer`,
  `tracker/webui/static/app.js`). `tracker infer` answers the PRD's two analytical
  questions and reaching it meant leaving the page, finding the id and typing a
  command, which is why almost nobody ran it. A button, not an automatic panel:
  the AI overview generates on open because it is cached by content, while an
  inference is never cached or stored, so running it on open would spend a call
  every time a drawer opened.

- **The claim envelope: what a value is a value *of*** (migration `0015`,
  `tracker/vocab.py`, `tracker/ingest/crawl.py`, `tracker/prompts/extract-v1.txt`).
  Hyperion (#10) carries three investment figures — $10B for "the buildout of the
  infrastructure itself", $27B for the Blue Owl campus JV, $50B "of investment to
  the region" — and they are not a disagreement. They are three measurements of
  three different things, collapsed into one scalar because that is all the schema
  had, so every merge policy was picking a winner among claims that were not
  competing. The row held the oldest and smallest while its own notes read
  "expanded to up to $50 billion".

  Four axes now travel with each claim in `source.claim_meta`: `scope` (this site,
  a named tranche, the programme, the region, the operator's portfolio, or
  unnamed), `bound` (exact, approximate, at\_least, at\_most), `modality`
  (speculated → targeted → planned → contracted → achieved) and `as_of`. They
  extend the existing `evidence` array in the prompt, which already paired a field
  with a quote and was the right home.

  **Every axis is verified against the quote, and this is the whole design.**
  `evidence_gate` asks whether the article states the value; the new `axis_gate`
  asks whether it states the qualifier. `bound: at_least` needs a hedge word in
  the sentence; `scope: block:<label>` must resolve to a tranche on the record;
  `modality: achieved` needs evidence of something having happened, and is
  demoted to `targeted` outright when the date is in the future — which is exactly
  Hyperion's live defect, where "an interim milestone of 1.5 GW is being targeted
  by the end of 2027" was stored as `announced`, dated 2027-12-31, and counted as
  *reached* on the track strip.

  The check runs against the *stored* quote, not the model's offered text, because
  `_verbatim_run` may have repaired the quote to the article's own words —
  checking the model's version would let it license a hedge by writing one into a
  sentence nobody published, reopening one level up the fabrication route the
  evidence gate closed.

  **A refused axis never costs the value.** `axis_gate` returns labels and is
  never given the figure, so the worst case is a claim described no better than it
  was yesterday. A model labelling everything `at_least` to sound careful gains
  nothing, which is the property that stops the axis drifting into decoration —
  `risk.severity` being the cautionary case, a judgement no article states, `watch`
  on every risk in the database, fully populated and carrying nothing. Nothing
  reads the axes to choose a value yet, deliberately, for the reason `source_type`
  demonstrates: it became load-bearing before it was measured and
  `confidence.find_conflicts` is now documented as too risky to correct.

  **Measured over a full re-extraction, and one axis failed its pre-registered
  kill criterion.** `bound` passes (32.0% coverage, 87.4% `exact`) and works on
  the case it was built for — "roughly $27 billion" reads `approximate`, "more
  than $50 billion" reads `at_least`. `modality` passes weakly (84.3% `planned`).
  **`scope` failed at 96.9% `this_site`**, and worse, the decisive test failed:
  across every `investment_usd` claim in the database it returned 44 `this_site`,
  4 `unnamed`, 1 `block:VA13` and **zero `region`, zero `programme`** — the two
  values that would have separated Hyperion's $10B buildout from its $50B
  regional figure never fired once. An axis whose informative values are never
  produced is decoration however carefully it is verified, so `scope` must not
  become load-bearing and that distinction needs a different mechanism.

  One weakness found in `bound` and not yet fixed: the predicate asks whether a
  hedge word is in the sentence, not whether it attaches to *this* number. A quote
  reading "more than $50 billion… up from the roughly $27 billion plan" licensed
  `approximate` from a "roughly" belonging to the other figure. The check needs to
  be positional.

- **Date precision is stored instead of discarded** (migration `0015`,
  `tracker/upsert.py`). `normalize.parse_date` has always returned
  `day|month|quarter|half|year` and its own docstring says why it matters — "Q3
  2025" and "2025-07-01" are stored identically and mean very different things.
  **Nothing outside that module had ever read it.** The precision went into a
  prose note and the row rendered a day-precision date the article never gave.
  Now cached on the project like `confidence` and `h200_equivalent`, taken from
  the claim that actually won rather than from the best precision anybody offered,
  and rendered at the precision the source gave: `2024`, not `2024-01-01`. The
  rare display change that is both shorter and more honest.

- **Bug: any host starting `news.` was treated as a company filing**
  (`tracker/ingest/crawl.py`). `^(news|about|blog|ir|investor|newsroom|press)\.`
  returned `company_filing` — weight 3, the heaviest in the system — with no check
  on whose domain it was. Live that meant `news.17173.com`, a Chinese gaming
  portal, and `news.futunn.com`, a stock brokerage. On Fairwater (#1) the gaming
  site was the *only* `company_filing` on the row: it decided the stored $3.3B and
  supplied the "strongest source is company_filing" line in the confidence
  rationale. A newsroom subdomain is now only evidence together with a domain
  already known to belong to an operator, which is what `classify_source_type`'s
  own docstring always said it did — "never returns `company_filing` on a guess
  about a general domain". The cost is that a genuine newsroom absent from
  `feeds.toml` drops to `general_media`; adding it there is the designed fix.

- **The planted-mutant harness now exists** (`scripts/measure_extraction.py
  --mutants`). `HANDOFF.md` and `CHANGELOG.md` both cited "16 planted mutants, all
  caught" as the evidence for `tracker audit`, and no script, test or commit
  contained it — the run was manual, against a copy of a live database nobody
  kept. It plants faults in a throwaway copy and reports the catch rate.

- **`source.published_at`, and a merge tiebreak that can read it** (migration
  `0014`, `tracker/models.py`, `tracker/upsert.py`, `tracker/config.py`).
  `upsert.claims_by_field` ranks claims by `(confirmed, weight, fetched_at, url)`,
  and `fetched_at` is the moment the crawler happened to visit the page. Most of
  this corpus is trade press, so ties on credibility are the common case and the
  tiebreak decides them — on crawl order, which is arbitrary with respect to the
  truth.

  The date was already being collected. `discover` writes it to
  `ingest_url.published_at` from the feed, where it was 78% populated and had
  never been read by anything downstream, because there was no column on `source`
  to carry it to and the merge is the only place it matters. The migration adds
  that column and backfills it by URL — unlike `unconfirmed_reasons` in `0013`,
  which was deliberately *not* backfilled, and the difference is the point: that
  column recorded a decision some past extraction made, so inferring it later
  would have invented a refusal no gate ever issued, whereas this one records when
  a publisher published something, which is a fact about the URL and not about our
  reading of it. 241 of 553 sources filled; NULL stays meaningful, because a
  hand-supplied URL has no date anywhere and must fall back to `fetched_at`
  rather than sort as infinitely old.

  **`merge_by_publication_date` is off by default.** With it on, the six live
  inversions go to zero. It stays off because it moves stored values and they are
  not uniformly improvements: Hyperion correctly stops holding Meta's superseded
  $10B, but #116 would move from 120 MW to 40 MW because the smaller figure was
  published a day later. Publication order is the more *defensible* rule, not the
  one that always yields the larger number, and that is a judgement for somebody
  with the report in front of them. Note for whoever flips it: the flag changes
  the policy, and stored values only move as each row is next written.

- **Bug: `ARTICLE_DATE` was always `unknown`** (`tracker/ingest/crawl.py`).
  `extract_one`'s `published_date` parameter has existed since the prompt did,
  the USER section interpolates it, and **no caller ever passed it**. Prompt
  RULE 5 resolves relative timing against it — "construction begins next year" is
  only a date if you know when "next" was written — so with the date unknown the
  rule correctly forced every such phrase to null. Nothing was fabricated; the
  cost was silent, in schedule fields never extracted, for want of a value that
  was already in the database one join away.

- **A measurement of what the stored data actually rests on** (`tracker/quality.py`,
  `scripts/measure_extraction.py`, `tests/test_quality.py`). Two numbers already
  existed and neither answered the question. "98.7% of stored quotes are exact
  substrings of their own article" measures the quotes that *exist*, so it reads
  as reassurance about a population it never looked at; "66% of claims carry no
  quote" counts the model's raw output, most of which the evidence gate correctly
  demoted, so it reads as a scandal and is mostly the gate working.

  The number that matters is the share of **stored** values whose winning source
  recorded a sentence for them. Measured over 748 values on the live database:
  49.2% quote-backed, 38.2% correctly flagged 待确认, and **11.9% — 89 values —
  confirmed with no quote at all**. That last bucket is the defect, because
  nothing on the row says the value is unsupported, so every reader and every
  rollup treats it as a fact.

  All 89 come from two prompt vintages that predate migration `0007`, the
  migration that added the column a quote lives in — 61 from `extract-v1@8eb51f2a`
  and 28 from `extract-v1@cef10fb4`. **None come from the current extractor.** So
  the gate works and the damage is stratigraphy: a fact about history, invisible
  to every per-row check, findable only by counting.

  Nothing is re-derived. The winning source comes from `gaps.provenance`, the
  merge order from `upsert.claims_by_field` — the same definitions the write path
  and both display surfaces use. That is not decoration: a hand-rolled version of
  this measurement returned 83 rather than 89, differing on exactly the fields
  whose merge policy is MAX/MIN/PHASE rather than PREFER_WEIGHT, because a
  re-derived sort picks a different winning source than the write path did.

  The script also reports two things no per-row check can see: which prompt
  vintage produced each source (348 of 368 extracted sources are on a superseded
  prompt), and 6 field values kept an older article over a newer one of equal
  credibility because the merge tiebreak is `fetched_at` — when the crawler
  visited, not when anybody published. Worst of them: Aligned Phoenix at 65 MW
  from a 2017 article over 400 MW from a 2022 one.

- **`tracker ingest crawl --stale-prompt` re-reads what an older prompt wrote**
  (`crawl.stale_by_prompt`). `stale_sources` asks whether the *article* may have
  changed; nothing asked whether *we* had. Every tightening of the gate —
  placeholder demotion, the prose floor, per-field quotes, `unconfirmed_reasons` —
  applied only to rows written after it landed, and `source.extractor` has
  recorded which prompt produced every row since `0001` without anything ever
  comparing it to the current stamp.

  A fourth URL selector on the existing command rather than a new one, because
  choosing URLs is all that differs: `--from-queue` already establishes the shape,
  and the extractor setup, dry-run, cache and reporting are then shared rather
  than duplicated. Served from the article cache by default, which makes it a
  re-read rather than a re-fetch — `--no-cache` would confound "the prompt
  improved" with "the page changed". Live, it selects 228 URLs of which 224 are
  already cached.

  Deliberately unlike `backfill`, which writes `source.blocks` and never updates
  the stamp beside it, so a backfilled row still advertises the prompt that wrote
  its scalars. `test_remediation_leaves_nothing_on_a_superseded_prompt` pins the
  postcondition: after a re-read, the selector returns nothing.

  **Run live against all 228 stale URLs**: 230 LLM calls, 15 projects inserted,
  248 updated, 4 fetch errors and 2 pages refused by the prose floor. Silent
  defects fell **89 → 14** and quote-backed values rose 368 → 435 of a total that
  grew 748 → 808. Before and after reports are in `data/runs/`.

  Two things the run established that measurement alone could not. First, **it
  does not fix the recency inversions** — Hyperion still holds Meta's superseded
  $10B over the $27B that replaced it, because re-extraction gave all three
  claims quotes and left them tied, which is a tiebreak problem and not an
  evidence problem. Second, **re-reading a URL does not always refresh the row it
  wrote.** The write path is keyed on `(project_id, url)` and project identity is
  re-derived from the article every time, so a re-read that routes to a different
  project — or to none — orphans the original source at its old vintage. Of the
  61 URLs still stale afterwards, 28 now yield no project at all: the
  Switch/Data Foundry acquisition story built two campuses under the old prompt
  and is declined outright by the current one. That is either the gate getting
  stricter or a regression, so those rows are reported and left alone.

- **A page with nothing to quote is refused before it costs an LLM call**
  (`tracker/ingest/crawl.py`, migration `0011`). A fetch that returns 200 and 600
  characters of navigation furniture is not an article, and nothing checked. The
  model was handed a teaser card, invented a plausible project from the title,
  and then *every* quote failed — `company / city / county / state / phase`
  refused together, which is the log signature that prompted this work.
  `build_records` then restored the identity fields from the ungated values and
  wrote the row anyway, so the call was paid for and a phantom project outlived
  it.

  The refusal is on **prose**, not raw length, because raw length cannot draw the
  line: a real Meta 8-K excerpt is 590 characters and an Applied Digital teaser
  card is 598, and the shorter one is the genuine one. Counting only characters
  in lines long enough to be sentences separates them — the 8-K scores 553, all
  15 cached teaser cards score 74, being one site-wide banner line ("Applied
  Digital has signed a 210 MW lease at Delta Forge 2… Read More >>"), which is
  exactly the sentence the model was inventing projects out of.

  Measured over the 544 cached articles that could be matched to a URL: the floor
  of 200 refuses 20 of them (3.7%), every one read and confirmed to be nav
  furniture, an 8-character stub, a bare revenue table or one Chinese wire
  newsflash. It cannot fire on the main corpus — 246 trade-press articles, the
  thinnest at 3,025 — nor on the real filings that were the stated risk, since
  only 1 of 115 cached SEC filings falls below it. Line length is measured in
  characters rather than words on purpose: a word count scores every
  Chinese-language page at zero, and recording `thin_content` against a real
  4,392-character article would be a false reason in the database.

  `thin_content` is its own `ingest_url` status, deliberately not `no_project`:
  that status means a model read the page and found nothing, and discovery never
  retries it. Nothing read this page, so it stays in `tracker queue --failed`
  (grouped by host, which is how eight identical teasers become one visible
  pattern) and `tracker sync --retry-failed` picks it up if the site later serves
  the body.

- **`scripts/measure_evidence_gate.py`** re-runs the three measurements the
  gate's thresholds rest on, against whatever corpus you actually have. Corpora
  change and docstrings do not, so this is how you check the numbers rather than
  trusting a comment. It reads the cache and the database, writes nothing, and
  needs no API key.

  Its negative control is the experiment `MIN_RUN_CHARS` was tuned against and
  the one `docs/plan-evidence-gate.md` makes mandatory for any change to the
  matching. Getting it right needed one correction worth recording: "unrelated"
  has to mean a different *publisher*. Pairing naively across the whole cache
  reported three crossings, and all three were one company's own boilerplate
  recurring in its own documents — two filings under one SEC CIK, two pages on
  one domain. Those are reported on their own line now, because they name the
  gate's real blind spot rather than a threshold that needs raising: boilerplate
  is verbatim everywhere a company publishes, so quoting it proves the sentence
  was published and proves nothing about which site it describes.

- **`tracker audit`: numbers that cannot be true** (`tracker/audit.py`). `logic
  check` asks whether a row's fields contradict each other, and could not help
  here: each of these rows was perfectly self-consistent around a figure wrong by
  three orders of magnitude.

  **Project 72** is why it exists. The row read *Flexential, Englewood expansion,
  11,250 MW* — larger than any campus planned anywhere, for a colocation operator
  whose whole portfolio is under 500 MW, unquoted, and implying $187k per MW against
  the $2-30M a real build costs. Three independent smells, no contradiction, so
  nothing flagged it. It was the largest number in the database, feeding an
  8.7-million-H200 estimate and every national total. A unit error does not look
  like a lie; it looks like a big number.

  Six checks, each leaning on stated physics or economics rather than a picked
  threshold: `same_figure_two_units` (two sources ~1000x or ~100x apart),
  `campus_exceeds_worlds_largest`, `block_out_of_scale`,
  `giant_capacity_unconfirmed`, `usd_per_mw_out_of_band`, and
  `h200_disagrees_with_capacity`. Free, read-only, no LLM, scopeable to given ids.

  **Nothing is ever changed.** Which of two figures is wrong is a judgement about a
  sentence, so every remedy is a read or a re-read. Unit errors sort first, because
  those are the ones that poison totals. On the live database: 21 findings across 19
  of 206 projects — a rate you can work through, which is the difference between a
  check people run and one they mute. 16 mutants, all caught — measured by hand
  against a copy of the live database, which is why
  `scripts/measure_extraction.py --mutants` now exists to re-run it.

- **Every number in the capex table opens** (`tracker/capex.py`,
  `tracker/webui/dataset.py`, `server.py`, `app.js`,
  `tracker/prompts/capex-overview-v1.txt`). An aggregate a reader cannot open is
  an aggregate they have to trust, and this table asks to be trusted about
  billions.

  - **Click any figure in a row** and it breaks into the sites that make it up,
    and *which* figure decides the view — because "8 sites", "$185B" and "MW at
    risk" are three different questions and one generic list answers none of them
    well. Seven views: every counted site; planned capacity with a share bar and
    the sites contributing nothing; capacity actually running; investment per
    site with the never-confirmed ones marked and their ingest reason on hover;
    what is obstructing which site, with each obstacle's own summary; which sites
    have slipped; and per year column, which sites are dated into it. Clicking a
    site opens its drawer, so the drill-down bottoms out at citations rather than
    at another aggregate. **The panel never sums** — every figure is a stored
    per-project value, so a reader adding the rows up arrives at the cell they
    clicked (verified live: Meta's twelve rows add to 8,250 MW and $27.3B
    exactly), and a site with no cited capacity says so instead of showing a
    zero that would balance the arithmetic and misstate the world. `Position`
    carries `project_ids` / `duplicate_skipped_ids`, ids only, looked up in the
    projects payload the page already has.
  - **Hover a buyer** and a card shows the instant facts with a model-written
    reading of the position streaming underneath — the capex twin of the project
    drawer's AI overview, same fast model (`M2-her`), via a new
    `/api/capex/overview/stream` endpoint with the same contract: POST plus a
    confirm token because it spends, cut at the sentinel, cached by a fingerprint
    over the position's figures and every underlying row's `updated_at`, never
    stored, never evidence. Measured live: first word in 1.7s, whole card in
    ~2.5s, and re-hovering an unchanged buyer is free. The hover waits 450ms so
    mousing down the table does not fire a request per row.

    **The prompt asks for no figures at all, and that is the finding.** Written as
    an analyst on the reader's desk — one characterising sentence, one bullet,
    one open question — the fast model produced good copy and unreliable numbers:
    across four measured rounds it subtracted running from planned and called the
    remainder "3,300 MW due mid-year", summed two sites into "4,200 MW in 2028",
    wrote "only 30% online", spelled out "nine thousand seven hundred and
    thirty-nine megawatts", and invented a source ("likely the January
    statement"). Three rounds of tightening rules did not fix it; removing the
    job did. Every derivation it was reaching for is now computed server-side and
    labelled — each site's share **in words** (`_SHARE_WORDS`, because it also
    got "about a quarter" wrong as "more than a third"), and the unbuilt
    remainder marked `NOTHING DATES IT` — and the prompt's rule is that the
    answer contains no digits, since the figures sit on the card directly above
    it. Measured after: 5 of 7 briefings digit-free, and both leaks were figures
    copied correctly from the context. Names, places and the closing question are
    what this model is good at, so that is all it is asked for now.

- **`tracker logic check --audit N`: does each value's evidence actually say it?**
  (`tracker/logic.py`, `tracker/prompts/evidence-v1.txt`). Every existing check
  asks whether values are supported or agree with each other; this asks the prior
  question — whether the sentence recorded as a value's evidence actually states
  that value *for this project*. The gate that stored the quote checked
  mechanically (the figure appears in the sentence); what survives that and still
  goes wrong is semantic: a programme-wide total quoted as one campus's money
  (`misattributed`), a sentence about a different building (`unsupported`), an
  aspiration recorded as a schedule (`hedged`). One LLM call per row, costliest
  rows first, off by default. Same guard rails as `--read`: a finding must name a
  field the model was shown, use one of the three defined verdicts, give a
  checkable reason and clear the confidence floor, or it is dropped — and nothing
  is ever written. A confirmed finding is answered by demoting the value in
  `tracker review`; an unconfirmed investment figure already stays out of the
  capex sums, so the repair path existed before the audit did.

- **Placeholders are rejected in more shapes, and flagged if they ever reach
  storage** (`tracker/normalize.py`, `tracker/logic.py`). `is_blank` already
  nulled `TBD` / `N/A` / `—`; it now also catches decorated and spelled-out forms
  — `$TBD`, `TBD (est.)`, `to be determined`, `not yet announced`, `N.D.`,
  `...`, `??`, `xx` — via a start-anchored pattern, so a sentence merely
  containing the letters survives and `ND` still reaches the state normalizer.
  Two new free `logic check` rules watch the stored data itself:
  `placeholder_value` (ERROR — a non-answer stored as a fact, meaning some path
  bypassed the normalizer) and `placeholder_quote` (WARNING — a value whose
  recorded evidence is empty or itself a placeholder, so the console would show
  "TBD" as the sentence behind a number). Measured on the live database: both
  return zero today, which is the normalizer earning its keep — the rules exist
  so a regression is caught rather than trusted.

- **The capex table now defends its own numbers** (`tracker/capex.py`,
  `tracker/cli.py`, the console's Capex view). Three changes, each answering one
  way the table was wrong, all disclosing rather than hiding:

  - **One row per suspected campus.** The Abilene Stargate campus was stored four
    times — once per company a source attached to it — and `rollup()` counted
    1.2 GW four times against OpenAI. The rollup now counts one representative per
    `suspected_duplicates` group (a named tenant first, then the largest capacity,
    then the oldest id — the row a merge would most likely keep) and sets the
    others aside in per-buyer `*_skipped` disclosure fields. Skipped, never
    merged: `tracker merge` remains the only real repair. Measured live: 10,293 MW
    and $707.9B set aside.
  - **Only confirmed dollars are summed.** `investment_usd` asserted by a source
    but confirmed by none — the signature of a programme-wide total ("OpenAI's
    $500 billion Stargate") quoted in an article about one campus and demoted at
    ingest by the `MAX_USD_PER_MW` ceiling — is excluded from the sum and
    disclosed as `investment_excluded_usd`. The rollup reads back what ingest
    decided (`Source.unconfirmed_fields`) rather than re-judging the figure, per
    the same rule `webui.dataset._unconfirmed_because` follows. Measured live:
    OpenAI's investment column went from $3,215B to $635B counted, with $2,012.9B
    disclosed beside it — the numbers sum back, nothing is hidden.
  - **The year grid is a continuous range** (`capex.year_columns`), so a year
    nothing is dated for renders as an empty column instead of vanishing — 2029
    now appears, empty, between a dated 2028 and 2030. Quarters stay data-only
    (`capex.quarter_columns`): the quarter view is a shape, and a shape survives
    gaps. Both windows are computed server-side and shipped in the dataset
    payload; the browser's own copy of the window logic was deleted per the
    "browser never re-implements a judgement" rule.

- **`project_alias`: merges that outlive the next crawl** (migration `0010`,
  `tracker/merge.py`, `tracker/upsert.py`). `upsert_record` matches on exact
  `dedup_key`, so a merge used to last exactly until the next crawl: fold the
  OpenAI-angle Abilene row into the Crusoe one, and the next OpenAI-angle article
  quietly re-created it. `tracker merge` now records each folded identity in a
  `project_alias` table (the project-level sibling of `block_alias`, and for the
  same stated reason: a hand-merge with nowhere durable to live evaporates), and
  the upsert consults it after an exact-key miss, routing the record to the
  survivor. Aliases point at project ids and are repointed when their target is
  itself merged, so chains stay flat and resolution is one lookup. `--force-new`
  still bypasses it — the escape hatch for two genuinely separate campuses —
  and deleting a survivor cascades its aliases away, so a stale redirect cannot
  outlive its target.

- **`capacity_block`: what an AI data center actually is** (migration `0009`,
  `tracker/blocks.py`, `tracker/vocab.py`, `tracker/ingest/crawl.py`).

  `project` carried one `phase`, one `mw_planned`, one `mw_built`, one `customer`.
  That was adequate when a campus was either built and serving customers or not
  built. A modern AI campus is several of those at once — 150 MW energised and
  serving one buyer, 150 MW under construction pre-leased to another, 300 MW planned
  with nobody named — and the row could not say it. Measured on the live database:
  **28 projects partly built, 15 in `construction` with megawatts already live, 12
  with power energised while construction was mid-track, 49 with a customer named
  and nothing built, and 52 whose sources described a phase with its own capacity
  that was being discarded into a single `mw_planned`.**

  A block carries its own label, MW, status, customer and dates, each with its own
  citation. The status ladder makes two distinctions the project enum cannot:
  **`shell_complete`** (built, no power — which `tracks.py` calls the most
  informative signal in the dataset and which previously had nowhere to live) and
  **`energized` vs `serving`** (power on, versus a customer running on it).

  Verified end to end against Iron Mountain's Q1 2026 filing. **Project 39 — the row
  that read "AZP-2, 48 MW, $47.4M, online Q3 2026" with the capacity from one
  facility and the money and date from another — now carries `azp-3.phase-3` as its
  own 8 MW block with its own Q3 2026 date.** VA-9 came in as two tranches with
  *different* dates, Q4 2026 and Q1 2027, where before that was one row with one.

  Four design points, each with tests:

  - **Identity is a derived key, never a name a source chose.** `block_key` folds
    "Phase 1" / "Phase I" / "phase one" / "first phase" onto `phase-1`, and makes a
    filing's "AZP-3 Phase 3" meet an article's "Phase 3" *of AZP-3* — the convergence
    project 39 needed. It never decides `phase-1` and `azp-2` are one block on a
    similarity score; that is an operator's call, recorded in a new `block_alias`
    table. Same asymmetry `dedup.py` argues for projects.
  - **A project row is not one campus.** `dedup_key` is `company|city|state`, so one
    row holds every facility an operator has in one city. The likeliest corruption
    this could cause is a generic "Phase 1" from two different campuses colliding and
    summing their megawatts — so blocks carry `parent` and a `generic` flag, and an
    unplaceable block's capacity is **excluded** from the rollup rather than guessed.
  - **The rollup only ever raises.** `reconcile` may lift a scalar or fill a null,
    never lower one or blank one. A block sum is a *floor* on the campus; a cited
    campus total is a different, also-valid figure. That is what let migration 0009
    land on 227 live rows with every value provably unchanged, and it means the
    "9 of 12" count can only go up.
  - **Each block's evidence pool is sealed.** `evidence_gate` deliberately ignores
    field labels and lets any verified quote support any value — earned behaviour
    that recovered 89 values across 64 projects. At block granularity that same
    tolerance *is* the project-39 bug, since block megawatts get summed. So the gate
    runs once per block over that block's own evidence, and a second check requires
    the containing sentence to actually name the block: the segment's head **and**,
    where it has one, its ordinal — because `AZP-2` and `AZP-3` share a stem and it
    is the number that distinguishes them.

  Blocks are a cache rebuilt wholesale from a new `source.blocks` column, the same
  status `confidence` and `h200_equivalent` have, so re-ingest is idempotent and
  `merge` and `recompute_from_sources` get the behaviour without a second
  implementation. `tracker init` recomputes them. `upsert.resolve` was extracted so
  block fields go through the field engine — including the 待确认 rule — rather than
  a copy of it.

  Not yet done, and honest about it: the `logic` rules are not yet re-expressed per
  block and the read surfaces do not show blocks. Deliberately **not** a thirteenth
  tracked field.

- **The rules ask the blocks before calling a campus contradictory**
  (`tracker/logic.py`). Four rules were written when a campus was either built and
  serving customers or not built. On a modern AI campus — part energised for one
  buyer, part still going up — they fired on the ordinary shape of the thing and told
  an operator to fix data that was correct. **That was all 18
  `energized_but_not_operational` findings and a share of another 45
  `past_its_own_date`**, out of 144 total.

  A campus with no blocks keeps exactly the previous behaviour, because no blocks
  means nothing has been read rather than that the row is coherent.

  `past_its_own_date` becomes per tranche: a campus whose phase-1 date passed while
  phase 2 runs to a later schedule is a campus, not a defect.
  `operational_without_built_capacity` splits in two — a *running* tranche whose
  capacity no quote confirms is a missing citation, not a phase to step back.

  Two new rules are the design's own instrumentation: `block_label_ambiguous` for a
  tranche that cannot be placed, and `blocks_may_double_count` for labels nested
  inside one another. Riot Rockdale came back as "AMD Lease", "AMD Lease Initial
  Deployment" and "AMD Lease Expansion" — one lease at three grains, whose megawatts
  sum three times. All four block rules are report-only: each names something only a
  person can settle, and an automatic edit would be guessing at exactly the grain
  this design exists to stop guessing at.

- **Blocks are visible** (`tracker show`, `to_json_object`, the console drawer). The
  block table had been written to since migration `0009` and read by nothing, so the
  richer state existed in the database and was invisible in the product. `show` gets
  a table above the sources, because on a partly-built campus it is the answer to
  "what state is it in". The JSON carries an `mw_counted` flag per block — without
  it the tranche figures appear not to add up to `mw_planned`, since a 待确认
  capacity is shown and deliberately not summed. The drawer's Blocks tab is offered
  only when there are blocks: an empty tab on 88% of the database would read as
  "this campus has one tranche", the opposite of what a missing backfill means.

- **Capex attributes capacity per tranche** (`capex.block_shares`). Lake Mariner is
  378 MW being built for Fluidstack beside 60 MW already serving Core42, and all 750
  went to whichever name reached `project.customer` first. Capacity a tranche assigns
  to a named buyer now goes to that buyer; the rest of the campus stays where it was,
  so the total is **conserved rather than replaced**. A tranche books on its own
  date, so a buyer's capacity appears when it first arrives instead of when the last
  building finishes.

  Megawatts are split and money is not: a tranche states its capacity often and its
  share of the investment almost never, so splitting the money would mean inventing a
  ratio. One consequence stated plainly — the `projects` column can now exceed the
  row count, because two buyers at one campus really are two positions.

- **A shared tranche is evidence of a duplicate row** (`capex.suspected_duplicates`).
  Three rows in Andrews, TX each hold the same 70 MW AWS block, so an unmerged pair
  now double-counts at the tranche grain as well as the campus one. A derived
  `block_key` on both rows is much harder evidence than a name resemblance, so it
  raises pairs the name test misses and is reported as the argument for the ones it
  finds. Generic keys are excluded — half the database has a `phase-1`, and pairing
  on it would pair everything.

- **`tracker backfill blocks`** (`tracker/backfill.py`). The 227 rows ingested
  before migration `0009` have no blocks, because turning an article into blocks
  needs the article text rather than the schema. This re-reads the stored articles
  for that one purpose.

  Deliberately not `ingest crawl --force`, which would re-extract every scalar with
  a model that behaves differently today than it did at ingest time — churning 227
  rows and every `updated_at` inside what is meant to be a backfill. This writes one
  column, `source.blocks`, and lets the rollup do the rest. Keyed on URL, not source
  row: **373 crawled sources are only 229 distinct articles**, since 62 feed more
  than one project, and 193 are already cached. Resumable, idempotent, filings first.

  **The hard part is deciding whose blocks these are**, and both guards exist because
  the unguarded version wrote real wrong numbers into a copy of the live database:

  - **Locality, never the operator.** An 80 MW "Portland Expansion" landed on eight
    STACK rows — San Jose, Prince William, Chicago, Avondale, Fort Worth, New Albany
    and two Portlands — because the only thing being matched on was a company name
    all eight share. Matching now runs over name and city, and a *disagreeing* city
    is a veto rather than a low score: "STACK Infrastructure"/Chicago against "STACK
    Infrastructure"/Portland still scores 0.67 on the operator's two words alone.
  - **A portfolio article is split, but only when it is one.** A Core Scientific
    filing describing Denton, Dalton, Austin, Marble and Muskogee gave all six of its
    blocks to both the Denton row and the Dalton row, recording 588 MW twice. Each
    block is now routed by its own label — against what *distinguishes* the sibling
    rows, since the tokens they share are exactly what makes them indistinguishable.
    Demanding this unconditionally was tried first and was worse: it emptied Lake
    Mariner, whose blocks are "Akela" and "La Lupa", because a building is usually
    named after nothing in particular. So portfolio-ness is detected from the
    article rather than assumed, and only then must every block earn its place.

  **A 待确认 capacity is shown and not summed** (`blocks.mw_is_confirmed`). Found by
  reading the first live tranche rather than by a test: `rollup` summed every
  placeable block's megawatts regardless of whether a quote named them, and since
  `reconcile` records no tier, the campus then asserted the total as though it were
  cited. **It raised Applied Digital Jamestown from 7 MW to 7,500 MW off one
  unconfirmed block**, and CHI-1 from 12 to 36. Keeping an unconfirmed figure is the
  whole point of the 待确认 tier; *summing* it launders it. Blocks still show the
  number — `reconcile` now discloses which ones are excluded and why. The three
  contaminated scalars were repaired by re-deriving them from their citations, which
  `Policy.MAX` cannot do on its own because it counts the existing value.

  Both guards skip rather than guess, which is the recoverable direction. Verified on
  a nine-campus article that routed Colossus to Memphis, Stargate to Abilene and
  Prometheus to New Albany, and dropped an unattributable "Planned 600 MW Expansion"
  entirely. **Lake Mariner now reads the way the schema was rebuilt to allow: 378 MW
  under construction for Fluidstack beside 60 MW already serving Core42.**

- **`h200_equivalent`: capacity restated as accelerators** (migration `0008`,
  `tracker/compute.py`). Megawatts is what gets reported and is not what anybody
  is asking; the question behind these rows is how much training capacity a site
  represents.

  Derived from capacity by default and tiered `derived`, like `county` and the
  coordinates — a unit conversion, not a new claim. An article that states a chip
  count outright beats it and comes through the evidence gate with its own quote.
  A site nobody has sized stays **null rather than zero**, because a zero would be
  summed and every total would be wrong.

  The ratio is **1.3 kW per H200 at the meter** (~770 per MW), built from
  published figures rather than picked: the H200 SXM board is 700 W, a DGX H200
  draws 8.5 kW for eight of them — 1.06 kW per GPU of node-level IT load, which is
  what a data center actually powers — and a liquid-cooled AI hall is underwritten
  at PUE 1.15–1.25 for 2026. Every input to that ages, so it is
  `TRACKER_KW_PER_H200` and the column is recomputed rather than migrated:
  `tracker init` re-bases the whole table. Output is rounded to two significant
  figures, because the megawatt input was rounded before it was published.

  Deliberately **not** a thirteenth tracked field. Those twelve are the PRD's
  definition of done and "9 of 12" is quoted in the docs, the console header and
  the export.

- **A command box on the Commands page**, for what the forms cannot say —
  `merge 4 7 9 --into 2`, `ingest crawl --url a --url b`, several positionals.

  It is not a shell and does not become one. The line is parsed server-side by
  `catalog.parse_command_line` into exactly the `(cmd, flags)` a form produces, and
  `build_argv` turns that into the same validated argument list. `cd`, `rm`, `;`,
  `|` and backticks are words the catalog has never heard of and are refused by
  name, with a suggestion when it is a near miss. A blocked command is still
  blocked; confirmation is still required and is a second Enter. Tab completes, ↑
  recalls. Running from the box does not jump to the Runs view — that would
  unmount the box and take its history with it — so it prints a "view output" link
  instead.

- **`TRACKER_TUNNEL_NAME` / `TRACKER_TUNNEL_HOSTNAME`**, so `tracker cloudflare`
  publishes to a permanent hostname with no arguments. They are settings rather
  than flags retyped every session because they describe the machine, not the run:
  the tunnel credentials are already in the home directory and the DNS record is
  already in the zone.

  The pair is taken **together, and only when neither flag was given**. An
  explicit `--name` does not inherit the configured hostname — printing a real
  hostname beside a different tunnel produces a URL that looks right and points at
  the wrong thing, which is worse than printing none. `--quick` ignores the
  configuration and gets a throwaway URL; it and `--name` are mutually exclusive.
  `serve --tunnel` reads the same pair, so the two ways of publishing cannot land
  on different URLs. A hostname configured without a name is refused by name.

  `--check` now reports where it will publish, and says the DNS route is *not*
  verified from here — `cloudflared tunnel route dns` writes a CNAME this command
  cannot see, so a hostname pointing at a deleted tunnel reports clean and then
  fails at the edge with a 1033.

- **Routines in the console** (`webui/workflows.py`): four named sequences —
  *Catch up on the news* (`sync → ingest geo → logic check`), *Deepen what we
  already have*, *Tidy the database*, *Prepare a report* — run as **one job with
  one log and one entry in the run history**, not chained by the browser.

  The console could always run any single command, which left the operator doing
  the sequencing by hand and guessing at the order. The order matters: deriving
  geography before reading articles wastes the derivation. Each step states why it
  follows the last, in the UI and in the log.

  Every guarantee the single-command path enforces holds here — a sequence cannot
  reach a blocked command, cannot spend tokens without confirmation, and reports
  the cost of its most expensive step. Every step's argv is built before anything
  executes, so a typo in step three is not discovered after steps one and two have
  spent money. Stops at the first real failure; `duplicates` and `logic check` exit
  non-zero when they *find* something, which is a finding, so those are marked
  `tolerate_failure` and the run continues.

- **`tracker point --url URL`** (repeatable): read a specific link instead of
  searching for one, for a press release or a filing that search will not surface.
  Works whether or not the campus is already tracked — the links go through
  `crawl.run` like any other article, so the evidence gate, the dedup key and the
  merge policies all apply unchanged. The identification is advisory on this path:
  it says which row to expect, and the dedup key decides. Overriding it with the
  matched id would let a mistyped name file a filing under the wrong campus, which
  is the one error nothing downstream detects.

- **Streaming for the written briefing** (`llm.MiniMaxExtractor.stream`,
  `overview.stream`, `POST /api/overview/stream`). Reasoning is filtered out *as it
  arrives* — these models put `<think>` in the content field, and `<think>` shows
  up split across frames as `<th` then `ink>`, so a naive passthrough types the
  model's private deliberation into the drawer and then has to erase it.

  Deliberately not retried: `_post` can replay a failed request because nothing has
  been shown yet, but once the first token has reached the reader a retry restarts
  the paragraph mid-sentence. A stream that dies partway is not cached either —
  half a briefing that stops mid-sentence would otherwise be served as that row's
  reading forever, since the content it is keyed on never changes.

- **A survey of government data sources, and the decision not to build one**
  (`docs/government-sources.md`, `scripts/probe_government_sources.py`). Four
  uniform machine-readable routes were tested against the markets holding the
  capacity, and all four failed:

  Municipal permit portals (Socrata) have one API across ~460 jurisdictions and
  none of the ones that matter — Loudoun, Prince William, all of Virginia and
  Arizona return zero datasets; the hits that exist are $500k server-room
  retrofits. FERC and the state PUCs hold the right content behind ASP.NET forms
  with no API. County news feeds produced **0 candidates from 177 entries** scored
  by this project's own discovery filter, with Abilene's city feed silent on
  Stargate Abilene while it is built there. Legistar's agenda API does not have
  the data-center counties as clients, and its "data center" matters are municipal
  IT procurement from 2005.

  Shipping any of them would have added a source class that yields nothing while
  making the source mix look like government coverage exists. The probe script
  exists so the finding can be rechecked rather than believed — portals change.

  What does work is recorded alongside: utilities file large-load and
  interconnection commitments **with the SEC**, which is the already-built
  `ingest edgar --kind utility` path, and a specific `.gov` document can already
  be read with `ingest crawl --url` and is filed as `government_doc`
  automatically. Bulk discovery is the part that does not exist.

- **`tracker logic check` and `tracker logic resolve`**: find values that
  contradict each other, and settle the ones that can be. Every other check
  asks whether a value is supported; this asks whether the supported values agree.
  A row can be perfectly cited and still be impossible.

  Three layers, cost-ordered. **Rules** are free and deterministic — paying a model
  to notice `mw_built > mw_planned` is paying for arithmetic, and a rule states
  its reasoning where anybody can argue with it. On the live database: 21
  impossibilities and 125 warnings across 221 projects.

  **Collisions** report which of two conflicting sources the database keeps, and
  why. The winner is asked for, never re-derived: `upsert.resolve_field` is the
  function the write path uses. That mattered more than expected — the first
  version assumed credibility always decides and reported **73 of 221 rows** as
  drifted from their sources. Each field has a declared policy: built capacity
  takes the largest, `first_announced` the earliest, `phase` the furthest along
  unless something says it stopped, identity fields are never overwritten. Only
  the rest go by credibility then recency. After asking the real resolver, drift is
  **zero**, which is the correct answer for a working write path. `resolve_field`
  is now public for exactly this reason.

  **Judgement** is `--read N`, one call per project, off by default. Findings must
  name two fields and quote their evidence or they are dropped; it may not pick a
  collision winner, because which of two cited numbers is right is a question
  about sources and sources have weights and dates so nobody has to guess. Nothing
  it says is written. Across four rows read during development it returned
  nothing — the guards hold; its usefulness here is unproven and the rules are
  carrying the value.

  Also surfaces a quirk rather than silently working around it:
  `tracks.standing` reads an event's type and never its date, so a milestone dated
  next December counts as reached today. `milestone_in_the_future` reports it,
  because redefining "reached" would move every track strip in the product and
  that is not this command's call to make.

  **`logic resolve` settles what can be settled.** The first cut of this shipped
  as reporting only, which under-read the ask: finding a collision and applying
  its winner are two halves of one job. A row drifts when its stored value is no
  longer what its own citations support — after a hand edit, or a source attached
  by a path that did not re-derive — and `upsert.recompute_from_sources` was
  reachable only through `merge`, so there was no way to repair one. Now there is,
  and it previews unless given `--apply`.

  It settles that and nothing else, which is the honest scope. Measured on the
  live database: **0 of 149 findings** were mechanically resolvable. Whether
  100 MW built against 32 MW planned means a revised plan or two figures about
  different phases of one campus is not in the row, and a tool that picked one
  would be inventing a fact.

  Worth stating plainly because it is the part most likely to surprise: **five
  fields are not decided by credibility.** Built capacity takes the largest cited
  figure, `first_announced` the earliest, `phase` the furthest along unless a
  source says it stopped, and the identity fields are never overwritten once set.
  Only the rest go by source weight and then recency. `logic check` prints which
  rule settled each collision so the reason is always on screen.

- **Utilities and contractors as SEC filers** — 20 companies added to
  `seed/edgar-companies.toml`, taking it from 20 to 40. The power company is the
  counterparty that cannot be bypassed, and its filings say what no operator
  press release does: which large load has actually signed an interconnection
  agreement, and when energisation is expected. `power` is the track this
  database is worst at and the one it refuses to infer from construction, so this
  aims at the gap rather than at more of what already works.

  **Chosen by measured exposure, not by size.** Each utility serves a state
  holding ≥1% of tracked capacity — TX 33.8%, CO 11.7%, NM 8.5%, OH 8.4%,
  GA 7.8%, VA 7.8% — because a utility for a state with no projects is a
  subscription to noise. Constellation and Talen are in for one specific reason:
  a nuclear PPA names its counterparty and its site, which is exactly the
  customer-attribution fact 60% of the database is missing. Contractors are in
  for backlog, which leads energisation by a year or two.

  **Each class is searched with its own phrases** (`[search.by_kind]`). A utility
  does not write "build-to-suit"; it writes "large load" and "interconnection
  agreement". Adding a class of filer without adding its vocabulary is how a new
  source comes back empty and looks like it had nothing to say. Verified against
  the live API: `--kind utility --per-company 1` found 19 filings and prepared 17.

  `--kind` filters a run to one class, which is also the cost dial now that the
  list covers five kinds — reading the utilities is a different question from
  reading the hyperscalers and is worth being able to ask on its own. Utilities
  and contractors are deliberately *not* end users in `capex.attribute`, so
  adding them cannot move anybody's attributed capacity; there is a test.

- **Quarterly buckets on the pipeline.** "Whose capacity lands next quarter" is a
  question a year column cannot answer, and it was the one thing the Capex view
  was asked for and did not have. `tracker capex --by-quarter` and a year/quarter
  toggle on the page.

  Shipped with its own caveat measured rather than assumed: `capex.date_precision`
  counts how many dated projects land on 1 January, which is where a source that
  said only "2027" normalises to. On the live database that is **34%** — so the
  quarters are a shape and the years are the number, and both surfaces say so.

- **`tracker cloudflare`**: publish the console through cloudflared as a
  first-class command rather than a flag on `serve`. Same loopback bind, same
  password requirement, same refusal to publish without one — `serve --tunnel`
  still works and both now run one shared implementation, because the interesting
  part is the refusals and a second copy of those is a second place for one to go
  quietly missing.

  Two things it adds. `--check` verifies the password, that cloudflared is present
  *and executes*, that a named tunnel exists, and that the database and front end
  are there, then exits — worth running once, since a truncated `cloudflared.exe`
  is a valid PE file that dies with WinError 193 and no output. And `--name`
  /`--hostname` run a named tunnel on your own account, so the hostname is yours
  and survives a restart. Creating that tunnel is deliberately not done for you:
  `cloudflared tunnel create` and `route dns` write credentials into your home
  directory and a record into your DNS zone, both of which outlive the process, so
  the command prints the three lines to run and stops.

  `cloudflare` is blocked in the console's own command palette. The stated reason
  is not that it would hold the run slot — it would — but that putting this page
  on the public internet is a decision for somebody at a terminal.

### Changed

- **`tracker risks` leads with whether an obstacle is quoted** (`tracker/cli.py`).
  The old layout printed every obstacle at the same weight and admitted at the
  bottom that a third of them rested on nothing quotable. That is the wrong way
  round: it is the first thing a reader needs and it was the last thing they were
  told. A kinds table now carries it per category — `4/15` on `grid_capacity` says
  something different about that number than `16/18` on `transmission` — each
  obstacle is marked in place, `--uncited` shows only those, and the footer breaks
  the 待确认 count down by *why* rather than reporting one total. Duplicate rows
  (same project, same category, same sentence, different `first_seen`, which the
  unique constraint permits) are collapsed to one line.

- **`tracker infer` answers two questions, laid out as two questions**
  (`tracker/cli.py`). It was a four-column table whose widest column was free
  prose, so reasoning wrapped to two characters a line on a narrow terminal, plus
  a run of unaligned "watch for" lines underneath. Now a heading per question, the
  judgement on its own line with a confidence bar and the figure beside it, the
  reasoning indented under it, and the provenance stated plainly at the end.
  `--json` emits the same structure, which is what the console's new panel reads.

- **`tracker duplicates` says what raised each pair, and raises fewer of them**
  (`tracker/dedup.py`, `tracker/capex.py`). "These two look similar" is not
  something a reader can check. Pairs are now sorted by evidence — a shared tranche
  key, a shared operator, a shared name word — and each prints the evidence beside
  it, with `--no-weak` to hide the last kind.

  Two live false positives forced the rules to tighten. `Aligned Data Centers
  Phoenix` matched `NTT Global Data Centers Americas Phoenix` on the token
  "centers", because the generic-word list held the singular and not the plural.
  `Element Critical — Houston One` matched `Switch — Houston Data Center Campus`
  because both had a tranche labelled "existing", a real word naming a kind of
  tranche and no particular one, which the `generic` flag cannot catch because it
  reads the label's own words. **A tranche key that turns up in more than one town
  is vocabulary, not identity.** Rarity is measured across localities rather than
  across rows, so the flagship case survives: the Abilene campus is stored four
  times and all four hold `building-1`, in one town.

- **A risk whose quote fails is kept as 待确认 instead of deleted** (migration
  `0012`, `tracker/ingest/crawl.py`, `upsert.py`, `capex.py`, `cli.py`).
  Migration 0006 gave every *field* a third outcome — retained, flagged, never
  treated as fact. A risk was the one thing in the ingest path that still went on
  the floor: fail the verbatim check or the category check and the obstacle, its
  severity and the model's summary were all discarded. That fell hardest on the
  field this database is worst at, because no press release names its own
  blocker, so an adversarial second source is the only thing that ever records
  one.

  The quote that failed is still not stored — a sentence is never kept beside the
  thing it failed to support, the same rule `evidence_gate` applies to fields —
  but `risk.unconfirmed` records *why*, and `tracker risks` prints the reason
  rather than a bare "uncited": "quoted nothing for it" sends you to find a
  source, "the quoted sentence does not state this category" sends you to correct
  one you already have. Two things still drop, because there is no 待确认 version
  of them: a category outside the vocabulary, and a missing summary.

  Unconfirmed risks **count** toward `tracker risks`' MW sums and the capex
  obstructed column, with the count disclosed in both footers — understating
  exposure is the worse error, and a total whose composition a reader cannot see
  is what this database exists not to produce. They may not, however, quietly
  become `project.blocker`: that is one of the twelve tracked fields, so
  `vocab.risk_precedence` ranks a confirmed obstacle above an unconfirmed one
  everywhere the "most severe open risk" is chosen, and an unconfirmed winner
  marks `blocker` unconfirmed on the source too. Without that, an obstacle the
  gate refused would arrive in `source.fields` reading as cited and be counted by
  confidence and by the 9-of-12 measure.

- **The 待确认 tier records why, not just that** (migration `0013`,
  `tracker/vocab.py`, `crawl.py`, `capex.py`, `webui/dataset.py`). One bit could
  not be acted on, because the tier covers situations that ask for opposite work:
  a figure nothing quotable backs wants another source, while a programme-wide
  total lifted from an article about one campus wants correcting — going looking
  for a citation would find one, and it would still be the wrong number.

  `evidence_gate` now returns a reason per refused field from a shared vocabulary
  (`no_quote`, `quote_unverified`, `quote_off_target`, `out_of_scale`), stored in
  `source.unconfirmed_reasons`. The consequence that matters is in `capex`: the
  investment column excluded *every* unconfirmed figure, so it dropped the
  programme total it meant to drop and also every campus figure nobody happened
  to quote — understating the one number the table exists to state. It now
  excludes only `out_of_scale`, counts the merely-unquoted, and discloses that
  sum separately. Sources written before this migration have no reason recorded
  and are read as excluded, which is exactly the previous behaviour, so no number
  already being reported moves.

  This also replaces the seam it was named after: `webui.dataset
  ._unconfirmed_because` reconstructed the one reason it could by string-matching
  a marker in the project's notes, and so could only ever speak about the scale
  demotion. It reads the column now, and every other field can say something
  about itself.

- **A rejected evidence quote says what was rejected** (`tracker/ingest/crawl
  .py`). The warning named the field and nothing else, so answering "are we
  losing a lot of data?" needed an instrumented replay of the extraction path. It
  now carries the offered quote and the longest run that really matched:

  ```
  evidence quote for 'mw_planned' is not in the article (best run 34 of 200 chars, 17%);
    offered: 'Vantage has begun construction on a data center campus in Port Washington…'
  ```

  Two lines, and every ordinary run now produces the dataset that question
  deserved. `_verbatim_run` returns the run statistics alongside the recovery so
  the failing path does not pay for the expensive match twice.

- **The console's Capex view now explains itself at first glance** (`app.js`).
  It opened with thirteen columns of raw numbers; a first-time reader — the
  person this page exists for — had to assemble the story from footnotes. Now:
  a five-number headline strip (GW planned, GW running, confirmed spend,
  claimed-but-not-counted, share with a named buyer) sits above the table; the
  columns carry plain-language names with a group row that says what the year
  columns *are* ("MW arriving, by year"); a buyer whose every row was set aside
  as a duplicate says so in words instead of rendering as a rank of dashes; and
  a buyer's excluded money shows inline beside the confirmed figure
  ("$185B +$465B claimed"), so "where is the $500B headline?" is answered on
  the row itself. The coverage tiles moved below the table — the headline strip
  now carries the essential caveat (share attributed) above the fold. Also fixed
  the merge-review card's claim that survivor choice "does not matter": identity
  fields keep the survivor's values, and the card now says so.

- **Project pickers search; so does the projects table.** The command form's
  pickers were `<select>`s holding all 224 rows, which is not a picker but a wall
  — and `merge`, which takes several ids, therefore looked like it took one. They
  are now type-to-filter with the results as removable chips. The table's search
  box gained the same matcher, so **`#42` finds project 42** and `meta ohio`
  narrows on both words. One definition of "matches", used in both places, because
  they had drifted: the table searched six fields and not the id, and the pickers
  did not search at all.

- **The AI overview is a card in the stats flow again**, under the figures it is a
  reading of, matching `.mrd-card`'s radius and shadow. Pinning it above the tab
  strip made it the one block in the drawer that could not be scrolled past.

- **The streamed reveal is smoother.** The animation loop was being torn down and
  rebuilt on every SSE frame, because the text sat in its effect dependencies — the
  cursor restarted several times a second, which was most of the stutter. It is
  created once now, paced by elapsed time rather than by frames, and reveals whole
  words: simulated against the old algorithm on identical arrivals, **23 renders
  with a half-drawn word became 0**. A word growing letter by letter re-wraps the
  line under it, which reads as twitching rather than typing.

- **The briefing is written by `M2-her` and is a third as long.** New
  `TRACKER_MINIMAX_FAST_MODEL`, a third model setting beside extraction and
  reasoning, because this call's constraint is neither volume nor depth but
  *latency*: the panel generates when a row is opened, so the model's speed is the
  page's speed. **46.6s → 2.7s to the first word, 231 → ~65 words.**
  `tracker infer` keeps the reasoning model, where nobody is waiting.

  Chosen by measuring every model on this prompt, and the ranking is not the one
  the model list implies. Time to the first *visible* word — tokens inside
  `<think>` are invisible, so a model that streams instantly and then deliberates
  is not fast:

  | model | thinks | first visible word |
  | --- | --- | --- |
  | `MiniMax-M3` (previous default) | yes | 46.6s, **and returned nothing at all** |
  | `MiniMax-M2.5-highspeed` | yes | 17.9s |
  | `MiniMax-M2.7` | yes | 16.0s |
  | `MiniMax-M2.7-highspeed` | yes | 15.5s |
  | `MiniMax-M2.1-highspeed` | yes | 12.5s |
  | `MiniMax-M2` | yes | 12.4s |
  | **`M2-her`** | **no** | **2.7s** |

  Note that plain `MiniMax-M2` beats every `-highspeed` variant. "Highspeed" is
  output tokens per second, and this job emits ~70 words after a fixed slab of
  reasoning, so throughput is the one thing that barely matters. `MiniMax-M3` is
  worse than slow: it spent the entire completion budget thinking and returned an
  **empty** briefing. Only removing the reasoning moves the number.

  **`M2-her` is the only MiniMax model that does not think**, which is why it is
  the default: **2.7s to the first word against 12.4s**, 65 words on average,
  nothing leaking. Three things were needed, and all three benefit every model:

  - the prompt asks for an `[[END]]` sentinel, because the API's own `stop`
    parameter is accepted and **ignored**;
  - `overview.RUNAWAY` cuts the *stream* at the sentinel, or where the model
    starts a second answer. Cutting the stream rather than the text is where the
    time is saved — abandoning the generator closes the connection, so the tokens
    after the answer are never waited for. Unchecked, `M2-her` writes 756–982 words
    against a 110-word instruction, repeats itself under "Final answer (last
    round)", and narrates its own word count;
  - `MODEL_TOKEN_CAP` clamps the budget to the 2048 it accepts. Without it every
    request was an HTTP 400 and the model was not selectable at all.

  **The known cost.** The shape was never the real problem. On a row whose
  construction track read `nothing reached` and whose other four tracks had
  passed, it wrote *"All tracks complete; construction the last to finish"* — the
  most informative field in the row, inverted. It has also named a utility and a
  permit process appearing nowhere in the data, and written phrases that mean
  nothing ("Major capex is confirmed via gas"). `MiniMax-M2` read the same row
  correctly. The behaviour is variable — four later runs on that row were clean.

  Taken deliberately, with the failure measured rather than assumed, and bounded
  by what the panel already is: labelled as a model's reading, never stored, never
  a source, unable to move confidence. A wrong briefing is a wrong *opinion* beside
  correctly cited values, not a wrong value. `TRACKER_MINIMAX_FAST_MODEL` =
  `MiniMax-M2` buys the accuracy back for about ten seconds a row.

  Thinking cannot be switched off on the rest: `thinking: {type: disabled}`,
  `reasoning_effort: none`, `reasoning_effort: minimal` and
  `enable_thinking: false` are all accepted by the API and all ignored, and an
  assistant prefill of `</think>` does not suppress it. Shrinking the prompt does
  not help either — 1300 fewer characters of provenance quotes moved the first word
  by less than the run-to-run noise. The reasoning is a fixed cost; the model is
  the only lever.

  `overview-v2` asks for one opening sentence and two or three bullets in
  markdown, 110 words maximum. It also carries a rule the fast model needed: read
  THE FIVE TRACKS one line at a time, and call a track blocked only if its own line
  says `nothing reached`. Without it the model merged two tracks into one claim —
  "permits and power both show nothing reached" for a project whose permits line
  read `permit_filed, permit_approved`. That is a false statement about data on the
  screen beside it, which is the worst thing this panel can do. Measured over 8
  projects: **2 misread a track before the rule, 0 after.**

- **The briefing panel generates on open and streams.** All three were reversals of the original design, which put it last
  behind a *Write a briefing* button on the reasoning that a drawer spending money
  when you click a row is a drawer nobody dares click. In use almost nobody clicked
  the button, so the panel cost nothing and did nothing. Cost control moved to
  where it belongs — the briefing is cached by content, so a row is paid for once
  and reopening is free — and generating on open then made the wait the first thing
  that happens when you open a row, which is what streaming is for.

  It is a card in the stats tab's ordinary flow, under the figures it reads. It
  was briefly pinned above the tab strip; that made it the one block in the drawer
  you could not scroll past, and put a model's reading in front of the numbers it
  is a reading *of*. It matches `.mrd-card`'s radius and shadow so it belongs to
  the page — the tint and the `inferred` hue are what mark it out, not a different
  shape — and it keeps its header saying a model wrote it.

  **Smoother streaming.** The reveal loop was being torn down and rebuilt on every
  SSE frame, because the text was in its effect dependencies — the cursor
  restarted several times a second, which was most of the stutter. It is now
  created once and reads the text from a ref, paced by elapsed *time* rather than
  by frames (so it looks the same on any refresh rate), and it reveals whole words
  rather than characters. Simulated against the old algorithm on the same clumped
  arrivals: **23 renders with a half-drawn word, down to 0** — a growing word
  re-wraps the line under it, which reads as twitching rather than typing.

- **The command form is built for someone who has not used a terminal.**
  Plain-language labels with the real flag beside them; a **project picker** instead
  of an id you had to go and look up in another tab; presets around the CLI's own
  default instead of an empty number box; required fields first with the rest folded
  behind *N more options* (`sync` has thirteen flags and all thirteen have defaults
  that work); and missing required values named before the click rather than by the
  server after it.

  Confirmation now distinguishes the two losses it was conflating. `merge` cannot be
  undone, so it keeps the typed command name — deliberate friction in front of an
  irreversible act. Spending tokens is recoverable, so it takes an explicit second
  click instead of homework. The server-side rule is unchanged; the UI supplies the
  string only after the operator has explicitly confirmed, which is exactly what
  that rule checks for.

  The argv preview stays. It is the honest record of what will run, it is what you
  paste into a terminal on a read-only console, and it is how the friendly labels
  teach the flags they stand for.

### Fixed

- **A fifth of what search returned was unreadable, and none of it was a
  paywall** (`tracker/ingest/fetch.py`, `pyproject.toml`). Six of ~31 fetches in
  one live `enrich 10` answered 403, including the Meta/Blue Owl press release
  that is the primary source for Hyperion's **$27B** — the figure the row has
  been holding the superseded $10B against.

  Diagnosed rather than assumed: **the same URL with the same User-Agent gets 200
  from curl and 403 from httpx.** The block is on the TLS ClientHello, and every
  host's `robots.txt` permits us (`investor.atmeta.com` says `Allow: /` with
  `Crawl-delay: 10`). So this is the over-broad-WAF case the project already
  sanctions escalating for, not anybody's access control, and DataCenterDynamics'
  genuine bot-management block stays discovery-only exactly as before.

  Escalation is now a **ladder, cheapest rung first**, which is the ordering
  `enrich` already uses for its harvesters:

  | rung | cost | what it clears |
  |---|---|---|
  | `httpx` | one request | the default; most pages |
  | `curl_cffi` (`[impersonate]`) | one request | a WAF fingerprinting the TLS handshake |
  | Chromium (`[crawl]`) | seconds | pages that assemble themselves after load |

  `curl_cffi` needs no flag — it costs an ordinary request — while Chromium stays
  behind `--browser`. `fetch_all` takes a sequence, starts each rung lazily on the
  first page that needs it, and closes every rung it entered. A single fetcher is
  still accepted, so existing callers are untouched.

  Measured end to end on the three permitted hosts: `entergy.com` 403 → **10,266
  characters of prose** via curl_cffi, `lailluminator.com` 403 → 2,844, and the
  Blue Owl release 403 → thin-200 → **8,638 via Chromium**.

  Two defects in the browser rung had to be fixed before it worked at all, and
  both had been silently making it useless on the pages it exists for:

  - **No settle time.** The Blue Owl page returned HTTP 200 and *one character* —
    a Q4 Inc. shell that fetches its own body after load. `JS_SETTLE_S = 3.0`
    turns that into 15,546 characters. Investor-relations pages are the worst case
    and the most valuable one, because `investment_usd` is the field this database
    is thinnest on and a press release states it in the first sentence.
  - **`form` was in `excluded_tags`.** ASP.NET WebForms — which every Q4 Inc.
    investor-relations site is built on — wraps the entire document body in one
    `<form runat="server">`, so excluding it deleted the article along with the
    search box. Same page, same settle, the only difference being that list:
    **1 character with `form` excluded, 9,180 without.**

- **`instagram.com` was not in the search blocklist** (`tracker/ingest/search.py`).
  One live `enrich 10` fetched four Instagram URLs and the prose floor measured
  **0 characters of prose** in every one — a reel has no sentence for the evidence
  gate to quote. Added with `threads.net` and `tiktok.com`. The 403 hosts are
  deliberately *not* blocklisted: they are permitted sources we simply cannot open
  yet, and this project keeps those visible for `--retry-failed` rather than
  disappearing them.

- **Installing the `[crawl]` extra made four tests fail, on some machines only**
  (`tests/conftest.py`, `tests/test_cli.py`). `import crawl4ai` pulls in a litellm
  fork that calls `load_dotenv()` at import time, so the developer's entire `.env`
  — search keys, provider pin, tunnel hostname and the API key itself — lands in
  `os.environ`. Neutralizing pydantic's `env_file` cannot help, because
  `os.environ` is always consulted: measured, `TRACKER_SERPER_API_KEY` absent
  before the import and present after. The autouse fixture's docstring already
  promised "no `.env` leakage" while stripping two variables by name; it now
  strips every `TRACKER_*`. And the two tests asserting the *missing*-extra
  message now hide the module explicitly instead of depending on the developer not
  having installed it — the same class of bug as the colour probes reading the
  developer's own database.

- **The tranche panel is a site plan, not a provenance ledger** (`tracker/blockcheck.py`,
  `tracker/export.py`, `app.js`). A block is a **section of a facility**, so which
  section it is comes first and its state is one of its attributes. The panel had it
  the other way round: rows sorted by `status`, arithmetic grouped by evidence tier.
  That answers "what do we believe", which is a question the rest of the drawer
  already answers, and it left Applied Digital's Polaris Forge reading as seven rows
  in status order when it is **four buildings**.

  Rows are now sections, in **identity order** — class then ordinal, never state —
  each saying what it delivers of what it holds:

  ```
  Building 2   also called Building 2 (ELN-02)     100 / 100 MW   Serving
  Building 3   also called Building 3 (ELN-03)       0 / 150 MW   Under construction
  Building 4   also called Building 4 (ELN-02 C)     0 / 150 MW   Under construction
  HPC Facility                                       0 / 100 MW   Under construction
  ```

  `delivering / held` is the distinction one `mw_planned` and one `mw_built` per
  campus cannot draw: a building under construction holds 150 MW and delivers none
  of it. The duplicate names are shown rather than hidden ("also called …") so the
  grouping can be checked instead of trusted, and `blockcheck.sections` computes it
  server-side because deciding that `Area II` is `Building 2` is a judgement.

  Two things it deliberately does not do. It **never picks between two confirmed
  capacities** — Hyperion's `Phase 1` at 2,000 MW beside `Phase 1 IT Load` at 1,500
  shows both and says they are two figures. And a section whose identity could not
  be settled says so rather than being filed under a guess. Only those two states
  take a hue; "four sources named this building" is said in words, because colour in
  this product means how much to believe a value or that a value is broken.

  Measured against the data first: **69% of blocks carry a capacity**, so
  `delivering / held` renders on most rows — but a parent string names another block
  only **8 times in 286**, so there is no hierarchy in this data to nest and building
  a tree would have been theatre.

- **A hedged figure reads as a hedged figure, on every surface** (`tracker/vocab.py`,
  `tracker/export.py`, `tracker/cli.py`, `app.js`). Fairwater's `mw_built` rests on
  *"Each exceeds 350 MW"* — a floor, stated across two sites — and every surface
  rendered it as a bare `350`. It now reads **`350+`**.

  A floor is a **suffix** rather than `≥350`, because that is how a reader outside
  this codebase writes "or more", and the floor is the case that matters most in
  this corpus. `~` and `≤` stay prefixes. The CLI and the console share the two
  affix tables, so notation cannot drift between them.

  Three things had to change before the number appeared at all:

  - **`exceeds` was not in the marker list** — the commonest hedge in this corpus,
    and the one under Fairwater's own figure. Also added: `exceeding`, `greater
    than`, `or more`, `under`, `below`, `at most`, `circa`, `estimated`. The list
    moved from `crawl` into `vocab` so the gate that *assigns* a bound and the
    surfaces that *display* one read one copy; writing this rule down twice is how
    `confidence.find_conflicts` became a third copy of another and started
    disagreeing with the other two on screen.
  - **Blocks had no bound at all.** A tranche carries no `claim_meta`, so there is
    no axis to read — but it does store the verbatim sentence, and `_mw_bound`
    derives one from that. Server-side, because the browser draws judgements and
    never makes them. Hyperion's `Phase 1` now reads `~400`.
  - **A stored `exact` falls back to the quote.** The `bound` axis reached 32% of
    claims, and everything extracted before `exceeds` existed says `exact` — so
    trusting the axis alone would keep reporting a floor as a point value until
    every row is re-read.

  `vocab.bound_from_quote` is **positional**, which closes a defect HANDOFF.md has
  carried: Hyperion's *"more than $50 billion ... up from the roughly $27 billion
  plan"* gave `approximate` to the $50B figure off the *other* number's hedge. Each
  figure now takes only a hedge within 32 characters of itself — a window measured
  against the two cases that decide it (gap 15 must match, gap 52 must not) rather
  than picked — and a stated direction outranks a stated imprecision, so *"more than
  approximately 350"* is a floor and not an estimate. The ingest gate is left
  non-positional on purpose: it is never given the figure, and that is what stops a
  refused axis from costing a value.

- **`tracker enrich <id>` did nothing at all on most projects, after fetching
  every archive sitemap to find that out** (`tracker/cli.py`,
  `tracker/ingest/enrich.py`). Two ordering defects, one symptom.

  `--target` defaulted to **9**, and `run` checks it *before* its first round. So
  on any project already holding 9+ of the 12 tracked fields — which is most of
  the good ones — `enrich 10` broke out immediately: no queue, no retry, no
  search, no refresh, no extraction. It reported `reached the 9-field target`,
  which reads as an accomplishment rather than as a refusal to work. That target
  is a *budget-sharing* rule — its own docstring says it leaves "the rest of a
  shared budget for the next project" — and there is no next project when you
  name one. Naming ids now means **no target**, i.e. exhaust the row, while
  `--select`/`--all` keep 9 to spread a shared budget. `--target 12` / `--target
  0` still override, and the first-round message now says plainly that nothing
  was harvested and how to change it.

  Worse, `run_many` swept all 22 configured sitemaps **before** anything asked
  whether a single project needed them — ~30 HTTP requests, then an immediate
  decline. The sweep is now conditional on some project actually reaching its
  harvesters (`will_harvest`, kept beside the loop's own break conditions so the
  two cannot drift apart).

  Measured on Hyperion (#10), same command both times: **0 articles read → 25**,
  behind 3 Serper queries and 23 mined Wikipedia references.

- **The search blocklist matched substrings, and `"x.com"` blocked every
  `equinix.com` URL** (`tracker/ingest/search.py`). `is_useful_host` tested
  `skip in host+path`, so a top-five operator whose newsroom already answers 403
  — search was the one path to its coverage — was silently unreachable, along
  with xilinx.com, spacex.com and anything else ending in those letters. Domains
  now match on label boundaries (`host == entry` or `host.endswith("." + entry)`),
  with `bloomberg.com/profile` carried as the one host+path prefix rule.
  Regression-tested against equinix.com, spacex.com, and a Bloomberg article URL.

- **`datacenters.atmeta.com` classified as `general_media`** (`seed/feeds.toml`).
  Meta's dedicated data-center site — the top search result for a Meta campus,
  one page per campus plus a news archive — was weight 1, ranking the operator's
  own page below the trade press that rewrote it. Added as a `company = "Meta"`
  newsroom sitemap (robots.txt allows crawling and advertises the sitemap,
  verified live), which makes it `company_filing` weight 3, matchable on
  locality alone, and sweepable by `sync --deep`.

- **Every URL `tracker queue` printed was a prefix of a real one** (`tracker/cli.py`).
  The column was `url[:60]`, which looked tidy and was the most damaging thing in
  the output: the link on screen 404'd in a browser and matched nothing in `--drop
  --url`, which is the only handle the command offered. A queue whose links all
  fail is a queue nobody trusts. Whole URLs now, with a row id beside them that
  cannot be mistaken for a link and that `--drop --id` takes, plus `--feed` to work
  one source at a time and newest-first ordering, because a queue is read by a
  person deciding what is worth a crawl while the crawl drains oldest-first.

- **`tracker logic resolve --llm` spent most of its budget on questions no edit
  could answer** (`tracker/logic.py`, `tracker/cli.py`). A live run read as twelve
  refusals before a single decision, and both causes were ours.

  Eleven of the sixteen rules offer no action on purpose — a phase enum arguing
  with a campus that is half energised is a contradiction in the schema, not in
  the data — and `decide` can only ever answer "nothing to choose between" for
  them. That was 174 of 283 findings, and with the queue ordered by project id the
  first `--limit 30` was almost entirely made of them. They are now counted and
  reported in one line, and the limit is a budget for calls that can act.

  The rest were duplicates: two `risk` rows for one obstacle produce two identical
  findings, and the action offered for one closes both.

- **The triage prompt was shown the wrong page, and the model correctly said so**
  (`tracker/logic.py`). A finding about an open `grid_capacity` obstacle on a
  finished power track declares `fields=("blocker",)`, so the evidence assembled
  for the model was one provenance quote behind a derived string — a sentence
  about something else. The model read it and answered "the provided quote
  addresses grid service approval, not the turbines", which looked like a stubborn
  model and was a prompt with the wrong page open. Findings now carry `subjects`
  (`risk:water`, `track:permits`, `event:energized:2027-06-01`) and the context is
  assembled from them: the obstacle with its own quote and source, the milestone
  with its date and the sentence that reported it. The declines that follow are
  now substantive — "the noise complaint was first seen after the permit was
  approved" — so they are printed in full rather than clipped at 90 characters.

- **The console served a stylesheet whose imported layers were unversioned**
  (`tracker/webui/assets.py`, `server.py`). `stamp` puts a version token on every
  URL the *page* references and did nothing for the twelve files `styles.css`
  itself pulls in with `@import`, so a browser or an edge cache could hold one
  layer from last month behind a parent that looked current. The visible symptom
  was the form layer missing: every dropdown fell back to a native control with
  the custom chevron still drawn beside it, and the switches rendered as bare
  buttons. Stylesheets are now served with their imports inlined and relative
  `url(...)` references re-anchored, and a parent's token covers every file it
  imports — so editing a layer changes the parent's URL, which is the whole
  mechanism. It also removes twelve serial round-trips, since an `@import` is
  discovered only after its parent has been parsed.

- **`_walk` dropped a command the moment it grew a subcommand**
  (`tracker/webui/catalog.py`). The catalog skipped any group and recursed into
  it, which was right while every group was only a namespace. `duplicates`,
  `audit` and `risks` all run on their own, and all three vanished from the
  console's palette the day they gained a subcommand.

- **Becoming a group cost four commands their `--help`** (`tracker/cli.py`).
  Typer takes a group's help text from `Typer(help=...)` when that is given and
  from the callback's docstring when it is not, so passing a one-line summary
  replaced the full explanation every other command in this CLI prints.
  `tracker duplicates --help` said eleven words and stopped. The four invokable
  groups no longer pass `help=`, which also restores the top-level listing to
  each docstring's own first line.

  Each group's prose now opens by saying what the *bare* form does, because the
  usage line reads `[OPTIONS] COMMAND [ARGS]...` and implies a subcommand is
  required — for these four it is not. Three tests pin all of it: the
  explanation survives, the bare-form sentence is present, and every subcommand's
  help is more than a restatement of its own name.

- **A stored number could outlive the claim that produced it, unseen**
  (`tracker/logic.py`). Two new free rules, `value_above_its_evidence` and
  `value_without_evidence`, ask whether a stored scalar agrees with the citations
  under it — as opposed to `logic check`'s usual question, whether a row's fields
  agree with each other.

  **Stargate Abilene is why.** The row read `mw_built = 1200` while the only
  `mw_built` claim on it was a well-quoted **200**. Both "1.2 GW" quotes had since
  been re-extracted as `mw_planned`, correctly — committed capacity is not
  energised capacity — but `mw_built` merges by MAX and `_resolve` counts the
  stored value among its own candidates, **so MAX can never come back down**. The
  figure outlived its claim by 1,000 MW, against a ~0.4 GW satellite read and the
  project's own `phase-1` block of 200 MW serving.

  `check_collisions` already reports `stored_disagrees` — the row drifted from its
  sources — but only *inside a collision*, and a collision needs two claims on one
  field to compare. **One claim and a row that disagrees with it was invisible**,
  which is the cheapest shape the error can take. Measured live: 226 collisions, 4
  flagged, and Abilene's 1,000 MW not among them.

  Both rules consult the **block rollup** as well as the claims, because
  `blocks.reconcile` deliberately raises a campus scalar to the sum of its
  tranches; the first cut ignored it and reported 28 rows behaving exactly as
  designed. Restricted to money and megawatts, where an unsupported figure
  misstates `tracker capex` and the national totals rather than one row. WARNING,
  not ERROR — nothing here is arithmetically impossible, so it is a question for a
  person. On the live database: **5 and 22 findings across 20 of 207 projects.**

- **A row's disclosures could outlive the claims they describe**
  (`tracker/upsert.py`). `recompute_from_sources` computed the derived note lines
  and discarded them — `_derived` was deliberately unused. It is the shared
  re-derive path for `tracker merge` and for `logic resolve` repairs, so after
  either one a row's values moved and the prose explaining them did not: a
  conflict disclosure naming two sources could outlive the disagreement, or the
  merge that folded it.

  Wiring it to `_merge_notes` took one piece of care. Derived lines are rebuilt
  wholesale, and two of them describe the *ingest* rather than the claims — which
  identity was routed here, and which existing row this one might duplicate.
  Neither is recoverable from the row (`duplicate_of` is not a column, so that
  note is the **only** record that the identity question is open) and a recompute
  has no ingest record to regenerate them from, so rebuilding wholesale would have
  deleted both. `_INGEST_ONLY_NOTES` names them and `preserve_derived` carries
  them across. Live database: 39 projects hold a duplicate proposal and one holds
  a routed-here note, so the path is load-bearing rather than defensive.

- **A citation that does not exist could set values** (`tracker/upsert.py`,
  `tracker/blocks.py`). `confidence.compute` already dropped placeholder URLs
  before weighting, and the comment there names the row that motivated it. That
  fix stopped at the **score** and left the **values** alone — the more dangerous
  half. A placeholder carries whatever `source_type` the seed file gave it, and
  `sample-projects.json` types them `company_filing`: **weight 3, the heaviest in
  the system, on a URL that does not exist.**

  Observed live on Fairwater (#1), where the placeholder was source 1, created in
  the same second as the project, and took every identity field on FILL_ONLY's
  first-seen-never-overwritten rule.

  **Demoted, not dropped.** `--allow-placeholders` exists so the shipped seed file
  can smoke-test the pipeline, and a claim-less source makes that produce empty
  rows. Demotion instead marks the claim 待确认, which routes it through a rule
  `resolve` already applies to every policy at once: unconfirmed claims are
  discarded outright the moment any confirmed claim exists. That covers the
  `phase` ladder, which ranks by progression and ignores weight — so zeroing the
  weight alone would not have saved it. A placeholder's "quote" is literally the
  instruction to go and paste one, so `confirmed=False` is not a special case, it
  is the truth about it.

  Three places, not one. `claims_by_field` for field claims;  `blocks_by_key` for
  the same hole at block level, where the **sort** is demoted too and not just the
  claim weight, because `label`/`parent` are never resolved by weight —
  `labels.setdefault` gives them to whichever source is seen first; and
  `_conflict_notes`, which did not apply the 待确认 rule `resolve` does, so a claim
  the engine had already discarded was still disclosed as a rival. #1's note read
  `conflict phase: 'construction' (company_filing) vs 'operational'
  (general_media); kept higher-weighted value` — crediting a URL that does not
  exist, and describing a contest that never happened on either count.

  Seven regression tests, all failing at the previous commit except the two
  pinning the contract that must not move: a placeholder on its own still
  populates its row. Values already written are untouched — identity fields are
  FILL_ONLY and stay put; purging the three stored placeholder citations is step 2
  of `docs/placeholder-remediation-plan.md`.

- **A tunnel that had not reconnected was reported as a database failure**
  (`app.js`). Restarting a published console briefly takes the tunnel down; a tab
  left open then fetched `/api/dataset`, got **Cloudflare's own 502 HTML page**,
  and the console rendered it under the heading "The console could not read the
  database" with the provider's entire error document dumped into the message
  area. Two false statements at once — the database was fine and the console had
  never answered at all. A non-JSON body is no longer taken as an error message,
  502/503/504 and an outright network failure now say *"The console is not
  answering — nothing is wrong with the data, this page just cannot reach the
  server"* with a retry button, and only a real server-side error keeps the
  database wording. Observed live on a restart of the published console.

- **`logic.review` could spend without a number anybody chose.** `read_limit=None`
  meant "unlimited", tolerable only while the extractor was set exclusively by
  `--read N`. The new `--audit` flag broke that invariant: an `--audit 20` run
  silently started contradiction-reading *every* row in the database on its way
  to the audit — caught live after ~10 wasted calls. `None` now means **none**:
  every model call needs an explicit limit, and a regression test holds the line.

- **`tracker capex --json` crashed.** The payload read `p.h200_equivalent` off
  `capex.Position`, which has no such field — every JSON invocation died with an
  `AttributeError`. The column is now derived from the position's planned MW via
  `compute.h200_equivalent`, the same unit conversion the per-project column
  uses, and a regression test parses the output.

- **`logic resolve` could destroy correct data to satisfy a coarse `phase` enum.**
  Three of its operator edits — `_drop_energized`, `_set_phase_operational` and
  `_built_equals_planned` — answered a contradiction by rewriting the row, and
  `--llm` could apply any of them unattended.

  The contradictions they hung off are largely artefacts of the schema rather than
  faults in the data. A modern campus is several states at once: measured on the
  live database, **28 projects are partly built, 15 are `construction` with
  megawatts already live, and 12 have power energised while construction is
  mid-track.** One `phase` enum cannot describe that, so
  `energized_but_not_operational` (19 findings) and
  `operational_without_built_capacity` (7) were mostly the schema complaining about
  itself — and the remedies were severe. `_drop_energized` deleted a real, cited
  energisation milestone, the most informative event type in the dataset.
  `_built_equals_planned` asserted a whole campus was energised because one phase
  was. `_set_phase_operational` marked a campus finished while most of it was still
  being built.

  Those two findings now offer no edit at all — accept or skip, which is the honest
  set of choices — and `past_its_own_date` keeps only the defensible half (clear a
  stale date; do not declare the campus operational). **73 of the 148 findings can
  no longer be auto-edited**; the 75 that remain are ones where an edit really does
  answer the question. Verified against a copy of the live database: a full
  `logic resolve --auto --apply` now leaves all 67 energisation milestones intact.

  A test locks it in, because the removed one-liners are convenient enough to come
  back by accident. The real repair — representing a campus as capacity blocks so
  these states can be *recorded* rather than flagged — is the work this is stage 0
  of.

- **A restart could not dislodge a stale front end.** Static files were served at
  bare URLs — `/static/app.js`, no version — with `Cache-Control: no-cache`. That
  is correct and it is not sufficient: a browser holding the file, or a CDN edge in
  front of a published console, goes on serving last week's page however many times
  the server restarts. The failure is silent, because the page still loads. It cost
  a round trip to establish that a rebuilt panel and a rewritten animation had in
  fact shipped and were simply not being fetched.

  `assets.stamp` now rewrites every `/static/...` reference in `index.html` to
  carry a token derived from the file's mtime and size, so **a changed file is a
  different URL** and nothing anywhere can serve the old bytes. The page itself is
  `no-store`, so new tokens always arrive.

  That also fixed the opposite problem. `no-cache` with no `ETag` meant every page
  load re-downloaded roughly three megabytes of vendored JavaScript, because there
  was no validator to make a conditional request with. A request carrying the
  current token is now answered `immutable, max-age=1y`; a bare or stale token
  still gets `no-cache`. `immutable` is only safe *because* the URL changes — which
  is exactly the objection the previous comment raised against it.

- **The evidence gate was discarding correct values over cosmetic edits to the
  quote.** `enrich` logged `evidence quote for 'mw_planned' is not in the article;
  ignoring` on real, well-sourced figures.

  Measured over 131 evidence quotes from 8 cached articles: 33 failed exact
  containment, and the dominant cause was not fabrication but the model resolving
  references while it quotes — the article says "The campus is a single building
  comprising two data halls that serve as a 16.5 MW data center" and the model
  writes "The *Austin* campus is a single building…". One word substituted, the
  whole citation rejected, the capacity lost.

  `_verbatim_run` now finds the longest stretch of the quote genuinely present in
  the article and stores **the article's own words for that stretch**, never the
  model's edit — then widens it to the enclosing sentence, because one observed run
  stopped at "…the offering was $" where the source wrapped a line inside the
  figure, leaving a real quote that no longer evidenced the value it was cited for.
  Floors of 40 characters and 50% of the quote were tuned against a negative
  control testing every sampled quote against an unrelated article; nothing
  crossed. Acceptance **75% → 95%, zero false positives**.

  The guarantee is unchanged: `_stated_in` runs against the stored text, so a value
  must still be asserted by a sentence somebody published. Risk quotes take the
  same path, with the category check applied to the recovered text.

- **Closing a tab mid-run printed two tracebacks**, and over a Cloudflare tunnel
  that is ordinary rather than rare: the edge drops idle connections and the
  browser's EventSource silently reconnects, so one crawl produces several.

  The cause was platform. Windows raises `ConnectionAbortedError` (WinError 10053)
  where POSIX raises `BrokenPipeError` or `ConnectionResetError`, and the SSE
  handler caught only the latter two — so on the platform this runs on it caught
  nothing. All four are subclasses of `ConnectionError`; that is what is caught
  now, in `_stream`, `do_GET` and `do_POST`.

  The second traceback was the apology failing: the catch-all handler tried to
  send a 500 down the same dead socket, raised again from inside an `except`
  block, and escaped to socketserver. `_error` now tolerates a peer that has
  already gone, and the `ConnectionError` clause sits ahead of the catch-all so it
  never gets that far.

  Verified over a live tunnel — attach to a run's stream, hang up mid-flight: the
  run completes, the console stays healthy, the log stays silent.

- **A Census geocode was rendered as a green, weight-3 official citation.** The
  place-code lookup `ingest geo` uses is served from a `.gov` host, so
  `classify_source_type` files it as `government_doc` — and the drawer then shows
  "a government document supports this project" for a county and a pair of
  coordinates nobody wrote about the campus. 158 of 509 citations are this.

  The scores were never affected, which is worth stating because it was the first
  thing checked: corroboration is counted over `KEY_FIELDS` and a geocode claims
  none of them, so re-scoring every project with the Census sources removed moves
  **0 of 221**. It was only ever a label, so it is fixed as a label — the chip
  reads "reference data — corroborates nothing" for any `derived:` extractor. A
  migration to re-tag rows would have been a lot of moving parts for a word.

- **A wide table in the run log came out shredded.** Rich lays its tables out at
  a fixed `COLUMNS` (160) and draws them with `+-|` characters, so the column
  positions are baked into the text. The log pane was `white-space: pre-wrap`,
  and at a measured 815px — about 113 characters — every 132-character row of
  `tracker list` folded onto a second line and the borders stopped lining up with
  the cells. There is no pane width but 160 characters at which wrapping works,
  so the pane no longer wraps: it scrolls sideways, which is what a terminal
  emulator does, and the scroll is bounded because Rich never emits a line wider
  than `COLUMNS`. Each line is `width: max-content` so a reversed or
  background-coloured run paints its whole width instead of being clipped at the
  pane edge. The page still never scrolls sideways, at 1280px or at 390px.

  A `wrap` toggle sits in the log's corner for the other half of the output —
  `gaps` notes and refusal messages are prose Rich has already wrapped, and
  reading those by scrolling is worse than reading them reflowed. Off by default:
  the tables are the case that breaks rather than merely inconveniences.

- **`tracker cloudflare` failed behind a proxy**, which on the machine it was
  built for meant three times in four. cloudflared builds its own
  `http.Transport` for the one request that asks Cloudflare for a quick tunnel,
  and a zero-value Transport has no proxy function — so that request ignores
  `HTTPS_PROXY` however it is set, while curl, pip and the browser all work.
  Measured against `api.trycloudflare.com` over an hour: 3.8s to 28s direct
  depending on the minute, a steady ~4s through the proxy, against a fixed client
  budget of about ten seconds. The result was `context deadline exceeded` and no
  way to act on it.

  The console now starts a loopback relay, points cloudflared's `--quick-service`
  at it, and forwards that request through the proxy — 4.1s, measured, where the
  direct attempt had just timed out. The proxy is taken from the environment or,
  on Windows, from `Internet Settings`, which is where Windows applications look
  and Go does not. `--proxy` forces one, `--no-proxy` opts out, `--check` reports
  which was found. The relay is not a general proxy: the upstream host is a
  constant, only the path travels, an absolute request URI is refused, and it
  closes with the tunnel.

  Attempts are also retried three times, because the underlying failure is a
  latency race rather than a refusal — the same request measured 3.8s and 28s an
  hour apart. And when it does give up, the message now names the two things that
  help instead of dumping the log: a proxy, or a named tunnel, which never calls
  that endpoint at all.

- **A failed quick tunnel was reported as a working public URL.** cloudflared's
  timeout message contains `Post "https://api.trycloudflare.com/tunnel": context
  deadline exceeded`, the hostname pattern matched the API host inside it, and the
  console printed `public: https://api.trycloudflare.com` — a link to Cloudflare's
  API, handed over as the operator's console. The pattern now excludes `api.`, and
  a "failed to request quick Tunnel" line ends the wait immediately with the real
  reason instead of timing out sixty seconds later with a vague one. Observed
  live; the request itself is transient and succeeded on the next attempt.

### Added

- **A Capex view in the console**, and the duplicate review that belongs beside
  it. `tracker capex` answers the question the site-keyed database cannot — how
  much capacity each end customer has in flight — and the console had no
  equivalent. The view carries the whole thing: the coverage banner saying what
  fraction of projects it can speak for, the buyer table with MW-by-year, at-risk
  and slipped columns, the `*` marker wherever attribution came from ownership
  rather than a cited tenant, the suspect-attribution list, and both honesty
  footers (how much is attributed; every figure is a floor).

  The duplicate review sits on that page rather than under Coverage because
  `capex.py` makes the argument itself: a row stored twice is a nuisance in a site
  listing and a wrong number the moment anything groups by buyer — Abilene was in
  the database four times, so 1.2 GW was counted four times against OpenAI. The
  repair belongs next to the figure it corrupts. Groups appear with their
  candidate rows side by side (capacity, citation count, dates), a radio picks the
  survivor, and the merge runs through the ordinary `/api/run` path rather than a
  bespoke route — one execution path, one lock, one audit log. Deciding which of
  four rows survives by eye is the one thing a browser genuinely does better than
  the CLI.

- **A `DESTRUCTIVE` gate in the console catalog, on its own axis from cost.**
  `tracker merge` permanently deletes project rows and was in neither
  `LLM_COMMANDS` nor `BLOCKED`, so a misplaced click ran it with no confirmation
  at all. It now needs its name typed back, the same ritual `sync` uses for a
  different loss — reporting a merge as "spends LLM tokens" would simply be false,
  which is why `cost` and `destroys` are separate fields rather than one enum. The
  check is on the command *name* and never on its flags: a gate that reads
  arguments is a gate with a bypass in it, and `--dry-run` must not be the thing
  standing between a click and a deletion.

- **`ingest edgar` priced.** It spends one LLM call per filing and shipped outside
  `LLM_COMMANDS`, so it ran from the console without the confirmation
  `ingest crawl` has. Same mechanism, cheaper failure, one line.

- **A distinct label for the second cause of 待确认.** Two very different things
  reach that tier and they need opposite work: nothing quotable backs the value
  (find another source), or the quote is real and the figure belongs to a
  programme rather than this site (correct it — searching would find a citation
  and it would still be wrong). The console reads the disclosure the ingest path
  already wrote into `project.notes`, keyed on `crawl.SCALE_NOTE_MARKER`, and
  shows it as a red "not this site's figure" chip with the recorded sentence. Read
  back rather than recomputed in the browser, which would sometimes accuse a
  figure no gate ever demoted. Six projects in the live database carry one.

- **Variadic positionals in the console catalog.** `merge` takes any number of ids
  as bare arguments, which click models as `nargs=-1` rather than as a `multiple`
  option; reading only `multiple` refused the list, so the Duplicates card could
  never have folded more than one row.

- **A plausibility ceiling on `investment_usd` against `mw_planned`**
  (`crawl._implausible_investment`, $50M/MW). The evidence gate can only confirm
  that a figure was quoted in the article, not that it is *this project's*
  figure — an article about one 1,167 MW campus quoting "OpenAI's $500 billion
  Stargate" verifies fine and would otherwise store the programme total as the
  site's own investment. The threshold was read off the live distribution rather
  than assumed: 41 projects citing both figures cluster under $23.3M/MW with
  nothing until $83.3M+, so it sits in a real gap. A figure over the ceiling is
  demoted to 待确认 rather than dropped, the same treatment migration 0006 gives
  any value the gate can't otherwise verify.

- **`dedup.looks_like_the_same_site`, `company_parts`, `shares_a_party`,
  `distinctive_name_tokens`**: recognise when two rows in one locality are
  probably one campus stored under different company names — a builder, a
  landlord and a tenant each producing their own `dedup_key`. Measured: the
  Abilene Stargate campus existed four times (Crusoe, Oracle, OpenAI,
  "OpenAI/Oracle"), each correctly keyed and each carrying the full 1.2 GW, which
  is exactly what made `tracker capex` overcount before this. Locality alone is
  not the test — Ashburn alone holds fourteen genuinely distinct projects — so a
  match requires either a shared company token or a distinctive shared name
  token once generic industry words and the locality itself are discounted.
  `upsert._find_duplicate_candidate` now also scans same-locality neighbours
  through this check; like every other dedup signal here, a match proposes a
  review candidate and never merges automatically.

- **`tracker ingest edgar`**: SEC filings as a source (`tracker/ingest/edgar.py`).
  Every other source here is somebody's website, and the good ones increasingly
  answer 403 to anything that is not a browser; a filing is a legal obligation to
  publish, served from a government host with a documented rate limit instead of a
  bot filter. Filings are also where the fields this project covers worst actually
  live — investment in the cash-flow statement, in-service dates in MD&A, the end
  customer in the lease footnotes. Precision comes from scoping EDGAR full-text
  search by CIK rather than by phrase (unscoped, "data center campus" returns
  1,066 hits led by shell companies); a 369,000-character 10-Q is reduced by
  scoring paragraphs on evidence density and keeping the best ~6% with their
  neighbours, rather than truncated head-and-tail as a news article would be; and
  an 8-K exhibit that is actually a credit agreement is dropped before it costs a
  call, by legal-vocabulary density (0.3 for a 10-Q, 20.1 for a financing
  exhibit). The module only ever produces article text — the selected section is
  written into the same cache `discover.cache_feed_text` writes to, and `crawl.run`
  reads and extracts it exactly as it would a news article. New
  `seed/edgar-companies.toml` (company name, CIK, `kind`) drives which filings are
  read and doubles as the end-user classification `tracker capex` uses. Needs
  `TRACKER_USER_AGENT` set to a real contact; the command refuses to start on the
  shipped placeholder rather than collect a run's worth of 403s.

- **`tracker capex`**: capacity and spend rolled up by the company actually buying
  it, not the site building it (`tracker/capex.py`). The database is keyed on
  `(operator, locality, state)`; much hyperscaler capacity is built by wholesale
  developers and leased, so the operator on a building is often not the tenant.
  Attribution is a named tenant where a source gives one (folded through
  `dedup.customer_key` so Meta/Facebook are one buyer), otherwise the operator
  itself where the operator is a known end user (from `edgar-companies.toml`'s
  `kind`, plus a short hard-coded list of private companies — OpenAI, xAI,
  Anthropic and others — that file nothing with the SEC and would otherwise be
  invisible), otherwise an explicit unattributed row rather than a silent drop.
  Every figure is a floor: a project whose capacity nobody has cited contributes
  zero. The footer states what fraction of projects the rollup can actually speak
  for, flags projects that name a tracked operator as their own customer
  (usually an extraction error, not a lease — never auto-corrected, only flagged,
  for the same reason `dedup` refuses to auto-merge across granularity), and
  flags likely duplicate rows for one physical site stored under a builder's name
  and a tenant's name both. Never infers a tenant: who signed a lease is a fact
  with a documented answer, and `tracker infer` exists to keep judgement and fact
  apart.

- **`dedup.is_undisclosed`**: recognises when a `customer` value hedges rather
  than names anybody — "a Fortune 100 technology company", "publicly-traded
  global enterprise" — so `tracker capex` doesn't count four hedges as four
  distinct one-project tenants. Matched on live data: 4 of 12 populated `customer`
  values were this shape.

- **Five feeds added to break a single-outlet dependency**
  (`bisnow-datacenter`, `constructiondive`, `semianalysis`, `qts-newsroom`,
  `coreweave-blog`, and others in `seed/feeds.toml`). Measured before adding: 130
  of ~180 editorial citations came from one domain, capping 109 of 124 projects
  below confidence 3 (`confidence.compute` requires two independent registrable
  domains). Each entry's match count is what `discover` actually saw on a real
  poll, not an estimate; `coreweave-blog` and `openai-blog` are deliberately not
  `topic_implied`, since their feeds are mostly product news that would otherwise
  queue GPU benchmarks as data center articles.

- **`discover.cache_feed_text`**: when a feed syndicates the full article body
  (RSS `content:encoded`, Atom `<content>`) rather than a teaser, the body is
  written straight into the article cache and the crawl phase never has to
  request the page. Several outlets — the state nonprofit newsrooms among them —
  serve their feed freely and then answer 403 to any non-browser request for the
  article itself; every one of those articles was previously unreadable. Not a
  bypass: nothing is fetched that the publisher did not hand over, and it's the
  syndication feed used for the purpose a syndication feed exists for. A short-body
  guard (`MIN_USEFUL_CHARS`, the same floor the fetcher itself uses) stops a
  summary-only feed from caching a teaser as though it were the article, and an
  existing cache entry is never overwritten, since a real fetch is more complete
  than a feed excerpt. `tracker discover` and `tracker sync` both report `bodies
  from feed` in their counts now.

- **The console on a phone.** It worked and was miserable: at 490px the sticky
  header took 15% of the screen, the filter card was 558px tall, and the first
  data row sat at y=1137 behind a table showing 321px of a 2112px grid. Below
  720px the table is now a card list — thirteen columns has no good phone form,
  and shrinking the type to force one is worse than changing shape. The header
  drops to a logo and a scrollable view strip, filters collapse behind a count,
  the map takes 60vh and the `compact` mode `dc-map` already had, and the intro
  prose, coverage strip and tier legend step aside (all three are in Help). 940px
  of chrome above the first card became 355px. Coarse pointers get 36px targets
  regardless of width.

- **A Help view.** The three ideas that make the rest legible — evidence tiers
  with the live swatches rather than a picture of them, the five tracks and why
  power is never inferred, confidence 0–3 — plus what each view is for, what
  costs money, and the keyboard. Deliberately does not repeat the README, so the
  two cannot disagree.

- **Colour in the run log.** `runner.py` set `NO_COLOR=1` and `TERM=dumb`, which
  threw away the CLI's own signalling at the one moment someone is reading the
  output. Now forced on and parsed back out of the ANSI stream into styled spans
  (`static/ansi.js`), on a fixed dark terminal surface in both themes — amber on
  cream is a different colour and barely legible, so this is the one surface that
  does not follow the page.

  `FORCE_COLOR=1` alone was not enough, and failed silently: Rich honours it,
  then takes the Windows branch of `_detect_color_system`, finds `legacy_windows`
  and picks `ColorSystem.WINDOWS`, which paints by calling the console API rather
  than writing escapes — down a pipe that API does nothing and the markup is
  simply stripped. `cli._forced_colour` names an ANSI dialect and turns legacy
  mode off, which fixes it for anyone piping this on Windows, not only for the
  console. `NO_COLOR` still wins, per no-color.org.

- **Zoom and pan on the map.** Wheel, drag, and +/−/reset. Geography scales;
  **the marks deliberately do not**. Scaling the bubbles too is the obvious
  implementation and the wrong one — the reason to zoom this map is that a dozen
  Northern Virginia projects sit on top of each other, and bubbles that grow with
  the map stay exactly as overlapped. Button-driven zoom eases in CSS; wheel and
  drag stay instant, because a transition on a continuous gesture reads as lag.

- **`tracker ingest crawl --url URL`**, repeatable, beside the existing
  `--urls FILE`. Reading one link no longer means writing a file first. The
  console's Queue view uses it for a per-article Crawl button, two-step rather
  than typing the command name: that ceremony is proportionate to 25 LLM calls
  and absurd for one. The server-side rule is unchanged — the UI supplies the
  confirmation only after the operator has confirmed. `catalog.build_argv` learned
  repeatable flags, reading click's own `multiple` rather than keeping a list, and
  refuses a list anywhere the CLI takes a single value.

- **`docs/`** — `architecture.md` (how the CLI, database and console fit
  together; no English equivalent existed), `README.md` as an index that says
  which documents you can skip, and the two Chinese documents `guide.zh-CN.md`
  and `architecture.zh-CN.md`. No English `guide.md`: the root README already is
  one, and two documents over the same ground is how one of them becomes wrong.

- **`tracker serve --tunnel`** publishes the console through a Cloudflare quick
  tunnel, and **refuses to start without `TRACKER_CONSOLE_PASSWORD`**. Refusing
  rather than warning is the point: a warning scrolls past, and there is no safe
  reading of "published and open" in front of a process that runs commands.

  The gate (`webui/auth.py`) is not localhost-grade. Everything is behind it —
  before signing in the whole site is one self-contained login page and every API
  route is 401, so not even the frontend is served. Constant-time comparison.
  Session tokens are random, server-side and revocable; the cookie is `HttpOnly`
  and `SameSite=Lax`, which is what actually stops another site POSTing to
  `/api/run`, with an Origin check behind it. Eight failures locks one client for
  15 minutes and **forty across all clients locks the gate** — per-IP limiting
  alone is the wrong shape against a published URL, where an attacker rotates
  addresses. That global limit is what makes a short password safe: 40 attempts
  per 15 minutes is ~3,800 a day against a 36⁷ keyspace, or about 57 million
  years.

  `find_cloudflared` prefers a real executable over npm's `.CMD` shim, which
  swallowed both stdout and the exit status, and checks the binary actually runs
  before starting a tunnel. Found the hard way: npm's postinstall had left a
  7.9 MB `cloudflared.exe` where the real one is 54 MB, and every launch died with
  WinError 193 and no output at all.

- **Honest density in the projects table.** It read as empty — 653 of the cells
  were dashes — because the default columns included fields that are legitimately
  null on most rows. Columns are now **ordered by their measured coverage** from
  `gaps.measure()`, defaulting to those above 50% with the rest one switch away
  and the switch saying how many it is hiding. Self-maintaining: as coverage
  improves, columns promote themselves. Visible cells went from ~46% populated to
  95%, with nothing hidden and no figure massaged.

  Alongside it: a real per-row `9/12`, a coverage strip carrying the three best
  *and* three worst fields with true numerators and denominators, and a distinct
  style for a null that is empty *correctly* (`mw_built` before ground is broken)
  versus one that is simply unknown — `gaps.for_project` already drew that line
  and nothing was reading it. 61 of 653 empty cells turn out to be the former.

- **Motion**, on Meridian's own tokens rather than hand-written curves: staggered
  row entrance capped at twelve, drawer scrim fade, track segments filling left to
  right, coverage bars growing from zero, log lines fading in, and header totals
  counting up on first arrival only — a number that re-animates on every keystroke
  is noise. Everything is a keyframe or a transition so `base.css`'s global
  `prefers-reduced-motion` rule reaches all of it; the count-up is the one timer
  and checks the query itself.

- **`tracker serve`** and `tracker/webui/` — a local console on 127.0.0.1 that
  reads the database live and can run the CLI. Six views (Projects, Map, Queue,
  Coverage, Commands, Runs) built from the Meridian design system, ported from a
  Claude Design mockup. Distinct from `tracker export html`, which stays: the
  export is one emailable file frozen at write time, this is a server.

  The runner is the security boundary and is deliberately narrow. `POST /api/run`
  takes a command name and a flag object, validates both against a catalog
  introspected from Typer, and builds an argv **list** — no shell, so `;` and
  backticks are inert, and an unknown flag is an error rather than something
  passed through. `--db` is injected by the server rather than accepted from the
  request, so a run cannot be pointed at another database and cannot silently
  resolve a default from its working directory. The five LLM-spending commands
  require their own name typed back. One run at a time, because SQLite takes one
  writer and the second would die partway through having already paid for its
  calls. `--no-run` serves the views without the runner.

  No network requests at all: React, htm, d3, topojson, three.js, Lucide, the
  Census boundary TopoJSON and three OFL webfonts are vendored (3 MB, flattened
  because `.gitignore` carries unanchored `dist/` and `build/` rules), and the
  server sends `default-src 'self'`. No build step and no `package.json` — the
  Meridian bundle is already compiled to `React.createElement` and `htm` supplies
  the templates.

  Run history is files, not a table: `data/runs/<id>.jsonl` plus an index. A
  command's stdout is operational exhaust with a different lifetime from the
  tracked data, and the schema is not the place for it. "Projects changed" is
  counted by comparing `updated_at` across the run rather than diffed, because
  field-level history does not exist and a count that is true beats a
  reconstruction.

- **`source.quotes`** (migration `0007_source_quotes.sql`) and
  **`gaps.provenance()`** — the sentence behind each individual value, not one
  excerpt per source. `evidence_gate` always computed the pairing; `_excerpt()`
  then collapsed it and threw the association away, so `tracker show` printed the
  same paragraph under all twelve fields. `provenance()` returns the tier, the
  quote, whether that quote is the field's own or the source excerpt falling back,
  and which citation it came from. It reuses `upsert.claims_by_field()` so the
  quote comes from the source whose value actually won the merge — for a contested
  `mw_planned`, quoting the strongest *tier* would print a sentence stating a
  number the row does not hold. `basis()` is now the tier half of it, so there is
  one definition rather than two that can drift. `tracker export json` gains `prov`
  and per-source `quotes`; schema tag `tracker/4`.

- **A `defaulted` provenance tier.** `phase` is NOT NULL and falls back to
  `announced` when no source states one; reporting that as 待确认 asserted a source
  had claimed it and failed to prove it. 37 values on the live database were
  mislabelled that way. `tracker show` renders it quietly rather than in red.

- `tracker/required.py` — the required-project matching extracted from
  `tracker verify` so the console and the command cannot disagree about what
  "present" means.

- Project scaffold: `pyproject.toml` (`dc-tracker`, console script `tracker`),
  `.gitignore`, `.gitattributes`, `.editorconfig`, `.env.example`,
  `requirements.lock` (pinned transitive set; there is no uv/poetry here).
- Schema: `project`, `source`, `event`, `ingest_url`. Defined authoritatively in
  `migrations/*.sql`, mirrored by `tracker/models.py`, with
  `tests/test_db.py::test_models_match_migrations` failing the build if the two
  drift apart.
- `tracker/db.py`: engine with `foreign_keys=ON` / WAL / `busy_timeout` pragmas,
  a raw-SQL migration runner with checksum-verified immutability, and
  `open_db(readonly=True)` so read commands cannot write.
- `tracker/normalize.py`: per-field coercion for state, MW, money, dates
  (carrying precision), phase, URLs and excerpts.
- `tracker/confidence.py`: 0–3 scoring by source weight, domain independence,
  agreement and conflict.
- `tracker/dedup.py` + `tracker/upsert.py`: the single write path, with project
  fields recomputed from `source.claims` so ingestion is idempotent and
  order-independent.
- `tracker/ingest/manual.py` and `seed/sample-projects.json`: hand-curated JSON
  ingest, refusing to load a file that still holds `PLACEHOLDER` values.
- `tracker/ingest/iso_maps.py` + `tracker/ingest/pjm.py`: ISO queue ingest for
  PJM/MISO/ERCOT/CAISO, reading CSV, XLSX and JSON. Aborts before row 1 on a
  renamed column, streams in chunks of 1000, and fails loudly when zero rows
  match or the reject rate exceeds 5%.
- `tracker/prompts/` + `tracker/llm.py`: versioned prompt files stamped by content
  hash, and a MiniMax client that enforces the JSON contract in code
  (parse → repair → validate → one corrective retry).
- `tracker/ingest/fetch.py` + `tracker/ingest/crawl.py`: article fetching with
  per-host rate limiting and browser escalation, LLM extraction gated on quoted
  evidence, an on-disk article cache, and per-URL outcomes in `ingest_url`.
- **`tracker/ingest/discover.py`**: polls the RSS/Atom feeds and sitemaps in
  `seed/feeds.toml`, keyword-filters headlines in two tiers (topic + project
  signal), and queues matches for triage. Closes the gap where nothing in the
  system could find an article to read, so the database only ever held what an
  operator typed in by hand. Uses stdlib `xml.etree` and `tomllib` — no new
  dependency.
- **`tracker sync`** — the whole pipeline in one command: discover new candidate
  articles, extract them, refresh existing projects by re-reading their sources,
  then list. Both crawl phases are capped since each article costs an LLM call,
  and `--dry-run` previews a run for free.
- `crawl.stale_sources()` selects the citations of existing projects that have not
  been re-read recently, which is how project data gets *updated* rather than only
  added. Placeholder URLs are excluded, being unfetchable by definition.
- `tracker list --limit N`, which reports the total it capped ("2 of 3").
- **`tracker ingest geo`** and `tracker/ingest/geo.py` — derives `county`, `lat`
  and `lon` from two free US Census files (place-to-county crosswalk and the 2024
  place gazetteer). No API key, no LLM, no per-row cost. Three of the twelve fields
  are a lookup rather than a research problem: articles write "Mount Pleasant,
  Wisconsin" without the county, and never print coordinates at all — which is why
  `lat`/`lon` were 0%, the evidence gate having correctly discarded every
  unquotable value the model produced. On the live database this moved `county`
  from 49% to 80% and coordinates from 0% to 89%.

  It refuses to guess two things. A city spanning several counties (Houston and
  Austin touch four each) leaves `county` NULL and is reported, because choosing
  one would invent a fact — that is what holds county to 80% rather than 100%. And
  every derived coordinate discloses in its own excerpt that it is the centre of
  the place, not the project site.

  Consolidated city-counties are resolved by alias: Census publishes Augusta as
  "Augusta-Richmond County consolidated government (balance)", and without the
  alias Augusta GA and Indianapolis IN were the only project cities that failed to
  match. Exact names always win over aliases.
- `confidence` now excludes any source whose `extractor` begins with `derived:`
  before scoring, and `SourceView` carries `extractor` to make that visible. A
  Census row is a real, checkable citation but it is not testimony about the
  project; counting it would let one press release plus a lookup read as two
  independent domains and reach confidence 3.
- **`tracker export html`** and `tracker/templates/dashboard.html` — the whole
  dataset as one self-contained page: sortable table over the 12 fields, a
  five-segment track strip per project, filters (state, phase, blocked-on,
  confidence, quoted-only), a per-project drawer with citations and milestones,
  capacity-behind-an-obstacle bars, and a coordinate plot.

  No network requests of any kind — no CDN, no webfont, no tile server — so it
  works offline and can be emailed. The dataset is inlined rather than fetched from
  a sibling `.json` because `fetch()` from a `file://` page is blocked as
  cross-origin, and a two-file build would open to an empty table unless the reader
  happened to be running a web server.

  Colour means **trust, never category**: the five tracks are a sequence so they get
  an ordinal neutral ramp, and every hue is reserved for how much to believe a value
  (amber for 待确认, blue for inferred) or for something being wrong (rose for a
  blocked track). The signature element is a provenance ledger that recomputes on
  every filter, so "what do the figures I am currently looking at rest on" is always
  on screen — the question this dataset exists to answer.

  Every measurement is set in a monospace stack with tabular figures and prose in the
  system sans, so number columns align and the family itself distinguishes a
  measurement from a description. Contrast verified in-browser against WCAG AA:
  muted labels 4.83:1 on surface, 待确认 amber 10.04:1, blocked rose 7.17:1.
- **Operator newsrooms as sources.** Seven company press-release archives added as
  `[[sitemap]]` entries. A release opens with the three fields that are hardest to
  find anywhere else — "X announces a $N billion campus, online in YEAR" — and is
  `company_filing`, weight 3. Measured across the whole database beforehand: trade
  press yielded 0.57 of those three fields per citation, and the *two* company
  sources in it yielded 1.50. The vein was untouched, not exhausted.

  A `company` field marks an entry as an operator's own newsroom, which does two
  things. `matches_known_project` stops requiring the company in the slug, because
  the domain already proves it — measured, that took the yield from 15 articles
  over 8 projects to 28 over 13, since a release titled "New Hillsboro campus
  announced" names the city and not the company. And `classify_source_type` learns
  the host is first-party. The locality-or-name-token requirement is unchanged, so
  precision holds: a careers page still matches nothing.

  Not included, with reasons recorded in `seed/feeds.toml`: QTS 404s; Flexential
  and Iron Mountain answer 403/429; STACK, Switch, Vantage, EdgeConneX and
  news.microsoft.com serve child sitemaps only to browser-like clients (curl 200,
  httpx 403 on the same URL — a TLS-fingerprint rule). Their robots.txt explicitly
  permits crawling and advertises the sitemap, so those need `--browser`.
- **A Bocha (博查) backend**, for networks where the other three cannot be signed
  up for — its registration works from mainland China with no Cloudflare
  challenge. It handles the trap that Bocha answers **HTTP 200 with the real
  status in the body's `code` field**, so the status line alone does not mean the
  call succeeded.

  Measured honestly, its index does not fit this tool. A project query returned
  sohu, zhihu, xueqiu and 163; `site:datacenterfrontier.com` returned that site's
  *homepage* rather than any article; and querying the **exact headline** of an
  article already in the database returned no trade-press URL at all. It is an
  index-coverage gap, not a query-syntax one. End to end against the live API:
  10 hits, 10 filtered, 0 survived. Useful for learning that a project exists,
  not for obtaining a citation — so it resolves **last** in `auto` order and can
  never displace a better index.
- **A language gate on search candidates** (`normalize.looks_english`). A host
  blocklist only stops the reposters you already know; one measured Bocha run
  surfaced `dahe.cn`, `topnews.cn` and `uyijian.zhiding.cn`, and the long tail is
  endless. Script is the property that generalises, so a candidate whose title and
  snippet are more than 10% CJK is dropped before it costs a fetch and an LLM call.
- `_SKIP_HOSTS` gained the Chinese portals and UGC platforms that Bocha favours,
  plus document dumps and academic indexes. Every one of sohu, zhihu, toutiao,
  csdn, researchgate and dl.acm.org passed the old filter.
- **Search is pluggable, with Brave and Serper alongside Google.** `PROVIDERS` maps
  a name to a class and `build_provider()` resolves it; `TRACKER_SEARCH_PROVIDER`
  pins one, and `auto` (the default) takes whichever backend holds a key. An
  explicit name without its key fails loudly rather than falling back to a
  different engine, because silently searching somewhere else is worse than
  stopping.

  Brave is the recommended addition: an independent index rather than a Google or
  Bing reseller, so it widens coverage instead of re-asking the same engine — one
  header, no cloud account, 2000 queries/month free. Its free tier answers HTTP 429
  for *pacing* (about one query a second) and not only for an exhausted monthly
  allowance, so a first 429 is retried after a pause instead of ending the run.
  Serper is included too but is Google's index under a simpler API, so it widens
  the quota rather than the coverage.

  **There is no Bing backend: Microsoft retired the standalone Bing Search APIs on
  2025-08-11**, and their documentation page now carries `is_retired: true`, so no
  new subscription key can be created. The successor, Grounding with Bing Search in
  Azure AI Foundry, is licensed for grounding a model's reply rather than for
  building a stored database of facts and citations — precisely what this tool
  does. Asking for it by name prints that explanation, with the Brave drop-in,
  rather than "unknown provider".

  `Settings.has_search_keys()` now means "some backend is configured";
  `has_google_keys()` is the specific check, and `GoogleCSEProvider` uses it so a
  Brave-only setup cannot construct it and fail later at request time.
- **`tracker enrich ID`** and `tracker/ingest/enrich.py` — throws every retrieval
  method at ONE project, in rounds, until a round stops paying. `tracker sync`
  spreads a budget across the database; this inverts it for when you want one row
  complete. Six harvesters run cheapest-first (derive → queue → retry → archive →
  search → refresh) so an expensive one never runs for a field a free one fills,
  and the loop stops on "a round filled nothing new", not at a fixed article count.

  Search queries are templates anchored on the project's quoted company and
  locality rather than LLM-generated: the project is already known, so there is
  nothing to infer, and an unanchored "data center investment billion" returns the
  industry instead of the site.

  `--dry-run` harvests and reports **without fetching or extracting**.
  `crawl.run(dry_run=True)` still fetches every page and still pays for every LLM
  call — it only declines to commit — and on the most expensive command in the tool
  a preview that bills you is a trap.

  Fields a null is correct for are excluded from its score rather than counted as
  failures, so a project with nothing built is not marked down for having no
  `mw_built`. Measured ceiling on a 94-project database with no search key: 17
  projects had unread archive articles and 77 had none, because the configured
  archives never covered them — the honest limit is the corpus, not the budget.
- `tracker/gaps.py` gained `for_project()`, per-field state for a single project
  (`filled` / `missing` / `not_applicable`), and `geo.run()` gained
  `only_project_id` so a single-project command cannot silently rewrite every row.
- **`tracker gaps`** and `tracker/gaps.py` — per-field coverage measured against
  the rows where the field can legitimately be set, not against every project.
  Raw NULL counts pointed effort at work that cannot succeed: 61 announced
  projects were being counted as `mw_built` misses when nothing is built on any of
  them, and `blocker` looked like a 2%-covered backlog when the truth is that
  most projects have no blocker. Fields whose absence carries no information are
  reported as unmeasurable rather than as a low score, and the report closes with
  the measurable fields that have the most rows left to fill.
- **A `risk` table** (`migrations/0004_risk.sql`) — obstacles as typed, dated,
  severity-ranked rows with their own citation, replacing the single free-text
  `project.blocker`. That column could not hold more than one obstacle when the
  PRD's own list names seven; could never be cleared, because `upsert._resolve`
  returns the existing value when a field has no claims, so a resolved obstacle sat
  on the row forever; and could not be counted, which is what the chip/cloud/power
  read-through needs.

  It also needed a carve-out to be evidenced at all. A blocker sentence is a
  paraphrase, so it can never be a verbatim substring of its own quote — both
  blockers in the live database fail `_stated_in` against their own article text —
  and `_SUMMARY_FIELDS` covers that by trusting the model's *label* over a verified
  quote. `risks[].quote` is the stronger form of the same idea: the quote must be
  real **and** must contain wording for the category it is filed under, checked
  against `_RISK_EVIDENCE` exactly as `phase` is checked against `_PHASE_EVIDENCE`.
  So `blocker` left `_SUMMARY_FIELDS`; obstacles became storable by tightening the
  check rather than loosening it.

  `category` is a closed vocabulary mapped to the PRD's obstacle list
  (`grid_capacity`, `transmission`, `permitting`, `environmental`,
  `equipment_supply`, `chip_supply`, `financing`, `offtake`,
  `community_opposition`, `water`, plus `unclassified`). `severity` is
  `watch`/`material`/`blocking`, **ordered** — that order decides which risk
  becomes `project.blocker`. `summary` may be a paraphrase and `quote` holds the
  verified verbatim sentence beside it, the same split `notes` already draws, so
  the gate needed no weakening.

  0004 backfills any existing `blocker` into an `unclassified` risk carrying the
  source that asserted it, so upgrading loses nothing. Verified against a copy of
  the live database: both rows migrated, both cited.
- Schedule slippage is measured. When a recomputed `expected_online` lands later
  than the stored one, `upsert._record_slippage` writes an `event(delayed)` carrying
  both dates and attaches `delay_days` to the project's most severe open risk.
  `expected_online` keeps its `PREFER_WEIGHT` policy: switching to newest-wins to
  make slips visible would have thrown away the source-quality ordering, and
  recording the movement as history keeps both.

  **A number is only attached across a year boundary.** The column stores no
  precision and `norm_date_detail` coarsens hedged dates into it — a bare "2027"
  lands on 2027-01-01 and "late 2027" on 2027-10-01 — so a source restating the same
  year more precisely is indistinguishable from a 273-day delay. Coarsening always
  stays inside the stated year, so a move into a later year cannot be an artefact
  and a move within one might be. The event is written either way, saying which case
  it is; only the unambiguous one gets counted.

  No risk is invented when none is open. A date moving says the timeline changed,
  not why, and manufacturing an obstacle from it would put an uncited guess into the
  field an operator acts on.
- **`tracker exposure`** — planned capacity sitting behind an open obstacle, rolled
  up `--by category | state | company | customer`. Severity is reported as three
  MW columns rather than collapsed into one number: collapsing needs a weighting,
  a weighting is a judgement rather than anything a source said, and this tool does
  not present judgements as facts. `--weighted` adds the single number for whoever
  wants it and prints the weights it used. Projects with an open risk but no cited
  capacity are counted in their own column rather than treated as zero MW at risk.
  Grouping by anything but category counts each project once, in its most severe
  open category, so a project obstructed three ways is not triple-counted.
- **`tracker risks`** — obstacles across the database grouped by kind, each with the
  projects it blocks and the planned MW behind them. This is the query one free-text
  sentence per project could not answer, and it is what carries the read-through:
  MW blocked on transmission is a power and utility signal, MW blocked on `offtake`
  or `chip_supply` is a cloud and semiconductor one. An uncited risk is labelled as
  such rather than presented alongside quoted ones.
- `tracker list --risk <category> --severity <level>`, composing with the existing
  filters. Matching is an EXISTS over *open* risks, so a project obstructed three
  ways is still one row and a resolved obstacle does not match.
- `tracker show` renders each risk with its severity, dates, delay and quote;
  `tracker stats` gains a "by open risk" table with MW at risk; `tracker review`
  calls out an open `blocking` risk that has no citation.
- Exports carry risks. CSV appends a `risks` column of open `category:severity`
  pairs — appended at the end, not slotted in beside `blocker` where it reads
  better, because that tuple is a positional contract. JSON gains a nested `risks`
  array including resolved ones, since it has a `status` field to say so. The JSON
  schema tag moves to `tracker/2`.
- Obstacle extraction: `extract-v1` returns a `risks[]` array instead of a
  `blocker` string, `crawl._risks` gates each entry, and `upsert._upsert_risks`
  writes them the way `_upsert_events` writes milestones — dedup on
  `(category, first_seen)` in Python, so re-ingest stays idempotent even for an
  undated obstacle where the UNIQUE constraint cannot help.

  `project.blocker` is now derived by `upsert._derive_blocker` and is in a new
  `DERIVED_FIELDS` set that the claims-merge loop skips. Sources still record a
  `blocker` claim so `source.fields` says which citation supports it, but the value
  is written and never read. Two consequences worth naming: an obstacle can finally
  be **cleared** (resolve the risk and the column goes NULL), and the citation for
  `blocker` now lives in `risk.source_id` — `test_every_field_is_cited` was extended
  to follow it there rather than dropped.

  An article that stops mentioning an obstacle does not clear it: that is not
  evidence it is gone. Re-reading updates wording and severity in place but never
  revives a risk an operator resolved — `status` belongs to the operator.
- `ingest manual` accepts a `risks` array; a bare `blocker` string still loads and
  becomes one `unclassified` risk cited to the record's first source, so curated
  files written before the table keep working. Two curated risks sharing a category
  and date are refused at validation, where the operator can see which lines
  collide, rather than as an IntegrityError partway through a write.
- **A third discovery tier, `risk_signal`, so obstacle news reaches the queue.**
  Every `signal` term was announcement-shaped — announce, expand, invest, build,
  campus, megawatt — which silently discarded every article about a project going
  *wrong*. Measured against the real filter, all of these were dropped for having
  "no project signal": "Loudoun supervisors reject data center rezoning
  application", "Georgia Power says transmission upgrades delay data center
  energization", "Transformer shortage pushes back hyperscale data center
  timelines", "Moratorium halts new data center development in Fayetteville",
  "Water use concerns stall Tucson data center vote". So the corpus the extractor
  ever saw was announcements only, and no schema change can recover an obstacle
  from an article that was never queued.

  A risk term satisfies the signal tier alone, but `topic` must still match, so a
  transformer shortage at a steel mill is still dropped and the `exclude` tier
  still runs first — commentary, analyst notes and share-price coverage stay out.
  The list is operator-editable in `seed/feeds.toml` and absent from a config
  entirely means the filter behaves exactly as before.

  Measured over one live poll of all eight feeds: 200 entries, 38 kept by the two
  tiers, 44 by the three, of which two were real project obstacles and four topical
  commentary — the same over-collect-and-triage ratio the queue is designed for.
  Short terms are padded (`" sue "`) like `" mw"` in the signal tier: unpadded,
  `sue` matched *issued* and queued "PJM Issued First Backup-Generator Warnings" as
  litigation news.

  This is deliberately **not** a lever for `blocker` coverage; `tracker gaps`
  reports that field as unmeasurable precisely because absence is usually the
  truth. The point is to stop discarding the articles where an obstacle is real.
- Among the queued articles covering a tracked project, the ones reporting an
  obstacle are crawled first (`pending(spec=...)`, `pending_risk_count`). Those are
  the highest-value calls available: a project's own press release never names its
  blocker, so an adversarial second source is the only thing that can record one.
- **The queue is prioritised toward depth.** A queued article covering a project
  already tracked becomes a SECOND source, which fills fields one article cannot
  and lifts confidence from 2 to 3; draining oldest-first instead just grew the
  database sideways into more single-source rows. Measured before the change: 26 of
  29 projects had exactly one source. `--breadth-first` restores the old order.
- **`tracker sync --deep`** walks site archives via their sitemaps, following a
  sitemap index one level and preferring article sitemaps over Company/Event ones.
  A measured run found 799 matching URLs going back to 2015, 477 of them new —
  with no API key, no quota, and no credentials to set up, because sitemaps are
  published expressly for machines to read. This is now the recommended way to
  fill the database; search is optional.
- **`tracker/ingest/search.py`** — search-based discovery. `tracker search` runs
  Google's official Custom Search JSON API, and `--from-llm N` has MiniMax propose
  the queries. Model-proposed project names are search leads only: nothing it says
  is stored, and a project appears only after a real article was fetched and its
  values backed by verbatim quotes. Also `tracker sync --search N`.
- `tracker queue --failed` and `tracker sync --retry-failed`, plus an always-on
  report of unread URLs grouped by host. They were previously invisible: `discover`
  never re-queues a known URL and the pending queue only holds `discovered`, so a
  run could say "queue is empty, 0 failed" while a dozen articles sat unread.
- `datacenterknowledge.com` added as a feed: 50 entries per poll, ~22 matching, and
  unlike datacenterdynamics its articles are fetchable over plain HTTP.
- `tracker/export.py`: deterministic Markdown, CSV and JSON export.
- `tracker/cli.py`: `init`, `ingest {manual,pjm,crawl}`, `discover`, `queue`,
  `list`, `show`, `stats`, `review`, `verify`, `export`, `version`.
- 701 tests, green offline with no API key and no network. 93% coverage on both
  `normalize.py` and `confidence.py`. A `network`-marked test checks the feed URLs
  still resolve.

### Fixed

- **An expired console session was invisible.** Every API call 401'd once the
  session cookie ran out, but the page kept showing whatever it already had and
  each feature reported its own misleading local reason — the 3D map said "3d
  unavailable offline" when the actual cause was an expired login. `api()` now
  redirects to `/` on a 401 rather than letting the caller render a stale page
  as if it were live.

- **A failed module/atlas load in the map and 3D-campus widgets was cached
  forever.** `p = p || import(...)` memoises the *rejected* promise too, so one
  transient failure (a dropped connection, or the 401 above hitting the module
  fetch) left the widget reporting "unavailable offline" for the rest of the
  page's life even after the cause was gone. The promise is now cleared on
  failure and the note becomes a "tap to retry" control
  (`dc-campus.js`, `dc-map.js`, `dc-map3d.js`).

- **A quote popover was unreachable on a touchscreen.** It only ever opened on
  `mouseenter`, so a phone or tablet — no hover — could see the underline
  styling implying a quote existed but never see the quote itself. A click/tap
  now toggles it open and sticky (dismissed by Escape, an outside tap, or
  scrolling) alongside the existing hover behavior; deliberately not given a
  keyboard tab stop, since 124 rows × 12 fields is 1,488 tab stops for a feature
  the drawer already exposes per-field with a real tab order.

- **Two events or risks with the same `(type, date)` in one record crashed the
  whole run.** `_upsert_events`/`_upsert_risks` looked up "already have this
  one?" in a map built once from what was already in the table before the
  record started, so a second same-key row within the same record was never
  seen as a duplicate — both were added, and the flush hit
  `uq_event_project_type_date`, failing the entire upsert including everything
  else the record carried. Seen live on an SEC filing listing two capacity
  expansions dated the same day, a shape a news article rarely produces, which
  is why this survived until filings became a source. Fixed by registering each
  new row into the map immediately after adding it, not just what pre-existed.

- **`html_to_text` mis-read numeric HTML entities**, silently dropping or
  corrupting figures next to them. `&#160;` (a non-breaking space, written
  numerically rather than as `&nbsp;`) appears 17,469 times across 39 SEC
  filings and routinely sits between a number and its unit: `"$ 13.5&#160;billion"`
  parsed as `$13` — a billion-fold error — and `"393&#160;MW"` matched nothing at
  all, silently losing the value. The old table hand-covered nine named entities
  and no numeric ones; replaced with `html.unescape`, which handles both. News
  HTML mostly emits `&nbsp;` (covered already), so this stayed invisible until a
  numeric-entity-heavy source — filings — arrived.

- **The entrance animation smeared the page.** A ghost of the coverage strip kept
  being painted at the bottom of the viewport, below the table, after scrolling.

  `animation-fill-mode: both` retains the final keyframe, and `rise` ends on a
  transform — an identity one, but a transform. That makes the element a
  containing block for every `position: sticky` descendant and keeps it
  composited indefinitely. The table has sticky id and company columns inside
  every row, so 124 rows were each holding a transform, and so was the container
  wrapping the whole table.

  Three changes: `backwards` instead of `both` everywhere, so the transform
  exists only while the animation is actually running; the entrance class is
  applied to the first twelve rows rather than all 124, since animating a hundred
  rows at once is a hundred compositing layers for no visible gain; and anything
  containing a sticky descendant — the table rows and the view container — fades
  without moving. Translation is a nice-to-have, not breaking `position: sticky`
  is not. Verified: zero sticky containers hold a transform, and the sticky
  columns stay pinned while the table scrolls sideways.

- **`--browser` never worked, on any path.** `enrich --browser`, `sync --browser`
  and `ingest crawl --browser` all built a `Crawl4AIFetcher` and passed it down
  without ever entering it, so the first page that needed escalating died with
  `Crawl4AIFetcher must be used as an async context manager`.

  Nobody could have entered it from where it was built: launching Chromium is
  async and every caller is synchronous — `crawl.run` owns the `asyncio.run`. So
  `fetch_all` now starts and stops it, being the only code already inside the
  loop. Lazily, on the first page that actually needs it, because most runs never
  escalate and a browser costs seconds and a process. It is started once per run
  however many pages escalate, and always shut down afterwards: Chromium does not
  exit on its own and a leaked one outlives the command. A browser that fails to
  start now logs once and lets the run finish on plain HTTP, rather than raising
  the same traceback for every URL.

- **`--browser` without the optional extra failed in the wrong place.** The
  `crawl4ai` import lives in `__aenter__`, so constructing the fetcher could not
  raise `MissingDependency` and `enrich`'s `try/except` around it was unreachable
  — the run got as far as the first escalation before noticing. All three
  commands now call `Crawl4AIFetcher.ensure_available()` up front, so the failure
  lands on the flag.

- **Rich ate the install instruction.** `_fail` printed its message as markup, so
  the crawl4ai error told you to run `pip install -e "."` — Rich did not
  recognise `[crawl]` as a style and dropped it. The message explaining how to
  fix the problem was broken by the same mechanism. Error text is data and is now
  escaped.

- **`_print_standing` was registered as a CLI command.** A stray `@app.command()`
  on a private helper put a broken `-print-standing` in `tracker --help`; it took
  a `project` string argument and would have crashed on any invocation.
- **`stats` and `gaps` emitted no JSON at all on an empty database.** Both
  returned early with prose even under `--json`, so a consumer piping stdout into
  a parser got something unparseable instead of "zero projects".
- README's "Known gaps" still said the crawl path had only been run against
  fixtures, never live — stale since `de4821c`'s live-run defect fixes and now
  since `tracker enrich`'s live verification against project #93.
- **A first-party press release scored below the trade-press rewrite of it.**
  `classify_source_type` recognised a company only by subdomain — `news.microsoft
  .com`, `about.fb.com`, `blog.google` — so an operator publishing at
  `www.stackinfra.com/news/…` fell through to `general_media`, weight 1, against
  trade press's 2. The single most authoritative source for capacity, investment
  and timeline was the lowest-weighted one. It now consults the operator hosts
  declared in `seed/feeds.toml`.
- **A foreign-language quote could evidence a project's `phase`.** Every other
  field is protected from a translated repost for free, because "230兆瓦" matches
  no MW pattern, "12亿美元" no currency pattern, and neither matches any English
  phase keyword. But `phase` is a `_SUMMARY_FIELD`, and that carve-out trusts the
  model's *label* over a verified quote — precisely so an honest paraphrase is not
  discarded for sharing no substring with its own evidence. It had no language
  check. Measured against a real Chinese repost of a US announcement,
  `phase=construction` was stored while every quantity in the same sentence was
  correctly dropped. The carve-out now requires its quote to look English too.
- **A company-name suffix is no longer treated as a distinctive project token.**
  `project_identities` excluded name tokens that appear in the *normalized* company
  key, but `company_key` strips corporate suffixes — so "STACK Infrastructure" keys
  to `stack` and left `infrastructure` looking distinctive in "STACK Infrastructure
  Hillsboro Campus", while every STACK slug contains `stack-infrastructure`.
  Company-wide stories ("raises $400 million to fund growth", "expansion into
  Asia-Pacific markets") were harvested as evidence about one Hillsboro project: 8
  false matches for that project alone, and any operator whose name ends in a
  stripped word — Infrastructure, Data Centers, Energy, Systems, Realty — leaked the
  same way. Tokens are now excluded against the raw company name as well as the key,
  which keeps the Facebook → meta aliasing working. Found while testing `tracker
  enrich`, which read 7 such articles and filled nothing.
- Read commands refuse a database that is behind on migrations, naming `tracker
  init` as the fix, instead of failing with a raw SQLAlchemy "no such table"
  traceback. Found on a real v3 database once `risk` landed: `tracker risks`,
  `show`, `stats` and `exposure` all query a table it does not have. A read command
  opens the file `mode=ro` and so cannot migrate on the operator's behalf; saying
  which command will is the only useful thing it can do.

### Changed

- Four additions beyond the PRD's three-table schema, each unblocking a stated
  PRD requirement: `source.claims` (Q2's "keep both conflicting values" and the
  confidence agreement rule), `source.extractor` (prompt-version traceability),
  `project.county` (ISO queues report county, not city), and the `ingest_url`
  table (the PRD's `fetch_error` marker cannot live on `source`, which requires
  a `project_id`).
- Confidence caps at 2 for a single source however authoritative; 3 requires
  independent corroboration or operator verification.
- ISO queue ingest is scoped as candidate generation, not a project feed: the
  public queues are *generator* queues with no data-center column, so matching is
  a keyword heuristic, confidence caps at 1, and queue MW is disclosed in `notes`
  rather than written to `mw_planned`. See docs/design-decisions.md.
- Crawl4AI is an optional extra used for fetching only, not for LLM extraction,
  so that prompt versioning is truthful and the JSON contract is enforced in
  testable code. `httpx` is the default fetcher.
- The database is treated as a build artifact and is not committed; `seed/*.json`
  and `data/raw/*.csv` are, and reproducibility is a documented replay.
- Hedged dates resolve instead of vanishing: `late 2027` → 2027-10-01 at quarter
  precision, `H1 2027` → half precision, `by 2028` → year precision, each with a
  note recording the original phrasing. Only genuinely unanchored phrasing
  (`next spring`) and directional hedges (`before 2028`) stay NULL. Treating every
  hedge as unparseable was discarding most of `expected_online`.

### Fixed

- **The evidence gate no longer discards values over the model's own bookkeeping.**
  It required a quote *tagged* with each field's name, so a correct value whose
  verbatim quote was filed under a different field was thrown away. T5@Augusta
  returned `mw_planned: 200` with the sentence "…a 140-acre, 200 megawatt campus
  in Georgia" attached to `name`, and lost the capacity. Across the first 90
  projects this discarded **89 correctly-evidenced values from 64 projects** — 60
  of them `phase`, which being NOT NULL silently became the `announced` default,
  so the stored phase distribution was an artefact of the gate rather than of the
  projects.

  A value now survives if any *verified* quote actually asserts it, whichever
  field the model filed it under. Quotes are still required to be real substrings
  of the fetched article, and the new check is strictly stronger than the one it
  replaces: numbers and dates are compared after normalization (so "1.2GW"
  evidences `1200.0`), which means a genuine sentence citing a *different* number
  no longer launders an invented value. `phase` is matched on article wording
  ("broke ground" → `construction`) because it is a judgement, never a quotable
  string; `blocker` and `notes` keep the label check, being paraphrases that
  legitimately share no substring with their own evidence.
- **Two overlapping runs no longer collide silently.** SQLite takes one writer, so
  a second `tracker sync` failed partway with a raw forty-line SQLAlchemy
  traceback — after it had already paid for LLM calls. A lock file now refuses the
  second run up front, reclaiming the lock if the holding process has died, and any
  remaining "database is locked" is translated into a message that says what to do.
- `crawl.run` commits after each URL rather than once per run. One transaction
  spanning 150 articles held the write lock for around 25 minutes, and a failure at
  article 149 discarded the other 148.

### Fixed (earlier)

Found by running the crawl path against the live MiniMax API for the first time:

- Rich read `[crawl]` in the "install the extra" hint as a style tag and
  deleted it, so the message told the operator to run `pip install -e "."` —
  omitting the one thing it existed to communicate. Same bug silently emptied
  the `--browser` help text.
- **A placeholder URL is no longer treated as a citation.** It is dropped before
  any weighting, so it can neither supply the "strongest source" nor count
  toward domain independence. Observed live: a real Microsoft project reached
  confidence 3 because a placeholder seed row contributed a weight-3
  `company_filing` for a URL that does not exist. Placeholder-only rows now
  score 0 and are routed to `tracker review`, which is the whole point of the
  seed guard.
- The "dropped unsupported value(s)" note over-reported. Identity fields are
  restored after the evidence gate (a project row cannot exist without them), and
  `notes` is a summary rather than a citable claim — but both were still listed as
  dropped. A false statement in the one place an operator looks to judge data
  quality is worse than no statement.
- Note lines contributed by an ingest record are now scoped to that record, so
  re-extracting an article *replaces* its own disclosures instead of leaving a
  stale variant beside the new one. Observed live: a corrected note appeared next
  to the wrong one it superseded.
- The possible-duplicate warning is derived rather than contributed, so it is
  recomputed from current state every run. It previously vanished when a record
  was re-ingested, even though the ambiguity had not been resolved.
- `--check` used a 16-token budget, but the M2.x/M3 models emit chain-of-thought
  inside `<think>` blocks in the content field, so the entire budget went to
  reasoning and the check reported a truncated thought instead of the answer. It
  now also reports `finish_reason` and whether the model spent thinking tokens.
- The test suite no longer reads the operator's `.env`. Deleting the environment
  variables was not enough; once a real `.env` existed, a test asserting "no key
  configured" passed on a clean machine and failed locally.
- The project's `.env` is read by absolute path. pydantic-settings resolves a
  relative `env_file` against the current directory, so the API key in
  `<project>/.env` was invisible whenever `tracker` ran from anywhere else —
  the normal case now the CLI is on PATH. A `.env` in the current directory is
  still read and still takes precedence.
- The missing-key error named `MINIMAX_API_KEY`; the variable actually read is
  `TRACKER_MINIMAX_API_KEY`.
- `migrations/`, the prompt files and the article cache are located relative to
  the installed package rather than the current directory. `tracker init` run from
  outside the project tree previously failed looking for a `migrations/` folder in
  the operator's home directory.
- Feed filtering normalizes URL slugs, so `data-center` matches the term
  `data cent` and `900MW` matches `mw`. Without it, matching against the URL —
  the only way to filter a sitemap entry or a feed with empty titles — never
  matched anything.
- Feed filtering matches the URL *path*, not the host. `datacenterfrontier.com`
  contains "datacent", so every article on a specialist outlet satisfied the topic
  tier from its domain name alone.
