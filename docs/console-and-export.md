# The console, and exporting

One page for the whole dataset, the live console and its two modes, accounts and what a stranger sees before signing in, driving it without a browser, and publishing it.

Part of the [dc-tracker documentation](README.md).

---

## The whole dataset as one page

```bash
tracker export html --out data/exports/tracker.html
```

One self-contained file: open it by double-click. Sortable table over the 12
fields, a five-segment track strip per project so stage is scannable down the
column, filters for state / phase / blocked-on / confidence / quoted-only, a panel
per project with its citations and milestones, capacity-behind-an-obstacle bars,
and a coordinate plot. It is one file with everything inlined, so it does its own
filtering — the paging the live console gained has no meaning for a document that
is already wholly in memory.

**No network requests at all** — no CDN, no webfont, no map tiles — so it works
offline and survives being emailed. The dataset is inlined rather than fetched from
a sibling `.json` on purpose: `fetch()` from a `file://` page is blocked as
cross-origin, so a two-file build would open to an empty table unless the reader
happened to be running a web server.

Two deliberate choices worth knowing. **Colour means trust, never category** — the
five tracks get a neutral ordinal ramp, and every hue is reserved for how much to
believe a value (amber = 待确认, blue = inferred) or for something being wrong
(rose = a blocked track). And the header strip is a **provenance ledger** that
recomputes on every filter, so the trust composition of whatever you are looking at
is always visible rather than something you have to go and check.

The coordinate panel is a plot, not a map: there is no coastline because there is no
boundary data here, and drawing one would be illustration rather than reporting.
Positions are city centres, not sites.

## The console: the same dataset, live, one reader at a time

```bash
tracker serve
```

## One console, and it reads

Six views — **Updates**, Monitor, Projects, Sources, Map, Capex — each on its own
URL, so a page can be linked to, refreshed and reached with the back button.
Sources opens any cited article in a reader view. Nothing here changes a project,
a citation or a figure.

**And a page per project, at `/projects/<id>`.** That used to be a drawer, and it
was the wrong shape for two reasons. It could not hold the data: 1040px with four
tabs, so most of what the database knows about a campus sat behind a click and
the visible part was squeezed into 330px columns. And it read as temporary,
because it had no URL — the one thing in the console you could not link to was
the thing the console is about. The rule the six views are held to is stated in
their own test: *"a page you cannot link to, refresh or reach with the back
button is a tab."*

The page reads one project fresh from `GET /api/project?id=<id>` rather than out
of the list payload, which buys it the per-field claim tables — those are 48% of
the list payload and are deliberately left out of it. Tabs became sections on one
page, so a reader can see a campus's capacity and the obstacle blocking it at the
same time, with a sticky jump nav to skip rather than to hide.

### The server answers the questions; the browser does not download the database

Everything the console shows used to arrive in one response, and the browser then
searched, filtered, sorted and paged it itself. That works until it doesn't:
measured on a 437-project fleet the response was **4.8 MB**, all of which had to
land and parse before the first row could be drawn, and it grows with the
database.

Now the table asks. `GET /api/projects?q=…&sort=…&offset=…` returns thirty rows
and a count for the whole filter; scrolling asks for the next thirty. The shell
payload keeps a **light index** of every project — identity, the headline
figures, open obstacles — which is what the two map components read and what the
watchlist picker searches. Capex and the citations list each fetch their own
data when their view opens: the rollup alone was 304 ms of the old payload's
406 ms, paid by five views that never draw it.

**A search of the articles sends a hundred at most.** It runs as the reader types, and
one letter brought back 20,445 of the 20,448 articles, 26 MB. It now sends the newest 100
and says how many match (`dataset.articles`, `SEARCH_SHOWN`), and the database does the
finding. An article's quoted sentences come when it is opened, not with every list.

| | before | after |
|---|---|---|
| first screen, 437 projects | 4,825 KB raw / 114 KB gz | **390 KB raw / 17 KB gz** |
| server time for it | 551 ms | **73 ms** |

**Two rules the front end is held to while it waits.** A pending request must
never look like an answer: an empty table means "nothing matches", dimmed rows
mean "this is last second's answer", and skeleton rows mean "we have not been
told yet". And the indicator starts at the keystroke rather than at the request,
so the quarter-second search debounce is visibly deliberate rather than a dead
control.

Sorting refetches from the first page rather than reordering what is loaded —
sorting thirty of four hundred rows and presenting it as the ranking is a lie
with nothing on screen to catch it. And "quoted only" is the one filter the
server cannot express in SQL, because a value's tier is derived from its sources
rather than stored; it is computed once and memoised against a fingerprint of the
data. See `tracker/webui/query.py`.

**One campus that cannot be shown does not take the page with it.** From 2026-12-18 to
12-23 the Projects page failed for every reader: eight of 1,885 campuses held a date where
a note expected money, one of them among the first thirty, and a page of the table was
built whole or not at all. Each part of a row is now built on its own
(`webui/faults.py`, `part`; `dataset.project_payload`). A part that fails is left out of
that row alone, a **!** beside the campus's number says what it is shown without, and the
server's log names the campus and the error. A campus whose evidence cannot be read at
all is shown from its own columns with every value marked 待确认, because who vouches for
a value is exactly what could not be read. The light index, which every view loads first,
is built the same way. What became of such a fault is under
[a page that cannot be shown](#a-page-that-cannot-be-shown).

**Suspected delays** are the other answer the table cannot read off a column.
Whether a campus is late depends on its tranches, its running capacity and its
milestones as well as its date (`tracker/delays.py`, the function `logic check`
reads too), so the `delayed` filter and the `days_late` sort are worked out for the
fleet in three queries and applied to the id list, never row by row. The answer
changes at midnight as well as on a commit, so the shell payload, which carries it
on every row of the light index, is cached against the day as well as the database
— as the capex rollup already was.

Its timeline is five lanes on one time axis rather than a list, because the five
tracks run in parallel and **the gap between two dates is the signal** — a list
draws every gap the same height. Colour there carries state (reached, implied,
blocked) and never track identity, which the lane labels already carry.

Long lists are capped at a dozen rows with an exact count and an in-place "show N
more". Measured on a project with 70 citations: that section alone was 14,660px —
fifteen screens, two thirds of the page — and a reader scrolling past it had no
way to know how much was left. Citations go further: the page shows five, and
"View all" opens `/projects/<id>/sources`, a page of its own that can be linked
and reached with the back button.

**A company has a page too**, at `/companies/<slug>` (the normalised name, with
hyphens: `compass-datacenters`). It lists every campus the company builds or
rents, with stage, capacity and open obstacles, plus the states and phases they
fall in and what was reported about them in the last two months. Campuses are
matched the way a watchlist entry on the same name matches (`tracker/company.py`
calls the watchlist's own matcher), so the page and a watch cannot cover
different campuses — plus any campus the Capex page credits to the company
through a party the watch does not read, because its megawatts are in the total.
Names on the Monitor tab and in a project's header link here. The slug is
restricted to lowercase letters, digits and hyphens, because the server writes it
into the page shell, and that restriction is the defence against script injection
there.

**Its planned and running figures are the Capex page's.** They were a raw sum over
the matched campuses, so a campus stored twice counted twice, cancelled campuses
counted, and the tenant of one building was credited with the whole campus — one
company, three totals, on the company page, Capex and the map. Now each campus is
divided by `capex.credits`, the same division `capex.rollup` makes, over the rollup
the console already caches (`capex.tally`): a company gets its Capex row, plus the
campuses it builds that name no buyer (Capex's "(no named customer)"), so every
megawatt is on exactly one company's page and the pages add up to the Capex
total. The table still lists every campus, and says beside each one that does not
count in full why not.

**One name per company, everywhere.** NTT is stored under eight spellings and
Amazon under six, and every list printed the stored string. `company.display_names`
gives each company key one name — the roster's (`seed/operators.toml`) when the
company is on it, else the spelling most rows use, ties to the shorter — and the
light index, table rows, project payload, Capex rows, Updates and Monitor cards all
carry it (`company_name`, `customer_name`). The source's own spelling stays in
`company` and `customer`, and a project's header shows it in small type where it
differs. The watch picker groups by the key (`company_slug`) instead of the stored
string, and the table's search matches the printed name as well as the stored one.

The company's mark is its own site icon, fetched by the console's server, because
the page's content policy loads images only from itself (`tracker/company_logo.py`,
`GET /api/company-logo`). The website is the cited domain that carries the
company's name. A short hand-kept list covers the big tenants, Meta, Amazon and
Oracle among them, which are cited almost only through their landlords' releases.
An icon, or the lack of one, is cached for 30 days under the cache directory, and
the page draws initials when there is none. The image is served under its own
`sandbox` policy, so an SVG opened directly in a tab cannot run script on the
console's origin.

There used to be a second face at `/dev` carrying Pipeline, Commands and Runs: a
palette built by introspecting the CLI, and a real subprocess per button. **It is
gone**, and not because it was broken. The database is changed from the CLI, by
one person, on the host, so the runner was three security properties that had to
stay correct forever — a typed-name confirmation, a single-writer check, and
argv-never-a-string — behind a public URL, for a feature nobody used.

`tracker tui` is where the commands live now, and it is the better home: it runs
in a terminal on the machine that owns the database, so "who may start this?" is
answered by ssh rather than by a cookie. See [the terminal interface](tui.md).

## Accounts

```bash
tracker users add you@example.com     # prompts for a password
tracker users                         # who exists: role, status, how much each watches
tracker users invite --note carol     # a single-use code, printed once
tracker users approve new@example.com # let a waiting sign-up in; --ai for the AI panels
tracker users approval off            # sign-ups are in once they confirm; `on` to review each
tracker users show you@example.com    # everything about one account
tracker users edit you@example.com --email new@example.com --name "Ann" --see-all --ai --api
tracker users passwd you@example.com
tracker users disable you@example.com # locks it; keeps the watchlist; `enable` undoes it
tracker users signout you@example.com # ends every session, password unchanged
tracker users admin you@example.com   # grants the admin page; --revoke takes it away
tracker users rm you@example.com      # takes their watchlist with it
tracker users notify --to old@example.com --about new@example.com --old-email old@example.com
tracker users notify --to ann@example.com --ask-password --message "Welcome aboard."
```

The console used to have one shared password. That made every reader the same
principal, and the cost was not only authentication: **Updates could only ever draw
one watchlist**, because with no way to tell two people apart "the things I am
watching" was not a sentence the data could express.

**Zero accounts means an open console**, which is what a fresh install is in and
is right on loopback — reaching 127.0.0.1 already means having the machine. What
refuses is publishing: `serve --tunnel` will not put a page with no way to gate it
on the open internet. Creating the first account closes the gate on a *running*
console within a few seconds, without a restart.

**A console that is already published never opens.** Behind a tunnel every
request arrives from 127.0.0.1, so the loopback argument is simply false there,
and the console requires a sign-in for as long as it runs whatever the account
count. Deleting the last account therefore refuses everyone, and the sign-in page
says `tracker users add` is the fix. It used to do the opposite: the check that
refused to publish ran only at startup, so `tracker users rm` of the last account
put the whole dataset on the public URL within five seconds, and the CLI reported
that the console was "open again".

### Before signing in

Once an account exists, a stranger at the console's address gets a short front
page: what the console follows, one drawing, the six pages it holds, and two
buttons, **Create an account** and **Sign in**. Each form is a page of its own, and
every one of them is built on the same frame, so a form's first field sits at the
same height on every page and going from signing in to creating an account moves
nothing above the password. Nothing on a form appears or disappears while you fill
it in; the server's answer goes under the button, and a finished form is replaced
by its result.

| address | signed out | signed in | open console (no accounts) |
| --- | --- | --- | --- |
| `/` | the front page | the console, on Updates | the console |
| `/signin`, `/register` | the form | on to `next`, or `/` | on to `next`, or `/` |
| `/forgot` | the form | `/account`, where you set a new password | `/` |
| `/reset?t=…`, `/confirm?t=…` | the page the mailed link is for | the same page | `/` |
| `/reset`, `/confirm` with no link | `/forgot`, `/signin` | the same | `/` |
| `/login`, `/signup`, the old names | `/signin`, `/register` | the same | the same |
| a console page: `/updates`, `/projects/42`, `/admin`… | `/signin?next=<that page>` | the page | the page |
| any other address | the "Nothing here" page, as a 404 | a JSON 404 | a JSON 404 |
| `/api/…` | 401, except the `POST`s the account pages and signing out make | the API | the API |
| `/static/…` | 401, except the five public files | the file | the file |

Every redirect is a 303. **The front page, the five account pages and the 404 page
are the whole of what a stranger can read**, and each was written to be public: the
same bytes for everyone, with nothing from the request, the database or the
environment in them, so they describe nothing about the data and cannot echo a
crafted link back. They are served under a stricter policy than the console (no
inline script, and no other site may frame them), never cached, and with no
referrer. The console's code, its data and its health check stay behind the
sign-in.

**Five files under `/static/` are public, and they are named one by one**
(`assets.PUBLIC_STATIC`): `public/site.css` and `public/site.js`, which were
written for those pages and carry no console code, and the Latin subsets of the
console's three typefaces. The fonts are the console's own files at the console's
own addresses, so somebody who then signs in already has them. The list is exact
rather than a directory or a prefix because a directory makes public whatever is
put in it later, and because both machines' filesystems ignore case:
`/static/PUBLIC/site.css` names a real file that a check on the `public/` prefix
would have let through. Each request is compared against the list as sent, before
the disk is looked at. The pages live in `static/public/` beside those two files
but are served only at their own addresses, never as `/static/public/signin.html`.
A public stylesheet that pulled in a file not on the list would be refused with a
500 and a log line rather than served.

**A console link opened while signed out comes back after you sign in.** The page
you asked for rides along as `next`, as in `/signin?next=/projects/42`, and signing
in, or creating an account with an invite code, goes there. `next` is accepted only
if it is one of the console's own pages, checked against the list of them rather
than parsed, so no way of spelling it can send anybody to another site. Anything
else goes to `/`, and a `/signin` or `/register` link carrying an unacceptable one
is redirected to the plain page, so the link visibly loses it. The query string is
never carried, `next` never goes to `/forgot`, `/reset` or `/confirm`, and it is
never written into a page. Whether `/projects/<id>` redirects depends on the
address's shape alone, never on a lookup, so a stranger cannot learn which ids
exist.

**Signing out goes to `/signin`**, which says "You're signed out." and carries no
`next`, so the next person at that computer does not land where the last one was.
**A session that ends mid-visit** (its twelve hours are up, or it was signed out
elsewhere) sends the tab to `/signin?next=<the page it was on>`. A deploy's restart
no longer ends one: see below.

**An address that is none of these** gets a small "Nothing here" page linking to
the front page, answered as a 404 so a typo still reads as one. Signed in, an
unknown address is the JSON 404 it always was.

**A console with no accounts has no front page.** On loopback it is open, so `/` is
the console itself and every account page sends you there: there is nobody to sign
in as. A *published* console with no accounts is different. It stays gated (above),
so everybody gets the front page, and a sign-in there is answered with the fix,
`tracker users add`.

**To look at these pages, use a scratch home**, since they only appear once an
account exists:

```bash
TRACKER_HOME=~/dc-preview tracker init
TRACKER_HOME=~/dc-preview tracker users add you@example.com
TRACKER_HOME=~/dc-preview tracker serve
```

Never add an account to the copy pulled down with `scripts/sync_db.py` instead.
That copy would then hold a row the host's does not, and the next pull refuses for
exactly that reason (`CLAUDE.md` §3). Without the mail settings below, `/register`
and `/forgot` answer that the console can't send email yet, which is one of the
states worth seeing; an invite code from `tracker users invite` still works.

### Three ways in

Behind a tunnel the front page and the account pages are public URLs, and every
account reads the whole dataset. So how an account is made decides how much it is
trusted:

| way in | confirms the email | needs approval | AI panels | API access |
| --- | --- | --- | --- | --- |
| `tracker users add`, at the host | no | no | on | on |
| an invite code (`tracker users invite`), on `/register` | no | no | on | on |
| **Create an account** on `/register`, no code | yes, by a mailed link | yes, by an admin — unless `tracker users approval off` | off until an admin switches them on | off, likewise |

An invite is still the way to let somebody straight in: `tracker users invite`
prints the code once and stores only its sha256, and the holder chooses their own
email and password. Use it rather than `users add` when you are not the person who
will be typing the password — a password you picked and sent them is a password in
a chat log.

**A plain sign-up waits twice.** The person asks for an account with an email and a
password, and is emailed a link to confirm the address — it works for 24 hours, and
an unconfirmed request is removed after a week, by the next sign-up or the daily
email run, whichever comes first. An address that already has an account is sent a
reset link instead, and a disabled one is sent nothing; the form answers the same
sentence in every case. Once they click it, every admin is
emailed, and the account waits on the admin page's **Waiting for approval** list
(or `tracker users`, which shows it as pending). **Approve** lets them in and emails
them; **Approve with AI panels** does both in one step; **Turn down** deletes the
request. Until then a correct password is answered with where they are — confirm
your email, or waiting for approval — and nothing else.

Why both steps. The confirmation is because the morning email goes to that address,
so it must belong to the person asking; the approval is because a stranger's
account would otherwise read the whole dataset the moment they clicked the link.
The AI panels start off because each click spends tokens; API access starts off
because a key is a stranger reading the whole dataset by program, which an admin
should decide on separately from letting them read it in a browser.

**Approval can be switched off**, at the terminal with `tracker users approval
off` or by an admin with the switch at the top of the admin page's Accounts
(`POST /api/admin/signups/approval`; the page asks first when people are waiting,
since they get in too). Off drops the second wait: the click that confirms the address also signs that browser in, and every
admin gets a "new account" email instead of "new sign-up waiting". The confirmation
stays, for the reason above, and so do the panels and API starting off.
`tracker users approval` alone says which it is; `on` puts the wait back. The
switch is a row in the database (`console_setting`, migration 0059) rather than a
line in `.env`, because the console reads `.env` only when it starts and reads the
database on every request — so it takes effect at once, with no restart. Switching
off lets in, and emails, anyone already confirmed and waiting (`--quiet` skips the
emails); switching back on locks out nobody who joined in between, because joining
writes the approval onto the account. With approval off the sign-up form no longer
needs an admin to exist, since nobody has to say yes.

`/forgot` emails a link that sets a new password: one hour, one use, and every
other session of the account ends. It works for any account that is not disabled,
including ones made at the terminal.

**What the forms never say.** Signing up and asking for a reset answer the same
sentence whether or not the address has an account, and the mail goes out on a
thread of its own so the answer's timing does not say it either; signing up with a
taken address emails its owner a reset link instead. The links are built from
`TRACKER_NOTIFY_CONSOLE_URL`, never from the request, so nobody can have a reset
link for your address pointed at their own server. Stored links are sha256 only,
like invite codes. The forms share the sign-in lockout, a mistyped or guessed link
counts toward it, and mail is budgeted: 5 emails an hour per visitor, 60 an hour in
total, and 3 links of one kind per address per hour.

**At most three sign-ups wait on their link at once** (`accounts.MAX_UNCONFIRMED`).
A confirmation goes to an address nobody has shown works, and a made-up one bounces.
Resend may shut an account down over a 4% bounce rate, and at this console's few
emails a day that is a handful of bounces, which would stop every email the tracker
sends. A real person confirms within minutes. So with three requests waiting, the
form answers *Sign-ups are paused*, the same for every address and with nothing
mailed, until one is confirmed or expires after a week. However often somebody
presses the button, at most three made-up addresses a week can bounce. The morning
alert says when the form is paused, and deleting fake requests on the Admin page
reopens it sooner. An invite code still works throughout.

**Without email set up, there is no sign-up and no reset.** Both need
`TRACKER_NOTIFY_CONSOLE_URL`, `TRACKER_RESEND_API_KEY` and `TRACKER_NOTIFY_FROM` —
the morning email's settings — and say so plainly when one is missing. Invites and
signing in are unaffected.

**An email that never arrived is reported the next morning.** Every email these
pages send is retried like the morning email, and recorded once it has been tried.
That covers confirmation links, resets, "your account is ready" (from the admin page
or `tracker users approve`), and an administrator's "new sign-up waiting". The
morning run asks Resend whether the sent ones bounced. Its alert to the
administrators names each one that failed or bounced, once, with what it means for
the person waiting: a sign-up without its link can sign up again, an approval that
didn't arrive means telling them yourself. `tracker notify status` lists them under
*account emails*. Before this, a failure reached only the console's log, and a
confirmation that never arrived looked like somebody who changed their mind.

**One role, and it is about accounts only.** Every account reads the same
dataset and keeps its own watchlist. An *admin* also gets the admin page (`/admin`,
behind **Admin** in the list of pages), which does what the `users` commands
above do, except two things: an admin cannot disable or delete their own account
there, and **nobody can grant admin from a browser**. Only `tracker users admin` on
the host does that, so a stolen admin session can manage accounts but cannot make
itself permanent. Every admin route re-reads the role from the row, so revoking it
at the terminal takes effect on the next request.

**Changing your own password asks for nothing but the new one.** Being signed in
is the authentication, by the operator's decision. Click your name at the foot of the
list of pages to reach `/account`. Every *other* session of the account ends; the one the change
was made in stays signed in. The same rule applies to an admin who signs
themselves out everywhere, or resets their own password from the admin page.

**A disabled account keeps everything and cannot sign in.** Deleting used to be the
only way to lock somebody out, and the cascade took their watchlist with it. A
correct password for a disabled account is answered "this account is disabled";
a wrong one still gets the same message as an unknown address.

**The notice email is sent only by hand.** `tracker users notify --to <address>`
describes an account as it is now — sign-in email, name, status, what it sees,
role. `--about <account>` names which account when it is not the one at `--to`:
you type the address because after an address change the person to tell is at
the *old* one, which the account no longer records. The rest is yours to add:

| flag | what it does |
| --- | --- |
| `--subject` | replaces the default subject line |
| `--message` (or `--note`) | a paragraph of your own, above the settings |
| `--old-email` | opens with "your sign-in changed from this to the current one" |
| `--new-password` | **sets** that password on the account and puts it in the email |
| `--ask-password` | the same, typed hidden, so it stays out of shell history |
| `--preview` | prints the message instead of sending; changes nothing |

A password goes in only when you pass one, and passing one sets it, so the email
and the account cannot disagree; if the send fails, the change is undone. The
email then tells them to change it after signing in. It goes through the same
Resend key and sender as the watchlist notifications.

**A sign-in survives a restart.** The deployer restarts the console on every
commit — eleven times on the night of 2026-11-09 — and each restart used to sign
every reader out. Each session is now also written to `console_session` (the
token's SHA-256, never the token, so a copy of the database signs nobody in), and
a restarted console that does not know a cookie looks it up once, re-reads the
account before opening anything, and carries on for the rest of the twelve hours.
Signing out deletes the row. A write that cannot get the database at once (the
nightly loop holding it) is skipped rather than waited on: that session works as
before and would just not survive a restart that night.

**A session lasts only as long as its account does.** Sessions are held in the
console's memory and `tracker users` runs in another process, so each request
re-checks its session against the account row, at most once every five seconds
per session. `tracker users rm`, `passwd`, `disable` and `signout` therefore end
that account's open sessions within seconds, on every route, with no restart — and
so does SQLite handing a deleted account's id to the next account created, which it
does. `signout` works by raising a counter folded into what each session is checked
against (`account.session_epoch`), so it needs no password change. Before this only the data route behind Updates looked the row up, and a
deleted account went on reading every other route for the rest of its twelve-hour
session.

**Updates, the page a signed-in reader opens on, answers one question: what
changed on what I am watching.** Two pages have held this slot. The first opened on
the projects table — filter card, coverage strip, eighteen columns, all at equal
weight before you had read a number. The second asked "can these numbers be quoted?" and
answered it well, but it described the *dataset*, and a reader arriving in the
morning is not asking about the dataset. Projects already carries the inventory
and carries it better.

**Updates** is a list of what moved, signed good or bad, most material first, for
the companies and projects on a watchlist. The vocabulary does the signing: an
`energized` event is good news and a `delayed` one is bad, an obstacle opening is
bad and the same obstacle clearing is good — all four are closed enums, so the
sign is a lookup rather than an opinion. `tracker/feed.py` has the reasoning, and
three parts of it are worth knowing here:

* **The window is on when a fact was *reported*, and it is two months.** A crawl
  reads one article and imports a project's whole back-history, so stored
  milestones run from 1997 to 2040 while the rows themselves arrived last night.
  The report date is the article's publish date, else the fact's own date, else
  the day we stored it, and nothing reported more than 60 days ago is on the page
  at all — an article from 2015 the crawler found yesterday is history. A milestone
  more than a year older than the article reporting it is that article's
  background, not its news, and is left out too. The week / month / 2 months
  control narrows by report date in the browser; each line says when it was
  reported and, where different, when it happened.
* **A future-dated milestone is a schedule, not an achievement.** "Full Phase 1
  *expected* online 2028" is marked as expected, scores lowest, and never counts
  as the blocker moving. This is the same trap `tracks.standing` filters with
  `as_of`, and it bit here too before the real database was pointed at the page.
* **A signal that reaches the milestone a *blocked* track was waiting for leads
  the page.** Power blocked, then an interconnection agreement signed: that is
  `ProjectStanding.watch_for` arriving, and it is the single most informative
  thing this dataset can say.

Signals whose evidence the gate could not confirm are held in their own tray,
counted separately, never mixed in — the console's standing rule is that a model's
answer is not a fact, and a briefing is the last place to abandon it.

**It leads with what needs a decision.** Four tiles — new since your last email,
needing attention, good news, still open — then what reached us since your last
email, then the rest of the window grouped by the day it was reported, then a
per-company table: how each watch's window went, how many blockers it still has,
and where it stands. The watches sit above it as filter chips; the list itself is
edited on Monitor. "New since your last email" and the ✓ *emailed* mark come
from the mailer's own ledger (`notify_sent`), never from comparing dates, so the
split is exactly what reached the inbox. With no email yet it is the last day.

**Showing and emailing are different bars.** Lines marked *worth emailing* clear
the bar the 8 a.m. email applies: the blocker moving, a decisive milestone, a dated
slip, or an obstacle of material severity opening or clearing. Everything else is
there to be read. The *worth emailing* filter narrows the page to just those.

**Monitor** (formerly *Watch for*; the old address redirects) is where the
watchlist is kept and the page the email's button opens. The top is the list: one
row per entry — a company, a typed project name, or one project followed by id —
with how many projects it reaches, a ✕ to drop it, the picker to add one, and the
*watch everything* switch. Below it, every open obstacle **reported in the last two
months** on the projects the list reaches, with how long it has been open, the
track it holds, its source and quote, and the milestone that would clear it —
"power — energized: look for an energization or service-start announcement from the
utility". Older open obstacles are counted, not listed: measured on the live
database, 231 of 339 had not been reported in two months, so "open" mostly meant
"nobody wrote that it closed". Unconfirmed obstacles sit in their own fold on each
project, labelled. It is `tracker/watchfor.py`, the same report the email is built
from, served at `/api/monitor`.

**☆ on any Projects row, or *Watch* on a project's page, follows that one project.**
It watches by id (migration 0033), not by name: a typed "xAI | Colossus" matches
"Colossus 2" as well, which is right for something typed and wrong for a button
pressed on one row. A row already covered by a company entry shows a dimmed ★ and
says which entry; that is changed on Monitor. A merge carries the watch to the
surviving row.

**The watchlist is editable, and it is the only thing on the console that
writes.** A `watch` row says whose news to show: nothing derives from it, no
ingest reads it, and losing the table would lose a preference rather than a fact.
It has its own flag — `serve --no-watch-edits` — because these are different risks
from spending a token and deserve different switches.

**It is your list, not the database's.** Each account keeps its own, so two people
reading the same console get two different Updates pages, and neither can drop the
other's entry. A visitor to a console with *no* accounts has no list to keep —
there is nobody to own one — and gets the whole-database digest instead, which is
the same fallback an empty watchlist has always had.

The same rows are `tracker watch` on the machine that holds the database, where
the view is deliberately the opposite: bare `tracker watch` reads **every**
account's entries with an owner column, because a terminal on the host is looking
at the database rather than at one person's slice of it. `--user alice@example.com`
narrows it, and `tracker digest --user alice@example.com` reproduces exactly the
page alice sees — the form to schedule if the nightly note is going to her.
Writing requires `--user`: reading across everybody is useful, but writing without
naming an owner would put an entry on somebody's page that they did not ask for.

The box that edits it is a picker rather than a text field, over the three shapes a
watch has: an **operator** (everything it builds), a **tenant** (what others build
for it) and a **project** (one campus). Every candidate comes from the dataset the
page already holds, so an empty box offers the largest operators instead of
demanding you know what the database calls things; an entry already covered is
shown as *watching*, sorted last, and skipped by the arrow keys. Text that matches
nothing is still accepted — a watch set before the project is tracked starts
reporting when the project appears. Clicking a chip narrows the list to that watch.

The header carries the last citation fetch, and complains after two days. A crawler
that died on Tuesday and a genuinely quiet week look identical on a page like this,
and only one of them is good news.

The evidence census and tier sweep the page before Updates led with have not gone
anywhere: they are `tracker stats` and `tracker clean`, which is where they were
computed from all along.

**Everything explanatory folds.** Each view opened with a paragraph that is useful
once and furniture thereafter — the page's name and its question stay, the prose
sits behind "About this page". On Projects the coverage strip and the seven-swatch provenance key
fold too; both were permanent furniture above the table. The filter card collapses
at every width, with a count on the button so a hidden active filter cannot
mislead you.

## The reader documentation

The console serves a documentation site for the people who read it: what each page
shows, what the labels and scores mean, where the data comes from. It replaced the
Help view, and the console's **Help** button and `/help` lead to it. It is public —
no sign-in — in English and Chinese, with search.

**Where it lives.** Pages are Markdown, one file per page per language, under
`tracker/webui/docs/{en,zh}/<slug>.md`; `tracker/webui/docs/manifest.json` gives the
sections, the page order and each title in both languages. The viewer is
`tracker/webui/static/docs/` (`docs.js`, `markdown.js`, `docs.css`) and the page shell
is `static/public/docs.html`. The server side is `tracker/webui/docsite.py` plus
`Handler._docs` in `server.py`. Python serves files and never renders: the Markdown is
turned into a page in the browser.

**Editing it.** Change the `.md` file, push, and the host serves it within a couple of
minutes — the manifest is re-read when it changes, so no restart. To add a page, add
both language files and a manifest entry; `tests/test_docsite.py` refuses a manifest
naming a missing file, a file the manifest does not name, a stub, or a link to a page
that does not exist. Preview locally at `http://127.0.0.1:8765/docs/`.

The renderer (`markdown.js`) is our own and reads only what the pages use: headings,
paragraphs, lists, tables, fenced code, quotes, `> [!NOTE]`-style callouts, links,
bold, italic and code, plus `{{v:<label>|text}}` for a value drawn with the console's
provenance styling, `{{tier:T2}}` and `{{kbd:/}}`. It escapes every character and
passes no raw HTML. Link to another page by its slug — `[tiers](tiers)` — not by path.

**Two addresses.** With `TRACKER_DOCS_HOSTNAME` set in `.env`, that whole host is the
docs and nothing of the console answers on it — not the API, not the console's code,
not the sign-in. Route the hostname to the console's tunnel
(`cloudflared tunnel route dns <tunnel> <hostname>`); the request's `Host` header picks
the docs. On any other host the same site is under `/docs/`. The shell learns which
from a `dc-base` meta rather than `<base href>`, because the public pages' CSP says
`base-uri 'none'`.

**Still an allowlist.** Like the rest of the public surface, nothing becomes public by
being put in a directory: the content files served are exactly those the manifest
names, compared as strings, and the viewer's three files are listed in
`assets.PUBLIC_STATIC`.

**The Chinese pages are product, not client deliverables.** `CLAUDE.md` §6 keeps
Chinese-language deliverables out of the repo; these are the console's user
documentation and ship with it, which is why they sit under `tracker/webui/docs/`
rather than matching `docs/*.zh-CN.md`.

## The watch on the morning email

A published console that can send email also watches the morning email
(`tracker/mailwatch.py`), because the run cannot report its own absence. After
`TRACKER_NOTIFY_DEADLINE` (08:30, this machine's time) it checks the mailer's
record every 15 minutes. If today's run never started, started but has not finished
after half an hour, or could not send its own alert, the console sends that alert
itself. It goes to the administrators and every `TRACKER_NOTIFY_ALERT_TO` address,
once a day. One it cannot send is tried again an hour later. A console on a laptop,
reading a copy of the database, does not watch. See the email section of
[analysis.md](analysis.md#sending-it-tracker-notify) for what it covers and what it
leaves to Cloudflare's tunnel alert.

## A page that cannot be shown

Nothing used to say when a console page was broken. The console rebuilds its shared
pages in the background after every change to the data (`webui/warm.py`), so it met the
error behind the Projects page's five days down within minutes, at every change, and
wrote it to a log nobody reads. What it cannot build is now kept in `status.db`
(`page_fault`, beside the status page's checks) and said where a person looks:

- **by email, once for each fault**, to the same people as the morning email's alerts,
  within about 20 minutes (`mailwatch.Watchdog`, which looks every 15). A hundred failed
  rebuilds are one email. A page that is mended and breaks again within a day has the
  same fault, since the nightly loop moves the data under it all evening. An email that
  cannot go is tried again an hour later;
- **on the Admin page**, for as long as it lasts, with the error;
- **on the status page**, when a whole page fails for everybody: which page and since
  when, never the error;
- **in the night's report**, under *the night in brief*, every morning until it is
  mended.

Three things count as a fault. A *shared page* the background rebuild fails to make
twice running, a minute apart: one failure can be a database busy for a moment. A
*part of a row*, with the campuses it is missing from; the rebuild tries those campuses
again each time, on their own pages and in the index too (`dataset.shown_without`), so
a repaired one leaves the list by itself and no other does. And a *reader's request*
answered with an error, which is the only sign that a page made per reader (Updates,
Monitor, a company's) is broken: it stands for a day after the last one. A database
that is only busy is none of these.

The console emails only when it is published and can send mail, as with the morning
watch. On a laptop the `!` marks and the log are what there is.

## The status page

One more public site on the same server, on its own hostname from `.env`
(`TRACKER_STATUS_HOSTNAME`, routed to the console's tunnel like the docs) and at
`/status/` on any other host. On its own hostname it answers only its own pages:
nothing of the console, the API or the docs is reachable there, and it answers no
write.

**The status page** (`webui/statussite.py`, `static/pages/status.js`) answers four
questions: does each public address answer, can the console show its pages, did last
night's update run, and how fresh is the data.

- *Checks.* With a status hostname set, `serve` starts a thread that asks the
  console's front page, the API's `/v1/health` and the docs through the
  internet every `TRACKER_STATUS_INTERVAL_S` (300) seconds — through the tunnel,
  because that is the part that fails without the process noticing. Two failures
  running are an outage; one, or an answer slower than 4 s, is degraded.
- *Where they are kept.* `status.db`, beside `tracker.db`, written with the standard
  library: not a migration and not the dataset, because a check every five minutes
  would otherwise queue behind the nightly loop's writes, and a write that waited past
  its slot would leave a gap that reads as an outage. Safe to delete; 90 days kept.
- *Gaps are downtime.* The checks run in the process that serves every address, so a
  stretch with no checks means that process or the machine was down. It is counted
  as downtime for every address — never left out, which would report the best uptime
  on the worst days — and called a restart when the machine's boot time, recorded at
  each start, falls inside it. One missed round is enough to count.
- *The console's own pages.* An address can answer while a page behind the sign-in
  shows every reader an error. One that cannot be built is an incident, and marks the
  console degraded until it can ([above](#a-page-that-cannot-be-shown)).
- *The nightly update* is read from `data/runs/overnight.log` and the months moved out
  of it (`overnight-YYYYMM.log`), as far back as the page goes: a night is from one
  "overnight starting" to the next, finished if it printed "overnight complete",
  running if the loop holds its lock with a live pid, cut off otherwise. A run
  restarted by hand within three hours is a false start, not a missed night. The
  log is quiet while a phase runs, so a cut-off night's last moment comes from its
  spend ledger.
- *Notes.* `tracker status note "…" --zh "…" --from … --to …` adds an explanation to
  the incident list; `tracker status notes`, `tracker status unnote N`. Bare
  `tracker status` prints what the page shows.

The reader docs write its address as `{{status}}`, filled from `.env` like
`{{api}}`.

**A hostname this server does not serve is sent to the console.** Every name routed
to the tunnel reaches this process, including one whose site has been taken down
while its DNS record still points here. Answered as the console, it would serve the
sign-in page — and set its cookie — under a name that is not the console's. So once
`TRACKER_TUNNEL_HOSTNAME` is set, a request for any other name that is not the docs,
API or status hostname gets a `307` to the same path on the console. An IP address
and `localhost` are never redirected (the deployer's health check asks `127.0.0.1`),
and with no console hostname set nothing is. Temporary rather than permanent,
because a browser keeps a permanent redirect long after a name is given a site of
its own.

### The Map view

`static/views-map.js` draws the console's Map with d3 on the Census state
boundaries (`static/vendor/us-states-10m.json`, projected with `geoAlbersUsa`): a
dot per campus with coordinates, coloured by stage and sized by a capacity band, a
hollow dashed ring where no size is published, states shaded by planned capacity,
stage toggles, zoom to 10× with dots that keep their size, and a table by state. The
dots are the console's own dataset, so a click opens the campus.

The figures beside it come from the server, at `GET /api/map`
(`webui/mapsummary.py`, behind the sign-in like every console route, cached until
the data changes): the totals, stage counts and per-state figures, counted over the
campuses `capex.rollup` counts — paused and cancelled left out, one row per
suspected duplicate, read off the same cached rollup as Capex — each at its own
planned capacity, and the ids of the duplicate rows not to draw. The Capex page's
buyer rows, and the company pages that divide them, can sum higher where a
campus's buildings, listed by buyer, add up past the campus's own figure; the map
takes the campus's. On the 2026-10-21 copy that is the whole difference: 271,716 MW
on Capex and summed over the company pages, 263,696 MW on the map. The browser
cannot work this out alone, because which rows the Capex page counts depends on
the duplicate pairs, which the dataset does not carry.

This design was first built as a public map on its own hostname, then moved into the
console in its place (2026-10-17): a picture of every campus is what the console is
for, and one map kept in step with the data is better than two.

## The public API

A read-only JSON API for programs, at `/v1/...` on `TRACKER_API_HOSTNAME` (routed to
the console's tunnel like the docs hostname) and at `/api/v1/...` on any other host.
Readers make keys on their own Account page; the reference for API users is in the
reader docs (`tracker/webui/docs/en/api.md`, `api-reference.md`).

**Keys** (`tracker/apikeys.py`, migration 0036): `dct_` plus 256 random bits, shown
once, stored as sha256 with an 8-character display prefix. Five active keys per
account. A key is checked against its account on every request, so disabling an
account stops its keys; revoking keeps the row, marked.

**API access per account** (`account.api_allowed`, migration 0037; the admin page's
editor, `tracker users edit --api/--no-api`). Off stops the account's keys and
refuses new ones, but revokes nothing: the key still verifies, the API answers `403
api_access_off` rather than `401`, and switching it back on restores the same keys.
Telling the caller why is safe because only the key's owner holds it. Existing
accounts were backfilled on, since they could all make keys before; new accounts
follow the AI panels' rule (table above). `last_used_at` is written at
most every ten minutes, best effort, so a read never waits on the nightly loop's
write lock.

**Requests** (`Handler._public_api`, `webui/publicapi.py`): `Authorization: Bearer`
or `X-API-Key`, never a query parameter, and never the session cookie — a key is the
only credential, so another site's page cannot read the API with a reader's session.
60 requests a minute per key (an in-memory token bucket; it resets on restart),
answered `429` with `Retry-After`. Every error is `{"error": {"code", "message"}}`.
Nothing on the API writes: a POST to it, or to anything on its hostname, is a `405`.
On the API hostname nothing of the console answers, not even `/docs/`.

**Shapes** are this module's own, built from `export.to_json_object` and the existing
readers rather than passed through from the console's `/api/*`, which change with the
pages. Within `v1` keys may be added, never renamed or removed.

**Hostnames in the docs.** The reader docs write the API's address as `{{api}}`; the
docs shell carries the real one in a `dc-api` meta from `.env`, and the viewer
substitutes it, so the repo never names the host (`CLAUDE.md` §6).

## Driving the console from outside a browser

```bash
curl -s localhost:8765/api | python -m json.tool
```

`GET /api` is a hand-written index of every route: what it answers, what it
reads, whether it writes, and what it costs. It exists because this console is
driven from a terminal about as often as from a browser, and "what can I ask this
server?" previously had no answer short of reading `_route_get`.

Hand-written for the same reason `catalog.GROUPS` is — a derived list describes
the code, and a caller needs to know what a route is *for*. A test compares it
against the routes the handler actually dispatches and fails if one is
undocumented, which is what stops it rotting; it caught six on the first run.

The three worth knowing:

| route | answers | cost |
|---|---|---|
| `GET /api/dataset` | a light index of every project with its open obstacles, plus field gaps, totals and vocabularies | 2.4 MB raw / 420 KB gzipped at 1,885 projects, refetched after each run |
| `GET /api/projects` | one page of the table, filtered and sorted by the server | 30 rows; `total` counts the whole filter |
| `GET /api/capex` | capacity by the company buying it | ~0.4 s on a copy of production (it was ~1.0 s and 2,031 statements); its own route for that reason |
| `GET /api/articles` | publishers, and one publisher's articles when asked | counts at rest; `?host=` for the list; `?q=` for the first 100 matches and how many there are; `?url=` for one article with its sentences |
| `GET /api/updates` | what changed on the watchlist, signed and ranked | one pass over projects, events and risks |
| `GET /api/monitor` | the list, and recent obstacles on what it reaches | `watchfor.report` |
| `GET /api/watch` | which projects this reader follows, and which by id | for the ☆ buttons |
| `POST /api/watch` | adds or drops a watchlist entry, or one project by `project_id` | **the only write there is** |
| `POST /api/login` | exchanges an email and password for a session cookie; takes a `next` and answers the checked one, `/` if it was refused | — |
| `POST /api/register` | spends an invite code and creates the account; takes and answers `next` the same way | — |
| `POST /api/signup` | asks for an account; with a `code`, is `/api/register` | one email, from the mail budget |
| `POST /api/confirm` | spends a confirmation link; emails the admins once | one email per admin |
| `POST /api/forgot` / `POST /api/reset` | mails a reset link / sets the password from one | one email |
| `POST /api/logout` | ends the session and clears the cookie; needs no session, so it works even for one that already ended | — |

`POST /api/run` is gone, along with `/api/runs`, `/api/commands` and
`/api/discover`. They 404 rather than 403: there is no runner to refuse.

`POST /api/watch` acts on the signed-in account's list, so it needs an account and
not merely a session — an anonymous visitor to an open console gets a 403 saying
so rather than a list with no owner.

Opens `http://127.0.0.1:8765/`. Six views — **Updates**, Monitor, Projects, Sources,
Map, Capex — reading the database live, so it reflects what the last run did
without re-exporting anything. The four heavy answers (the shell index, capex, the
publisher survey, the citations list) are cached until a commit changes the
database, which SQLite counts for us (`PRAGMA data_version`): a second visit to
Capex costs a few milliseconds instead of a rollup, and the first visit after a
run is as fresh as ever. Reload to pick up a run that finished while you were
reading; nothing on the page can start one.

**Different from `tracker export html`, and both are worth having.** The export is
one self-contained file you can email; it is frozen at the moment it was written.
The console is a server: live, reading the database every time it is asked.

Hovering any value shows the sentence behind it. That works because the evidence
gate's per-field quotes are now stored (`source.quotes`, migration 0007) rather
than collapsed into one excerpt — see "Provenance is per field, not per source"
below. Citations recorded before that migration fall back to the source excerpt
and the page says so rather than passing a paragraph off as the sentence behind
one number.

**It runs no commands.** The Commands and Runs views went with the runner (see
above), and later so did the six routines — named sequences such as `sync` →
`ingest geo` → `logic check`, run as one job — whose module had outlived its only
caller and was reachable from nothing but its own tests. The sequence that matters
is the nightly loop, which states why its order is what it is:
[`tracker/overnight.py`](../tracker/overnight.py), started by
[`scripts/overnight.sh`](../scripts/overnight.sh). Single commands run from
`tracker tui`.

**The AI overview** on each project page is the one thing in the console that
is a *reading* of the values rather than one of them. It is a card in the
figures section's ordinary flow, under the figures it is a reading of — it was
briefly pinned
above the tab strip, which made it the one block you could not scroll past. It generates
when you open the row and streams as it is written, and it is cached by content —
so a row is paid for once, and reopening it is free until something about the row
actually changes. It is never stored, never becomes a source, and cannot move
confidence. See `overview.py`.

It is written by `fast_extractor` — `TRACKER_DEEPSEEK_FAST_MODEL` with **reasoning
disabled**, and it is now the *only* tier that does not reason. That is
deliberate, and it is the one place in this tool where speed beats depth: the
briefing is a reading of values already on the page, it is labelled as a model's
opinion, it is never stored, it never becomes a source, and it cannot move
confidence. Nothing it writes reaches the database. Extraction and `infer`, which
do write, both reason.

**The latency here is a thinking question, not a model question**, and that took a
provider migration to be able to act on. Measured across MiniMax's whole roster on
this prompt, time to the first *visible* word ranged from 12.4s to 46.6s — and
`MiniMax-M3` was worse than slow, spending the entire completion budget thinking
and returning an empty briefing. Tokens spent inside `<think>` are invisible, so a
model that streams instantly and then deliberates is not fast; only removing the
reasoning moved the number. On MiniMax the only way to remove it was to pick the
one model that could not think (`M2-her`, 2.7s) — `thinking`, `reasoning_effort`
and `enable_thinking` were all accepted by that API and all ignored, and an
assistant prefill of `</think>` did not suppress it either.

That workaround had a measured cost. `M2-her` is built for dialogue and sometimes
read the data wrong: on Fairwater — construction track `nothing reached`, every
other track passed — it wrote *"All tracks complete; construction the last to
finish"*, inverting the most informative field in the row. It also named a utility
and a permit process that appear nowhere in the data.

DeepSeek honours `thinking: {"type": "disabled"}`, so the fast path is now the
same model as everything else with reasoning switched off at request
time, and **that accuracy trade is gone** — the role is unchanged, but it is no
longer paid for with a worse model. Any reasoning that does arrive is still
stripped as it streams, so it never reaches the page.

One guard survives the move and earns its place:

* the prompt asks for an `[[END]]` sentinel, and `overview.RUNAWAY` cuts the
  **stream** there, or at the point the model starts a second answer. Cutting the
  stream rather than the finished text is what saves the time: abandoning the
  generator closes the connection, so tokens after the answer are never waited
  for. Left alone, `M2-her` wrote 756–982 words against a 110-word instruction,
  repeated itself under headings like "Final answer (last round)", and narrated
  its own word count. "The model stops when asked" is not a property worth
  assuming of a provider on the strength of not yet having seen it fail.

`MODEL_TOKEN_CAP` also survives, empty. It clamped the budget to the 2048 `M2-her`
accepted — without it every request was an HTTP 400 and there was no briefing at
all. The v4 models take 384K, far above anything asked for here, so today it is a
no-op guarding a hazard that has happened once.

The reply is markdown — one sentence, then two or three bullets — rendered to
React elements by a small parser in `app.js`. Deliberately **not** `innerHTML`:
this text is written by a model out of articles fetched from the open web, which
makes it the least trustworthy string in the product, and turning it into markup
would run a path from someone else's page into a signed-in session on the console.
Links are flattened to their text for the same reason. Verified by feeding the
panel a briefing containing `<script>` and an `onerror` attribute: both render as
characters, nothing executes.

What bounds the console is short now. **The bind address**: loopback only, and
`--host` anything else is refused without `--allow-remote`, because anyone who
can reach the port could read the whole dataset and — with `--ai` — spend LLM
tokens a panel at a time. It cannot start a command at all. The runner is gone
from here, and with it the checks that stood in front of it — a typed
confirmation before anything that spends or deletes, and flags validated into an
argument list against the CLI's own catalog. Both still guard `tracker tui`,
which runs commands through the same executor; see
[the terminal interface](tui.md).

`--ai/--no-ai` governs the panels that call a model — the project briefing,
`infer`, the capex overview. They *read* a row and spend tokens, and `tracker
infer` has never written its answer anywhere, which is why spending was always its
own switch rather than a consequence of some other one. `serve --no-ai` is for a
console you would rather nobody could run up a bill on.

**No network requests at all** — React, d3, Lucide, the Census boundary
file and all three webfonts are vendored under `tracker/webui/static/vendor/`
(2 MB), and the server sends a `default-src 'self'` CSP so a CDN URL creeping back
in fails loudly instead of quietly reintroducing the dependency. The front end has
no build step and the repo has no `package.json`: React is a UMD global, the
Meridian component bundle is already compiled, and `htm` supplies JSX-like
templates from tagged template literals.

**The mark**, beside the wordmark in the header of the console and of every public
page, and in the tab, is a citation bracket whose bar stops where the evidence
stops — the empty half of the bracket is this project's one rule drawn literally: a
figure nobody published stays null rather than guessed. It is 168 bytes of inline SVG filled
from `currentColor`, which is what lets a single copy serve both themes (`--primary`
is honey `#a05e1c` on cream and `#dca75f` on espresso) at no request. The favicon
is the same two paths with **no background plate** — a honey tile would sit lit in
dark browser chrome, whereas the bare mark takes whatever the tab strip is. It is
drawn full-height on its 24-unit grid and aligned by baseline rather than centred,
because `dc-tracker` has no descenders and centring the mark on the line box drops
it 3.5px below the wordmark's optical middle.

## Putting the console on the internet

```bash
tracker cloudflare --check     # is everything in place?
tracker cloudflare             # publish it
```

The console still binds loopback. `cloudflared` makes an **outbound** connection
to Cloudflare and relays traffic back down it, so nothing is opened on your
network and no router or firewall changes are involved. `tracker serve --tunnel`
is the same thing in one flag; the command exists because publishing deserves a
readiness check and a second shape.

**Two shapes.** A *named tunnel* is one you created once on your own account: the
hostname is yours and survives a restart, which is what you want if the link is
going to anyone else — re-sending a fresh URL every session is how one ends up
written down somewhere it should not be. A *quick tunnel* is anonymous: a random
`https://<four-words>.trycloudflare.com`, no Cloudflare account, and a different
URL every session. **A quick-tunnel URL cannot be preserved across a restart**;
that is Cloudflare's design, not a missing flag.

Creating the named tunnel is deliberately left to you. It writes credentials into
your home directory and a DNS record into your zone, both of which outlive the
process:

```bash
cloudflared tunnel login
cloudflared tunnel create dc-console
cloudflared tunnel route dns dc-console console.example.com
```

Then record it once, in `.env`, and publishing takes no arguments:

```
TRACKER_TUNNEL_NAME=dc-console
TRACKER_TUNNEL_HOSTNAME=console.example.com
```

```bash
tracker cloudflare          # the configured tunnel; same URL every time
tracker cloudflare --quick  # a throwaway URL instead
```

These are settings rather than flags retyped every session because they describe
the machine, not the run. `--name` and `--hostname` override them **together**:
an explicit `--name` will not inherit the configured hostname, because printing a
real hostname beside a different tunnel produces a URL that looks right and points
at the wrong thing. `serve --tunnel` uses the same pair, so the two ways of
publishing cannot land on different URLs.

Restarting to pick up new code is then just Ctrl-C and the same command. The
console re-reads its static files from disk on every request and stamps every
asset URL with that file's version, so a restart genuinely replaces the front end
— a browser or a CDN edge cannot keep serving the previous one, because a changed
file is a different URL. Only the Python process needs the restart.

**At least one account is required for either shape** and the command refuses to
start without one — `tracker users add you@example.com` — and a published console
keeps requiring one: delete the last account while it runs and it refuses every
sign-in rather than opening. A quick-tunnel hostname
is random but **not secret** — it goes over the wire and Cloudflare knows it — so
it is obscurity, not access control. The sign-in, the per-client and global
lockouts, and the fact that nothing here can start a command are the access
control. The console never sees the tunnel: cloudflared connects to it over
loopback, which means the "refuse a non-loopback bind" check never fires and the
sign-in is what replaces it.

What makes a short password safe is not its length, it is the rate: eight failures
lock one client out for fifteen minutes, and forty across *all* clients within any
fifteen minutes close the gate for fifteen more. The second counter is the one that
matters here, where every request arrives from 127.0.0.1 and an attacker with a
thousand addresses would otherwise get a thousand budgets. Signing in successfully
forgets only your own failures, never the shared count — otherwise anybody with an
account could buy unlimited guesses by signing in as themselves between them.

**`--check` before you need it.** It verifies that an account exists, that
`cloudflared` is
present *and actually executes*, that a `--name` tunnel exists on the account, and
that the database, the front-end files and the public pages are there — then
exits. Worth running once, because two of those fail in ways that are otherwise
discovered at the worst moment: a truncated `cloudflared.exe` is a valid PE file that dies with WinError
193 and no output, and npm's `.CMD` shim on Windows swallows both.

**Behind a proxy, the quick tunnel is relayed.** cloudflared builds its own
`http.Transport` for the one request that asks Cloudflare for a quick tunnel, and
a zero-value Transport has no proxy function — so that request ignores
`HTTPS_PROXY` however it is set, while every other tool on the machine honours it.
On a filtered link that is the difference between working and not: measured
against `api.trycloudflare.com` over an hour, direct swung between 3.8s and 28s
while the proxy stayed near 4s, against a fixed client budget of about ten
seconds. `tracker cloudflare` failed with `context deadline exceeded` roughly
three times in four.

So the console starts a loopback relay and points cloudflared's `--quick-service`
at it. The relay forwards that one request through the proxy and hands the JSON
back; the outbound leg is still TLS to Cloudflare and the only plaintext hop is
inside loopback, where cloudflared and the console already talk. It is not a
general proxy — the upstream host is a constant, only the path travels, and an
absolute request URI is refused. The proxy is found in the environment or, on
Windows, in `Internet Settings`, which is where Windows apps look and Go does not.

`--proxy http://host:port` forces one, `--no-proxy` skips the relay entirely, and
`--check` prints which was found. Attempts are retried three times regardless,
because the underlying failure is a latency race rather than a refusal.

Before this, a failed request did something worse than fail: the error text
contains the API's own URL, the hostname pattern matched it, and the console
printed `public: https://api.trycloudflare.com` — a link to Cloudflare's API
presented as your console.

If it still times out, use a named tunnel. It never calls that endpoint.
