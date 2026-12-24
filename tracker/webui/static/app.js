/* The dc-tracker console.
 *
 * A port of the `DC Tracker Console.dc.html` mockup to real React. The mockup's
 * logic was already a pure data function — every style string, chip and track
 * segment computed in one `renderVals()` — so this is mostly the same code with
 * `{{ }}` become `${}` and `<sc-for>` become `.map`.
 *
 * One thing the port deliberately does NOT carry over. The mockup re-derived
 * track progress in JavaScript with its own shortcuts ("phase is operational, so
 * the power track is complete"). `tracker/tracks.py` already does that properly
 * and refuses exactly that inference: building ahead of power is routine and a
 * finished shell waiting on a substation is the single most valuable signal in
 * the dataset. So `project.standing` comes from the API and nothing here guesses.
 */

import { AccountView, AdminView } from "/static/views-account.js";
import { MonitorView } from "/static/views-monitor.js";
import { MapView } from "/static/views-map.js";
import { ExposureList, RulesView, eases } from "/static/views-rules.js";
import { PageHead } from "/static/ui.js";

const html = htm.bind(React.createElement);
const { useState, useEffect, useMemo, useRef, useCallback } = React;

/* A fragment, so one loop iteration can emit a group header plus its row without
   wrapping them in a div, which would break a grid that wants them as direct
   children. */
const Frag = React.Fragment;
const NS = window.MeridianDesignSystem_6e9015 || {};
const {
  Button, Card, CardHeader, CardTitle, CardDescription, Input, Select, Switch,
  Table, TableHeader, TableBody, TableRow, TableHead, Tabs, TabsList, TabsTrigger,
  StatCard, EmptyState, Skeleton, Glyph, Badge, Alert,
  /* Vendored with the bundle and unused until the sources page needed a large
     modal. It already handles Escape and locks body scroll — the two things a
     hand-rolled dialog gets wrong. */
  Dialog, DialogContent,
} = NS;

/* ---- vocabulary ---------------------------------------------------------- */

const TRACKED = ["name", "company", "customer", "city", "state", "mw_planned",
  "mw_built", "investment_usd", "phase", "first_announced", "expected_online", "blocker"];
/* Shown behind the "all fields" switch, with the tracked twelve. `h200_equivalent`
 * belongs here rather than in TRACKED: those twelve are the PRD's definition of
 * done and "9 of 12" is quoted in the docs, the header and the export, so a
 * thirteenth would silently restate every one of those numbers. */
const AUDIT = ["h200_equivalent", "county", "lat", "lon", "confidence", "last_verified_at"];
const RIGHT = new Set(["mw_planned", "mw_built", "investment_usd", "h200_equivalent",
                       "confidence", "lat", "lon"]);
/* Not a field: a column the server computes (`webui/query.py`'s `days_late`), drawn
 * beside the phase it qualifies so it is on screen without scrolling sideways. */
const LATE_COL = "days_late";
const withLateColumn = (keys) => {
  const at = keys.indexOf("phase");
  return at < 0 ? [...keys, LATE_COL] : [...keys.slice(0, at + 1), LATE_COL, ...keys.slice(at + 1)];
};

/* The projects table, fitted to the page (2026-10-21).
 *
 * The default view used to run 1,538px wide inside a 1,387px card on a 1,456px
 * screen, so a reader scrolled sideways, and because the card was a sideways
 * scroller the header could not stay pinned either. It now fits: a fixed layout
 * with set widths for the short columns, the two names sharing what is left and
 * cut with an ellipsis, town and state in one column, and the columns in reading
 * order — who, where, how far along, how big, when — rather than ranked by how
 * often each is filled, which put State before Phase and Running before Planned.
 * The "all fields" view keeps the old sideways-scrolling table: its twenty
 * columns cannot fit, and it is opened for checking data rather than reading. */
const LOCATION_COL = "location";
const TABLE_ORDER = ["name", "company", "customer", LOCATION_COL, "city", "state", "phase",
  LATE_COL, "mw_planned", "mw_built", "investment_usd", "first_announced", "expected_online",
  "blocker"];
//: px, measured against the widest header and value of each on a production copy:
//: a capacity header ("PLANNED", its sort mark, "MW" under it) is wider than any
//: figure in the column. A column not listed (the names, the obstacle) shares
//: what is left. The number's column also holds the watch star, a four-digit number
//: and the mark of a row shown short: at 64 every number read "…" to anyone signed in.
const FIT_WIDTH = {
  id: 104, company: 170, customer: 150, [LOCATION_COL]: 150, city: 130, state: 76,
  phase: 112, [LATE_COL]: 80, mw_planned: 122, mw_built: 122, investment_usd: 122,
  first_announced: 124, expected_online: 116, filled: 72, tracks: 108,
};
const sortKeyOf = (key) => (key === LOCATION_COL ? "state" : key);
//: The class a fitted column carries, so app.css can let it go on a narrow window.
const fitClass = (key) => (key === "first_announced" || key === "expected_online" ? "dc-col-date" : "");

function fitColumns(visible) {
  const keys = withLateColumn(visible);
  const placed = keys.includes("city") && keys.includes("state")
    ? keys.filter((k) => k !== "state").map((k) => (k === "city" ? LOCATION_COL : k))
    : keys;
  const rank = (k) => (TABLE_ORDER.indexOf(k) < 0 ? TABLE_ORDER.length : TABLE_ORDER.indexOf(k));
  return ["id", ...[...placed].sort((a, b) => rank(a) - rank(b))];
}

/*: Column heading, unit, and the tooltip that says what the number is OF.
 *
 * The table used to head every column with its own database field name —
 * `mw_planned`, `first_announced`, `investment_usd` — which is precise and
 * answers none of a reader's questions. Worse, it left the *unit* to be inferred
 * from the values, so a capacity column and a dollar column looked alike at a
 * glance and the reader had to stop and check.
 *
 * `unit` is rendered under the label in the header, once, instead of on every
 * cell. A unit repeated 25 times down a column is noise; a unit in the heading is
 * the thing a scanner actually needs.
 *
 * `why` is the tooltip. Each says what the figure is a figure OF, because that is
 * the question this dataset gets wrong most often — see `BASIS`.
 *
 * `zh` is the Chinese name from the reader docs' field dictionary
 * (`docs/zh/fields.md`), shown under the English one where a field is named on its
 * own — the client reads in Chinese, and saw `mw_planned` where a name belonged. */
const COLUMN = {
  id: { label: "#", why: "Row id. Hover for the identity key this row is stored under." },
  name: { label: "Project", zh: "项目", why: "The campus name the winning source uses." },
  company: { label: "Operator", zh: "运营商", why: "Who runs the site. Other parties — the developer, the landowner, the tenant, the utility — are in the project drawer." },
  customer: { label: "Buyer", zh: "买方", why: "Who occupies the site and pays for the compute. Empty is often correct: a hyperscaler building for itself has no external tenant." },
  city: { label: "City", zh: "城市" },
  location: { label: "Location", zh: "地点", why: "The town and state the campus is filed under. Sorts by state." },
  county: { label: "County", zh: "县" },
  state: { label: "State", zh: "州" },
  phase: { label: "Phase", zh: "阶段", why: "The furthest stage any source puts the campus at." },
  mw_planned: { label: "Planned", zh: "规划容量", unit: "MW", why: "Capacity at full build. Hover a marked figure: not every megawatt is the same kind." },
  mw_built: { label: "Running", zh: "运行容量", unit: "MW", why: "Capacity a source says is energised and serving today." },
  investment_usd: { label: "Investment", zh: "投资", unit: "USD", why: "Only figures a source confirmed for this specific site." },
  h200_equivalent: { label: "Compute", zh: "算力（H200 等效）", unit: "H200-eq", why: "The capacity restated as accelerators. Derived from MW unless a source stated a chip count." },
  first_announced: { label: "Announced", zh: "宣布时间", why: "When the project first became public." },
  expected_online: { label: "Online", zh: "上线时间", why: "Expected in service. A source saying only a year normalises to 1 January, so read these as approximate." },
  blocker: { label: "Biggest obstacle", zh: "最大障碍", why: "The most severe open obstacle. Most projects have none, and that is usually the truth." },
  confidence: { label: "Confidence", zh: "可信度", unit: "0-3", why: "How much to trust this row without checking it yourself. 3 needs two independent sources or a human sign-off." },
  lat: { label: "Lat", zh: "纬度" },
  lon: { label: "Lon", zh: "经度" },
  last_verified_at: { label: "Verified", zh: "核实时间", why: "When a person last signed the row off." },
  days_late: { label: "Late", zh: "疑似延期", why: "A suspected delay: how long ago the campus's own online date passed — the whole month, quarter or year it names — with nothing reported since saying it is running. Empty when it is not one." },
};

const columnLabel = (key) => (COLUMN[key] || {}).label || key;

/* Coverage at or above this shows by default. Chosen so the default table is
 * mostly populated rather than mostly dashes; everything below it is one switch
 * away and the switch says how many. */
const DENSE_THRESHOLD = 50;

/* label, and the sentence shown when a value has no quote of its own. */
const TIER = {
  reported:    ["quoted", "reported"],
  derived:     ["derived", "derived"],
  unconfirmed: ["待确认", "unconfirmed"],
  inferred:    ["inferred", "inferred"],
  defaulted:   ["default", "defaulted"],
  missing:     ["null", "missing"],
  na:          ["n/a", "not applicable"],
};
const TIER_NOTE = {
  missing: "Empty. Nobody has said. That is often the right answer rather than a gap — most projects have no problem to report and no named tenant.",
  defaulted: "Nobody has said, and this field cannot be left blank. It is counted and filtered as the fallback: a guess, not a fact.",
  unconfirmed: "待确认 — a source gave this figure but we could not find a sentence proving it. Kept so it can be checked later, and it counts for nothing until then.",
};
/* Phase hue lives on the map only, where a legend explains it. */
const PHASE_TOKEN = {
  announced: "--chart-5", permitting: "--chart-1", construction: "--chart-3",
  operational: "--chart-2", paused: "--warning", cancelled: "--muted-foreground", denied: "--danger",
};
const SEV_TOKEN = { watch: "--muted-foreground", material: "--warning", blocking: "--danger" };
const SEV_ORDER = ["watch", "material", "blocking"];

/* ---- formatting ---------------------------------------------------------- */

/* The trillions branch is not hypothetical. Summing investment by buyer put
   OpenAI at $3.2tn — inflated by duplicate rows and programme totals, but real
   output all the same, and it printed as "$3215B", which reads as a typo. */
const fmtUSD = (v) => v == null ? "—"
  : v >= 1e12 ? "$" + (v / 1e12).toFixed(1).replace(/\.0$/, "") + "T"
  : v >= 1e9 ? "$" + (v / 1e9).toFixed(1).replace(/\.0$/, "") + "B"
  : v >= 1e6 ? "$" + Math.round(v / 1e6) + "M"
  : "$" + v.toLocaleString();

function fmt(key, v) {
  if (v == null || v === "") return "—";
  if (key === "mw_planned" || key === "mw_built") return Number(v).toLocaleString();
  if (key === "investment_usd") return fmtUSD(v);
  // Six or seven digits in a table cell are unreadable, and the underlying
  // figure is two significant figures anyway — "690k" says everything "690,000"
  // does without implying the extra precision.
  if (key === "h200_equivalent") {
    const n = Number(v);
    return n >= 1e6 ? (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M"
         : n >= 1e3 ? Math.round(n / 1e3) + "k"
         : String(n);
  }
  if (key === "lat" || key === "lon") return Number(v).toFixed(4);
  if (key === "first_announced" || key === "expected_online") return String(v);
  if (key === "last_verified_at" || key === "updated_at") return String(v).slice(0, 10);
  return String(v);
}
const place = (p) => (p.city || (p.county ? p.county + " Co." : "")) + (p.state ? ", " + p.state : "");
/* A company as every page prints it: the one name the server gives each company
 * (`company.display_names` — the roster's, else the spelling most rows use), not
 * whichever of NTT's eight spellings this row's source happened to use. */
const companyName = (p) => p.company_name || p.company;
/* Null when the tenant the field names has left (`customer_former`, migration 0044):
 * every surface that asks "who buys this campus now" reads that as nobody. */
const customerName = (p) => p.customer_former ? null : (p.customer_name || p.customer);
/* "Cyxtera, until 2023 — lease rejected": who the field still names, and why not now. */
const formerText = (f) => `${f.name}${f.ended_on ? `, until ${f.ended_on.slice(0, 4)}` : ""}`;
/*: A risk category in a reader's words, and its severity separately.
 *
 * The table printed the stored pair verbatim — `grid_capacity/blocking`,
 * `water/material` — which is two facts welded into one slug with an underscore
 * and a slash in it. The category is what is wrong and the severity is how badly;
 * they answer different questions and a reader scanning for the blocking ones
 * should not have to parse a string to find them. */
const RISK_LABEL = {
  grid_capacity: "Grid capacity",
  transmission: "Transmission",
  permitting: "Permitting",
  environmental: "Environmental",
  equipment_supply: "Equipment supply",
  chip_supply: "Chip supply",
  financing: "Financing",
  offtake: "No committed buyer",
  community_opposition: "Local opposition",
  water: "Water",
  unclassified: "Unclassified",
};

const riskLabel = (slug) => RISK_LABEL[slug] || (slug || "").replace(/_/g, " ");

/*: A share-of-total bar, drawn under a number in a table cell.
 *
 * The job is "compare magnitude across rows", and the table already prints the
 * magnitude — what it could not do is let the eye rank twelve rows without
 * arithmetic. A 2px rule under the figure does that at no cost in height and no
 * cost in ink.
 *
 * **One hue for every bar, never a ramp.** Colouring each bar darker-where-bigger
 * would double-encode length as lightness, spend the one free channel on
 * information the bar already carries, and make a nominal list look ordered by
 * something other than the number. Single series, single colour.
 *
 * Scaled to the largest row rather than to the column total, because the question
 * a reader asks of a ranked table is "how does this compare with the biggest",
 * not "what fraction of everything is this" — and against a total, eleven of
 * twelve bars would be slivers. */
function ShareBar({ value, max, title }) {
  if (!value || !max || value <= 0) return null;
  const pct = Math.max(1.5, Math.min(100, (value / max) * 100));
  return html`
    <div aria-hidden="true" title=${title}
         style=${{ marginTop: 3, height: 2, borderRadius: 999, width: "100%",
                   background: "color-mix(in oklab, var(--muted-foreground) 12%, transparent)" }}>
      <div style=${{ width: `${pct}%`, height: "100%", borderRadius: 999,
                     background: "color-mix(in oklab, var(--primary) 62%, transparent)" }}></div>
    </div>`;
}

const chip = (token, outline) => {
  const t = `var(${token})`;
  return {
    display: "inline-flex", alignItems: "center", height: 22, padding: "0 9px",
    borderRadius: 999, fontFamily: "var(--font-mono)", fontSize: 12,
    letterSpacing: ".02em", whiteSpace: "nowrap",
    ...(outline
      ? { background: "transparent", color: "var(--foreground)", border: "1px solid var(--input)" }
      : { background: `color-mix(in oklab, ${t} 14%, transparent)`, color: t,
          border: `1px solid color-mix(in oklab, ${t} 32%, transparent)` }),
  };
};

/*: A suspected delay: the campus's own online date has passed and nothing reported
 * since says it is running.
 *
 * Drawn, never decided here. Whether "Q3 2025" is over yet, whether a tranche still
 * to come explains the date, whether a forecast counts as news — the server answers
 * all of it with the function `tracker logic check` uses (`tracker/delays.py`), and a
 * second copy in the browser would part company with it on the first boundary.
 * `days_late` counts to the payload's own `as_of`. The tooltip is the server's
 * one-sentence reason. */
const daysText = (n) => `${Number(n).toLocaleString()} day${n === 1 ? "" : "s"}`;

function DelayChip({ delay, compact = false, short = false }) {
  if (!delay) return null;
  // `short` is the fitted table's column: "81d", the reason on hover.
  const text = short ? `${Number(delay.days_late).toLocaleString()}d`
    : compact
    ? daysText(delay.days_late)
    : `Suspected delay — expected online ${delay.stated}, passed ${daysText(delay.days_late)} ago, no news of going live`;
  // The long form wraps: it is a sentence, and a pill that cannot wrap pushes the
  // header wider than a phone.
  const wrap = compact ? {} : { whiteSpace: "normal", height: "auto", minHeight: 22,
                                lineHeight: "18px", padding: "2px 10px" };
  return html`<span style=${{ ...chip("--warning"), ...wrap }} title=${delay.reason}>${text}</span>`;
}

/* A campus the server could not build whole (`webui/faults.py`): what it is shown
 * without. Said on the row, because a missing part otherwise reads as nothing to say —
 * an empty field with no reason beside it looks like one nobody has looked at. */
const shortText = (p) => p.short && p.short.length
  ? `Shown without ${p.short.join(", ")}: building that failed. The administrators are told.`
  : null;
const ShortMark = ({ p }) => shortText(p) && html`
  <abbr title=${shortText(p)} aria-label=${shortText(p)}
        style=${{ marginLeft: 3, fontWeight: 700, textDecoration: "none", cursor: "help",
                  color: "var(--warning)" }}>!</abbr>`;

/* Which tier a field sits at, and the sentence behind it. Both come from the
   API — `gaps.provenance()` — so the page never has to reason about evidence. */
const provOf = (p, key) => (p.prov || {})[key] || null;

/* The claim envelope (migration 0015): what a value is a value *of*, and how
 * exactly the article stated it. Rendered as one glyph on the number rather than
 * as columns of its own — these qualify a figure, they are not figures, and a
 * `bound` column would be empty on most rows and would break the numeric
 * alignment on the rest.
 *
 * Silent unless an axis has something to say. That is the whole discipline: the
 * previous round of added fields were rendered unconditionally, so they were
 * noise on the 190 rows where nothing was in dispute. */
const axesOf = (p, key) => provOf(p, key)?.axes || null;
/* `at_least` is a SUFFIX — "350+" rather than "≥350" — because that is how a
 * reader outside this codebase writes "or more", and the floor is the case that
 * matters most here: Fairwater's 350 MW rests on "Each exceeds 350 MW". The other
 * two stay prefixes, where they read naturally and where no plain-ASCII suffix
 * exists that is not ambiguous with a minus sign. */
const BOUND_PREFIX = { approximate: "~", at_most: "≤" };
const BOUND_SUFFIX = { at_least: "+" };
const withBound = (text, bound) =>
  text == null || text === "" || !bound || bound === "exact"
    ? text
    : `${BOUND_PREFIX[bound] || ""}${text}${BOUND_SUFFIX[bound] || ""}`;
const SCOPE_NOTE = {
  programme: "a programme-wide figure, not this campus",
  region: "economic impact on the region, which is not capex",
  portfolio: "the operator's whole estate, not this site",
  unnamed: "the article did not say what this figure covers",
};
const MODALITY_NOTE = {
  speculated: "reported as a rumour, not stated",
  targeted: "a target, not a commitment",
  contracted: "signed, filed or committed",
  achieved: "已完成 — the article says this has happened",
};
/* A year-precision date rendered as `2024-01-01` asserts a precision nobody
 * published. `normalize.parse_date` has always known the difference. */
const DATE_PRECISION_FMT = { year: 4, month: 7, quarter: 4, half: 4 };
const tierOf = (p, key) => (p[key] == null || p[key] === "") ? "missing" : (provOf(p, key)?.tier || "reported");
/* What a phase nobody has given reads as. Stored, filtered and exported as `announced`. */
const UNSAID = "not stated";
/* Why a 待确认 value is 待确认.
 *
 * One tier, two causes, opposite remedies. The ordinary one is that nothing
 * quotable backs the value, and the fix is another source. The other is that the
 * quote is real and the figure is not this site's — a programme total lifted from
 * an article about one campus — and the fix is a correction, because going
 * looking for a citation would find one and it would still be wrong.
 *
 * Recorded by the ingest path, read back here. Never recomputed in the browser:
 * that would sometimes accuse a figure no gate ever demoted. */
const whyUnconfirmed = (p, key) =>
  tierOf(p, key) === "unconfirmed" ? (p.unconfirmed_because || {})[key] || null : null;

function quoteOf(p, key) {
  const tier = tierOf(p, key);
  const pr = provOf(p, key);
  if (tier === "missing") {
    // If the backend knows the field cannot apply here, say which reason it is
    // rather than the generic "no source asserted this".
    const why = (p.nulls || {})[key];
    if (why?.status === "not_applicable" && why.reason) {
      return { text: `Not applicable — ${why.reason}`, exact: false };
    }
    // Searched for twice and set by nothing: an answer, not a gap.
    if ((why?.status === "not_stated" || why?.status === "unconfirmed_find") && why.reason) {
      return { text: why.reason, exact: false };
    }
    if (why?.reason) return { text: `${TIER_NOTE.missing}\n\n${why.reason}`, exact: false };
    return { text: TIER_NOTE.missing, exact: false };
  }
  if (pr?.quote) return { text: pr.quote, exact: !!pr.quote_is_exact, url: pr.source_url };
  // A value no citation's claim holds — a campus phase its named buildings lifted.
  // The server says what set it; there is no sentence to show, and borrowing another
  // claim's is how "operational" once sat over "Switch has unveiled plans".
  if (pr?.via) return { text: pr.via.charAt(0).toUpperCase() + pr.via.slice(1) + ".", exact: false };
  return { text: TIER_NOTE[tier] || "No excerpt recorded for this value.", exact: false };
}

/* ---- api ----------------------------------------------------------------- */

/* The session is gone: go to the sign-in page, and come back to this one after.
 *
 * `/` is no longer the way back — for a signed-out browser it is the public front
 * page — so the path rides along as `next`, which the server checks against the
 * console's own pages before it will send anybody there. Only the path: a query
 * is never carried.
 *
 * Never settles: the navigation is already in flight, and resolving here would let
 * callers paint an error for the frame before it happens. */
function toSignIn() {
  window.location.replace("/signin?next=" + encodeURIComponent(window.location.pathname));
  return new Promise(() => {});
}

async function api(path, options) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
    body: options?.body ? JSON.stringify(options.body) : undefined,
  });

  // An expired session used to be invisible: the page kept showing the data it
  // had, every request 401'd silently, and each feature reported its own
  // misleading local reason — the 3D map said "unavailable offline" when what
  // had actually happened was that the cookie ran out. Stale numbers that look
  // live are worse than no page, so go to /signin and come back.
  if (res.status === 401) return toSignIn();

  const text = await res.text();
  let payload = null;
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    // NOT `{error: text}`. When the console is behind a tunnel or a proxy and the
    // server is down — a restart, say — what comes back is the *provider's* HTML
    // error page, and taking its markup as an error message dumped a full
    // Cloudflare 502 document into the console's error box under the heading "the
    // console could not read the database". Two wrong statements at once: it is
    // not the database, and the console never answered at all.
    payload = { error: null, html: text };
  }
  // The body travels with the error. A refusal sometimes carries more than a
  // sentence — the confirmation word for a command, say — and the caller cannot
  // get at it if only the message survives.
  if (!res.ok) {
    // `unreachable` means "something in front of the console answered instead of
    // it", and a JSON `error` body is proof that it did not — that shape comes
    // from `Handler._error` and from nowhere else. Without this test the console's
    // own 503s were reported as the console being down, which is the opposite of
    // what happened and sends the reader to check the tunnel.
    const answered = payload?.error != null;
    throw Object.assign(new Error(payload?.error || _gatewayReason(res) || res.statusText),
                        { status: res.status, payload,
                          unreachable: _isGateway(res.status) && !answered });
  }
  return payload;
}

/* 502/503/504 from in front of the console: something between the browser and
 * the server answered instead of it. Worth its own name because the honest
 * message is the opposite of an application error — the console is fine and
 * unreachable, and the reader should wait rather than investigate. */
function _isGateway(status) {
  return status === 502 || status === 503 || status === 504;
}

function _gatewayReason(res) {
  if (!_isGateway(res.status)) return null;
  return `the console did not answer (HTTP ${res.status}). It is probably restarting, or the `
       + `tunnel in front of it has not reconnected yet.`;
}

/* POST, then read server-sent events off the response body.
 *
 * `EventSource` is GET-only, and the two things that stream here both spend
 * money — a GET that costs money is one a back button will happily re-issue. So
 * the request stays a POST and we parse the frames by hand, which is about
 * fifteen lines and buys the right verb. */
async function apiStream(path, body, onEvent, signal) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (res.status === 401) return toSignIn();
  if (!res.ok) {
    const text = await res.text();
    let payload = null;
    try { payload = text ? JSON.parse(text) : null; } catch { payload = null; }
    throw Object.assign(new Error(payload?.error || text || res.statusText), { status: res.status });
  }

  const reader = res.body.getReader();
  const decode = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decode.decode(value, { stream: true });
    // Frames are separated by a blank line; a partial one stays in the buffer.
    let cut;
    while ((cut = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const payload = frame.split("\n")
        .filter((l) => l.startsWith("data:"))
        .map((l) => l.slice(5).trim())
        .join("");
      if (!payload) continue;
      try { onEvent(JSON.parse(payload)); } catch { /* a torn frame costs a few words */ }
    }
  }
}

/* The one thing CSS cannot express here: below the breakpoint the table is not
 * restyled, it is replaced by a different component. Everything else that
 * changes on a narrow screen is a media query in app.css. */
const NARROW = "(max-width: 720px)";

function useMedia(query) {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mql = window.matchMedia(query);
    const onChange = () => setMatches(mql.matches);
    onChange();
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  }, [query]);
  return matches;
}

/* ---- small shared pieces ------------------------------------------------- */

/* The identity mark: a citation bracket with a bar that starts at the source and
 * stops where the evidence stops, so the empty half of the bracket is the
 * governing rule drawn literally — an unpublished figure stays null rather than
 * guessed.
 *
 * Inline and in `currentColor` rather than an <img> to a file: it is 168 bytes,
 * so a request would cost more than the drawing, and filling from the cascade is
 * what lets one copy serve both themes — `--primary` is honey #a05e1c on cream
 * and #dca75f on espresso — without a second asset or a media query.
 *
 * `aria-hidden`, because the wordmark it sits beside already says the name; a
 * label here would make a screen reader announce it twice. */
const Mark = ({ size = 20, color = "var(--primary)" }) => html`
  <svg viewBox="0 0 24 24" width=${size} height=${size} fill="currentColor"
       aria-hidden="true" style=${{ display: "block", flex: "none", color }}>
    <path d="M2 2h6v3H5v14h3v3H2zM22 2h-6v3h3v14h-3v3h6z" />
    <path d="M5 10h8v4H5z" />
  </svg>`;

/* One log line, with its ANSI colour intact.
 *
 * Every run is a React child, so the text is escaped on the way in — log lines
 * carry URLs and headlines fetched from the open web, and hand-built markup is
 * how one of those becomes a script tag. */
/* Every page's header (`ui.js`). Still called Eyebrow here, and passed to the map
   view under that name, so the call sites did not move. */
const Eyebrow = PageHead;

/* A value, with the sentence behind it one hover — or one tap — away.
 *
 * Hover alone made the product's central interaction unreachable on a phone: no
 * pointer, no quote, and the underline styles sat there implying something you
 * could not do. So a click toggles it too, which costs a mouse user nothing and
 * gives a touch user the feature at all.
 *
 * `stopPropagation`, because in the table a row click opens the drawer and on a
 * card the whole thing is a button — without it, asking for a quote would also
 * navigate.
 *
 * Keyboard deliberately does NOT get a tab stop here. Twelve fields across 124
 * rows is 1,488 of them, which would wreck the one thing keyboard navigation is
 * for. The keyboard path to the same evidence already exists and is better: the
 * row is focusable, Enter opens the drawer, and the drawer lists every field
 * with its tier and its quote inline.
 */
function Value({ project, field, text, extra, onQuote }) {
  const tier = tierOf(project, field);
  // An empty cell that is empty *correctly* reads differently from one that is
  // simply unknown.
  const nullStatus = tier === "missing" ? (project.nulls || {})[field]?.status : null;
  const na = nullStatus === "not_applicable";
  // "not stated": searched for twice, and nobody published it. A figure only the
  // search agent found reads "unconfirmed" — it may look, never set.
  const said = { not_stated: "not stated", unconfirmed_find: "found, unconfirmed" }[nullStatus];
  // The column cannot be blank, so it holds "announced" where nobody gave a phase.
  // Printed as such it read as somebody's report.
  const unsaid = field === "phase" && tier === "defaulted" ? UNSAID : null;
  const axes = axesOf(project, field);
  // Two qualifiers that cost no space: the hedge the article used, and the
  // precision it gave a date to. Both make the cell *shorter* — "2024" instead
  // of "2024-01-01" — while claiming less.
  let shown = text ?? (said || unsaid || fmt(field, project[field]));
  if (axes && text == null) {
    const cut = DATE_PRECISION_FMT[axes.date_precision];
    if (cut && typeof shown === "string") shown = shown.slice(0, cut);
    shown = withBound(shown, axes.bound);
  }
  /* A capacity that is NOT the kind the column is defined as gets a mark; one
   * that is, or that nobody qualified, does not.
   *
   * Marking the exception rather than the rule is the whole design. The honest
   * alternative — a basis label on all 25 rows — is the same information and
   * unreadable, because the reader has to compare 25 labels to find the two that
   * differ. Here the eye lands on exactly the figures that are not comparable
   * with the rest of the column. */
  const odd = ODD_BASIS[field] && ODD_BASIS[field][project[`${field}_basis`]];

  return html`
    <span class=${`dc-v dc-v--${na || said ? "na" : tier}`} style=${extra}
          onMouseEnter=${(e) => onQuote(e, project, field)}
          onMouseLeave=${() => onQuote(null, project, field, { hover: true })}
          onClick=${(e) => { e.stopPropagation(); onQuote(e, project, field, { sticky: true }); }}
          >${shown}${odd && html`<abbr style=${{ marginLeft: 4, fontSize: 10,
              textDecoration: "none", color: "var(--warning)", cursor: "help" }}
              title=${odd.why}>${odd.mark}</abbr>`}</span>`;
}

/*: Per capacity column, the bases that are NOT what that column means.
 *
 * `mw_planned` and `mw_built` are the power of the whole campus (decided
 * 2026-10-31). A figure the article gives as the computing load alone is 10-30%
 * lower and one measuring a generator is several times higher, so summing them with
 * the rest is adding unlike quantities — and nothing on the page used to say so.
 *
 * `facility` and an absent basis are deliberately unmarked. The first is what the
 * column claims and needs no annotation; the second is the common case, and
 * marking two thirds of the table teaches a reader to ignore the mark. Until
 * 2026-12-24 the mark was on the site's power, from when the column meant the load. */
const ODD_BASIS = {
  mw_planned: {
    it_load: { mark: "◒", why: "This figure is the computing load alone. The whole site draws more, typically 10-30%, and no source gives that. Not comparable with the unmarked figures." },
    nameplate: { mark: "⚡", why: "This figure is a generator's rating, not a data-center load at all. Usually several times higher than the campus's own capacity." },
  },
  mw_built: {
    it_load: { mark: "◒", why: "This figure is the computing load alone. The whole site draws more, typically 10-30%, and no source gives that. Not comparable with the unmarked figures." },
    nameplate: { mark: "⚡", why: "This figure is a generator's rating, not a data-center load at all." },
  },
};

/* Column order and the default column set, both taken from measurement.
 *
 * Hand-picking which columns to show would be a way of choosing how full the
 * table looks. Sorting them by their real coverage is not: the sparse fields are
 * still there, one click away, and the switch says how many it is hiding. As
 * coverage improves, columns promote themselves.
 */
function useColumns(data, showAll) {
  return useMemo(() => {
    const pct = Object.fromEntries(
      (data.gaps?.fields || []).map((g) => [g.field, g.measurable ? g.pct : null]),
    );
    // An unmeasurable field (blocker, customer) sorts last but keeps its real
    // fill count — it has no percentage because absence there carries no
    // information, not because nobody counted.
    const rank = (f) => (pct[f] == null ? -1 : pct[f]);
    const ordered = [...TRACKED].sort((a, b) => rank(b) - rank(a));
    const dense = ordered.filter((f) => rank(f) >= DENSE_THRESHOLD);
    return {
      ordered,
      visible: showAll ? ordered : dense,
      hidden: ordered.length - dense.length,
      pct,
    };
  }, [data, showAll]);
}

/* The five-segment strip. Reached segments are ink; a segment merely *implied*
   by a later milestone on another track is half-strength, because a deduction is
   not a citation; a blocked track's remaining segments turn rose. */
function TrackStrip({ standing, tracks }) {
  return html`<div style=${{ display: "inline-flex", gap: 2 }}>
    ${standing.tracks.map((t) => {
      const total = (tracks.find((x) => x.key === t.track) || {}).milestones?.length || 1;
      const reached = t.reached.length;
      const onlyImplied = reached > 0 && t.reached.every((m) => t.implied.includes(m));
      const cls = reached === 0
        ? (t.blockers.length ? "dc-seg-cell--blocked" : "dc-seg-cell--todo")
        : onlyImplied ? "dc-seg-cell--implied" : "dc-seg-cell--reached";
      return html`<span key=${t.track} class=${`dc-seg-cell ${cls}`}
                        style=${{ width: Math.max(8, 26 / total) }} />`;
    })}
  </div>`;
}

/* ---- quote popover ------------------------------------------------------- */

function QuotePopover({ quote }) {
  if (!quote) return null;
  const tier = TIER[quote.tier] || TIER.reported;
  return html`
    <div class="dc-pop" style=${{
      position: "fixed", zIndex: 70, left: quote.x, top: quote.y, width: "min(400px, 86vw)",
      padding: "13px 15px", background: "var(--surface)", border: "1px solid var(--border)",
      borderRadius: 14, boxShadow: "var(--shadow-pop)", pointerEvents: "none" }}>
      <div style=${{ display: "flex", alignItems: "center", gap: 8, marginBottom: 7, flexWrap: "wrap" }}>
        <span style=${chip(quote.tier === "reported" ? "--foreground"
          : quote.tier === "unconfirmed" ? "--warning"
          : quote.tier === "inferred" ? "--chart-5" : "--muted-foreground")}>${tier[0]}</span>
        ${quote.why && html`<span style=${chip("--danger")}>not this site's figure</span>`}
        ${/* The scope chip. This is the one Hyperion needed: three investment
              figures on one row, none of them in conflict, because $10B was the
              buildout, $27B the campus JV and $50B the regional economic impact.
              Shown only when the scope is something other than this campus —
              a chip on every row saying "this site" would be noise. */
          quote.scope && quote.scope !== "this_site" && html`
          <span style=${chip(quote.scope === "unnamed" ? "--muted-foreground" : "--warning")}
                title=${SCOPE_NOTE[quote.scope] || ""}>
            ${quote.scope.startsWith("block:") ? quote.scope.slice(6) : quote.scope}
          </span>`}
        ${/* Modality, and likewise silent on the default. A target read as an
              achievement is how a 2027 milestone came to count as reached. */
          quote.modality && quote.modality !== "planned" && html`
          <span style=${chip(quote.modality === "achieved" ? "--success" : "--muted-foreground")}
                title=${MODALITY_NOTE[quote.modality] || ""}>${quote.modality}</span>`}
        ${/* The sentence below prints no date: say where the date is from. */
          quote.byArticle && html`
          <span style=${chip("--muted-foreground")}
                title="No sentence prints the date. It is the day this article, which announces the project, was published, or the day before.">
            dated by its article</span>`}
        ${quote.exact === false && quote.hasQuote && html`
          <span style=${{ fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--muted-foreground)" }}>
            from the source excerpt, not this field's own sentence
          </span>`}
      </div>
      ${quote.why && html`
        <p style=${{ margin: "0 0 8px", fontSize: 12, lineHeight: "18px", color: "var(--danger)" }}>
          ${quote.why.note}
        </p>`}
      <p style=${{ margin: 0, fontSize: 14, lineHeight: "21px" }}>
        ${quote.exact ? `“${quote.text}”` : quote.text}
      </p>
    </div>`;
}

function useQuote() {
  const [quote, setQuote] = useState(null);
  //: A tapped quote stays until dismissed; a hovered one follows the pointer.
  //: Without the distinction, moving the mouse off a cell would instantly close
  //: a popover the reader had just tapped open.
  const sticky = useRef(false);

  const show = useCallback((event, project, field, opts = {}) => {
    if (event === null) {
      if (opts.hover && sticky.current) return; // mouse left; the tap holds it
      sticky.current = false;
      return setQuote(null);
    }
    const key = `${project.id}:${field}`;
    if (opts.sticky && sticky.current && quote?.key === key) {
      // Tapping the same value again closes it.
      sticky.current = false;
      return setQuote(null);
    }
    if (opts.sticky) sticky.current = true;

    const r = event.currentTarget.getBoundingClientRect();
    const W = 400, H = 150;
    const below = r.bottom + H + 16 < window.innerHeight;
    const q = quoteOf(project, field);
    setQuote({
      key,
      x: Math.max(10, Math.min(r.left, window.innerWidth - W - 12)),
      y: below ? r.bottom + 8 : Math.max(10, r.top - H - 8),
      text: q.text, exact: q.exact, hasQuote: !!provOf(project, field)?.quote,
      tier: tierOf(project, field), sticky: !!opts.sticky,
      why: whyUnconfirmed(project, field),
      scope: axesOf(project, field)?.scope,
      modality: axesOf(project, field)?.modality,
      byArticle: axesOf(project, field)?.dated_by === "article",
    });
  }, [quote]);

  // A tapped popover needs a way out that is not another tap on the same cell.
  useEffect(() => {
    if (!quote?.sticky) return;
    const dismiss = () => { sticky.current = false; setQuote(null); };
    const onKey = (e) => { if (e.key === "Escape") dismiss(); };
    // Bubble phase, not capture. A value's own handler calls stopPropagation, so
    // a tap on a value never reaches this — which is what lets tapping the same
    // value twice toggle it shut instead of closing and immediately reopening.
    document.addEventListener("click", dismiss);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", dismiss, { passive: true });
    return () => {
      document.removeEventListener("click", dismiss);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", dismiss);
    };
  }, [quote?.sticky, quote?.key]);

  return [quote, show];
}

/* ---- Projects ------------------------------------------------------------ */

/* What the dataset actually rests on, in the operator's line of sight.
 *
 * Three strongest and three weakest measurable fields with their true numerators
 * and denominators. Showing the weak end is the point — the strip is there so the
 * table's completeness is a stated fact rather than an impression, and half a
 * fact would be worse than none. */
function CoverageStrip({ data }) {
  const measurable = (data.gaps?.fields || []).filter((g) => g.measurable && g.applicable > 0);
  if (measurable.length < 4) return null;
  const sorted = [...measurable].sort((a, b) => b.pct - a.pct);
  const best = sorted.slice(0, 3);
  const worst = sorted.slice(-3).reverse();
  const tint = (pct) => (pct >= 80 ? "--success" : pct >= 50 ? "--chart-1" : "--warning");

  const cell = (g) => html`
    <div key=${g.field} style=${{ display: "grid", gap: 4, minWidth: 116 }}>
      <div style=${{ display: "flex", alignItems: "baseline", gap: 6 }}>
        <span class="dc-num" style=${{ fontSize: 15, fontWeight: 600, color: `var(${tint(g.pct)})` }}>
          ${g.pct}%</span>
        <span style=${{ fontFamily: "var(--font-mono)", fontSize: 11,
                        color: "var(--muted-foreground)" }}>${g.field}</span>
      </div>
      <div style=${{ height: 4, borderRadius: 999, background: "var(--muted)", overflow: "hidden" }}>
        <div class="dc-bar" style=${{ height: "100%", width: `${g.pct}%`, borderRadius: 999,
                                      background: `var(${tint(g.pct)})` }} />
      </div>
      <span class="dc-num" style=${{ fontSize: 11, color: "var(--muted-foreground)" }}>
        ${g.filled} of ${g.applicable}</span>
    </div>`;

  return html`
    <div class="dc-cover">
    <${Card}>
      <div style=${{ display: "flex", flexWrap: "wrap", gap: "16px 28px", padding: "14px 20px",
                     alignItems: "flex-start" }}>
        <div style=${{ minWidth: 150, maxWidth: 260 }}>
          <div style=${{ fontSize: 12, fontWeight: 500, textTransform: "uppercase",
                         letterSpacing: "0.08em", color: "var(--muted-foreground)" }}>coverage</div>
          <p style=${{ margin: "4px 0 0", fontSize: 12, lineHeight: "17px",
                       color: "var(--muted-foreground)" }}>
            Measured against the rows where each field can legitimately be set, not against
            every project.
          </p>
        </div>
        <div style=${{ display: "flex", flexWrap: "wrap", gap: "14px 20px" }}>${best.map(cell)}</div>
        <div style=${{ display: "flex", flexWrap: "wrap", gap: "14px 20px", opacity: 0.85 }}>
          ${worst.map(cell)}
        </div>
      </div>
    <//>
    </div>`;
}

/* Which projects this reader follows, for every watch button in the console.
 *
 * Held once in the shell rather than per view, because the same answer drives the
 * Projects table, a project's page and the Monitor list, and a star that says
 * "watching" in one place and not in another is worse than no star. `exact` is
 * what a button can turn off — a watch on that project by id (migration 0033).
 * A project covered only by a company-wide entry is `watched` but not `exact`,
 * and that entry is changed on Monitor, where the list is.
 *
 * `enabled` is `allow_watch` from the dataset: nobody signed in has no list. */
function useWatchState(enabled) {
  const [state, setState] = useState({ watched: new Set(), exact: new Set(), via: {}, watchAll: false });
  const [busy, setBusy] = useState(() => new Set());
  const [error, setError] = useState(null);
  const refresh = useCallback(() => api("/api/watch")
    .then((b) => setState({
      watched: new Set(b.watched || []),
      exact: new Set(b.exact || []),
      via: b.via || {},
      watchAll: !!b.watch_all,
    }))
    .catch(() => {}), []);
  useEffect(() => { if (enabled) refresh(); }, [enabled, refresh]);
  const toggle = useCallback(async (id) => {
    const on = !state.exact.has(id);
    setBusy((b) => new Set(b).add(id));
    setError(null);
    try {
      await api("/api/watch", { method: "POST", body: { action: on ? "add" : "remove", project_id: id } });
      await refresh();
    } catch (err) {
      setError(err.message || "that did not work");
    } finally {
      setBusy((b) => { const next = new Set(b); next.delete(id); return next; });
    }
  }, [state.exact, refresh]);
  return { ...state, enabled: !!enabled, busy, error, toggle, refresh };
}

/* The watch button on one project: ☆ to follow it, ★ when you do.
 *
 * Three states, not two. A project covered by a company-wide entry ("xAI") is
 * already followed, and a button that offered to "watch" it would add a second
 * row that does nothing; one that offered to "unwatch" it could not, because the
 * entry is the company's. So it shows the star dimmed and says where the watch
 * lives. `wide` is the labelled form for a project's own page. */
function WatchButton({ id, watch, wide = false, onGoto }) {
  if (!watch?.enabled) return null;
  const exact = watch.exact.has(id);
  const via = !exact && (watch.watched.has(id) ? watch.via[String(id)] : watch.watchAll ? "everything" : null);
  const busy = watch.busy.has(id);
  const stop = (e) => e.stopPropagation();
  const label = exact ? "Watching" : via ? `Watching via ${via}` : "Watch";
  const title = exact
    ? "You watch this project. Click to stop."
    : via
      ? `Covered by your “${via}” watch. Change that on Monitor.`
      : "Watch this project: its updates reach your Updates page and morning email.";
  if (via) {
    return html`
      <button type="button" class=${`dc-star dc-star--via${wide ? " dc-star--wide" : ""}`}
              title=${title} aria-label=${title}
              onClick=${(e) => { stop(e); onGoto?.("monitor"); }} onKeyDown=${stop}>
        <span aria-hidden="true">★</span>${wide ? html`<span>${label}</span>` : null}
      </button>`;
  }
  return html`
    <button type="button" class=${`dc-star${exact ? " dc-star--on" : ""}${wide ? " dc-star--wide" : ""}`}
            aria-pressed=${exact} disabled=${busy} title=${title}
            aria-label=${exact ? "Stop watching this project" : "Watch this project"}
            onClick=${(e) => { stop(e); watch.toggle(id); }} onKeyDown=${stop}>
      <span aria-hidden="true">${exact ? "★" : "☆"}</span>${wide ? html`<span>${label}</span>` : null}
    </button>`;
}

/* One project as a card. The phone form of a table row: the six facts worth
 * having at a glance, and the same drawer behind a tap. */
function ProjectCard({ p, data, onOpen, onQuote }) {
  const blocking = p.risks.some((r) => r.status === "open" && r.severity === "blocking");
  return html`
    <button type="button" class="dc-pcard"
            onClick=${() => onOpen(p.id)}
            aria-label=${`${companyName(p)} ${p.name}, ${place(p)}, confidence ${p.confidence}`}>
      <div class="dc-pcard-top">
        <span class="dc-pcard-name">${companyName(p)} — ${p.name}<${ShortMark} p=${p} /></span>
        <span style=${chip(p.confidence >= 3 ? "--success" : p.confidence === 2 ? "--chart-1" : "--warning")}>
          ${p.confidence}</span>
      </div>
      <div class="dc-pcard-meta">
        <span>${place(p)}</span><span>·</span><span>${p.phase}</span>
        ${blocking && html`<span style=${{ color: "var(--danger)" }}>· blocking</span>`}
        ${p.suspected_delay && html`<span style=${{ color: "var(--warning)" }}
            title=${p.suspected_delay.reason}>· late ${daysText(p.suspected_delay.days_late)}</span>`}
      </div>
      <div class="dc-pcard-facts">
        <${Value} project=${p} field="mw_planned" onQuote=${onQuote}
          text=${p.mw_planned == null ? "no cited MW" : `${p.mw_planned.toLocaleString()} MW`}
          extra=${{ fontFamily: "var(--font-mono)", fontVariantNumeric: "tabular-nums", fontSize: 13 }} />
        <${Value} project=${p} field="investment_usd" onQuote=${onQuote}
          extra=${{ fontFamily: "var(--font-mono)", fontVariantNumeric: "tabular-nums", fontSize: 13 }} />
        <span class="dc-num" style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
          ${p.filled}/12 fields</span>
      </div>
      <div style=${{ display: "flex", alignItems: "center", gap: 8 }}>
        <${TrackStrip} standing=${p.standing} tracks=${data.tracks} />
        <span style=${{ fontSize: 11, color: "var(--muted-foreground)", minWidth: 0,
                        overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          ${p.standing.watch_for ? `watch for ${p.standing.watch_for}` : "nothing outstanding"}</span>
      </div>
    </button>`;
}

/* ---- the table asks the server -------------------------------------------
 *
 * Searching, filtering, sorting and paging all moved to `webui/query.py`. What
 * is left here is the three things a client is actually better placed to do:
 * debounce the typing, keep the old rows on screen while the new ones are in
 * flight, and ask for the next thirty before the reader reaches the bottom.
 *
 * The rule the loading states follow: **never let a pending request look like an
 * answer.** An empty table means "nothing matches", a dimmed table means "this
 * is last second's answer", and a skeleton means "we have not been told yet".
 * Blanking the table during a 250ms debounce reads as "no results", and a reader
 * who sees that once stops trusting the filter.
 */

const PAGE_SIZE = 30;

/* A value that lags the one being typed, so a keystroke is not a request.
   250ms is what the updates view settled on: long enough that "abilene" is one
   query rather than seven, short enough to land while the reader is still
   looking at the box. */
function useDebounced(value, ms) {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    if (settled === value) return undefined;
    const timer = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms, settled]);
  return settled;
}

function projectsUrl(filters, sort, offset) {
  const params = new URLSearchParams();
  for (const [key, value] of [["q", filters.q], ["state", filters.state], ["phase", filters.phase],
                              ["conf", filters.conf], ["risk", filters.risk],
                              ["severity", filters.severity]]) {
    if (value) params.set(key, value);
  }
  if (filters.quoted) params.set("quoted", "1");
  if (filters.delayed) params.set("delayed", "1");
  params.set("sort", sort.key);
  params.set("dir", sort.dir);
  params.set("offset", String(offset));
  params.set("limit", String(PAGE_SIZE));
  return `/api/projects?${params.toString()}`;
}

/* One page of the table, and the state a reader needs told about it.
 *
 * `live` is a sequence number rather than a boolean: a fast typist has several
 * requests outstanding, and the hazard is not that an old one *errors* but that
 * it *succeeds* and paints over a newer answer. Only the newest may paint.
 *
 * A changed sort refetches from zero rather than reordering what is loaded.
 * Sorting thirty of four hundred rows and presenting it as the ranking is the
 * kind of lie that is impossible to see. */
function useProjectPage(filters, sort) {
  const q = useDebounced(filters.q.trim(), 250);
  const key = JSON.stringify([{ ...filters, q }, sort]);
  // Memoised on the serialised query, not on `filters`: that object is new on
  // every keystroke, and an identity changing every render would rebuild the
  // scroll observer every render.
  const query = useMemo(() => ({ ...filters, q }), [key]);
  const [state, setState] = useState({
    rows: [], total: null, loading: true, appending: false, error: null, stale: false,
  });
  const [attempt, setAttempt] = useState(0);
  const live = useRef(0);
  const latest = useRef(state);
  latest.current = state;

  useEffect(() => {
    const mine = ++live.current;
    const ctl = new AbortController();
    setState((s) => ({ ...s, loading: true, error: null, stale: s.rows.length > 0 }));
    api(projectsUrl(query, sort, 0), { signal: ctl.signal })
      .then((page) => {
        if (live.current !== mine) return;
        setState({ rows: page.rows, total: page.total, loading: false,
                   appending: false, error: null, stale: false });
      })
      .catch((err) => {
        if (live.current !== mine || ctl.signal.aborted || err.name === "AbortError") return;
        setState((s) => ({ ...s, loading: false, stale: false,
                           error: err.message || "could not read the table" }));
      });
    return () => ctl.abort();
  }, [key, attempt, query, sort]);

  const more = useCallback(() => {
    const s = latest.current;
    if (s.loading || s.appending || s.error) return;
    if (s.total == null || s.rows.length >= s.total) return;
    const mine = live.current;
    setState((cur) => ({ ...cur, appending: true }));
    api(projectsUrl(query, sort, s.rows.length))
      .then((page) => {
        if (live.current !== mine) return;
        setState((cur) => {
          // Ids already held are dropped rather than appended. An offset is
          // resolved against the database as it is now, so an ingest finishing
          // mid-scroll can shift a row across the boundary — and a duplicate key
          // is a React warning and a row the reader counts twice.
          const seen = new Set(cur.rows.map((r) => r.id));
          return { ...cur, appending: false, total: page.total,
                   rows: [...cur.rows, ...page.rows.filter((r) => !seen.has(r.id))] };
        });
      })
      .catch((err) => {
        if (live.current === mine) {
          setState((cur) => ({ ...cur, appending: false,
                               error: err.message || "could not read the next page" }));
        }
      });
  }, [query, sort]);

  /* `pending` starts at the keystroke, not at the request. The debounce is a
     quarter of a second of deliberate silence, and a reader who has just typed
     something should not spend it wondering whether the box is connected to
     anything — so the bar comes on while the query is still settling, and the
     rows dim as soon as they are known to be out of date. */
  const settling = q !== filters.q.trim();
  return { ...state, more, retry: () => setAttempt((n) => n + 1),
           pending: state.loading || settling,
           stale: (state.stale || settling) && state.rows.length > 0,
           hasMore: state.total != null && state.rows.length < state.total };
}

/* Load the next page before the reader arrives at the bottom, not when they do.
   400px of lead time is the difference between a list that continues and a list
   that stops and then continues. */
function useSentinel(onHit, active) {
  const ref = useRef(null);
  useEffect(() => {
    const node = ref.current;
    if (!node || !active || typeof IntersectionObserver !== "function") return undefined;
    const observer = new IntersectionObserver(
      (entries) => { if (entries.some((e) => e.isIntersecting)) onHit(); },
      { rootMargin: "400px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [onHit, active]);
  return ref;
}

/* Placeholder rows in the real column widths, so the table does not jump when
   the answer lands. `aria-hidden` with a live region beside it: a screen reader
   should hear "loading", not fourteen empty cells. */
function SkeletonRows({ columns, count }) {
  return html`${Array.from({ length: count }, (_, r) => html`
    <tr key=${`skel-${r}`} class="dc-row dc-row--skel" aria-hidden="true">
      ${Array.from({ length: columns }, (_, c) => html`
        <td key=${c} class="dc-cell">
          <${Skeleton} className="mrd-shimmer" height=${12}
                       width=${`${[68, 88, 54, 76][(r + c) % 4]}%`} />
        </td>`)}
    </tr>`)}`;
}

const BLANK_FILTERS = { q: "", state: "", phase: "", conf: "", risk: "", severity: "", quoted: false,
                        delayed: false };

/* The id column's width, which the second sticky column is offset by. Wider than
   the id alone because the watch star sits in it, where it stays on screen however
   far the table is scrolled sideways. */
const ID_COL_W = 84;

function ProjectsView({ data, onOpen, watch, onGoto }) {
  const [f, setF] = useState(BLANK_FILTERS);
  const [wide, setWide] = useState(false);
  const [sort, setSort] = useState({ key: "confidence", dir: "desc" });
  const [quote, showQuote] = useQuote();
  const set = (k) => (v) => setF((prev) => ({ ...prev, [k]: v }));
  const cols = useColumns(data, wide);
  const narrow = useMedia(NARROW);
  // Six stacked selects is 558px of filter card before any data. Collapsed by
  // default on a phone; search stays out, because it is the one control that
  // gets used constantly.
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [showKey, setShowKey] = useState(false);
  const [showCoverage, setShowCoverage] = useState(false);
  const activeFilters = Object.entries(f).filter(([k, v]) => k !== "q" && v !== "" && v !== false).length;

  const { rows, total, loading, appending, error, stale, pending, more, retry, hasMore } =
    useProjectPage(f, sort);
  const sentinel = useSentinel(more, hasMore && !loading && !error);

  const fit = !wide;
  const columns = fit ? fitColumns(cols.visible) : ["id", ...withLateColumn(cols.visible), ...AUDIT];
  const clean = JSON.stringify(f) === JSON.stringify(BLANK_FILTERS);
  // The fleet's count, from the light index the shell already holds, so the switch
  // says how many it would keep before anybody turns it on.
  const lateCount = useMemo(
    () => (data.projects || []).filter((p) => p.suspected_delay).length, [data.projects]);
  // Every state in the fleet, from the light index the shell already holds — a
  // filter offering only the states on the current page would hide the rest of
  // the country the moment paging arrived.
  const states = useMemo(
    () => [...new Set((data.projects || []).map((p) => p.state))].sort(), [data.projects]);
  const fleet = (data.totals || {}).projects || (data.projects || []).length;
  const first = loading && rows.length === 0;

  const field = (id, label, node) => html`
    <div key=${id} style=${{ display: "grid", gap: 5 }}>
      <label for=${id} style=${{ fontSize: 12, fontWeight: 500, textTransform: "uppercase",
                                 letterSpacing: "0.08em", color: "var(--muted-foreground)" }}>${label}</label>
      ${node}
    </div>`;
  const options = (values) => values.map((v) => html`<option key=${v} value=${v}>${v}</option>`);

  const nothing = html`
    <${EmptyState} variant="dashed" title="No project matches these filters"
      description=${`Widen the confidence floor or clear the obstacle filter. ${fleet} projects are tracked.`} />`;
  const failed = html`
    <${Alert} variant="danger"><div>
      <div class="mrd-alert-title">The table could not be read</div>
      <div class="mrd-alert-desc">
        ${error}${" "}
        <button type="button" class="dc-intro-toggle" onClick=${retry}>try again</button>
      </div>
    </div><//>`;

  return html`
    <div class="dc-view dc-rise" style=${{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16,
                     padding: "22px 26px 60px" }}>
      <${Eyebrow} figure="fig. 01 — projects" title="Every project, and where each number came from">
        The underline under a value says who vouches for it — a quoted source, a lookup, a model's guess,
        or nobody. Hover it, or tap it on a phone, to read the exact sentence behind it. Click a row for
        everything we hold on that project.
      <//>

      <${Card}>
        ${/* Search stays out of the fold at every width: it is the one control
             that gets used constantly, and six stacked selects is 558px of card
             before any data. The count on the button is what makes a collapsed
             filter honest — a hidden active filter is how a table lies. */ ""}
        <div style=${{ display: "grid", gap: 10, padding: "14px 16px" }}>
          <${Input} size="sm" placeholder="name, city, operator…" value=${f.q}
                    onChange=${(e) => set("q")(e.target.value)} />
          <div style=${{ display: "flex", gap: 10, alignItems: "center" }}>
            <${Button} size="sm" variant="outline" style=${{ flex: narrow ? 1 : "none" }}
              onClick=${() => setFiltersOpen((o) => !o)}>
              ${filtersOpen ? "Hide filters" : `Filters${activeFilters ? ` (${activeFilters})` : ""}`}
            <//>
            ${!clean && html`<${Button} size="sm" variant="ghost"
              onClick=${() => setF(BLANK_FILTERS)}>Clear<//>`}
          </div>
        </div>
        <div style=${{ display: filtersOpen ? "grid" : "none",
                       gridTemplateColumns: "repeat(auto-fit, minmax(148px, 1fr))",
                       gap: "12px 14px", padding: "16px 20px" }}>
          ${/* No search field here — it is above the fold now, and two inputs
               bound to the same state is a bug waiting to be reported. */ ""}
          ${field("f-state", "state", html`<${Select} id="f-state" size="sm" value=${f.state}
             onChange=${(e) => set("state")(e.target.value)}>
               <option value="">any</option>${options(states)}<//>`)}
          ${field("f-phase", "phase", html`<${Select} id="f-phase" size="sm" value=${f.phase}
             onChange=${(e) => set("phase")(e.target.value)}>
               <option value="">any</option>${options(data.phases)}<//>`)}
          ${field("f-conf", "confidence", html`<${Select} id="f-conf" size="sm" value=${f.conf}
             onChange=${(e) => set("conf")(e.target.value)}>
               <option value="">any</option>
               <option value="1">1 or better</option>
               <option value="2">2 or better</option>
               <option value="3">3 only</option><//>`)}
          ${field("f-risk", "obstacle", html`<${Select} id="f-risk" size="sm" value=${f.risk}
             onChange=${(e) => set("risk")(e.target.value)}>
               <option value="">any</option>${options(data.riskCategories)}<//>`)}
          ${field("f-sev", "severity", html`<${Select} id="f-sev" size="sm" value=${f.severity}
             onChange=${(e) => set("severity")(e.target.value)}>
               <option value="">any</option>${options(data.riskSeverities)}<//>`)}
        </div>
        <div style=${{ display: filtersOpen ? "flex" : "none", flexWrap: "wrap",
                       alignItems: "center", gap: 16, padding: "0 20px 18px" }}>
          <${Switch} size="sm" label="Quoted only" checked=${f.quoted} onCheckedChange=${(v) => set("quoted")(!!v)} />
          <${Switch} size="sm" label=${`Suspected delays only (${lateCount})`} checked=${f.delayed}
            onCheckedChange=${(v) => set("delayed")(!!v)} />
          <${Switch} size="sm"
            label=${wide ? "All fields" : `Show ${cols.hidden} sparser field${cols.hidden === 1 ? "" : "s"}`}
            checked=${wide} onCheckedChange=${(v) => setWide(!!v)} />
          <span style=${{ flex: 1 }} />
          <${Button} size="sm" variant="ghost" disabled=${clean}
                     onClick=${() => setF(BLANK_FILTERS)}>Clear filters<//>
        </div>
        ${/* The one piece of chrome that is not decoration: while a query is in
             flight the rows below are last second's answer, and this is what
             says so. It sits on the filter card because that is what the reader
             just touched. */ ""}
        <div class=${`dc-pending${pending ? " dc-pending--on" : ""}`} aria-hidden="true" />
      <//>

      ${/* Both the coverage strip and the seven-swatch provenance key now fold.
           They were permanent furniture above the table: six percentages and
           seven labelled swatches to read before the first row, every visit,
           forever. The key is still one click away and the strip is still
           honest about its weak end — see gaps.py — but neither is the answer
           anyone opened this view for. */ ""}
      <div style=${{ display: "flex", flexWrap: "wrap", alignItems: "baseline",
                     justifyContent: "space-between", gap: "10px 18px" }}>
        <span style=${{ fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--muted-foreground)" }}
              aria-live="polite">
          ${first
            ? "reading the table…"
            : `${rows.length}${total != null && total > rows.length ? ` of ${total}` : ""} project${rows.length === 1 ? "" : "s"} · sorted by ${sort.key} ${sort.dir}`}
        </span>
        <div style=${{ display: "flex", gap: 16 }}>
          <button type="button" class="dc-intro-toggle" aria-expanded=${showKey}
                  onClick=${() => setShowKey(!showKey)}>what do the underlines mean?</button>
          <button type="button" class="dc-intro-toggle" aria-expanded=${showCoverage}
                  onClick=${() => setShowCoverage(!showCoverage)}>coverage</button>
        </div>
      </div>

      ${showKey && html`
        <div class="dc-legend" style=${{ display: "flex", flexWrap: "wrap", gap: "6px 16px",
                                          fontSize: 12, color: "var(--muted-foreground)" }}>
          ${["reported", "derived", "unconfirmed", "inferred", "defaulted", "missing", "na"].map((t) => html`
            <span key=${t} style=${{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              ${/* cursor:default — the swatch is a key, not something to hover for a quote */ ""}
              <span class=${`dc-v dc-v--${t}`} style=${{ fontSize: 12, cursor: "default" }}>
                ${t === "missing" ? "—" : "abc"}</span>
              ${TIER[t][0]}
            </span>`)}
        </div>`}

      ${showCoverage && html`<${CoverageStrip} data=${data} />`}

      ${error && rows.length === 0 ? failed : narrow
        ? html`
          <div class=${`dc-paged${stale ? " dc-paged--stale" : ""}`} style=${{ display: "grid", gap: 9 }}>
            ${rows.map((p, i) => html`
              <div key=${p.id} class=${`dc-pcard-wrap${i < 12 ? " dc-enter" : ""}`} style=${i < 12 ? { "--i": i } : undefined}>
                <${ProjectCard} p=${p} data=${data}
                                onOpen=${onOpen} onQuote=${showQuote} />
                ${/* Beside the card rather than in it: the card is a button, and a
                     button inside a button is not a thing HTML allows. */ ""}
                <${WatchButton} id=${p.id} watch=${watch} onGoto=${onGoto} />
              </div>`)}
            ${first && [0, 1, 2, 3, 4].map((i) => html`
              <${Skeleton} key=${`skel-${i}`} className="mrd-shimmer" style=${{ height: 104 }} />`)}
            ${!loading && rows.length === 0 && nothing}
            ${appending && html`<${Skeleton} className="mrd-shimmer" style=${{ height: 104 }} />`}
            <div ref=${sentinel} />
            ${hasMore && html`<${Button} size="sm" variant="outline" onClick=${more}
              disabled=${appending}>${appending ? "loading…" : `Load ${Math.min(PAGE_SIZE, total - rows.length)} more`}<//>`}
          </div>`
        : html`
      <${Card}>
        ${/* No inner scroll region. The mockup capped the table at 62vh, which
             was invisible against its 13-row sample and actively misleading
             against 124: the page scrolled while the table sat still, so it read
             as though only twenty projects existed. The table is now as long as
             the data and the page scrolls. `overflow: hidden` on this wrapper
             went with it — it makes an ancestor scroll container, which changes
             how everything inside positions. See app.css for why the header row
             cannot also be sticky. */ ""}
        <div class="dc-table-frame">
          <div class=${`dc-paged${stale ? " dc-paged--stale" : ""}`}>
          <${Table} density="compact" containerClassName=${fit ? "dc-fit" : ""}
                    className=${fit ? "dc-fit-table" : ""}>
            ${fit && html`
              <colgroup>
                ${columns.map((key) => html`
                  <col key=${key} class=${fitClass(key)}
                       style=${FIT_WIDTH[key] ? { width: FIT_WIDTH[key] } : undefined} />`)}
                <col class="dc-col-filled" style=${{ width: FIT_WIDTH.filled }} />
                <col class="dc-col-tracks" style=${{ width: FIT_WIDTH.tracks }} />
              </colgroup>`}
            <${TableHeader}><${TableRow}>
              ${columns.map((key, i) => html`
                <${TableHead} key=${key} className=${fit ? fitClass(key) : ""}
                  align=${RIGHT.has(key) ? "right" : "left"}
                  sortable=${key !== "id"}
                  sortDirection=${sort.key === sortKeyOf(key) ? sort.dir : null}
                  onSort=${() => setSort((s) => {
                    const by = sortKeyOf(key);
                    return { key: by, dir: s.key === by && s.dir === "desc" ? "asc" : "desc" };
                  })}
                  style=${fit ? undefined : i < 2 ? { position: "sticky", left: i === 0 ? 0 : ID_COL_W, zIndex: 4,
                                    background: "var(--surface)",
                                    ...(i === 0 ? { width: ID_COL_W, minWidth: ID_COL_W } : {}) } : undefined}>
                  <span title=${(COLUMN[key] || {}).why || key}>${columnLabel(key)}</span>
                  ${(COLUMN[key] || {}).unit && html`<span style=${{ display: "block", fontWeight: 400,
                      fontSize: 9.5, letterSpacing: ".06em", textTransform: "none",
                      color: "var(--muted-foreground)" }}>${COLUMN[key].unit}</span>`}<//>`)}
              <${TableHead} align="right" className="dc-col-filled">filled<//>
              <${TableHead} className="dc-col-tracks">tracks<//>
            <//><//>
            <${TableBody}>
              ${rows.map((p, i) => html`
                <tr key=${p.id} class=${`dc-row${i < 12 ? " dc-enter" : ""}`}
                    style=${i < 12 ? { "--i": i } : undefined}
                    role="button" tabindex="0"
                    aria-label=${`${companyName(p)} ${p.name}, ${place(p)}, confidence ${p.confidence}`}
                    onClick=${() => onOpen(p.id)}
                    onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpen(p.id); } }}>
                  <td class=${fit ? "" : "dc-sticky"}
                      style=${fit ? { whiteSpace: "nowrap" } : { left: 0, whiteSpace: "nowrap", width: ID_COL_W, minWidth: ID_COL_W }}>
                    <${WatchButton} id=${p.id} watch=${watch} onGoto=${onGoto} />
                    <span class="dc-v dc-num" style=${{ fontSize: 12, color: "var(--muted-foreground)" }}
                          title=${p.dedup_key}>#${p.id}</span><${ShortMark} p=${p} />
                  </td>
                  ${columns.slice(1).map((key, i) => html`
                    <td key=${key}
                        class=${`dc-cell${["name", "company", "blocker"].includes(key) ? " dc-cell--wide" : ""}${i === 0 && !fit ? " dc-sticky" : ""}${fit && fitClass(key) ? ` ${fitClass(key)}` : ""}`}
                        style=${i === 0 && !fit ? { left: ID_COL_W } : undefined}>
                      ${key === LATE_COL
                        ? html`<${DelayChip} delay=${p.suspected_delay} compact=${true} short=${fit} />`
                        : key === LOCATION_COL
                        ? html`<${Value} project=${p} field="city" text=${place(p)} onQuote=${showQuote} />`
                        : html`<${Value} project=${p} field=${key} onQuote=${showQuote}
                        text=${key === "company" ? companyName(p) : key === "customer" ? customerName(p) : undefined}
                        extra=${{
                          ...(RIGHT.has(key) ? { fontFamily: "var(--font-mono)", fontVariantNumeric: "tabular-nums" } : {}),
                          ...(key === "name" || key === "company" ? { fontWeight: 600 } : {}),
                        }} />`}
                    </td>`)}
                  <td class="dc-num dc-col-filled" title=${`${p.filled} of the 12 tracked fields are populated`}
                      style=${{ fontSize: 12, whiteSpace: "nowrap",
                                color: p.filled >= 9 ? "var(--success)"
                                     : p.filled >= 6 ? "var(--muted-foreground)" : "var(--warning)" }}>
                    ${p.filled}/12</td>
                  <td class="dc-col-tracks"><${TrackStrip} standing=${p.standing} tracks=${data.tracks} /></td>
                </tr>`)}
              ${first && html`<${SkeletonRows} columns=${columns.length + 2} count=${8} />`}
              ${appending && html`<${SkeletonRows} columns=${columns.length + 2} count=${2} />`}
            <//>
          <//>
          </div>
          <div ref=${sentinel} />
          ${!loading && rows.length === 0 && html`
            <div style=${{ padding: "8px 20px 20px" }}>${nothing}</div>`}
          ${error && rows.length > 0 && html`
            <div style=${{ padding: "0 20px 16px" }}>${failed}</div>`}
          ${/* The button is not a fallback for the sentinel, it is the keyboard
               path to it: a reader tabbing down the table never scrolls, and an
               observer that only fires on scroll would strand them at row 30. */ ""}
          ${hasMore && !error && html`
            <div style=${{ padding: "4px 20px 18px" }}>
              <${Button} size="sm" variant="outline" onClick=${more} disabled=${appending}>
                ${appending ? "loading…" : `Load ${Math.min(PAGE_SIZE, total - rows.length)} more`}
              <//>
            </div>`}
        </div>
      <//>`}
      <${QuotePopover} quote=${quote} />
    </div>`;
}


/* ---- The project page ------------------------------------------------------
 *
 * This was a drawer, and the drawer was the wrong shape twice over.
 *
 * **It could not hold the data.** 1040px with four tabs, so most of what the
 * database knows about a campus sat behind a click, and the visible part was
 * squeezed into 330px columns — which is how the twelve-field table, ten times
 * taller than its neighbour, came to leave a column of dead space beside it.
 *
 * **And it read as temporary.** A drawer has no URL, so a project could not be
 * linked, bookmarked, refreshed or reached with the back button, and every nav
 * click threw it away. The console's own standard is stated in a test: *"A page
 * you cannot link to, refresh or reach with the back button is a tab."* All six
 * views met it. The project — the thing this database is about — did not.
 *
 * So: one page per project at `/projects/<id>`, everything on it, nothing behind
 * a tab. The tabs became sections, and that is the point rather than a side
 * effect — a reader can now see a campus's capacity and the obstacle blocking it
 * at the same time.
 */

//: The page's sections, in reading order, for the jump nav.
//:
//: An investor's order, not the order the modules were built in (client review,
//: 2026-10-21, which found the page "very long, with many modules" and asked
//: which parts matter for investment). What the campus is and when it delivers —
//: the summary — then how its capacity splits, who is buying and building, and
//: what could make it late; then the evidence behind every value; and last the
//: history, the comparisons and the citations, which start closed. A reader who
//: opens one keeps it open on every project (`useSections`).
//:
//: `when` decides whether a section exists at all: an empty "Tranches" heading on
//: the 88% of the database with no blocks would read as "this campus has one
//: tranche", which is the opposite of what a missing backfill means.
//:
//: "Exposed to" — rules for the campus's place (`views-rules.js`) — sits right
//: after the obstacles and apart from them. Its rows come beside the project in the
//: route's answer, not inside it, so `when` is handed them as a second argument. A
//: campus only rules that ease building reach has the section as "Helped by": help
//: must not be filed under a heading that reads as a threat.
const rulesTitle = (exposures) =>
  ((exposures || []).some((e) => !eases(e)) ? "Exposed to" : "Helped by");

const PAGE_SECTIONS = [
  { id: "summary", label: "Summary", when: () => true, fixed: true },
  { id: "tranches", label: "Capacity by tranche",
    when: (p) => (p.blocks || []).length || (p.serving || []).length },
  { id: "parties", label: "Who is involved", when: (p) => (p.parties || []).length > 0 },
  { id: "risk", label: "Delay risk", when: () => true },
  { id: "rules", label: (p, exposures) => rulesTitle(exposures),
    when: (p, exposures) => (exposures || []).length > 0 },
  { id: "fields", label: "Fields and evidence", when: () => true },
  { id: "progress", label: "Progress and timeline", when: () => true, closed: true },
  { id: "context", label: "In context", when: (p) => p.mw_planned != null, closed: true },
  { id: "citations", label: "Citations", when: (p) => (p.sources || []).length > 0, closed: true },
];

function scrollToSection(id) {
  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
}

/* Which sections are open, and the reader's own choices kept across projects.
 *
 * A section a reader opens or closes stays that way on the next campus, in this
 * browser only. Only the sections actually toggled are stored, so a default
 * changed later still reaches everyone who never touched that one. A jump from the
 * nav opens a closed section for this visit without storing anything: following a
 * link is not a preference. Storage that throws (a private window, blocked site
 * data) leaves the defaults. */
const SECTIONS_KEY = "dc.project.sections";

function storedSectionChoices() {
  try {
    const value = JSON.parse(localStorage.getItem(SECTIONS_KEY) || "{}");
    return value && typeof value === "object" ? value : {};
  } catch {
    return {};
  }
}

function useSections(projectId) {
  const [choices, setChoices] = useState(storedSectionChoices);
  const [visiting, setVisiting] = useState(() => new Set());
  // A jump opened a section on one campus; the next campus starts from the choices.
  useEffect(() => { setVisiting(new Set()); }, [projectId]);
  const isOpen = useCallback(
    (s) => s.fixed || visiting.has(s.id) || (s.id in choices ? !!choices[s.id] : !s.closed),
    [choices, visiting]);
  const toggle = useCallback((id, open) => {
    setVisiting((current) => { const next = new Set(current); next.delete(id); return next; });
    setChoices((current) => {
      const next = { ...current, [id]: open };
      try { localStorage.setItem(SECTIONS_KEY, JSON.stringify(next)); } catch { /* defaults stand */ }
      return next;
    });
  }, []);
  const visit = useCallback((id) => {
    setVisiting((current) => (current.has(id) ? current : new Set(current).add(id)));
    // After the section has rendered open, or there is nothing yet to scroll to.
    requestAnimationFrame(() => scrollToSection(id));
  }, []);
  return { isOpen, toggle, visit };
}

/* One section: a heading the jump nav can reach, and its content.
 *
 * The heading carries its count where there is one, so a reader deciding whether
 * to open or scroll does not have to do either to find out. A section that can
 * close has its heading as the button (the accordion pattern: the button inside
 * the heading, so the outline stays a list of headings), and a closed section
 * renders nothing below it — the timeline is not drawn for a reader who never
 * opens it. */
function Section({ id, title, count, blurb, hint, open = true, onToggle = null, children }) {
  const label = html`${title}${count != null && html`<span class="dc-sec-count dc-num">${count}</span>`}`;
  return html`
    <section id=${id} class=${`dc-sec${open ? "" : " is-closed"}`}>
      <h2 class="dc-sec-title">
        ${onToggle
          ? html`<button type="button" class="dc-sec-toggle" aria-expanded=${open}
                         aria-controls=${`${id}-body`} onClick=${() => onToggle(!open)}>
                   <span class="dc-sec-chev" aria-hidden="true">›</span>${label}</button>`
          : label}
      </h2>
      ${!open && hint && html`<p class="dc-sec-hint">${hint}</p>`}
      ${open && blurb && html`<p class="dc-sec-blurb">${blurb}</p>`}
      ${open && html`<div id=${`${id}-body`} class="dc-sec-body">${children}</div>`}
    </section>`;
}

/* The source's own spelling, small, beside a company's name where the two differ.
 *
 * Every page prints one name per company, and the header should too — but the
 * citations below say "Amazon Web Services", and a reader checking a sentence
 * against the header needs to see that the two are the same company. */
const filedAs = (raw, shown) => raw && shown && raw.trim() !== shown
  ? html`<span style=${{ fontSize: 11.5, color: "var(--muted-foreground)" }}
               title="How this campus's sources write the name">filed as “${raw.trim()}”</span>`
  : null;

function ProjectPage({ id, data, onBack, watch, onGoto, onOpenCompany, onAllSources }) {
  /* Fetched per visit, not read out of the list payload the console already has.
   *
   * Two reasons, and the second is the one that matters. The list deliberately
   * omits `claims_by_field` — 48% of a 19 MB payload — so a page built from it
   * could never show the rival claims behind a contested value, which is most of
   * what a project page is for. And the list is a snapshot from whenever the
   * console loaded, while an ingest run on the host moves values underneath it;
   * this page is where somebody goes to *check* a figure. */
  const [state, setState] = useState({ loading: true, project: null, exposures: [], error: null });
  const [quote, showQuote] = useQuote();
  const sectionsState = useSections(id);

  /* `exposures` — the rules for the campus's place — arrive beside the project,
   * not inside it: nothing the page counts about the campus may read them. */
  const loaded = (payload) => ({
    loading: false, project: payload.project, exposures: payload.exposures || [], error: null,
  });

  useEffect(() => {
    let cancelled = false;
    setState({ loading: true, project: null, exposures: [], error: null });
    window.scrollTo({ top: 0 });
    api(`/api/project?id=${id}`)
      .then((payload) => {
        if (!cancelled) setState(loaded(payload));
      })
      .catch((err) => {
        if (!cancelled) {
          setState({ loading: false, project: null, exposures: [],
                     error: String((err && err.message) || err) });
        }
      });
    return () => { cancelled = true; };
  }, [id]);

  /* After an admin rules on a tranche: the page re-reads its project in place —
   * no skeleton, no scroll — so the arithmetic under the ruling is the server's. */
  const reload = () => api(`/api/project?id=${id}`)
    .then((payload) => setState(loaded(payload)))
    .catch(() => {});

  const back = html`
    <button type="button" class="dc-linkish" onClick=${onBack}
            style=${{ justifySelf: "start" }}>← every project</button>`;

  if (state.loading) {
    return html`
      <div class="dc-view" style=${{ display: "grid", gap: 16, padding: "22px 26px 60px" }}>
        ${back}
        <${Skeleton} style=${{ height: 38, maxWidth: 460 }} />
        <${Skeleton} style=${{ height: 130 }} />
        <${Skeleton} style=${{ height: 340 }} />
      </div>`;
  }

  if (!state.project) {
    /* The id was well formed — the server 404s the path otherwise — so this is a
     * project that does not exist, or a link that outlived its row. Name the id,
     * because somebody who followed a link wants to know what they were
     * promised, and name the likeliest cause: a merge deletes the row it folds. */
    return html`
      <div class="dc-view" style=${{ display: "grid", gap: 16, padding: "22px 26px 60px" }}>
        ${back}
        <${EmptyState} variant="dashed" title=${`No project #${id}`}
          description=${state.error
            ? `The console could not load it: ${state.error}`
            : "Nothing in the database has that id. It may have been folded into another "
              + "row by a merge, which deletes the row it folds."} />
      </div>`;
  }

  const p = state.project;
  const exposures = state.exposures;
  // Restricting rules are "Exposed to"; the ones that ease building are "Helped by".
  const restricting = exposures.filter((e) => !eases(e));
  const easing = exposures.filter(eases);
  const open = (p.risks || []).filter((r) => r.status === "open");
  const populated = TRACKED.filter((k) => p[k] != null).length;
  const sections = PAGE_SECTIONS.filter((s) => s.when(p, exposures));
  const { isOpen, toggle, visit } = sectionsState;
  // Everything one section needs to be drawn: whether it exists, whether it is open,
  // and the button that opens or closes it.
  const at = (key) => {
    const s = sections.find((x) => x.id === key);
    return s ? { open: isOpen(s), onToggle: s.fixed ? null : (v) => toggle(key, v) } : null;
  };
  const risk = p.delay_risk || { level: "low", reasons: [] };

  return html`
    <div class="dc-view dc-rise dc-project" style=${{ display: "grid", gap: 22, padding: "22px 26px 72px" }}>
      ${back}

      ${/* Identity first. A real heading rather than a dialog label: this is a
            page somebody may have reached from a pasted link, and the first
            question is "what am I looking at". */ ""}
      <header style=${{ display: "grid", gap: 9 }}>
        <div style=${{ display: "flex", alignItems: "baseline", gap: 11, flexWrap: "wrap" }}>
          <span class="dc-num" style=${{ fontSize: 13, color: "var(--muted-foreground)" }}
                title=${p.dedup_key}>#${p.id}</span>
          <h1 class="dc-pagehead-title dc-pagehead-title--entity">${p.name}</h1>
          <span style=${{ alignSelf: "center" }}>
            <${WatchButton} id=${p.id} watch=${watch} wide=${true} onGoto=${onGoto} />
          </span>
        </div>
        ${watch?.error && html`<div style=${{ fontSize: 12, color: "var(--danger)" }}>${watch.error}</div>`}
        <div style=${{ display: "flex", alignItems: "center", gap: 9, flexWrap: "wrap" }}>
          ${p.company_slug && onOpenCompany
            ? html`<button type="button" class="dc-linkish" style=${{ fontSize: 14, fontWeight: 500 }}
                           title=${`Every campus of ${companyName(p)}`}
                           onClick=${() => onOpenCompany(p.company_slug)}>${companyName(p)}</button>`
            : html`<span style=${{ fontSize: 14, fontWeight: 500 }}>${companyName(p)}</span>`}
          ${filedAs(p.company, companyName(p))}
          ${p.customer_shared && html`
            <span style=${{ fontSize: 13, color: "var(--muted-foreground)" }}
                  title="Several buyers are named and nothing divides the campus between them, so Capex credits none of them.">
              for ${customerName(p)}</span>`}
          ${!p.customer_shared && customerName(p) && p.customer_slug && p.customer_slug !== p.company_slug && onOpenCompany && html`
            <span style=${{ fontSize: 13, color: "var(--muted-foreground)" }}>for</span>
            <button type="button" class="dc-linkish" style=${{ fontSize: 14 }}
                    title=${`Every campus of ${customerName(p)}`}
                    onClick=${() => onOpenCompany(p.customer_slug)}>${customerName(p)}</button>
            ${filedAs(p.customer, customerName(p))}`}
          ${p.customer_former && html`
            <span style=${{ fontSize: 12.5, color: "var(--muted-foreground)" }}
                  title=${p.customer_former.reason || ""}>formerly for ${formerText(p.customer_former)}</span>`}
          <span style=${{ color: "var(--border)" }}>·</span>
          <span class="dc-num" style=${{ fontSize: 12.5, color: "var(--muted-foreground)" }}>
            ${place(p)}${p.iso ? " · " + p.iso : ""}</span>
          <span style=${chip("--foreground", true)}>${tierOf(p, "phase") === "defaulted" ? `phase ${UNSAID}` : p.phase}</span>
          <span style=${chip(p.confidence >= 3 ? "--success" : p.confidence === 2 ? "--chart-1" : "--warning")}
                title="How much to trust this row without going and checking it yourself. 3 needs two independent sources, or a person signing it off.">
            confidence ${p.confidence}</span>
          ${p.suspected_delay && html`
            <span style=${chip("--warning")} title=${p.suspected_delay.reason}>
              suspected delay · ${daysText(p.suspected_delay.days_late)} past its date</span>`}
          ${open.length > 0 && html`
            <button type="button" style=${{ ...chip(open.some((r) => r.severity === "blocking")
                      ? "--danger" : "--warning"), cursor: "pointer", border: "none" }}
                    onClick=${() => visit("risk")}
                    title="jump to the obstacles">
              ${open.length} open obstacle${open.length === 1 ? "" : "s"}</button>`}
          ${/* Outlined, never in an obstacle's colours: a rule for the place is not
                something reported about this campus. */ ""}
          ${exposures.length > 0 && html`
            <button type="button" style=${{ ...chip("--foreground", true), cursor: "pointer" }}
                    onClick=${() => visit("rules")}
                    title="Policies and laws that affect this project along with others nearby. Not counted as its obstacles.">
              ${restricting.length
                ? `exposed to ${restricting.length} rule${restricting.length === 1 ? "" : "s"}`
                : `helped by ${easing.length} rule${easing.length === 1 ? "" : "s"}`}</button>`}
        </div>
        ${shortText(p) && html`
          <${Alert} variant="warning"><div class="mrd-alert-desc">${shortText(p)}</div><//>`}
      </header>

      ${/* Sticky jump nav. A closed section opens when it is jumped to — for this
            visit, without becoming the reader's stored choice. */ ""}
      <nav class="dc-jump" aria-label="Sections of this project">
        ${sections.map((s) => html`
          <button key=${s.id} type="button" class=${`dc-jump-btn${isOpen(s) ? "" : " is-closed"}`}
                  onClick=${() => visit(s.id)}>
            ${typeof s.label === "function" ? s.label(p, exposures) : s.label}</button>`)}
      </nav>

      <${Section} id="summary" title="Summary" ...${at("summary")}>
        <${ProjectSummary} p=${p} data=${data} onQuote=${showQuote} onOpenCompany=${onOpenCompany}
          onJump=${visit} populated=${populated} open=${open} />
        ${/* The model's reading, under the figures it is a reading *of*: a
              reader meets the evidence first and the paraphrase after. */ ""}
        <${InsightPanel} project=${p} allowAi=${data.allow_ai} aiOff=${data.ai_off} />
      <//>

      ${at("tranches") && html`
        <${Section} id="tranches" title="Capacity by tranche" count=${(p.blocks || []).length}
          hint="Which part of the campus is running, building or planned, and for whom."
          blurb="A modern campus is several states at once — one phase energised and serving a buyer, the next under construction, a third planned with nobody named."
          ...${at("tranches")}>
          <${BlocksTab} p=${p} admin=${!!(data && data.account && data.account.admin)} onRuled=${reload} />
        <//>`}

      ${at("parties") && html`
        <${Section} id="parties" title="Who is involved" count=${(p.parties || []).length}
          hint="The companies building, owning, buying and powering this campus."
          blurb="Names by role. Hover or tap a name for the sentence behind it."
          ...${at("parties")}>
          <${PartyList} p=${p} />
        <//>`}

      <${Section} id="risk" title="Delay risk and obstacles"
        count=${open.length ? `${open.length} open` : null}
        hint=${`${RISK_WORD[risk.level] || risk.level} delay risk${open.length ? ` · ${open.length} open obstacle${open.length === 1 ? "" : "s"}` : ""}.`}
        ...${at("risk")}>
        <${DelayRiskCard} p=${p} risk=${risk} />
        <${RisksTab} data=${data} p=${p} />
        ${/* The model's answer to the same question, behind its own button: it
              costs a call per click and nothing it says is evidence. */ ""}
        <${InferPanel} project=${p} allowAi=${data.allow_ai} aiOff=${data.ai_off} />
      <//>

      ${at("rules") && html`
        <${Section} id="rules" title=${rulesTitle(exposures)}
          count=${restricting.length || easing.length}
          hint="Policies and laws we track that affect this project along with others — a state's permit pause, a town's ban, a tax exemption."
          blurb="Policies and laws that affect many projects at once, this one among them. They are not counted as its obstacles. Exact: its state or county matches. Likely: matched by its town or grid region, or its size is unknown — worth checking. Open a line for why it applies, what would lift a restriction, and the articles."
          ...${at("rules")}>
          ${restricting.length > 0 && html`<${ExposureList} exposures=${restricting} />`}
          ${restricting.length > 0 && easing.length > 0 && html`
            <h3 class="dc-cond-subhead">Helped by<span class="dc-sec-count dc-num">${easing.length}</span></h3>`}
          ${easing.length > 0 && html`<${ExposureList} exposures=${easing} />`}
        <//>`}

      <${Section} id="fields" title="Fields and evidence" count=${`${populated} of 12`}
        hint="The twelve tracked fields, each with its tier and the sentence behind it."
        blurb="The twelve fields every campus is tracked on. Hover or tap a value for its sentence; open a field for every claim made about it and why this one was kept."
        ...${at("fields")}>
        <${TrackedFields} p=${p} populated=${populated} onQuote=${showQuote}
          claims=${p.claims_by_field} onJump=${visit} />
      <//>

      <${Section} id="progress" title="Progress and timeline"
        hint="The five tracks a campus moves along — land, power, permits, construction, buyer — and its dated milestones."
        blurb="Five things happen in parallel, not in a line: a campus can own its land and still wait four years for power. The next milestone on a stuck track is the thing to watch for."
        ...${at("progress")}>
        <${TracksCard} p=${p} data=${data} />
        <${Timeline} p=${p} data=${data} />
      <//>

      ${at("context") && html`
        <${Section} id="context" title="In context"
          hint="Share of its state and of everything tracked, cost per megawatt, compute — derived, not cited."
          ...${at("context")}>
          <${InContext} p=${p} data=${data} />
        <//>`}

      ${at("citations") && html`
        <${Section} id="citations" title="Citations" count=${(p.sources || []).length}
          hint="Every article this row rests on, and what each one supports."
          blurb="Every article this row rests on, what each one supports, and what its publisher is worth."
          ...${at("citations")}>
          <${SourcesTab} data=${data} p=${p} limit=${CITATIONS_ON_PAGE} onAll=${onAllSources} />
        <//>`}

      <${QuotePopover} quote=${quote} />
    </div>`;
}

/* The parties, compact (client review, 2026-10-21).
 *
 * One line per role, the companies in it as names, and the sentence behind each a
 * hover or a tap away rather than printed under it. Abilene carried 34 party rows
 * and some 1,170 words of quotes, and what a reader wanted from the section was the
 * names. A party first cited in the last thirty days is marked *new* and listed
 * again at the top: a new contractor or tenant on a known campus is news.
 *
 * Unchanged in substance from the list this replaces: a role with a sentence
 * behind it reads as a fact, and one inferred from the operator column reads as an
 * inference — a dashed outline, and the popover says so — or the list launders the
 * second into the first. */
const PARTY_ROLES = [
  ["operator", "Operator"], ["developer", "Developer"], ["owner", "Owner"],
  ["customer", "Customer"], ["contractor", "Contractors & suppliers"], ["utility", "Utility"],
];
/* `parties.NEW_DAYS`: a company page's *Newly mentioned suppliers* reads the same thirty days. */
const NEW_PARTY_DAYS = 30;

function partyIsNew(party, now = Date.now()) {
  const t = party.first_cited ? Date.parse(party.first_cited) : NaN;
  return Number.isFinite(t) && now - t <= NEW_PARTY_DAYS * 86400e3;
}

const partyRoleLabel = (role) => (PARTY_ROLES.find(([r]) => r === role) || [role, role])[1];

/* A role with no sentence behind it (inferred from the operator or customer column)
 * reads as an inference; one a sentence was offered for and would not support reads
 * as 待确认. Shared by every list of party names, so one cannot launder the other. */
const partyInferred = (party) => party.unconfirmed === "role_inferred";
const partyRefused = (party) => party.unconfirmed != null && !partyInferred(party);

const partyChipStyle = (party) => ({
  display: "inline-flex", alignItems: "center", gap: 6, padding: "2px 10px",
  borderRadius: 999, border: `1px ${partyInferred(party) ? "dashed" : "solid"} var(--border)`,
  background: "transparent", font: "inherit", fontSize: 13.5, lineHeight: "22px",
  cursor: "pointer", color: partyRefused(party) ? "var(--warning)" : "var(--foreground)",
});

/* The sentence behind a party name, on hover or tap: hovered follows the pointer,
 * tapped stays until dismissed — as `useQuote`. Returns the popover's state for
 * `PartyPop` and the handler a name's events call (`show(null)` to leave). */
function usePartyPop() {
  const [pop, setPop] = useState(null);
  const sticky = useRef(false);

  const show = (event, party, opts = {}) => {
    if (event === null) {
      if (!sticky.current) setPop(null);
      return;
    }
    const key = `${party.role}:${party.key}`;
    if (opts.sticky) {
      event.stopPropagation();
      if (sticky.current && pop?.key === key) {
        sticky.current = false;
        return setPop(null);
      }
      sticky.current = true;
    } else if (sticky.current) return;
    const r = event.currentTarget.getBoundingClientRect();
    const W = 400, H = 170;
    const below = r.bottom + H + 16 < window.innerHeight;
    setPop({ key, party, sticky: !!opts.sticky,
      x: Math.max(10, Math.min(r.left, window.innerWidth - W - 12)),
      y: below ? r.bottom + 8 : Math.max(10, r.top - H - 8) });
  };

  useEffect(() => {
    if (!pop?.sticky) return;
    const dismiss = () => { sticky.current = false; setPop(null); };
    const onKey = (e) => { if (e.key === "Escape") dismiss(); };
    document.addEventListener("click", dismiss);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", dismiss, { passive: true });
    return () => {
      document.removeEventListener("click", dismiss);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", dismiss);
    };
  }, [pop?.sticky, pop?.key]);

  return [pop, show];
}

function PartyList({ p }) {
  const [pop, show] = usePartyPop();
  /* A role that has ended — a former tenant (migration 0044) — is listed apart,
   * with when and why: still part of the campus's story, no longer its buyer. */
  const all = p.parties || [];
  const parties = all.filter((x) => !x.ended_reason);
  const gone = all.filter((x) => x.ended_reason);
  const fresh = parties.filter((x) => partyIsNew(x));
  const roles = [...PARTY_ROLES,
    ...[...new Set(parties.map((x) => x.role))]
      .filter((r) => !PARTY_ROLES.some(([known]) => known === r)).map((r) => [r, r])];

  const name = (party) => html`
    <button key=${party.role + party.key} type="button" class="dc-party"
            aria-label=${`${party.name}, ${partyRoleLabel(party.role)}: show the sentence`}
            onMouseEnter=${(e) => show(e, party)} onMouseLeave=${() => show(null)}
            onFocus=${(e) => show(e, party)} onBlur=${() => show(null)}
            onClick=${(e) => show(e, party, { sticky: true })}
            style=${partyChipStyle(party)}>
      ${party.name}
      ${partyIsNew(party) && html`<span style=${{ ...chip("--success"), height: 18, padding: "0 6px",
        fontSize: 10.5 }}>new</span>`}
      ${partyRefused(party) && html`<span style=${{ fontFamily: "var(--font-mono)", fontSize: 11 }}>待确认</span>`}
    </button>`;

  return html`
    <${Card}>
      <div style=${{ display: "grid", gap: 0 }}>
        ${fresh.length > 0 && html`
          <div style=${{ display: "grid", gridTemplateColumns: "150px minmax(0,1fr)", gap: 14,
                         alignItems: "baseline", padding: "10px 20px" }}>
            <span style=${{ fontSize: 12.5, fontWeight: 600, color: "var(--success)" }}>
              Newly mentioned</span>
            <span style=${{ fontSize: 13, lineHeight: "20px", color: "var(--muted-foreground)" }}>
              ${fresh.map((x) => `${x.name} (${partyRoleLabel(x.role).toLowerCase()}, first cited ${x.first_cited})`)
                .join(" · ")}
            </span>
          </div>`}
        ${roles.map(([role, label]) => {
          const list = parties.filter((x) => x.role === role);
          if (!list.length) return null;
          return html`
            <div key=${role} style=${{ display: "grid", gridTemplateColumns: "150px minmax(0,1fr)", gap: 14,
                 alignItems: "baseline", padding: "9px 20px", borderTop: "1px solid var(--border)" }}>
              <span style=${{ fontSize: 12.5, fontWeight: 600, color: "var(--muted-foreground)" }}>
                ${label}<span style=${{ fontFamily: "var(--font-mono)", fontWeight: 400, marginLeft: 6 }}>
                  ${list.length}</span></span>
              <div style=${{ display: "flex", flexWrap: "wrap", gap: 6, minWidth: 0 }}>${list.map(name)}</div>
            </div>`;
        })}
        ${gone.length > 0 && html`
          <div style=${{ display: "grid", gridTemplateColumns: "150px minmax(0,1fr)", gap: 14,
                         alignItems: "baseline", padding: "9px 20px", borderTop: "1px solid var(--border)" }}>
            <span style=${{ fontSize: 12.5, fontWeight: 600, color: "var(--muted-foreground)" }}>Former</span>
            <span style=${{ fontSize: 13, lineHeight: "20px", color: "var(--muted-foreground)" }}>
              ${gone.map((x) => `${x.name} (${partyRoleLabel(x.role).toLowerCase()}${
                x.ended_on ? `, until ${x.ended_on.slice(0, 4)}` : ""}) — ${x.ended_reason}`).join(" · ")}
            </span>
          </div>`}
        <p style=${{ margin: 0, padding: "9px 20px 11px", borderTop: "1px solid var(--border)",
                     fontSize: 12, color: "var(--muted-foreground)" }}>
          Hover or tap a name for the sentence behind it. A dashed outline is a role nobody
          stated; amber is one a sentence was offered for and would not support.</p>
      </div>
      <${PartyPop} pop=${pop} />
    <//>`;
}

function PartyPop({ pop }) {
  if (!pop) return null;
  const { party } = pop;
  const inferred = partyInferred(party);
  const refused = partyRefused(party);
  return html`
    <div class="dc-pop" style=${{
      position: "fixed", zIndex: 70, left: pop.x, top: pop.y, width: "min(400px, 86vw)",
      padding: "13px 15px", background: "var(--surface)", border: "1px solid var(--border)",
      borderRadius: 14, boxShadow: "var(--shadow-pop)", pointerEvents: "none" }}>
      <div style=${{ display: "flex", alignItems: "center", gap: 8, marginBottom: 7, flexWrap: "wrap" }}>
        <span style=${{ fontSize: 14, fontWeight: 600 }}>${party.name}</span>
        <span style=${chip("--muted-foreground")}>${partyRoleLabel(party.role).toLowerCase()}</span>
        ${inferred && html`<span style=${chip("--muted-foreground", true)}>inferred</span>`}
        ${refused && html`<span style=${chip("--warning")}>待确认 · ${party.unconfirmed}</span>`}
        ${partyIsNew(party) && html`<span style=${chip("--success")}>new</span>`}
      </div>
      ${party.spelling && html`
        <p style=${{ margin: "0 0 6px", fontSize: 11.5, color: "var(--muted-foreground)" }}>
          written “${party.spelling}” by the source</p>`}
      <p style=${{ margin: 0, fontSize: 14, lineHeight: "21px" }}>
        ${party.quote ? `“${party.quote}”`
          : inferred ? "Nobody stated this role — it is what the operator or customer column means. Shown as an inference, and never used to attribute capacity to a buyer."
          : "No sentence was kept for this role."}
      </p>
      ${party.where && html`
        <p style=${{ margin: "8px 0 0", fontSize: 12.5, color: "var(--muted-foreground)" }}>
          on ${party.where}</p>`}
      ${party.first_cited && html`
        <p style=${{ margin: "8px 0 0", fontFamily: "var(--font-mono)", fontSize: 11,
                     color: "var(--muted-foreground)" }}>first cited ${party.first_cited}</p>`}
    </div>`;
}

/* Companies newly named on a campus, across many campuses (client review,
 * 2026-10-22: "recently mentioned new suppliers").
 *
 * The portfolio form of the project page's *new* mark, computed on the server
 * (`parties.newly_named`): one line per company however many campuses named it, each
 * campus with its role, the date it was first cited, a link to the campus and to the
 * article, and the sentence on hover or tap. Shown on Updates (every campus) and on a
 * company page (its campuses).
 *
 * **Opens on suppliers** — contractors and utilities, `vocab.PARTY_ROLES_SUPPLYING`.
 * They are what the client asked for, and with every role at once they are buried:
 * each newly reported campus brings its own developer, owner and operator, which are
 * news about the campus rather than about who supplies it. Customers are one tap away
 * and their chip carries their count, because a newly named tenant is a demand signal
 * an investor wants as much as a new supplier.
 *
 * **A 待确认 company waits behind a button**, as an unconfirmed update does on this
 * page: its name is in the article, but no sentence there supports the role, and a
 * bank filed as a contractor is not a supplier. A company with one confirmed campus
 * is listed, its other campuses marked. */
const NEW_PARTY_GROUPS = [
  ["suppliers", "Suppliers", ["contractor", "utility"]],
  ["customers", "Customers", ["customer"]],
  ["builders", "Builders & owners", ["developer", "operator", "owner"]],
  ["all", "All", null],
];
const NEW_PARTY_NOUN = {
  suppliers: ["supplier", "suppliers"], customers: ["customer", "customers"],
  builders: ["builder or owner", "builders and owners"], all: ["company", "companies"],
};
const NEW_PARTIES_SHOWN = 12;

function narrowNewParties(list, roles) {
  const out = [];
  for (const party of list || []) {
    const campuses = roles ? party.campuses.filter((c) => c.roles.some((r) => roles.includes(r))) : party.campuses;
    if (campuses.length) out.push({ ...party, campuses });
  }
  return out;
}

function NewPartiesPanel({ payload, when, onOpen, scope, loading }) {
  const [group, setGroup] = useState("suppliers");
  const [all, setAll] = useState(false);
  const [showHeld, setShowHeld] = useState(false);
  const [pop, show] = usePartyPop();
  const list = payload?.parties || [];
  const isHeld = (p) => p.campuses.every(partyRefused);
  // Each chip counts what it lists, as the heading does: the 待确认 ones are apart.
  const counts = useMemo(() => Object.fromEntries(NEW_PARTY_GROUPS.map(([key, , roles]) =>
    [key, narrowNewParties(list, roles).filter((p) => !isHeld(p)).length])), [list]);
  const roles = (NEW_PARTY_GROUPS.find(([key]) => key === group) || NEW_PARTY_GROUPS[0])[2];
  const narrowed = useMemo(() => narrowNewParties(list, roles), [list, roles]);
  const held = narrowed.filter(isHeld);
  const listed = narrowed.filter((p) => !isHeld(p));
  const shown = all ? listed : listed.slice(0, NEW_PARTIES_SHOWN);
  const [one, many] = NEW_PARTY_NOUN[group];
  const host = (url) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return null; } };
  const shownRole = (c) => (roles && c.roles.find((r) => roles.includes(r))) || c.role;
  const popParty = (p, c) => ({ key: `${p.key}@${c.id}`, name: p.name, role: shownRole(c), quote: c.quote,
    unconfirmed: c.unconfirmed, first_cited: c.first_cited,
    where: [c.name, c.company, c.state].filter(Boolean).join(" · ") });

  const row = (p) => {
    // The name reads as its best evidence: a confirmed campus's sentence if it has one.
    const lead = popParty(p, p.campuses.find((c) => !partyRefused(c)) || p.campuses[0]);
    return html`
      <div key=${p.key} style=${{ display: "flex", flexWrap: "wrap", gap: "6px 14px", alignItems: "baseline",
                                   padding: "10px 20px", borderTop: "1px solid var(--border)" }}>
        <div style=${{ flex: "0 0 210px", maxWidth: "100%", minWidth: 0 }}>
          <button type="button" class="dc-party" style=${partyChipStyle(lead)}
                  aria-label=${`${p.name}: show the sentence that named it`}
                  onMouseEnter=${(e) => show(e, lead)} onMouseLeave=${() => show(null)}
                  onFocus=${(e) => show(e, lead)} onBlur=${() => show(null)}
                  onClick=${(e) => show(e, lead, { sticky: true })}>
            ${p.name}
            ${partyRefused(lead) && html`<span style=${{ fontFamily: "var(--font-mono)", fontSize: 11 }}>待确认</span>`}
          </button>
        </div>
        <div style=${{ flex: "1 1 300px", minWidth: 0, display: "grid", gap: 4 }}>
          ${p.campuses.map((c) => {
            const party = popParty(p, c);
            const site = c.url && host(c.url);
            return html`
              <div key=${c.id} style=${{ display: "flex", flexWrap: "wrap", gap: "2px 8px", alignItems: "baseline",
                                         fontSize: 13, lineHeight: "20px" }}>
                <span style=${{ fontFamily: "var(--font-mono)", fontSize: 11.5, color: partyRefused(c)
                                ? "var(--warning)" : "var(--muted-foreground)" }}>
                  ${shownRole(c)}${partyRefused(c) ? " · 待确认" : partyInferred(c) ? " · inferred" : ""}</span>
                <button type="button" class="dc-linkish" style=${{ fontWeight: 600 }}
                        onMouseEnter=${(e) => show(e, party)} onMouseLeave=${() => show(null)}
                        onClick=${() => onOpen(c.id)}>${c.name}</button>
                <span style=${{ color: "var(--muted-foreground)" }}>
                  ${[c.company, [c.place, c.state].filter(Boolean).join(", ")].filter(Boolean).join(" · ")}
                  ${c.new_campus ? " · campus new to the tracker" : ""}</span>
                <span class="dc-num" style=${{ fontSize: 11.5, color: "var(--muted-foreground)" }}>${c.first_cited}</span>
                ${site && html`<a href=${c.url} target="_blank" rel="noopener noreferrer"
                                   style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>${site} ↗</a>`}
              </div>`;
          })}
        </div>
      </div>`;
  };

  return html`
    <div style=${{ display: "grid", gap: 12 }}>
      <${SectionHead} title=${`Newly mentioned ${many}`} count=${payload ? listed.length : null}>
        Companies a source named on ${scope} for the first time ${when}, dated by the article
        that first named them. Hover or tap a name for that sentence; the campus opens its page.
      <//>
      <div class="dc-seg" aria-label="which roles">
        ${NEW_PARTY_GROUPS.map(([key, label]) => html`
          <button key=${key} type="button" class="dc-seg-btn" aria-pressed=${group === key}
                  onClick=${() => { setGroup(key); setAll(false); setShowHeld(false); }}>
            ${label}${payload ? html` <span class="dc-num" style=${{ opacity: 0.7 }}>${counts[key]}</span>` : ""}
          </button>`)}
      </div>
      ${loading && !payload && html`<${Skeleton} style=${{ height: 96 }} />`}
      ${payload && html`
        <${Card}>
          <div style=${{ display: "grid", gap: 0 }}>
            ${!listed.length && html`
              <p style=${{ margin: 0, padding: "12px 20px", fontSize: 13, color: "var(--muted-foreground)" }}>
                No ${one} was named for the first time ${when}${held.length
                  ? " with a sentence that supports its role" : ""}.</p>`}
            ${shown.map(row)}
            ${listed.length > shown.length && html`
              <div style=${{ padding: "9px 20px", borderTop: "1px solid var(--border)" }}>
                <button type="button" class="dc-linkish" onClick=${() => setAll(true)}>
                  Show all ${listed.length}</button>
              </div>`}
            ${held.length > 0 && html`
              <div style=${{ padding: "9px 20px", borderTop: "1px solid var(--border)" }}>
                <button type="button" class="dc-linkish" onClick=${() => setShowHeld((v) => !v)}>
                  ${showHeld ? "Hide" : "Show"} ${held.length} more named in an article whose wording
                  does not support the role (待确认)</button>
              </div>`}
            ${showHeld && html`<div style=${{ opacity: 0.8 }}>${held.map(row)}</div>`}
            <p style=${{ margin: 0, padding: "9px 20px 11px", borderTop: "1px solid var(--border)",
                         fontSize: 12, color: "var(--muted-foreground)" }}>
              Suppliers are contractors and utilities. A campus new to the tracker brings all its
              companies with it; the rest are new names on campuses already followed.</p>
          </div>
        <//>`}
      <${PartyPop} pop=${pop} />
    </div>`;
}

/* ---- Markdown, rendered to React elements ---------------------------------
 *
 * Headings, paragraphs, nested bullet and numbered lists, tables, block quotes,
 * fenced code, horizontal rules, and inline bold / italic / strike / code.
 *
 * **Never assign markup, and that is the whole reason this file has a parser in
 * it rather than a dependency.** This string is written by a model out of
 * articles fetched from the open web, which makes it the least trustworthy text
 * on the page — anything that turns it into markup is an injection path running
 * from someone else's web page, through the extraction pipeline, into a console
 * that runs commands. Every branch below emits a React element or a string, so a
 * `<script>` in the briefing is a `<script>` on the screen, as characters.
 *
 * The subset used to be four constructs, because the prompt asked for four. The
 * prompt now asks for an analytical briefing with sections and comparison tables,
 * so the renderer had to grow with it — but it grew by adding element branches,
 * never by reaching for React's raw-markup escape hatch or a markdown library. A
 * library here would be a third-party parser standing between untrusted text and
 * the DOM, which is the one shape this panel must not have. `test_webui.py` fails
 * the build if either name appears anywhere in this file, comments included, so
 * the rule cannot be weakened quietly.
 *
 * Links are flattened to their text, and that stays true at any size. A clickable
 * destination chosen by a model reading an untrusted page is a phishing surface,
 * and nothing in a briefing is worth linking to — the citations below it are the
 * real links and they come from the database. */

const MD_INLINE = /(\*\*[^*\n]+\*\*|__[^_\n]+__|~~[^~\n]+~~|`[^`\n]+`|\*[^*\n]+\*|_[^_\n]+_)/g;

function mdInline(text, key) {
  const parts = [];
  let at = 0;
  let match;
  MD_INLINE.lastIndex = 0;
  while ((match = MD_INLINE.exec(text)) !== null) {
    if (match.index > at) parts.push(text.slice(at, match.index));
    const token = match[0];
    const k = `${key}-${match.index}`;
    if (token.startsWith("**") || token.startsWith("__"))
      parts.push(html`<strong key=${k}>${token.slice(2, -2)}</strong>`);
    else if (token.startsWith("~~")) parts.push(html`<s key=${k}>${token.slice(2, -2)}</s>`);
    else if (token.startsWith("`"))
      parts.push(html`<code key=${k} class="dc-md-code">${token.slice(1, -1)}</code>`);
    else parts.push(html`<em key=${k}>${token.slice(1, -1)}</em>`);
    at = match.index + token.length;
  }
  if (at < text.length) parts.push(text.slice(at));
  return parts;
}

const MD_HEADING = /^(#{1,6})\s+(.*)$/;
const MD_BULLET = /^(\s*)[-*+]\s+(.*)$/;
const MD_ORDERED = /^(\s*)\d+[.)]\s+(.*)$/;
const MD_QUOTE = /^\s*>\s?(.*)$/;
const MD_FENCE = /^\s*(?:```|~~~)/;
const MD_RULE = /^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/;
/* A table's alignment row: `| --- | :--: |`. Tested only against the line that
   *follows* a candidate header, so it never has to fight `---` as a rule. */
const MD_DIVIDER = /^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$|^\s*\|\s*:?-{2,}:?\s*\|\s*$/;

function mdCells(line) {
  return line.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|").map((c) => c.trim());
}

function mdAlign(cell) {
  const left = cell.startsWith(":");
  const right = cell.endsWith(":");
  if (left && right) return "center";
  if (right) return "right";
  return "left";
}

function mdStartsBlock(raw) {
  const line = raw.trim();
  return (
    !line ||
    MD_HEADING.test(line) ||
    MD_BULLET.test(raw) ||
    MD_ORDERED.test(raw) ||
    MD_QUOTE.test(line) ||
    MD_FENCE.test(line) ||
    MD_RULE.test(line)
  );
}

/* A run of list items at one indent, with deeper runs recursed into the item
   above them. Indentation is the only nesting signal a model reliably produces. */
function mdList(lines, start) {
  const first = lines[start].match(MD_BULLET) || lines[start].match(MD_ORDERED);
  const indent = first[1].length;
  const ordered = !MD_BULLET.test(lines[start]);
  const items = [];
  let i = start;

  while (i < lines.length) {
    const raw = lines[i];
    if (!raw.trim()) {
      // A blank line inside a list is only a break if nothing follows it that is
      // still a list item — models put blank lines between items constantly.
      const next = lines[i + 1];
      if (!next || !(MD_BULLET.test(next) || MD_ORDERED.test(next))) break;
      i++;
      continue;
    }
    const match = raw.match(MD_BULLET) || raw.match(MD_ORDERED);
    if (!match) break;
    const at = match[1].length;
    if (at < indent) break;
    if (at > indent) {
      const [nested, next] = mdList(lines, i);
      if (items.length) items[items.length - 1].children.push(nested);
      else items.push({ text: "", children: [nested] });
      i = next;
      continue;
    }
    // A numbered run and a bulleted run at the same indent are two lists.
    if (!MD_BULLET.test(raw) !== ordered) break;
    items.push({ text: match[2], children: [] });
    i++;
  }
  return [{ type: "list", ordered, items }, i];
}

function mdBlocks(lines) {
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const line = raw.trim();

    if (!line) {
      i++;
      continue;
    }

    if (MD_FENCE.test(line)) {
      const body = [];
      i++;
      while (i < lines.length && !MD_FENCE.test(lines[i].trim())) body.push(lines[i++]);
      // An unterminated fence is the ordinary mid-stream state, not an error:
      // render what has arrived rather than swallowing the rest of the briefing.
      if (i < lines.length) i++;
      blocks.push({ type: "code", text: body.join("\n") });
      continue;
    }

    const heading = line.match(MD_HEADING);
    if (heading) {
      blocks.push({ type: "h", level: heading[1].length, text: heading[2] });
      i++;
      continue;
    }

    if (line.includes("|") && i + 1 < lines.length && MD_DIVIDER.test(lines[i + 1])) {
      const head = mdCells(line);
      const align = mdCells(lines[i + 1].trim()).map(mdAlign);
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(mdCells(lines[i].trim()));
        i++;
      }
      blocks.push({ type: "table", head, align, rows });
      continue;
    }

    if (MD_RULE.test(line)) {
      blocks.push({ type: "hr" });
      i++;
      continue;
    }

    if (MD_QUOTE.test(line)) {
      const body = [];
      while (i < lines.length && MD_QUOTE.test(lines[i].trim())) {
        body.push(lines[i].trim().match(MD_QUOTE)[1]);
        i++;
      }
      blocks.push({ type: "quote", blocks: mdBlocks(body) });
      continue;
    }

    if (MD_BULLET.test(raw) || MD_ORDERED.test(raw)) {
      const [list, next] = mdList(lines, i);
      blocks.push(list);
      i = next;
      continue;
    }

    // Consecutive non-blank lines are one paragraph, the way markdown means it —
    // otherwise a model that hard-wraps produces a line break every nine words.
    const text = [line];
    i++;
    while (i < lines.length && !mdStartsBlock(lines[i])) {
      // Stop before a table header, whose own line is ordinary prose until the
      // divider under it proves otherwise.
      if (lines[i].includes("|") && i + 1 < lines.length && MD_DIVIDER.test(lines[i + 1])) break;
      text.push(lines[i].trim());
      i++;
    }
    blocks.push({ type: "p", text: text.join(" ") });
  }
  return blocks;
}

function mdRender(blocks, prefix) {
  return blocks.map((block, i) => {
    const key = `${prefix}-${i}`;
    if (block.type === "h") {
      // Capped at h4/h5. The drawer owns the headings above it, and a model's
      // section title must never outrank the panel's own label — an outline
      // where untrusted prose sits at the same level as the interface is a
      // misuse of the document structure a screen reader announces.
      const tag = block.level <= 2 ? "h4" : "h5";
      return html`<${tag} key=${key} class="dc-md-h">${mdInline(block.text, key)}<//>`;
    }
    if (block.type === "hr") return html`<hr key=${key} class="dc-md-hr" />`;
    if (block.type === "code")
      return html`<pre key=${key} class="dc-md-pre"><code>${block.text}</code></pre>`;
    if (block.type === "quote")
      return html`<blockquote key=${key} class="dc-md-quote">
        ${mdRender(block.blocks, key)}
      </blockquote>`;
    if (block.type === "table")
      return html`<div key=${key} class="dc-md-scroll">
        <table class="dc-md-table">
          <thead>
            <tr>
              ${block.head.map(
                (cell, c) =>
                  html`<th key=${c} style=${{ textAlign: block.align[c] || "left" }}>
                    ${mdInline(cell, `${key}-h${c}`)}
                  </th>`,
              )}
            </tr>
          </thead>
          <tbody>
            ${block.rows.map(
              (row, r) =>
                html`<tr key=${r}>
                  ${row.map(
                    (cell, c) =>
                      html`<td key=${c} style=${{ textAlign: block.align[c] || "left" }}>
                        ${mdInline(cell, `${key}-${r}-${c}`)}
                      </td>`,
                  )}
                </tr>`,
            )}
          </tbody>
        </table>
      </div>`;
    if (block.type === "list") {
      const tag = block.ordered ? "ol" : "ul";
      return html`<${tag} key=${key}>
        ${block.items.map(
          (item, j) =>
            html`<li key=${j}>
              ${mdInline(item.text, `${key}-${j}`)}${mdRender(item.children, `${key}-${j}`)}
            </li>`,
        )}
      <//>`;
    }
    return html`<p key=${key}>${mdInline(block.text, key)}</p>`;
  });
}

function renderMarkdown(source) {
  const text = source
    // Links → their text. The target allows one level of nesting so that a URL
    // like `(javascript:alert(1))` is consumed whole rather than leaving its
    // closing bracket behind as debris.
    .replace(/\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)/g, "$1");
  return mdRender(mdBlocks(text.split("\n")), "b");
}

/* Hide the markers whose partner has not arrived yet.
 *
 * Without this, streaming shows `**Phoenix` as literal asterisks for a second and
 * then reflows into bold. Dropping the lone marker keeps the words and lets them
 * simply become bold when the closer lands.
 *
 * Every paired inline marker the renderer understands gets the same treatment,
 * because the richer output uses more of them — and a stray `~~` reading as
 * literal tildes for half a second is the same flaw as the asterisks were.
 *
 * A heading marker with nothing after it yet is dropped whole: `##` alone parses
 * as an empty heading, which lands as a blank line that pushes the text down and
 * then jumps back when the title arrives. */
function tidyPartialMarkdown(text) {
  let out = text.replace(/(^|\n)#{1,6}[ \t]*$/, "$1");
  const pairs = [
    // A fence is three of the same character, so counting them as pairs would
    // strip one and stop the fence being a fence. Skip the marker entirely while
    // one is open — an unterminated fence already renders what has arrived.
    { find: /\*\*/g, cut: /\*\*(?![\s\S]*\*\*)/, skip: false },
    { find: /~~/g, cut: /~~(?![\s\S]*~~)/, skip: out.includes("~~~") },
    { find: /`/g, cut: /`(?![\s\S]*`)/, skip: out.includes("```") },
  ];
  for (const { find, cut, skip } of pairs) {
    if (skip) continue;
    if ((out.match(find) || []).length % 2 === 0) continue;
    out = out.replace(cut, "");
  }
  return out;
}

const REDUCED_MOTION = () =>
  window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* Reveal received text at a steady rate rather than in whatever bursts the
 * network delivered.
 *
 * SSE frames arrive clumped — several sentences, then nothing, then several more.
 * Rendering each frame as it lands looks like stuttering, not like writing.
 *
 * Three things make it smooth, and the first version had none of them.
 *
 * **The loop is created once.** Putting `text` in the effect's dependencies tore
 * the animation frame down and rebuilt it on every SSE frame, so the cursor
 * restarted several times a second. That alone was most of the stutter. The text
 * now lives in a ref the loop reads.
 *
 * **The pace is set by elapsed time, not by frames.** A per-frame character step
 * runs at whatever rate the display happens to refresh and stalls whenever the
 * main thread is busy. Characters per *second* looks the same everywhere.
 *
 * **Whole words appear at once.** Revealing mid-word makes every line re-wrap as
 * the word grows, which reads as twitching rather than typing. Rounding the
 * cursor down to the last word boundary also cuts re-renders from ~60 a second to
 * ~12, since the visible string only changes when a word completes. */
const REVEAL_CPS = 62;        // comfortable reading pace when the model is ahead
const REVEAL_CATCHUP_S = 0.7; // never let the backlog sit longer than this

function useTypewriter(text, active) {
  const [shown, setShown] = useState(0);
  const target = useRef(text);
  const cursor = useRef(0);
  target.current = text;

  useEffect(() => {
    if (!active) return;
    if (REDUCED_MOTION()) { setShown(target.current.length); return; }

    let frame = 0;
    let last = performance.now();
    const tick = (now) => {
      const elapsed = Math.min(now - last, 100) / 1000; // a backgrounded tab must not lurch
      last = now;
      const full = target.current;
      const behind = full.length - cursor.current;
      if (behind > 0) {
        // Steady, unless the model has got far enough ahead that a fixed pace
        // would still be typing long after the stream closed.
        const speed = Math.max(REVEAL_CPS, behind / REVEAL_CATCHUP_S);
        cursor.current = Math.min(full.length, cursor.current + speed * elapsed);
        const edge = wordBoundary(full, Math.floor(cursor.current));
        setShown((current) => (edge > current ? edge : current));
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [active]);

  // Snap to the end when the stream closes, so a finished briefing is never a
  // few characters short because the last frame did not run.
  useEffect(() => {
    if (!active) { cursor.current = text.length; setShown(text.length); }
  }, [active, text.length]);

  return active ? Math.min(shown, text.length) : text.length;
}

/* The end of the last complete word at or before `index`.
 *
 * Everything up to the cursor is shown except a partly-revealed final word, which
 * would otherwise grow letter by letter and re-wrap the line under it. Once the
 * whole text has arrived the cursor may sit at the very end, and that is a
 * boundary too. */
function wordBoundary(text, index) {
  if (index >= text.length) return text.length;
  const space = text.lastIndexOf(" ", index);
  const newline = text.lastIndexOf("\n", index);
  return Math.max(space, newline) + 1;
}

/* A reading of the row, from a model — the console's version of an AI overview.
 *
 * It sits at the top of the drawer, generates when the row is opened and streams
 * as it is written. Both were deliberate reversals: it used to be a card at the
 * bottom behind a button, on the reasoning that a drawer which spends money when
 * you click a row is a drawer nobody dares click. In use almost nobody clicked
 * the button, so it cost nothing and did nothing. Cost control moved to where it
 * belongs — the briefing is cached by content, so a row is paid for once and
 * reopening is free.
 *
 * **The honesty signal got quieter, not weaker.** The previous version fronted
 * two lines of disclaimer above three of content, which is the shape of something
 * nobody reads. Now: a labelled heading that says a model wrote it, the tier hue
 * the legend already teaches, and the caveat as a footnote under the text where a
 * reader lands after the claim rather than before it. Still impossible to mistake
 * for a cited value; no longer shouting. */
function InsightPanel({ project, allowAi, aiOff }) {
  const [state, setState] = useState({ status: "idle", text: "" });
  const [expanded, setExpanded] = useState(false);
  const abort = useRef(null);

  const ask = useCallback(() => {
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    setState({ status: "writing", text: "" });
    setExpanded(false);

    apiStream("/api/overview/stream", { project_id: project.id, confirm: "overview" }, (event) => {
      if (event.type === "text") {
        setState((s) => ({ ...s, status: "writing", text: s.text + event.text }));
      } else if (event.type === "end") {
        setState({ status: "done", text: event.text, model: event.model, cached: event.cached });
      } else if (event.type === "error") {
        setState((s) => ({ ...s, status: "failed", error: event.error }));
      }
    }, controller.signal).catch((e) => {
      if (e.name === "AbortError") return;
      setState({ status: "failed", text: "", error: e.message });
    });
  }, [project.id]);

  // A new project means a new briefing, and the request for the old one is
  // abandoned — without that, opening a second row shows the first row's text
  // arriving under the second row's name.
  useEffect(() => {
    if (!allowAi) { setState({ status: "unavailable", text: "" }); return; }
    ask();
    return () => abort.current?.abort();
  }, [project.id, allowAi, ask]);

  const streaming = state.status === "writing";
  const shown = useTypewriter(state.text, streaming);
  const visible = state.text.slice(0, shown);
  const body = visible.trim()
    ? renderMarkdown(streaming ? tidyPartialMarkdown(visible) : visible)
    : null;

  // Only offer "Show more" when there is more. A short briefing that already
  // fits, under a control implying it is cut off, is worse than no control —
  // and most of them do fit, which is the point of asking for 60 to 110 words.
  const prose = useRef(null);
  const [clipped, setClipped] = useState(false);
  useEffect(() => {
    const el = prose.current;
    setClipped(!!el && el.scrollHeight > el.clientHeight + 2);
  }, [visible, expanded]);

  return html`
    <section class="dc-ai" aria-label="Model-written overview">
      <div class="dc-ai-head">
        <span class="dc-ai-spark" aria-hidden="true">✦</span>
        <span class="dc-ai-label">AI overview</span>
        ${streaming && html`<span class="dc-ai-dots" aria-live="polite" aria-label="writing"><i /><i /><i /></span>`}
        ${state.status === "done" && html`
          <button type="button" class="dc-ai-redo" onClick=${ask}
                  title=${state.model + (state.cached ? " · from cache" : "")}>Rewrite</button>`}
      </div>

      ${state.status === "unavailable" && html`
        <p class="dc-ai-quiet">${aiOff || "The AI panels are not available here."}</p>`}

      ${state.status === "failed" && html`
        <p class="dc-ai-quiet">
          ${state.error} <button type="button" class="dc-ai-redo" onClick=${ask}>Try again</button>
        </p>`}

      ${streaming && !body && html`
        <div class="dc-ai-wait" aria-hidden="true">
          ${[96, 88, 62].map((w) => html`<span key=${w} style=${{ width: w + "%" }} />`)}
        </div>`}

      ${body && html`
        <div ref=${prose}
             class=${"dc-ai-body" + (streaming ? " is-writing" : "") + (expanded ? " is-open" : "")}>
          ${body}
        </div>`}

      ${body && !streaming && html`
        <div class="dc-ai-foot">
          ${(clipped || expanded) && html`
            <button type="button" class="dc-ai-more" onClick=${() => setExpanded(!expanded)}>
              ${expanded ? "Show less" : "Show more"}
            </button>`}
          <span>Written by a model from the values below — not stored, not evidence.</span>
        </div>`}
    </section>`;
}

/* `tracker infer`, as a button on the row it is about.
 *
 * The PRD asks two questions no article answers — 可能遇到的困难 and what signal
 * would show the project is still advancing — and the CLI has answered them since
 * the beginning. Reaching them meant leaving the page, finding the id and typing a
 * command, which is the reason almost nobody ran it.
 *
 * **A button, not an automatic panel, and that is a deliberate difference from the
 * overview above it.** The briefing generates on open because it is cached by
 * content: a row is paid for once and reopening is free. An inference is not
 * cached and never stored — its whole value is that somebody asked for it against
 * the row as it stands right now — so running it on open would spend a call every
 * time a drawer was opened. One click, one call, one answer.
 *
 * Everything rendered here is the model's judgement and none of it is evidence.
 * The panel says so once, plainly, at the bottom, and uses the same tint the
 * overview uses so a reader already knows what that colour means. */
function InferPanel({ project, allowAi, aiOff }) {
  const [state, setState] = useState({ status: "idle" });

  // A new project means the previous project's analysis must go. Without this,
  // opening a second row shows the first row's obstacles under the second name.
  useEffect(() => { setState({ status: "idle" }); }, [project.id]);

  // `api` throws on a refusal rather than returning `{error}` — a panel that
  // checked the return value for an error sat on its loading state forever the
  // first time the console was read-only.
  const run = useCallback(async () => {
    setState({ status: "running" });
    try {
      setState({ status: "done", data: await api("/api/infer", {
        method: "POST",
        body: { project_id: project.id, confirm: "infer" },
      }) });
    } catch (e) {
      setState({ status: "failed", error: e.message });
    }
  }, [project.id]);

  const d = state.data;
  const empty = d && !d.obstacles?.length && !d.signals?.length;

  return html`
    <section class="dc-infer" aria-label="Model-inferred analysis">
      <div class="dc-ai-head">
        <span class="dc-ai-spark" aria-hidden="true">◈</span>
        <span class="dc-ai-label">Inferred analysis</span>
        <span class="dc-infer-sub">what could go wrong, and what would show it is moving</span>
        ${allowAi && state.status !== "running" && html`
          <button type="button" class="dc-ai-redo" onClick=${run}>
            ${state.status === "done" ? "Run again" : "Run analysis"}
          </button>`}
        ${state.status === "running" && html`
          <span class="dc-ai-dots" aria-live="polite" aria-label="thinking"><i /><i /><i /></span>`}
      </div>

      ${!allowAi && html`
        <p class="dc-ai-quiet">${aiOff || "The AI panels are not available here."}</p>`}

      ${allowAi && state.status === "idle" && html`
        <p class="dc-ai-quiet">
          Not run yet — it costs one model call, and nothing here is cached or stored.
        </p>`}

      ${state.status === "running" && html`
        <div class="dc-ai-wait" aria-hidden="true">
          ${[92, 74, 84].map((w) => html`<span key=${w} style=${{ width: w + "%" }} />`)}
        </div>`}

      ${state.status === "failed" && html`
        <p class="dc-ai-quiet">
          ${state.error} <button type="button" class="dc-ai-redo" onClick=${run}>Try again</button>
        </p>`}

      ${d?.rejected?.length > 0 && html`
        <p class="dc-infer-refused">
          Refused to accept ${d.rejected.join(", ")} — a model may not assert a fact.
        </p>`}

      ${empty && html`<p class="dc-ai-quiet">No conclusion the recorded facts support.</p>`}

      ${d?.obstacles?.length > 0 && html`
        <div class="dc-infer-group">
          <h4 class="dc-infer-h">What could obstruct this</h4>
          ${d.obstacles.map((o, i) => html`
            <div class="dc-infer-row" key=${"o" + i}>
              <div class="dc-infer-head">
                <${Meter} value=${o.confidence} />
                <span style=${chip("--chart-5")}>${o.category}</span>
                <span style=${chip(SEV_TONE[o.severity] || "--muted-foreground")}>${o.severity}</span>
              </div>
              <p class="dc-infer-why">${o.reasoning}</p>
            </div>`)}
        </div>`}

      ${d?.signals?.length > 0 && html`
        <div class="dc-infer-group">
          <h4 class="dc-infer-h">What would show it is still moving</h4>
          ${d.signals.map((s, i) => html`
            <div class="dc-infer-row" key=${"s" + i}>
              <div class="dc-infer-head">
                <${Meter} value=${s.confidence} />
                <span class="dc-infer-signal">${s.signal}</span>
              </div>
              <p class="dc-infer-why">${s.reasoning}</p>
            </div>`)}
        </div>`}

      ${d && !empty && html`
        <p class="dc-infer-foot">
          Inferred by ${d.model} from this row's recorded obstacles, milestones and gaps.
          Not stored, not evidence — a judgement drawn from the facts, shown beside them.
        </p>`}
    </section>`;
}

/* Confidence as five cells. A bare 0.65 beside three other decimals is something
 * a reader decodes every time; the figure stays, and the shape carries it. */
function Meter({ value }) {
  const filled = Math.max(1, Math.min(5, Math.round((value || 0) * 5)));
  const tone = value >= 0.7 ? "--success" : value >= 0.5 ? "--warning" : "--danger";
  return html`
    <span class="dc-meter" title=${`model confidence ${(value || 0).toFixed(2)}`}>
      ${[0, 1, 2, 3, 4].map((i) => html`
        <i key=${i} style=${{ background: i < filled ? `var(${tone})` : "var(--border)" }} />`)}
      <b>${(value || 0).toFixed(2)}</b>
    </span>`;
}

//: Severity to a colour token, shared by the inferred obstacles and the recorded ones.
const SEV_TONE = { blocking: "--danger", material: "--warning", watch: "--muted-foreground" };

/* What this campus's numbers mean next to something.
 *
 * Replaced a 3D schematic that extruded `mw_planned / 150` into halls, clamped to
 * eight, under a caption asserting "8 halls @ ~150 mw · 0 built" — a wrong number
 * stated twice, from a row whose capacity was 14,462 MW of gas plants and
 * double-counted phases. Its whole input set is rendered better, from real data, by
 * the blocks and tracks panels two cards away.
 *
 * Every figure here is derived in the page from two payload scalars AND LABELLED
 * as derived. That is within the rule `dataset.py` states — the browser must not
 * re-implement a JUDGEMENT. The one thing it used to re-implement was the H200
 * conversion, which is now the server's `h200_cited` flag: both the count and the
 * capacity behind it are rounded, and two roundings that disagree by one step
 * read as a different provenance — `Math.round` takes a half up where Python's
 * takes it to even, so a 16.25 MW campus was labelled as a source's own figure.
 *
 * Deliberately no "×N households" or "×N times the parish's usage", which is the
 * one LouisianAI idea this codebase should refuse: we hold no consumption
 * baseline, and inventing one puts an uncited number on a page whose whole premise
 * is that every fact traces to a source and a sentence. */
function InContext({ p, data }) {
  const mw = p.mw_planned;
  if (mw == null) return null;

  const totals = data.totals || {};
  const stateTotal = (data.projects || [])
    .filter((x) => x.state === p.state && x.mw_planned)
    .reduce((sum, x) => sum + x.mw_planned, 0);
  const perMw = p.investment_usd && mw ? p.investment_usd / mw : null;
  const acct = p.accounting;

  const rows = [
    stateTotal > 0 && {
      label: `share of tracked ${p.state}`,
      value: `${Math.round((mw / stateTotal) * 100)}%`,
      note: `${fmtMw(mw)} of ${fmtMw(stateTotal)} MW — a floor: only projects citing a figure count`,
    },
    totals.mw_planned > 0 && {
      label: "share of everything tracked",
      value: `${((mw / totals.mw_planned) * 100).toFixed(1)}%`,
      note: `of ${fmtMw(totals.mw_planned)} MW across the database`,
    },
    perMw && {
      label: "capex per MW",
      value: `$${(perMw / 1e6).toFixed(1)}M`,
      note:
        perMw < 3e6
          ? "below the $8–15M/MW a build of this size costs — likely a superseded figure"
          : perMw > 3e7
            ? "above the $8–15M/MW band — likely a programme total, not this site"
            : "inside the $8–15M/MW a campus of this size costs to build",
    },
    p.h200_equivalent && {
      label: "compute",
      value: fmt("h200_equivalent", p.h200_equivalent),
      note: p.h200_cited
        ? "a source stated this accelerator count outright — not derived from megawatts"
        : `H200-equivalent at ${data.kwPerH200} kW each — derived from megawatts, not cited`,
    },
    acct?.total_is_floor && {
      label: "itemised",
      value: `${Math.round((acct.counted_mw / (acct.total || 1)) * 100)}%`,
      note: "of the campus total is broken into tranches a quote confirms",
    },
  ].filter(Boolean);

  if (!rows.length) return null;
  return html`
    <${Card}>
      <${CardHeader}>
        <${CardTitle}>In context<//>
        <${CardDescription}>Each figure computed from two stored values, and labelled as
          derived rather than cited.<//>
      <//>
      <div style=${{ display: "grid", gap: 0 }}>
        ${rows.map((r, i) => html`
          <div key=${i} style=${{ display: "grid", gridTemplateColumns: "minmax(0,1fr) auto", gap: 12,
               alignItems: "baseline", padding: "10px 20px", borderTop: "1px solid var(--border)" }}>
            <div style=${{ minWidth: 0 }}>
              <div style=${{ fontSize: 13 }}>${r.label}</div>
              <p style=${{ margin: "2px 0 0", fontSize: 12, lineHeight: "17px",
                           color: "var(--muted-foreground)" }}>${r.note}</p>
            </div>
            <span class="dc-num" style=${{ fontSize: 16, fontWeight: 500 }}>${r.value}</span>
          </div>`)}
      </div>
    <//>`;
}

/* The milestones a project actually reached, one row each.
 *
 * This replaced a flat list of every stored event. Hyperion has 72 of them —
 * eleven `announced`, eight `groundbreaking`, eight `permit_approved` — because
 * each article restates the same moment with its own date, and
 * `uq_event_project_type_date` only dedups exact matches. 72 rows is a log, not a
 * timeline, and a reader cannot see the shape of the project through it.
 *
 * The grouping is done server-side in `export._timeline_json` (the browser never
 * re-implements a judgement): earliest confirmed event per milestone, the rest
 * counted as restatements, and where confirmed dates disagree by more than a year
 * BOTH ends are shown and neither is chosen. Nothing is deleted — every event is
 * still in `events[]` behind the toggle — which is what makes this curation
 * rather than suppression.
 *
 * A CSS grid rather than a chart: dates here range from day precision to
 * year-only, and a horizontal axis would draw false precision on most rows. */
/* ---- The timeline ----------------------------------------------------------
 *
 * A list of dated milestones grouped by track answers "what happened". The
 * question an analyst actually brings to a construction tracker is *"which of
 * the five things that must happen in parallel is behind, and by how long"* —
 * and a list cannot answer that, because the gaps between dates are the whole
 * signal and a list renders every gap the same height.
 *
 * So: five lanes on one time axis. The distance between two marks is the time
 * between them, which is the one thing worth drawing here.
 *
 * **Colour carries state, not identity.** The five tracks are told apart by
 * their lane labels, never by hue — so the hue is free to say the thing a reader
 * is looking for: reached, merely implied, or blocked. Giving each track its own
 * colour would have spent the only free channel on information the row labels
 * already carry, and left "which one is stuck" to be worked out.
 */

//: Lane geometry, in viewBox units. The chart is drawn at a fixed 1000-unit
//: width and scaled to its container, so these are proportions rather than
//: pixels: at a typical 1200px container everything here renders ~1.2x.
const LANE_H = 30;
//: The label gutter, wide enough for the longest track name there is.
//:
//: 132 was picked by eye and was wrong: the track names carry a Chinese gloss —
//: "customer & finance (客户/资金)" measures 153 units — so the longest label
//: overran the gutter and sat on top of its own lane. Measured rather than
//: guessed this time, with room for a longer name than any current one.
const LANE_LABEL_W = 176;
const CHART_W = 1000;
const CHART_PAD_R = 18;

const DAY = 86400000;

function asTime(value) {
  if (!value) return null;
  const t = Date.parse(value);
  return Number.isNaN(t) ? null : t;
}

/* Round a span out to whole years, so the axis ticks land on January and the
 * first and last marks are not jammed against the frame. */
function axisSpan(times) {
  const lo = Math.min(...times);
  const hi = Math.max(...times);
  const pad = Math.max((hi - lo) * 0.04, 20 * DAY);
  return [lo - pad, hi + pad];
}

function yearTicks(t0, t1) {
  const out = [];
  for (let y = new Date(t0).getUTCFullYear(); y <= new Date(t1).getUTCFullYear(); y += 1) {
    const t = Date.UTC(y, 0, 1);
    if (t >= t0 && t <= t1) out.push([t, y]);
  }
  // More than eight labels on a 1000-unit axis collide; drop every other one.
  return out.length > 8 ? out.filter((_, i) => i % 2 === 0) : out;
}

function TimelineChart({ p, data }) {
  const rows = (p.standing?.timeline || []).filter((r) => asTime(r.date));
  const tracks = p.standing?.tracks || [];
  const trackLabel = (key) =>
    (data.tracks.find((t) => t.key === key) || {}).label || key.replace(/_/g, " ");

  // Everything with a date that belongs on the axis: the milestones, plus the
  // two dates the row itself carries. `expected_online` especially — a chart of
  // what has happened that stops before the date it is all aimed at is drawing
  // half the question.
  const marks = rows.map((r) => asTime(r.date));
  const online = asTime(p.expected_online);
  const today = Date.now();
  if (!marks.length) return null;
  const [t0, t1] = axisSpan([...marks, ...(online ? [online] : []), today]);

  const x = (t) => LANE_LABEL_W + ((t - t0) / (t1 - t0)) * (CHART_W - LANE_LABEL_W - CHART_PAD_R);
  const lanes = tracks.length ? tracks : [...new Set(rows.map((r) => r.track))].map((t) => ({ track: t }));
  const height = lanes.length * LANE_H + 34;

  return html`
    <div class="dc-scroll-x">
      <svg viewBox=${`0 0 ${CHART_W} ${height}`} width="100%" role="img"
           style=${{ display: "block", minWidth: 520 }}
           aria-label=${`Milestones by track for ${p.name}, ${new Date(t0).getUTCFullYear()} to ${new Date(t1).getUTCFullYear()}`}>
        ${/* Year rules first, behind everything: an axis is context, not data. */ ""}
        ${yearTicks(t0, t1).map(([t, y]) => html`
          <g key=${y}>
            <line x1=${x(t)} x2=${x(t)} y1="14" y2=${lanes.length * LANE_H + 16}
                  stroke="var(--border)" stroke-width="1" />
            <text x=${x(t)} y="9" text-anchor="middle" font-size="9.5"
                  fill="var(--muted-foreground)" font-family="var(--font-mono)">${y}</text>
          </g>`)}

        ${/* Today, and the date it is all aimed at. Both are the reader's own
              frame of reference rather than anything a source said, so both are
              dashed and neither is a data mark. */ ""}
        <line x1=${x(today)} x2=${x(today)} y1="14" y2=${lanes.length * LANE_H + 16}
              stroke="var(--foreground)" stroke-width="1" stroke-dasharray="2 3" opacity="0.45" />
        <text x=${x(today)} y=${lanes.length * LANE_H + 29} text-anchor="middle" font-size="9"
              fill="var(--muted-foreground)" font-family="var(--font-mono)">today</text>
        ${online && html`
          <${Frag}>
            <line x1=${x(online)} x2=${x(online)} y1="14" y2=${lanes.length * LANE_H + 16}
                  stroke="var(--chart-1)" stroke-width="1" stroke-dasharray="4 3" opacity="0.8" />
            <text x=${x(online)} y=${lanes.length * LANE_H + 29} text-anchor="middle" font-size="9"
                  fill="var(--chart-1)" font-family="var(--font-mono)">online</text>
          <//>`}

        ${lanes.map((lane, i) => {
          const y = 16 + i * LANE_H + LANE_H / 2;
          const mine = rows.filter((r) => r.track === lane.track);
          const blocked = (lane.blocking_risks || []).length > 0;
          const last = mine.length ? Math.max(...mine.map((r) => asTime(r.date))) : null;
          return html`
            <g key=${lane.track}>
              <text x="0" y=${y + 3} font-size="10" fill="var(--foreground)">
                <title>${trackLabel(lane.track)}</title>${trackLabel(lane.track)}</text>
              ${blocked && html`
                <text x="0" y=${y + 14} font-size="8.5" font-family="var(--font-mono)"
                      fill=${lane.blocker_severity === "blocking" ? "var(--danger)" : "var(--warning)"}
                      >blocked</text>`}

              ${/* The lane itself: solid as far as it has got, dashed from there
                    to the horizon. The dashed part is the part nobody has
                    reported yet, and drawing it solid would claim progress. */ ""}
              <line x1=${LANE_LABEL_W} x2=${last ? x(last) : LANE_LABEL_W} y1=${y} y2=${y}
                    stroke="var(--primary)" stroke-width="2" stroke-linecap="round" opacity="0.5" />
              ${last && html`
                <line x1=${x(last)} x2=${CHART_W - CHART_PAD_R} y1=${y} y2=${y}
                      stroke="var(--border)" stroke-width="2" stroke-dasharray="2 4"
                      stroke-linecap="round" />`}

              ${mine.map((r, j) => {
                const cx = x(asTime(r.date));
                const tone = r.implied ? "var(--muted-foreground)"
                  : r.unconfirmed ? "var(--warning)" : "var(--primary)";
                const detail = [
                  `${trackLabel(lane.track)} — ${r.milestone.replace(/_/g, " ")}`,
                  r.date,
                  r.implied ? "implied, not read anywhere" : null,
                  r.unconfirmed ? "no quote stood up for this" : null,
                  r.restatements ? `${r.restatements} more mention(s)` : null,
                  r.description,
                ].filter(Boolean).join("\n");
                return html`
                  <g key=${j}>
                    <title>${detail}</title>
                    ${/* A 2-unit ring in the surface colour, so two milestones a
                          fortnight apart read as two marks rather than a blob. */ ""}
                    <circle cx=${cx} cy=${y} r="6.5" fill="var(--background)" />
                    <circle cx=${cx} cy=${y} r="4.5" fill=${r.implied ? "var(--background)" : tone}
                            stroke=${tone} stroke-width="1.6" />
                  </g>`;
              })}
            </g>`;
        })}
      </svg>
    </div>`;
}

function Timeline({ p, data }) {
  const [all, setAll] = useState(false);
  const rows = p.standing?.timeline || [];
  const tracks = Object.fromEntries((p.standing?.tracks || []).map((t) => [t.track, t]));
  const [events, moreEvents] = useCapped(p.events || [], 20);

  if (!rows.length && !p.events.length) {
    return html`
      <${Card}>
        <${CardHeader}><${CardTitle}>Milestones<//><//>
        <div style=${{ padding: "4px 20px 20px" }}>
          <${EmptyState} variant="dashed" size="sm" title="No milestones recorded"
            description="Nothing read so far states one. Silence is not evidence — a milestone appears when a source reports it." />
        </div>
      <//>`;
  }

  let lastTrack = null;
  return html`
    <div style=${{ display: "grid", gap: 14 }}>
      <${Card}>
        <${CardHeader}>
          <${CardTitle}>${rows.length} milestone${rows.length === 1 ? "" : "s"} reached<//>
          <${CardDescription}>Five tracks on one axis, because they run in parallel rather than in
            a line — a campus can own its land and still wait four years for power. The gap between
            two marks is the time between them. A hollow mark was deduced from a later milestone
            rather than read anywhere; an amber one had no quote stand up.<//>
        <//>
        <div style=${{ padding: "4px 20px 18px" }}>
          <${TimelineChart} p=${p} data=${data} />
        </div>
      <//>

      <${Card}>
        <${CardHeader}>
          <${CardTitle}>Every milestone, with what it rests on<//>
          <${CardDescription}>The earliest cited date for each, grouped by track. A milestone
            restated across several articles is one milestone; ${p.events.length} events were
            recorded in total.<//>
        <//>
        <div style=${{ display: "grid", gap: 0 }}>
          ${rows.map((r, i) => {
            const head = r.track !== lastTrack;
            lastTrack = r.track;
            const t = tracks[r.track];
            return html`
              <${Frag} key=${i}>
                ${head && html`
                  <div style=${{ padding: "12px 20px 4px", borderTop: i ? "1px solid var(--border)" : "none",
                                 display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap" }}>
                    <strong style=${{ fontSize: 12, letterSpacing: ".04em", textTransform: "uppercase",
                                      color: "var(--muted-foreground)" }}>${r.track.replace("_", " ")}</strong>
                    ${t?.blocking_risks?.length ? html`
                      <span style=${chip(SEV_TONE[t.blocker_severity] || "--muted-foreground")}
                            title=${t.blocking_risks.map((b) => `#${b.id} ${b.category}: ${b.summary}`).join("\n")}>
                        blocked — ${t.blocking_risks[0].category}
                        ${t.blocking_risks.length > 1 ? ` +${t.blocking_risks.length - 1}` : ""}
                      </span>` : null}
                  </div>`}
                <div class="dc-milestone-row" style=${{ padding: "8px 20px 8px 32px" }}>
                  <span class="dc-num" style=${{ fontSize: 12, color: "var(--muted-foreground)",
                        opacity: r.implied ? 0.5 : 1 }}>${r.date || "—"}</span>
                  <div style=${{ minWidth: 0 }}>
                    <span style=${{ fontSize: 14, lineHeight: "20px", opacity: r.implied ? 0.6 : 1 }}>
                      ${r.milestone.replace(/_/g, " ")}
                    </span>
                    ${r.implied && html`
                      <span style=${{ ...chip("--muted-foreground"), marginLeft: 8 }}
                            title="deduced from a later milestone, not read anywhere">implied</span>`}
                    ${r.unconfirmed && html`
                      <span style=${{ ...chip("--warning"), marginLeft: 8 }}>not cited</span>`}
                    ${r.restatements > 0 && html`
                      <span style=${{ marginLeft: 8, fontSize: 11, color: "var(--muted-foreground)" }}>
                        +${r.restatements} more mention${r.restatements === 1 ? "" : "s"}</span>`}
                    ${r.conflicting_dates?.length === 2 && html`
                      <p style=${{ margin: "3px 0 0", fontSize: 12, color: "var(--warning)" }}>
                        sources date this between ${r.conflicting_dates[0]} and ${r.conflicting_dates[1]} —
                        shown as the earliest, neither chosen</p>`}
                    ${r.description && html`
                      <p style=${{ margin: "2px 0 0", fontSize: 13, lineHeight: "19px" }}>${r.description}</p>`}
                  </div>
                  <div style=${{ minWidth: 0 }}>
                    ${r.quote && html`
                      <p style=${{ margin: 0, fontSize: 12, lineHeight: "17px", maxWidth: "84ch",
                                   color: "var(--muted-foreground)", borderLeft: "2px solid var(--primary)",
                                   paddingLeft: 9 }}>“${r.quote}”</p>`}
                  </div>
                </div>
              <//>`;
          })}
        </div>
        <div style=${{ padding: "10px 20px 16px", borderTop: "1px solid var(--border)" }}>
          <button type="button" onClick=${() => setAll(!all)}
            style=${{ background: "none", border: "none", padding: 0, cursor: "pointer", font: "inherit",
                      fontSize: 12, color: "var(--muted-foreground)", textDecoration: "underline",
                      textUnderlineOffset: 3 }}>
            ${all ? "hide" : `show every recorded event (${p.events.length})`}
          </button>
          ${all && html`
            <div style=${{ display: "grid", gap: 0, marginTop: 8 }}>
              ${events.map((e, i) => html`
                <div key=${i} style=${{ display: "grid", gridTemplateColumns: "96px 168px minmax(0,1fr)",
                     gap: 14, alignItems: "baseline", padding: "6px 0", borderTop: "1px solid var(--border)" }}>
                  <span class="dc-num" style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>${e.event_date}</span>
                  <span style=${chip(e.event_type === "delayed" ? "--danger"
                    : e.event_type === "expanded" ? "--chart-5" : "--muted-foreground")}>${e.event_type}</span>
                  <span style=${{ fontSize: 13, lineHeight: "19px" }}
                        title=${e.quote ? `“${e.quote}”` : undefined}>
                    ${e.description}
                    ${e.unconfirmed && html`
                      <span style=${{ ...chip("--warning"), marginLeft: 8 }}
                            title=${e.unconfirmed === "forecast"
                              ? "The article only expected this, so no track counts it as reached."
                              : e.unconfirmed === "listing_date"
                                ? "The only date the source gives is when a directory listed the site, not when the project was announced."
                                : undefined}>
                        ${e.unconfirmed === "forecast" ? "expected, not reported done"
                          : e.unconfirmed === "listing_date" ? "listing date, not announced"
                          : "not cited"}</span>`}
                  </span>
                </div>`)}
              ${moreEvents}
            </div>`}
        </div>
      <//>
    </div>`;
}

/* Every claim any citation made for one field, beside the value that won.
 *
 * The question a reader actually asks when a figure looks wrong is not "what is
 * the evidence for this" — `prov` answers that above — but "what else did anybody
 * say, and why did this one win?". Hyperion stored $10B for a campus whose current
 * figure is $50B+, and both are in the database; the page simply showed one.
 *
 * Collapsed by default. It is the answer to a question most rows never raise, and
 * a table under all twelve fields would bury the values it is meant to qualify.
 *
 * Everything here is decided server-side in `export._claims_json`: the ORDER is the
 * merge engine's own, the WINNER is resolved through `resolve_field`, and
 * `decided_by` is only set when a real rival exists. The browser sorts nothing and
 * decides nothing — three claims at different scopes are not a disagreement, and
 * saying "credibility won" there would be a plausible sentence and the wrong one. */
function ClaimTable({ claims, field, initiallyOpen = false }) {
  const [open, setOpen] = useState(initiallyOpen);
  /* Fetched per drawer rather than shipped with the list — it was 48% of a 19 MB
     payload for a table that renders one project at a time. Absent means still in
     flight, and rendering nothing is right: the row above already carries the
     value and its tier. */
  const env = (claims || {})[field];
  if (!env || env.claims.length < 2) return null;

  const rivals = env.claims.length - 1;
  return html`
    <div style=${{ marginTop: 2 }}>
      <button type="button" onClick=${() => setOpen(!open)}
        style=${{ background: "none", border: "none", padding: 0, cursor: "pointer",
                  font: "inherit", fontSize: 12, color: "var(--muted-foreground)",
                  textDecoration: "underline", textUnderlineOffset: 3 }}>
        ${open ? "hide" : `${rivals} other claim${rivals === 1 ? "" : "s"}`}
      </button>
      ${env.stored_unsupported && html`
        <span style=${{ ...chip("--danger"), marginLeft: 8 }}>no claim supports the stored value</span>`}
      ${!env.stored_unsupported && env.stored_differs && html`
        <span style=${{ ...chip("--warning"), marginLeft: 8 }}>
          the quoted claims say ${fmt(field, env.claims_say)}</span>`}
      ${open && html`
        <div style=${{ marginTop: 8, display: "grid", gap: 6 }}>
          ${env.why
            ? html`<p style=${{ margin: 0, fontSize: 12, color: "var(--muted-foreground)" }}>
                <strong>why this one:</strong> ${env.why}</p>`
            : env.set_aside
            ? html`<p style=${{ margin: 0, fontSize: 12, color: "var(--muted-foreground)" }}>
                ${env.set_aside}</p>`
            : html`<p style=${{ margin: 0, fontSize: 12, color: "var(--muted-foreground)" }}>
                ${env.claims.length} claims, none in conflict — different scopes rather than a
                disagreement.</p>`}
          ${env.claims.map((c, i) => html`
            <div key=${i} style=${{ display: "grid", gridTemplateColumns: "minmax(0,1fr) auto",
                 gap: 10, alignItems: "baseline", paddingLeft: 9,
                 borderLeft: `2px solid var(${c.is_winner ? "--primary" : "--border"})` }}>
              <div style=${{ minWidth: 0 }}>
                <span style=${{ fontFamily: "var(--font-mono)", fontSize: 13,
                                fontWeight: c.is_winner ? 600 : 400 }}>${fmt(field, c.value)}</span>
                ${c.is_winner && html`<span style=${{ ...chip("--primary"), marginLeft: 8 }}>kept</span>`}
                ${!c.confirmed && html`
                  <span style=${{ ...chip("--warning"), marginLeft: 8 }}>
                    待确认${c.unconfirmed_reason ? ` · ${c.unconfirmed_reason}` : ""}</span>`}
                ${c.quote && html`
                  <p style=${{ margin: "3px 0 0", fontSize: 12, lineHeight: "17px",
                               color: "var(--muted-foreground)", maxWidth: "72ch" }}>“${c.quote}”</p>`}
              </div>
              <a href=${c.source_url} target="_blank" rel="noopener noreferrer"
                 style=${{ fontSize: 11, color: "var(--muted-foreground)", whiteSpace: "nowrap" }}
                 title=${c.source_url}>
                ${c.source_type}${c.tertiary ? " · directory" : ""}${c.part ? " · one building" : ""}${c.waiting ? " · waiting for a second report" : ""}${c.by_article ? (c.is_winner ? " · dated by its article" : " · its article's date, which only fills a gap") : ""} · w${c.weight}
              </a>
            </div>`)}
        </div>`}
    </div>`;
}

/* Why this obstacle and not the other twenty-six.
 *
 * `blocker` is one sentence chosen out of every open obstacle a project carries,
 * and until now the page showed the winner and never said the others had been
 * considered — so a reader could not tell whether it was the worst, the newest, or
 * simply the first row the database returned.
 *
 * The sentence comes from `upsert.blocker_rationale`, which shares `choose_blocker`
 * with the write path. The page does not re-derive it: an explanation free to name
 * a different risk than the column holds is worse than no explanation.
 *
 * When the choice was arbitrary — several obstacles ranking equally, settled on
 * the lowest row id — it says so. That is the case a reader most needs to know
 * about, and it is the one a confident-sounding sentence would hide. */
function BlockerWhy({ why, onTab }) {
  if (!why) return null;
  return html`
    <div style=${{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap",
                   fontSize: 12, lineHeight: "18px",
                   color: why.arbitrary ? "var(--warning)" : "var(--muted-foreground)" }}>
      <span>Chosen because it is ${why.why}.</span>
      ${why.considered > 1 && html`
        <button type="button" class="dc-linkish" onClick=${() => onTab && onTab("risks")}
          >see all ${why.considered}</button>`}
    </div>`;
}

/*: What KIND of megawatt a stored capacity is, for the two places that show one.
 *
 * The page used to label both capacity cards "IT capacity", which is what the
 * column is *defined* as and not necessarily what the article measured. Three
 * quantities arrive in it — the computing load, the whole site's draw, and a
 * nearby generator's rating — 30% or more apart. Asserting the first when the
 * source said the second is the page telling the reader something no citation
 * supports, which is the one thing this console is built not to do.
 *
 * `null` basis means no citation recorded one. That is not "IT load"; it is
 * "unknown", and it has to read that way. */
const BASIS = {
  it_load: { label: "IT capacity", hint: "the computing load alone; the whole site draws more" },
  facility: { label: "Facility power", hint: "the whole site's draw — what this column is for" },
  nameplate: { label: "Generator rating", hint: "a power plant's output, not a data-center load" },
  unspecified: { label: "Capacity", hint: "the article did not say which kind of megawatt" },
};

function basisOf(basis) {
  return BASIS[basis] || { label: "Capacity", hint: "no source records which kind of megawatt" };
}

/* ---- The summary an investor reads first ---------------------------------
 *
 * Client review, 2026-10-21: the page had grown to eight modules in the order they
 * were built, and the reviewer asked which of it matters for investment and how to
 * show that. The answer at the top: how big, how much runs, how much is still to
 * come and when, how likely it is to slip, what it costs, who is buying, and what
 * would show it moving — in one place, each figure a hover away from the sentence
 * behind it.
 *
 * Nothing here is decided in the browser. Each figure is a value the sections
 * below carry with their evidence, or arithmetic on two of them that says so; the
 * delay risk and the buyers are the server's readings, the same ones the company
 * page and Capex make (`dataset.project_payload`). */

//: A delay-risk level in a reader's words. The colours are the company page's
//: (`RISK_TONE`), so a campus reads the same on both.
const RISK_WORD = { high: "High", elevated: "Elevated", low: "Low" };

//: A stored date at the precision its source gave it: "2026" for a year, a
//: quarter or a half, "Jan 2026" otherwise. The table cuts dates the same way.
function whenText(p, key) {
  const v = p[key];
  if (!v) return null;
  const precision = axesOf(p, key)?.date_precision;
  return precision === "year" || precision === "quarter" || precision === "half"
    ? String(v).slice(0, 4) : fmtMonth(v);
}

//: "14 Oct 2026", for a timestamp a reader wants as a day.
function fmtDay(iso) {
  if (!iso) return null;
  const [y, m, d] = String(iso).slice(0, 10).split("-");
  return MONTHS[Number(m) - 1] ? `${Number(d)} ${MONTHS[Number(m) - 1]} ${y}` : String(iso).slice(0, 10);
}

//: Why a campus has no delay risk, said for its phase rather than as one
//: sentence that would call a cancelled campus "on schedule".
function noRiskText(p) {
  if (p.phase === "operational") {
    if (p.still_to_come?.unknown) return "Running; no source says how much, so what is left is unknown.";
    return p.still_to_come?.mw > 0
      ? "Running, and nothing recorded says the rest is slipping."
      : "Operating — no date left to miss.";
  }
  if (p.phase === "paused" || p.phase === "cancelled" || p.phase === "denied") return `The campus is ${p.phase}; a delay reading does not apply.`;
  return "No slipped date, no date passed and no open obstacle a source says moved the schedule.";
}

function KeyFigure({ label, zh, value, hint, tone, title, children }) {
  return html`
    <div class="dc-kf" title=${title}>
      <span class="dc-kf-label">${label}${zh && html`<span class="dc-kf-zh">${zh}</span>`}</span>
      <span class="dc-kf-value" style=${tone ? { color: `var(${tone})` } : undefined}>${value}</span>
      ${hint && html`<span class="dc-kf-hint">${hint}</span>`}
      ${children}
    </div>`;
}

function ProjectSummary({ p, onQuote, onOpenCompany, onJump, populated, open }) {
  const planned = p.mw_planned;
  const built = p.mw_built;
  const late = p.suspected_delay;
  const risk = p.delay_risk || { level: "low", reasons: [] };
  const due = late ? late.stated : p.expected_online_stated || whenText(p, "expected_online");
  // Planned less running, and when the rest is due — the server's reading, the one
  // the company page's supply table makes (`supply.still_to_come`).
  const rest = p.still_to_come;
  const restWhen = rest?.unknown ? "running; how much is not cited"
    : !rest || rest.mw === 0 ? (rest ? "all of it running" : "no planned figure")
    : rest.overdue ? `its date (${rest.when}) has passed`
    : rest.from === "tranche" ? `next tranche due ${rest.when}`
    : rest.when ? `expected ${rest.when}` : "no date stated";
  const perMw = p.investment_usd && planned ? p.investment_usd / planned : null;
  // The kind of megawatt, when the source said (`BASIS`); "Capacity" says nothing.
  const basis = (key) => {
    const b = p[`${key}_basis`];
    return b && b !== "unspecified" ? ` · ${basisOf(b).label}` : "";
  };
  // A figure that answers a hover with the sentence behind it, as in the table.
  const figure = (key, text) => html`<${Value} project=${p} field=${key} onQuote=${onQuote} text=${text} />`;
  const mw = (key) => figure(key, p[key] == null ? "—" : `${withBound(fmt(key, p[key]), axesOf(p, key)?.bound)} MW`);

  const blocking = open.filter((r) => r.severity === "blocking").length;
  const utilityParties = (p.parties || []).filter((x) => x.role === "utility");
  const utilities = [...new Set(utilityParties.filter((x) => !x.unconfirmed).map((x) => x.name))];
  const newest = (p.sources || [])
    .map((s) => s.published_at || s.fetched_at).filter(Boolean).sort().pop();
  const company = (name, slug) => (slug && onOpenCompany
    ? html`<button type="button" class="dc-linkish" onClick=${() => onOpenCompany(slug)}>${name}</button>`
    : html`<span>${name}</span>`);
  const buyers = p.buyers || [];

  return html`
    <div class="dc-summary">
      <div class="dc-kfs">
        <${KeyFigure} label="Planned" zh="规划容量" value=${mw("mw_planned")}
          hint=${planned == null ? "no source cited one" : TIER[tierOf(p, "mw_planned")][0] + basis("mw_planned")} />
        <${KeyFigure} label="Running" zh="运行容量" value=${mw("mw_built")}
          hint=${built != null && planned
            ? `${Math.round((built / planned) * 100)}% of planned${basis("mw_built")}`
            : built != null ? TIER[tierOf(p, "mw_built")][0] + basis("mw_built")
            : p.phase === "operational" ? "operating; no running figure cited" : "nothing reported running"} />
        <${KeyFigure} label="Still to come" zh="待交付"
          title="Planned minus running: arithmetic on the two figures beside it, not a cited value."
          value=${rest && rest.mw != null ? `${fmt("mw_planned", rest.mw)} MW` : "—"}
          tone=${rest?.overdue ? "--warning" : null}
          hint=${restWhen} />
        <${KeyFigure} label="Expected online" zh="预计上线"
          value=${figure("expected_online", due || "—")}
          tone=${late ? "--warning" : null}
          hint=${late ? `passed ${daysText(late.days_late)} ago — no news of going live`
            : p.phase === "operational" ? "in service"
            : p.first_announced ? `announced ${whenText(p, "first_announced")}` : null} />
        <${KeyFigure} label="Delay risk" zh="延期风险"
          value=${RISK_WORD[risk.level] || risk.level}
          tone=${risk.level === "low" ? null : RISK_TONE[risk.level]}
          hint=${risk.reasons[0] || noRiskText(p)}>
          ${risk.reasons.length > 1 && html`
            <button type="button" class="dc-linkish dc-kf-more" onClick=${() => onJump("risk")}>
              +${risk.reasons.length - 1} more reason${risk.reasons.length === 2 ? "" : "s"}</button>`}
        <//>
        <${KeyFigure} label="Investment" zh="投资" value=${figure("investment_usd")}
          hint=${perMw ? `$${(perMw / 1e6).toFixed(1)}M per planned MW, derived`
            : p.investment_usd == null ? "no figure confirmed for this site"
            : TIER[tierOf(p, "investment_usd")][0]} />
      </div>

      <dl class="dc-facts dc-facts--summary">
        <div class="dc-fact">
          <dt>${buyers.length > 1 ? "Buyers" : "Buyer"}<span class="dc-fact-zh">买方</span></dt>
          <dd>
            ${buyers.length
              ? html`<span>${buyers.map((b, i) => html`${i ? ", " : ""}${company(b.name, b.slug)}`)}</span>`
              : p.customer_former
              ? html`<span class="dc-quiet">none now</span>
                  <span class="dc-fact-note" title=${p.customer_former.reason || ""}>
                    formerly ${formerText(p.customer_former)}${p.customer_former.reason ? ` — ${p.customer_former.reason}` : ""}</span>`
              : p.customer
              ? figure("customer", customerName(p))
              : html`<span class="dc-quiet">none named</span>`}
            ${buyers.length > 1 && html`
              <span class="dc-fact-note">several named, so Capex credits none of them</span>`}
          </dd>
        </div>
        <div class="dc-fact">
          <dt>Operator<span class="dc-fact-zh">运营商</span></dt>
          <dd>${company(companyName(p), p.company_slug)}</dd>
        </div>
        <div class="dc-fact">
          <dt>Power<span class="dc-fact-zh">电力</span></dt>
          <dd>${utilities.length || p.iso
            ? [utilities.join(", "), p.iso].filter(Boolean).join(" · ")
            : html`<span class="dc-quiet">${utilityParties.length
              ? "none confirmed — see Who is involved" : "no utility named"}</span>`}</dd>
        </div>
        <div class="dc-fact">
          <dt>Watch for<span class="dc-fact-zh">关注</span></dt>
          <dd>${p.standing?.watch_for || html`<span class="dc-quiet">nothing outstanding</span>`}</dd>
        </div>
        <div class="dc-fact dc-fact--wide">
          <dt>Biggest obstacle<span class="dc-fact-zh">最大障碍</span></dt>
          <dd>
            ${p.blocker ? figure("blocker", p.blocker) : html`<span class="dc-quiet">none recorded</span>`}
            ${open.length > 0 && html`
              <button type="button" class="dc-linkish dc-fact-note" onClick=${() => onJump("risk")}>
                ${open.length} open${blocking ? `, ${blocking} blocking` : ""}</button>`}
          </dd>
        </div>
        <div class="dc-fact dc-fact--wide">
          <dt>Evidence<span class="dc-fact-zh">证据</span></dt>
          <dd class="dc-num dc-fact-meta">
            confidence ${p.confidence} of 3 · ${(p.sources || []).length} source${(p.sources || []).length === 1 ? "" : "s"}${newest ? `, newest ${fmtDay(newest)}` : ""} · ${populated} of 12 fields
          </dd>
        </div>
      </dl>
    </div>`;
}

/* The delay risk, with every reason it rests on — the summary shows the first.
 * The reasons are sentences the server wrote from evidence on this page: the
 * passed date, the recorded slips, the obstacles a quote says moved the schedule. */
function DelayRiskCard({ p, risk }) {
  const tone = RISK_TONE[risk.level] || "--muted-foreground";
  return html`
    <div class="dc-riskcard">
      <div class="dc-riskcard-head">
        <span style=${chip(tone)}>${RISK_WORD[risk.level] || risk.level} delay risk</span>
        <span class="dc-riskcard-note">read from the evidence on this page, the same reading the
          company page gives this campus</span>
      </div>
      ${risk.reasons.length
        ? html`<ul class="dc-riskcard-list">${risk.reasons.map((r) => html`<li key=${r}>${r}</li>`)}</ul>`
        : html`<p class="dc-riskcard-none">${noRiskText(p)}</p>`}
    </div>`;
}

/* The twelve tracked fields, dense (client review, 2026-10-21).
 *
 * They were a three-column table — name, value, the sentence — one field to a row,
 * so twelve narrow values took a screen and a half, and the reviewer found the
 * page loose and hard to read. Now two columns of one-line facts: the name in
 * English and Chinese, the value, its tier. The sentence is a hover or a tap on the
 * value, as in the table; opening a field — its name is a button — shows the
 * sentence, the source, and every rival claim with why this one was kept, below the
 * grid. That is also the keyboard's way to the evidence, now that the quotes are no
 * longer printed. */
function TrackedFields({ p, onQuote, claims, onJump }) {
  const [picked, setPicked] = useState(null);
  useEffect(() => { setPicked(null); }, [p.id]);
  return html`
    <${Card}>
      <dl class="dc-facts dc-facts--fields">
        ${TRACKED.map((key) => {
          const tier = tierOf(p, key);
          const env = (claims || {})[key];
          const rivals = env ? env.claims.length - 1 : 0;
          const unit = (COLUMN[key] || {}).unit;
          return html`
            <div key=${key} class=${`dc-fact${key === "blocker" ? " dc-fact--wide" : ""}${picked === key ? " is-picked" : ""}`}>
              <dt>
                <button type="button" class="dc-fact-open" aria-expanded=${picked === key}
                        title=${(COLUMN[key] || {}).why || key}
                        onClick=${() => setPicked(picked === key ? null : key)}>
                  ${columnLabel(key)}${unit && html`<span class="dc-fact-unit"> · ${unit}</span>`}</button>
                <span class="dc-fact-zh">${(COLUMN[key] || {}).zh || ""}</span>
              </dt>
              <dd>
                <${Value} project=${p} field=${key} onQuote=${onQuote}
                  text=${key === "company" ? companyName(p) : key === "customer" ? customerName(p) : undefined}
                  extra=${RIGHT.has(key) ? { fontFamily: "var(--font-mono)", fontVariantNumeric: "tabular-nums" } : undefined} />
                <span class="dc-fact-tier" style=${chip(tier === "reported" ? "--foreground" : tier === "unconfirmed" ? "--warning"
                  : tier === "inferred" ? "--chart-5" : "--muted-foreground")}>${TIER[tier][0]}</span>
                ${whyUnconfirmed(p, key) && html`<span class="dc-fact-tier" style=${chip("--danger")}>not this site's figure</span>`}
                ${key === "customer" && p.customer_shared && html`
                  <span class="dc-fact-tier" style=${chip("--muted-foreground")}
                        title="The stored field holds the first one a source gave; the summary and Capex read all of them.">several named · Capex credits none</span>`}
                ${(env?.stored_unsupported || env?.stored_differs) && html`
                  <span class="dc-fact-tier" style=${chip(env.stored_unsupported ? "--danger" : "--warning")}>disputed</span>`}
                ${rivals > 0 && html`
                  <button type="button" class="dc-linkish dc-fact-claims" onClick=${() => setPicked(picked === key ? null : key)}>
                    ${rivals + 1} claims</button>`}
              </dd>
            </div>`;
        })}
      </dl>
      ${picked && html`
        <${FieldEvidence} p=${p} field=${picked} claims=${claims} onJump=${onJump}
          onClose=${() => setPicked(null)} />`}
    <//>`;
}

/* One field's evidence, opened from the grid: the sentence, where it is from, why a
 * 待确认 figure is one, and every claim any citation made with the one kept. */
function FieldEvidence({ p, field, claims, onJump, onClose }) {
  const q = quoteOf(p, field);
  const why = whyUnconfirmed(p, field);
  const excerpt = q.exact === false && !!provOf(p, field)?.quote;
  let host = null;
  try { host = q.url ? new URL(q.url).hostname.replace(/^www\./, "") : null; } catch { host = null; }
  return html`
    <div class="dc-evidence" role="region" aria-label=${`Evidence for ${columnLabel(field)}`}>
      <div class="dc-evidence-head">
        <strong>${columnLabel(field)}</strong>
        <span class="dc-fact-zh">${(COLUMN[field] || {}).zh || ""}</span>
        ${/* The stored name, for whoever is reading the export or the API beside
              the page — out of the grid, where it was what the client saw first. */ ""}
        <code class="dc-evidence-key">${field}</code>
        <span style=${{ flex: 1 }} />
        <button type="button" class="dc-linkish" onClick=${onClose}>close</button>
      </div>
      ${why && html`<p class="dc-evidence-why">${why.note}</p>`}
      <p class=${`dc-evidence-quote${q.exact ? " is-exact" : ""}`}>${q.exact ? `“${q.text}”` : q.text}</p>
      ${(host || excerpt) && html`
        <p class="dc-evidence-src">
          ${host && html`<a href=${q.url} target="_blank" rel="noopener noreferrer">${host}</a>`}
          ${excerpt && html`<span>${host ? " · " : ""}from the source excerpt, not this field's own sentence</span>`}
        </p>`}
      ${field === "blocker" && html`<${BlockerWhy} why=${p.blocker_rationale} onTab=${() => onJump("risk")} />`}
      <${ClaimTable} claims=${claims} field=${field} initiallyOpen=${true} />
    </div>`;
}

/* The five tracks a campus moves along: where each stands, what blocks it, and the
 * next milestone to watch for. */
function TracksCard({ p, data }) {
  // The five tracks are named by the dataset, not here, so the card and the
  // strip in the table cannot disagree about what a track is called.
  const label = (key) => (data.tracks.find((t) => t.key === key) || {}).label || key;
  return html`
    <${Card}>
      <div style=${{ display: "grid", gap: 0 }}>
        ${p.standing.tracks.map((t, n) => {
          const onlyImplied = t.reached.length > 0 && t.reached.every((m) => t.implied.includes(m));
          /* `complete` means the ladder is exhausted, NOT that the work is
             finished — so it is said as the milestone reached rather than as
             a verdict. "construction: complete" beside a campus under
             construction is the sentence that made this worth changing. */
          const status = t.complete ? `reached ${t.status.replace(/_/g, " ")}`
            : t.blockers.length ? "blocked" : t.reached.length === 0 ? "not started" : "in progress";
          return html`
            <div key=${t.track} style=${{ display: "grid", gridTemplateColumns: "minmax(0,1fr) 90px",
                 gap: 12, alignItems: "center", padding: "10px 20px",
                 borderTop: n ? "1px solid var(--border)" : "none" }}>
              <div style=${{ display: "grid", gap: 3, minWidth: 0 }}>
                <span style=${{ fontSize: 14, fontWeight: 600 }}>${label(t.track)}</span>
                <span style=${{ fontFamily: "var(--font-mono)", fontSize: 12,
                  color: t.blockers.length ? "var(--danger)" : t.complete ? "var(--success)" : "var(--muted-foreground)" }}>
                  ${status}${onlyImplied ? " (implied)" : ""} — ${t.next_milestone ? "watch for " + t.next_milestone
                    : t.blockers.length ? "nothing further on this ladder" : "nothing outstanding"}
                </span>
                ${/* WHICH obstacle. `blockers` holds bare category names, so
                      every surface could say a track was obstructed and none
                      could say by what — leaving a reader to guess which of
                      twenty-eight recorded risks was meant. */
                  (t.blocking_risks || []).length > 0 && html`
                  <span style=${{ fontSize: 12, lineHeight: "17px", color: "var(--danger)" }}>
                    blocked by #${t.blocking_risks[0].id} (${t.blocking_risks[0].category}):
                    ${" "}${t.blocking_risks[0].summary}
                    ${t.blocking_risks.length > 1
                      ? html`<span style=${{ color: "var(--muted-foreground)" }}>
                          ${" "}+${t.blocking_risks.length - 1} more</span>`
                      : null}
                  </span>`}
              </div>
              <div style=${{ display: "flex", gap: 3, justifyContent: "flex-end" }}>
                ${((data.tracks.find((x) => x.key === t.track) || {}).milestones || []).map((m, i) => html`
                  <span key=${m} style=${{ "--i": i }} class=${`dc-seg-cell ${
                    t.reached.includes(m) ? (t.implied.includes(m) ? "dc-seg-cell--implied" : "dc-seg-cell--reached")
                    : t.blockers.length ? "dc-seg-cell--blocked" : "dc-seg-cell--todo"}`} />`)}
              </div>
            </div>`;
        })}
      </div>
    <//>`;
}

//: Block status to a colour token. `serving` and `energized` are the two that mean
//: megawatts are actually delivering, so they share the success colour.
//: One entry per block status: how to colour it, how to say it, and how far along it
//: is. `rank` orders the table so a reader meets a campus the way it was built —
//: running capacity first, plans last — instead of in whatever order the keys sorted.
//: The words are spelled out because `under_construction` is a database value, not
//: something to put in front of an analyst.
const BLOCK_STATE = {
  serving: { tone: "--success", label: "Serving", rank: 7 },
  energized: { tone: "--chart-2", label: "Energised", rank: 6 },
  shell_complete: { tone: "--chart-1", label: "Shell complete", rank: 5 },
  under_construction: { tone: "--warning", label: "Under construction", rank: 4 },
  permitting: { tone: "--chart-5", label: "Permitting", rank: 3 },
  planned: { tone: "--muted-foreground", label: "Planned", rank: 2 },
  paused: { tone: "--danger", label: "Paused", rank: 1 },
  cancelled: { tone: "--danger", label: "Cancelled", rank: 0 },
};

const blockState = (status) =>
  BLOCK_STATE[status] || { tone: "--muted-foreground", label: status, rank: 2 };

//: Megawatts, rounded the way capacity is actually published. A tranche is never
//: quoted to a decimal place, and "36" reads faster than "36.0".
const fmtMw = (v) => (v == null ? "—" : Math.round(v).toLocaleString());

//: A month is as precise as an `expected_online` ever honestly is — most are
//: normalised from "the second half of 2026" — so a day component invites a
//: precision the source never offered.
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function fmtMonth(iso) {
  if (!iso) return null;
  const [y, m] = String(iso).split("-");
  return MONTHS[Number(m) - 1] ? `${MONTHS[Number(m) - 1]} ${y}` : iso;
}

/* ---- Capacity by tranche ----------------------------------------------------
 *
 * Rewritten with the rest of the page (client review, 2026-10-21). The headline
 * and the state bar at the summary's size; one line per section, like the
 * obstacles — its state, name, what it delivers of what it holds, its customer and
 * its date — with what a reader checks only now and then (other names, a figure two
 * sources disagree on, one nobody quoted) opened from the line; and the arithmetic
 * and the utility's plant folded underneath. It was a 30px headline over a table of
 * three-line rows, which on Abilene ran to five screens.
 *
 * The figures are unchanged. Every one comes from the server's accounting
 * (`blocks.account`, `webui/dataset.py`), and the browser decides nothing about
 * which tranche counts: a second sum here is how this panel once read 132 MW at the
 * top and 36,126 at the bottom. */

const RESIDUAL_LABEL = {
  unconfirmed: "Stated, unconfirmed",
  unplaceable: "Not tied to a facility",
  unitemised: "Not yet itemised",
};
const RESIDUAL_TONE = {
  unconfirmed: "--warning",
  unplaceable: "--chart-5",
  unitemised: "--border",
};
const RECON_LABEL = {
  unitemised: "Not yet itemised",
  unconfirmed: "Stated, unconfirmed",
  unplaceable: "Not tied to a facility",
  out_of_scale: "Out of scale, excluded",
  generation: "Power serving the campus",
  overlap: "Counted twice over",
  same_as: "Another name for a tranche above",
  superseded: "Superseded",
  elsewhere: "Another campus",
};

/* Who placed a tranche in the campus (`blocks.structure`, `block_nesting`). A rule
 * says which rule; a model and a person are named as such, so a reader can tell a
 * judgement from arithmetic. */
const RULED_BY = {
  "auto:names": "automatic — the same name in other words",
  "auto:parent": "automatic — its source names the tranche it is part of",
  "auto:campus": "automatic — it fits inside the campus-wide tranche",
  model: "the nightly review",
};
const rulerOf = (by) => RULED_BY[by] || (by ? `ruled by ${by}` : "");
const SET_ASIDE_WORD = {
  same_as: "Same as",
  superseded: "Superseded",
  elsewhere: "Another campus",
};

/* The sections as the tree they form: each followed by the ones it holds, indented.
 * A section whose parent is not among the rows (set aside, or generation) is a root.
 * Server order is kept among siblings — it is identity order. */
function treeOrder(rows) {
  const keys = new Set(rows.map((r) => r.key));
  const kids = {};
  for (const r of rows) if (r.within && keys.has(r.within)) (kids[r.within] = kids[r.within] || []).push(r);
  const out = [];
  const seen = new Set();
  const visit = (r, depth) => {
    if (seen.has(r.key)) return;
    seen.add(r.key);
    out.push({ ...r, depth });
    for (const k of kids[r.key] || []) visit(k, depth + 1);
  };
  for (const r of rows) if (!(r.within && keys.has(r.within))) visit(r, 0);
  for (const r of rows) visit(r, 0);
  return out;
}

//: One line of the arithmetic. A column of megawatts a reader can add up, because
//: the complaint that started this panel was that the numbers did not visibly add up.
function ReconRow({ label, mw, note, strong, tone }) {
  const colour = tone ? { color: `var(${tone})` } : undefined;
  return html`
    <div class=${`dc-recon-row${strong ? " is-total" : ""}`}>
      <span style=${colour}>${label}</span>
      <span class="dc-num" style=${{ ...colour, textAlign: "right" }}>${mw}</span>
      <span class="dc-quiet">${note || ""}</span>
    </div>`;
}

//: What a reader may want to check about one section, in words. Empty for most.
function sectionNotes(sec) {
  const notes = [];
  if (sec.aliases.length) notes.push({ text: `Also called ${sec.aliases.join(", ")}.` });
  if (sec.verdict === "ambiguous") {
    notes.push({ tone: "--warning", text: "Which section this is could not be settled." });
  }
  if (sec.generic && !sec.parent && sec.aliases.length === 0) {
    notes.push({ text: "Not tied to a named facility." });
  }
  if (sec.capacity_conflict.length > 1) {
    notes.push({ tone: "--danger",
      text: `Two sources confirm ${sec.capacity_conflict.map((v) => fmtMw(v)).join(" and ")} MW — two figures, not one.` });
  }
  if (sec.capacity != null && !sec.capacity_confirmed) {
    notes.push({ tone: "--warning",
      text: "待确认 — a source states this capacity, but no quote names this section, so it is not counted as cited." });
  }
  /* A date in the past on a section that is not running is news we have missed, not
   * a plan. Decided by the server with the rule `tracker logic check` reads tranches
   * with (`delays.tranche_state`): the period a date names has to be over, so "2026"
   * is not due in March 2026, and a paused or cancelled tranche is not late. */
  if (sec.overdue) {
    notes.push({ tone: "--warning", text: `Was due ${fmtMonth(sec.expected_online)}; nothing since says it runs.` });
  }
  if (sec.ruled_by && !sec.relation) {
    notes.push({ text: `${sec.within ? `Part of ${sec.withinLabel || "the tranche above"}` : "Its own part of the campus"} — ${
      rulerOf(sec.ruled_by)}${sec.ruling ? `: ${sec.ruling}` : ""}.` });
  }
  return notes;
}

/* An admin's hand on one tranche: how it relates to the rest, or the ruling taken
 * back. What `tracker tranches rule` does, posted to the console; a person's ruling
 * outranks the model's and every automatic rule (`nesting.rule`). */
const RELATION_CHOICES = [
  ["part_of", "Part of"],
  ["same_as", "Same as"],
  ["separate", "Its own part of the campus"],
  ["superseded", "Superseded"],
  ["elsewhere", "Another campus"],
];

function RuleControl({ projectId, sec, others, onRuled }) {
  const [relation, setRelation] = useState(sec.relation || (sec.within ? "part_of" : "separate"));
  const [target, setTarget] = useState(sec.within || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const needsTarget = relation === "part_of" || relation === "same_as";
  const byKey = Object.fromEntries(others.map((o) => [o.key, o]));
  const post = async (path, body) => {
    setBusy(true);
    setError(null);
    try {
      const res = await api(path, { method: "POST", body: { project_id: projectId, key: sec.tranche, ...body } });
      if (res && res.error) setError(res.error);
      else if (onRuled) await onRuled();
    } catch (err) {
      setError(String((err && err.message) || err));
    } finally {
      setBusy(false);
    }
  };
  const save = () => post("/api/admin/tranches/rule", {
    relation, target: needsTarget || (relation === "superseded" && target) ? (byKey[target] || {}).tranche || null : null,
  });
  const ruledByPerson = sec.ruled_by && !sec.ruled_by.startsWith("auto:");
  return html`
    <div class="dc-rule" onClick=${(e) => e.stopPropagation()}>
      <span class="dc-quiet">Rule:</span>
      <select value=${relation} disabled=${busy}
              onChange=${(e) => setRelation(e.target.value)} aria-label="How this tranche relates">
        ${RELATION_CHOICES.map(([value, label]) => html`<option key=${value} value=${value}>${label}</option>`)}
      </select>
      ${(needsTarget || relation === "superseded") && html`
        <select value=${target} disabled=${busy}
                onChange=${(e) => setTarget(e.target.value)} aria-label="The other tranche">
          <option value="">${needsTarget ? "choose a tranche" : "(nothing named)"}</option>
          ${others.map((o) => html`<option key=${o.key} value=${o.key}>${o.label}</option>`)}
        </select>`}
      <button type="button" class="dc-linkish" disabled=${busy || (needsTarget && !target)} onClick=${save}>Save</button>
      ${ruledByPerson && html`
        <button type="button" class="dc-linkish" disabled=${busy}
                onClick=${() => post("/api/admin/tranches/undo", {})}>Take back</button>`}
      ${error && html`<span style=${{ color: "var(--danger)" }}>${error}</span>`}
    </div>`;
}

function TrancheRow({ sec, admin, projectId, others, onRuled }) {
  const depth = Math.min(sec.depth || 0, 4);
  const state = blockState(sec.status);
  const when = sec.energized_on || sec.expected_online;
  const cap = sec.capacity;
  const live = sec.delivering || 0;
  const notes = sectionNotes(sec);
  const tone = notes.some((n) => n.tone === "--danger") ? "--danger"
    : notes.some((n) => n.tone === "--warning") ? "--warning" : null;
  const line = html`
    <span class="dc-tr-state" style=${chip(state.tone)}>${state.label}</span>
    <span class="dc-tr-name" style=${depth ? { paddingLeft: `${depth * 14}px` } : undefined}>
      ${depth > 0 && html`<span class="dc-tr-nest" aria-label="part of the row above">└ </span>`}${
        !depth && sec.parent && html`<span class="dc-tr-parent">${sec.parent} ›</span>`}${sec.label}
      ${notes.length > 0 && html`<span class="dc-tr-count" style=${tone ? { color: `var(${tone})` } : undefined}>${
        ` · ${notes.length} note${notes.length === 1 ? "" : "s"}`}</span>`}
    </span>
    <span class="dc-tr-mw dc-num">
      ${cap == null
        ? html`<span class="dc-quiet">—</span>`
        : html`<span><span class=${live > 0 ? "" : "dc-quiet"}>${fmtMw(live)}</span><span class="dc-quiet"> / ${fmtMw(cap)} MW</span></span>
            <i class="dc-tr-bar"><b style=${{ width: `${Math.min(100, (live / cap) * 100)}%`,
              background: `var(${state.tone})`, opacity: sec.capacity_confirmed ? 1 : 0.4 }} /></i>`}
    </span>
    <span class="dc-tr-cust">${sec.customer
      ? html`${sec.customer}${sec.customer_confirmed === false && html`<span class="dc-quiet"
          title="No sentence that names this tranche names its buyer"> 待确认</span>`}`
      : html`<span class="dc-quiet">—</span>`}</span>
    <span class="dc-tr-when dc-num" style=${sec.overdue ? { color: "var(--warning)" } : undefined}>
      ${when ? `${sec.energized_on ? "since " : sec.overdue ? "was due " : ""}${fmtMonth(when)}` : "—"}</span>`;
  return notes.length || admin
    ? html`<li><details class="dc-tr"><summary class="dc-tr-line">${line}</summary>
        <ul class="dc-tr-notes">${notes.map((n, i) => html`
          <li key=${i} style=${n.tone ? { color: `var(${n.tone})` } : undefined}>${n.text}</li>`)}
          ${admin && html`<li><${RuleControl} projectId=${projectId} sec=${sec}
              others=${others.filter((o) => o.key !== sec.key)} onRuled=${onRuled} /></li>`}</ul>
      </details></li>`
    : html`<li><div class="dc-tr-line">${line}</div></li>`;
}

function BlocksTab({ p, admin = false, onRuled }) {
  const blocks = p.blocks || [];
  const serving = p.serving || [];
  const acct = p.accounting;
  // Read off the reconciliation rather than summed here: the backend puts every
  // megawatt of the campus on exactly one line.
  const servingMw = ((acct && acct.residuals) || [])
    .filter((r) => r.reason === "generation")
    .reduce((sum, r) => sum + r.mw, 0);
  const uncited = blocks.filter((b) => !b.mw_counted && b.mw != null);
  const customers = [...new Set(blocks.map((b) => b.customer).filter(Boolean))];

  /* **Rows are sections, ordered by identity — not by state.** A block is a section
   * of a facility, so which section it is comes first and its state is one of its
   * attributes. The sections come from the backend: deciding that `Building 2
   * (ELN-02)` and `Building 2` are one building is a judgement, and the browser
   * draws judgements rather than making them. The first twelve, then the rest on
   * request: Abilene's sources describe thirty. */
  const all = p.sections || [];
  const labelOf = Object.fromEntries(all.map((r) => [r.key, r.label]));
  const rows = treeOrder(all.filter((r) => !r.relation)).map((r) => ({ ...r, withinLabel: labelOf[r.within] }));
  // Ruled the same as another, superseded, or another campus's: listed apart, with
  // why, and kept out of every figure (`blocks.SET_ASIDE`).
  const aside = all.filter((r) => r.relation);
  const [listed, moreRows] = useCapped(rows);

  const campusTotal = acct && acct.total != null ? acct.total : blocks.reduce((sum, b) => sum + (b.mw || 0), 0);

  // Which tranches were rejected as implausible is decided by `blocks.account`.
  const rejectedLabels = new Set(
    ((acct && acct.residuals) || []).filter((r) => r.reason === "out_of_scale").flatMap((r) => r.labels));
  const outOfScale = (b) => rejectedLabels.has(b.label);
  const rejected = blocks.filter(outOfScale);
  const plotted = blocks.filter((b) => b.mw != null && !outOfScale(b));

  // Confirmed capacity by state, then everything the campus is made of that we will
  // not commit to. Only `mw_counted` capacity counts as delivering: a figure nobody
  // confirmed cannot be the headline number for a campus.
  // By state off the server's tree (`accounting.by_state`): a building inside a
  // campus-wide tranche is counted once there, and would be twice if summed here.
  const byState = {};
  if (acct && acct.by_state) Object.assign(byState, acct.by_state);
  else for (const b of plotted.filter((x) => x.mw_counted)) byState[b.status] = (byState[b.status] || 0) + b.mw;
  const confirmed = Object.entries(byState).sort((a, b) => blockState(b[0]).rank - blockState(a[0]).rank);
  const live = confirmed.filter(([s]) => s === "serving" || s === "energized").reduce((sum, [, mw]) => sum + mw, 0);

  /* Why the headline can honestly read 0 while sections below are running: only cited
   * capacity is summed, and a campus can be live with every running tranche's MW
   * absent or 待确认 (Fairwater, energised in April, read "0 MW delivering"). The
   * zero stays, and the line under it says why. */
  const running = blocks.filter((b) => (b.status === "serving" || b.status === "energized") && !outOfScale(b));
  const statedLive = running.reduce((sum, b) => sum + (b.mw != null && !b.mw_counted ? b.mw : 0), 0);
  const liveIsUncited = live === 0 && running.length > 0;
  // The headline is the campus's own running figure, the summary's *Running*
  // (`blocks.delivering`). Summed from the tranches marked live, Abilene read
  // "1,600 MW delivering of 1,200 MW": its sources describe the campus as a whole and
  // again building by building.
  const headline = acct && acct.delivering != null ? acct.delivering : live;
  const overDescribed = acct && acct.live_mw != null && acct.delivering != null && acct.live_mw > acct.delivering + 0.5;

  // The bar is the accounting drawn: confirmed capacity by state, then what is stated
  // but unconfirmed, then the remainder nobody has itemised, straight from the
  // reconciliation, so the legend can never disagree with the lines under it.
  const extras = ((acct && acct.residuals) || [])
    .filter((r) => RESIDUAL_LABEL[r.reason] && r.mw > 0.5)
    .map((r) => [`_${r.reason}`, r.mw]);
  const described = [...confirmed, ...extras];
  const shown = described.reduce((sum, [, mw]) => sum + mw, 0);
  const describedOver = shown > campusTotal + 0.5;
  /* **When the tranches describe more than the campus, the bar draws the campus.**
   * Drawn as described, Abilene's bar read 2,006 MW serving or energised and
   * 13,329 MW in all under a headline of 421 of 1,200 — the very disagreement the
   * client's review began with ("1,600 MW delivering"), moved one line down. Until
   * the tranche review has nested them, the bar is the campus's own reading — what
   * runs, and the rest of its plan — and the sources' breakdown sits in the fold
   * below it, with why it does not add up. */
  const reconciled = (describedOver || overDescribed) && campusTotal > 0;
  const bars = reconciled
    ? [["@running", Math.min(headline, campusTotal)], ["@rest", Math.max(campusTotal - headline, 0)]]
      .filter(([, mw]) => mw > 0.5)
    : described;
  const denom = reconciled ? Math.max(campusTotal, 1) : Math.max(campusTotal, shown, 1);
  const CAMPUS_BAR = { "@running": ["Running", blockState("serving").tone], "@rest": ["Not yet running", blockState("planned").tone] };
  const barTone = (key) => (key.startsWith("@") ? CAMPUS_BAR[key][1]
    : key.startsWith("_") ? RESIDUAL_TONE[key.slice(1)] : blockState(key).tone);
  const barLabel = (key) => (key.startsWith("@") ? CAMPUS_BAR[key][0]
    : key.startsWith("_") ? RESIDUAL_LABEL[key.slice(1)] : blockState(key).label);
  // The reconciliation's lines inside the total, and the two named beside it.
  const OUTSIDE = ["generation", "out_of_scale", "same_as", "superseded", "elsewhere"];
  const inside = ((acct && acct.residuals) || []).filter((r) => !OUTSIDE.includes(r.reason));
  const outside = ((acct && acct.residuals) || []).filter((r) => OUTSIDE.includes(r.reason));

  return html`
    <div class="dc-tranches">
      <div class="dc-tr-card">
      <div class="dc-tr-head">
        <div class="dc-tr-headline">
          <span class="dc-tr-big dc-num">${fmtMw(headline)} MW</span>
          <span class="dc-quiet">delivering of ${fmtMw(campusTotal)} MW${acct && acct.total_is_floor ? " (at least)" : ""}</span>
          <span class="dc-tr-meta">${blocks.length} tranche${blocks.length === 1 ? "" : "s"}
            ${rows.length !== blocks.length ? ` in ${rows.length} section${rows.length === 1 ? "" : "s"}` : ""}${customers.length > 1
              ? ` · ${customers.length} customers` : customers.length === 1 ? ` · ${customers[0]}` : ""}</span>
        </div>
        ${liveIsUncited && !(acct && acct.delivering) && html`
          <p class="dc-tr-note" style=${{ color: "var(--warning)" }}>
            ${running.length} section${running.length === 1 ? " is" : "s are"} running with no cited
            MW${statedLive > 0 ? ` — ${fmtMw(statedLive)} MW stated, 待确认` : ""}.</p>`}
        <div class="dc-tr-barfull">
          ${bars.map(([key, mw], i) => html`
            <span key=${i} title=${`${barLabel(key)}: ${fmtMw(mw)} MW`}
                  style=${{ width: `${(mw / denom) * 100}%`, background: `var(${barTone(key)})` }} />`)}
        </div>
        <div class="dc-tr-legend">
          ${bars.map(([key, mw], i) => html`
            <span key=${i}><i style=${{ background: `var(${barTone(key)})` }} />${barLabel(key)}
              <span class="dc-num"> ${fmtMw(mw)} MW</span></span>`)}
        </div>
        ${reconciled && html`
          <details class="dc-tr-note">
            <summary>
              ${describedOver
                ? `The tranches add up to ${fmtMw(shown)} MW against this ${fmtMw(campusTotal)} MW campus${
                    overDescribed ? `, ${fmtMw(acct.live_mw)} MW of it marked live` : ""}`
                : `The tranches marked live add up to ${fmtMw(acct.live_mw)} MW`}: sources describe some
              buildings more than once, or the campus and its buildings separately, so the bar shows the
              campus's own figures. As the sources describe them:</summary>
            <div class="dc-tr-legend" style=${{ marginTop: 6 }}>
              ${described.map(([key, mw], i) => html`
                <span key=${i}><i style=${{ background: `var(${barTone(key)})` }} />${barLabel(key)}
                  <span class="dc-num"> ${fmtMw(mw)} MW</span></span>`)}
            </div>
            <p style=${{ margin: "6px 0 0" }}>The nightly tranche review nests them — a building inside the
              campus, one tranche under two names, another campus's — and the figures below follow its rulings.</p>
          </details>`}
      </div>

      ${rows.length > 0 && html`
        <div class="dc-tr-table">
          <div class="dc-tr-line dc-tr-cols" aria-hidden="true">
            <span>State</span><span>Section</span><span>Delivering / held</span><span>Customer</span><span>Online</span>
          </div>
          <ul class="dc-tr-list">${listed.map((sec) => html`<${TrancheRow} key=${sec.key} sec=${sec}
            admin=${admin} projectId=${p.id} others=${all} onRuled=${onRuled} />`)}</ul>
          ${moreRows}
        </div>`}

      ${aside.length > 0 && html`
        <details class="dc-tr-aside">
          <summary>${aside.length} set aside<span class="dc-quiet"> — another name for a tranche above, superseded,
            or another campus; in no figure</span></summary>
          <ul class="dc-tr-notes">${aside.map((r, i) => html`
            <li key=${i}><strong>${r.label}</strong>${r.capacity != null ? ` · ${fmtMw(r.capacity)} MW` : ""} — ${
              SET_ASIDE_WORD[r.relation] || r.relation}${r.relation === "same_as" && labelOf[r.within] ? ` ${labelOf[r.within]}` : ""}${
              r.ruling ? `: ${r.ruling}` : ""} <span class="dc-quiet">(${rulerOf(r.ruled_by)})</span>
              ${admin && html`<${RuleControl} projectId=${p.id} sec=${r}
                others=${all.filter((o) => o.key !== r.key)} onRuled=${onRuled} />`}</li>`)}</ul>
        </details>`}

      ${rejected.length > 0 && html`
        <p class="dc-tr-note dc-tr-foot">
          <strong style=${{ color: "var(--danger)" }}>Out of scale:</strong>
          ${" "}${rejected.map((b) => `${b.label} ${fmtMw(b.mw)} MW`).join(", ")}
          ${" "}${rejected.length === 1 ? "is" : "are"} larger than this whole campus and left out of the
          figures — almost always kilowatts read as megawatts.</p>`}
      </div>

      ${acct && html`
        <details class="dc-fold">
          <summary>How the ${fmtMw(acct.total)} MW adds up
            <span class="dc-quiet">${inside.length
              ? ` — ${fmtMw(acct.counted_mw)} MW cited per tranche, the rest on ${inside.length} line${inside.length === 1 ? "" : "s"} of its own`
              : ` — all of it cited per tranche`}</span></summary>
          <div class="dc-fold-body">
            <${ReconRow} label="Cited per tranche" mw=${fmtMw(acct.counted_mw)}
              note="capacity a quote confirms for a named tranche" />
            ${inside.map((r, i) => html`
              <${ReconRow} key=${i}
                label=${RECON_LABEL[r.reason] || r.reason}
                mw=${(r.reason === "overlap" ? "−" : "") + fmtMw(r.mw)} note=${r.note} tone="--warning" />`)}
            <${ReconRow} strong label=${acct.total_is_floor ? "Accounted for (at least)" : "Accounted for"}
              mw=${fmtMw(acct.total)}
              note=${acct.total_is_floor ? "no source states a campus figure — this is the sum of the parts" : ""} />
            ${/* Named, and kept out of the sum above: the column adds up to the total
                  only without them (`blocks.Accounting.accounted_mw`). */ ""}
            ${outside.length > 0 && html`
              <p class="dc-recon-sub">Not part of the total</p>
              ${outside.map((r, i) => html`
                <${ReconRow} key=${`o${i}`} label=${RECON_LABEL[r.reason] || r.reason} mw=${fmtMw(r.mw)}
                  note=${r.note} tone=${r.reason === "out_of_scale" ? "--danger" : null} />`)}`}
            ${uncited.length > 0 && html`
              <p class="dc-tr-note" style=${{ marginTop: 8 }}>
                <strong style=${{ color: "var(--warning)" }}>待确认</strong> marks a capacity the article states
                without any quote naming that tranche. It is shown and accounted for above, and kept out of the
                cited figure — a number nobody stated should not read as one that was.</p>`}
          </div>
        </details>`}

      ${/* The relationships this campus does not yet close (`tracker/invariants.py`):
            each said in a sentence, with what breaks it here. */ ""}
      ${(p.relations || []).length > 0 && html`
        <details class="dc-fold">
          <summary>${p.relations.length} relationship${p.relations.length === 1 ? "" : "s"} not yet closed
            <span class="dc-quiet"> — how this campus's figures relate (勾稽关系)</span></summary>
          <div class="dc-fold-body">
            ${p.relations.map((r, i) => html`
              <div key=${i} class="dc-recon-row" style=${{ gridTemplateColumns: "minmax(0, 1fr)" }}>
                <span>${r.statement} <span class="dc-quiet">${r.zh}</span></span>
                <span class="dc-quiet">${r.detail}</span>
              </div>`)}
            <p class="dc-tr-note" style=${{ marginTop: 8 }}><a href="/help" target="_blank" rel="noopener">How the figures relate</a> is in the help.
              None of these changes a figure on this page; each says what the sources do not yet settle.</p>
          </div>
        </details>`}

      ${/* The utility's plant, folded under the campus it serves. Entergy building
            2,262 MW of gas for Hyperion is one of the most important facts about that
            campus, and it is not the campus's capacity: a plant's output and a data
            center's load are different quantities, so it is never added above. The
            split is made in `webui/dataset.py` with the predicate the sums use. */ ""}
      ${serving.length > 0 && html`
        <details class="dc-fold">
          <summary>Power serving this campus <span class="dc-num">${fmtMw(servingMw)} MW</span>
            <span class="dc-quiet"> — ${serving.length} generation or grid asset${serving.length === 1 ? "" : "s"},
              the utility's; never added to the campus figures</span></summary>
          <div class="dc-fold-body">
            ${serving.map((sec, i) => html`
              <${ReconRow} key=${i} label=${`${sec.parent ? sec.parent + " · " : ""}${sec.label}`}
                mw=${sec.capacity == null ? "—" : fmtMw(sec.capacity) + " MW"} note=${blockState(sec.status).label} />`)}
          </div>
        </details>`}
    </div>`;
}

/*: How many rows of a long list to draw before the reader asks for the rest.
 *
 * Measured on a project with 70 citations: the section was 14,660px — fifteen
 * screens, two thirds of the whole page — and a reader scrolling past it to
 * reach the timeline had no way to know how much was left. Twelve is about one
 * screen, which is enough to see the shape of the list and judge whether the
 * rest is worth opening.
 *
 * **Not the tabs coming back.** A tab hides a category and gives no hint what is
 * inside; this shows the beginning, says exactly how many more there are, and
 * opens in place. Nothing here is behind a navigation. */
const LIST_CAP = 12;

/* The "and N more" control for a capped list.
 *
 * A hook rather than a component so the caller keeps its own markup: these lists
 * are a table, a card stack and a set of rows, and wrapping them in a shared
 * container would flatten three deliberate layouts into one. */
function useCapped(rows, cap = LIST_CAP) {
  const [all, setAll] = useState(false);
  const hidden = Math.max(0, rows.length - cap);
  const shown = all || !hidden ? rows : rows.slice(0, cap);
  const more = hidden === 0 ? null : html`
    <button type="button" class="dc-linkish"
            style=${{ padding: "10px 20px", justifySelf: "start" }}
            onClick=${() => setAll((v) => !v)}>
      ${all ? `show only the first ${cap}` : `show ${hidden} more (${rows.length} in all)`}
    </button>`;
  return [shown, more];
}

/* The obstacles, one line each (client review, 2026-10-21).
 *
 * Each used to be a card — category, chips, the summary at 16px, the quote in a
 * shaded block, the track — about 200px apiece, and Abilene carries 24. Now a row:
 * how bad, what kind, what it is, when it was seen; the sentence and the track it
 * sits on open under it. Open obstacles come first, worst first; resolved ones are
 * history and fold away behind their count. Obstacles are rows, not a sentence, so
 * a campus can carry several and each can be cleared on its own — an article that
 * stops mentioning one does not clear it. */
const SEV_RANK = { blocking: 0, material: 1, watch: 2 };

function RiskRow({ r, data, p }) {
  const track = data.riskTrack[r.category];
  const trackLabel = (key) => (data.tracks.find((t) => t.key === key) || {}).label || key;
  const next = track && (p.standing.tracks.find((x) => x.track === track) || {}).next_milestone;
  return html`
    <li>
      <details class=${`dc-risk${r.status === "open" && r.severity === "blocking" ? " is-blocking" : ""}`}>
        <summary>
          <span class="dc-risk-sev" style=${chip(r.status === "open" ? SEV_TOKEN[r.severity] : "--muted-foreground")}>${r.severity}</span>
          <span class="dc-risk-cat">${riskLabel(r.category)}</span>
          <span class="dc-risk-text">${r.summary}</span>
          ${!r.quote && html`<span class="dc-risk-uncited" title="No verified sentence carries wording for this obstacle; the summary is a paraphrase.">uncited</span>`}
          <span class="dc-risk-when dc-num">${r.first_seen || ""}${r.resolved_at ? " → " + r.resolved_at : ""}${r.delay_days ? ` +${r.delay_days}d` : ""}</span>
        </summary>
        <div class="dc-risk-body">
          <p class=${r.quote ? "dc-risk-quote" : "dc-risk-quote is-missing"}>
            ${r.quote ? `“${r.quote}”`
              : "Uncited — the summary is a paraphrase and no verified sentence carries wording for this category."}</p>
          <p class="dc-risk-meta">
            ${r.status} · track ${track ? trackLabel(track) : "unplaced"}${track ? ` · next signal ${next || "track complete"}` : ""}</p>
        </div>
      </details>
    </li>`;
}

function RisksTab({ data, p }) {
  const risks = p.risks || [];
  const bySeverity = (a, b) => (SEV_RANK[a.severity] ?? 3) - (SEV_RANK[b.severity] ?? 3);
  const open = risks.filter((r) => r.status === "open").sort(bySeverity);
  const closed = risks.filter((r) => r.status !== "open");
  const [rows, more] = useCapped(open);
  const [history, setHistory] = useState(false);
  return html`
    <div class="dc-obstacles">
      ${open.length > 0
        ? html`<ul class="dc-risk-list">${rows.map((r, i) => html`<${RiskRow} key=${i} r=${r} data=${data} p=${p} />`)}</ul>`
        : html`<p class="dc-quiet" style=${{ margin: 0, fontSize: 13 }}>
            No open obstacle. Nothing read about this campus reports one; if one appears it lands
            here with the sentence that stated it.</p>`}
      ${more}
      ${closed.length > 0 && html`
        <button type="button" class="dc-linkish" style=${{ justifySelf: "start", fontSize: 12.5 }}
                aria-expanded=${history} onClick=${() => setHistory(!history)}>
          ${history ? "hide the resolved ones" : `${closed.length} resolved or set aside`}</button>`}
      ${history && html`
        <ul class="dc-risk-list is-history">${closed.map((r, i) => html`<${RiskRow} key=${i} r=${r} data=${data} p=${p} />`)}</ul>`}
    </div>`;
}

/* How many citations the project page shows before "View all". Enough to see
   what kind of sourcing a row has; the rest is a click away on its own page,
   where the list can be read without scrolling past the timeline to get there. */
const CITATIONS_ON_PAGE = 5;

/* Every citation behind one project, at `/projects/<id>/sources`.
 *
 * Its own page rather than an ever-longer section: a well-covered campus carries
 * forty citations, and the project page's job is the figures and the tracks —
 * the full list buried both under a wall of cards. */
function ProjectSourcesPage({ id, data, onBack }) {
  const [state, setState] = useState({ loading: true, project: null, error: null });
  useEffect(() => {
    let cancelled = false;
    setState({ loading: true, project: null, error: null });
    api(`/api/project?id=${id}`)
      .then((payload) => { if (!cancelled) setState({ loading: false, project: payload.project, error: null }); })
      .catch((err) => { if (!cancelled) setState({ loading: false, project: null, error: String((err && err.message) || err) }); });
    return () => { cancelled = true; };
  }, [id]);
  const p = state.project;
  return html`
    <div class="dc-view dc-rise" style=${{ display: "grid", gap: 20, padding: "22px 26px 72px" }}>
      <button type="button" class="dc-linkish" onClick=${onBack} style=${{ justifySelf: "start" }}>
        ← ${p ? p.name : `project #${id}`}</button>
      ${state.loading && html`<${Skeleton} style=${{ height: 220 }} />`}
      ${!state.loading && !p && html`
        <${EmptyState} variant="dashed" title=${`No project #${id}`}
          description=${state.error || "Nothing in the database has that id."} />`}
      ${p && html`
        <${Eyebrow} figure=${`#${p.id} — citations`} title=${`Every source behind ${p.name}`}>
          ${(p.sources || []).length} article${(p.sources || []).length === 1 ? "" : "s"}, what each one
          supports, and what its publisher is worth. One source alone caps confidence at 2.
        <//>
        <${SourcesTab} data=${data} p=${p} limit=${null} />`}
    </div>`;
}

/* A company's mark: its own site icon when the server found one, else initials.
 *
 * The server fetches the icon from the company's cited website and caches it
 * (`tracker/company_logo.py`); a 404 or a broken image falls back to initials on
 * a tint, so the header never shows a broken-image glyph. */
function CompanyMark({ slug, name, size = 64 }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => { setFailed(false); }, [slug]);
  const initials = (name || "?").split(/\s+/).filter(Boolean).slice(0, 2)
    .map((w) => w[0].toUpperCase()).join("");
  return html`
    <span class="dc-co-mark" style=${{ width: size, height: size }} aria-hidden="true">
      ${failed
        ? html`<span class="dc-co-initials" style=${{ fontSize: size * 0.36 }}>${initials}</span>`
        : html`<img src=${`/api/company-logo?slug=${encodeURIComponent(slug)}`} alt=""
                    onError=${() => setFailed(true)} />`}
    </span>`;
}

/* One company: every campus it builds or occupies, at `/companies/<slug>`.
 *
 * Reached from a watchlist entry, a company name on a project page or a Monitor
 * card. Matched the way a watch on the same name matches (`tracker/company.py`),
 * so following the company from here and the list on this page cover the same
 * campuses. Each row says whether the company builds it or is the tenant.
 *
 * Laid out as a profile rather than a report: who it is (mark, name, website),
 * four numbers, then the campuses beside where they are and what stage they are
 * at, then what moved on them recently. */
/* A company named on another's page, opened in place. */
function CompanyLink({ co, onOpenCompany }) {
  return onOpenCompany
    ? html`<button type="button" class="dc-linkish" onClick=${() => onOpenCompany(co.slug)}>${co.name}</button>`
    : html`<a href=${`/companies/${co.slug}`}>${co.name}</a>`;
}

function CompanyPage({ slug, data, onOpen, onGoto, onListChanged, onOpenCompany }) {
  const [state, setState] = useState({ loading: true, company: null, error: null });
  const [busy, setBusy] = useState(false);
  const [nonce, setNonce] = useState(0);
  // Whose megawatts the page reads: as buyer (the Capex page's figures) or as builder.
  const [basis, setBasis] = useState(null);
  useEffect(() => { setBasis(null); }, [slug]);
  useEffect(() => {
    let cancelled = false;
    setState((s) => ({ ...s, loading: true }));
    api(`/api/company?slug=${encodeURIComponent(slug)}`)
      .then((payload) => { if (!cancelled) setState({ loading: false, company: payload, error: null }); })
      .catch((err) => { if (!cancelled) setState({ loading: false, company: null, error: String((err && err.message) || err) }); });
    return () => { cancelled = true; };
  }, [slug, nonce]);

  const c = state.company;
  const toggleWatch = async () => {
    setBusy(true);
    try {
      await api("/api/watch", { method: "POST",
        body: { action: c.watching ? "remove" : "add", entry: c.name } });
      if (onListChanged) await onListChanged();
      setNonce((n) => n + 1);
    } finally {
      setBusy(false);
    }
  };
  const role = (via) => (via === "operator" ? "builds" : via === "block_customer" ? "tenant (tranche)" : "tenant");
  const stat = (value, label, hint) => html`
    <div class="dc-co-stat">
      <span class="dc-co-stat-value dc-num">${value}</span>
      <span class="dc-co-stat-label">${label}</span>
      ${hint && html`<span class="dc-co-stat-hint">${hint}</span>`}
    </div>`;
  const gw = (mw) => (mw >= 1000 ? `${(mw / 1000).toFixed(1).replace(/\.0$/, "")} GW` : `${fmtMw(mw)} MW`);

  if (!c) {
    return html`
      <div class="dc-view dc-rise" style=${{ display: "grid", gap: 22, padding: "22px 26px 72px" }}>
        <button type="button" class="dc-linkish" onClick=${() => onGoto("projects")}
                style=${{ justifySelf: "start" }}>← every project</button>
        ${state.loading
          ? html`<${Skeleton} style=${{ height: 240 }} />`
          : html`<${EmptyState} variant="dashed" title="No campus for this company"
              description=${state.error || "Nothing in the database is built or occupied under this name."} />`}
      </div>`;
  }

  const t = c.totals;
  const maxMw = Math.max(1, ...c.projects.map((r) => r.mw_planned || 0));
  const states = c.states || [];
  const stateMax = Math.max(1, ...states.map(([, n]) => n));
  const summary = [
    `${t.projects} ${t.projects === 1 ? "campus" : "campuses"}`,
    t.as_operator && `builds ${t.as_operator}`,
    t.as_tenant && `tenant on ${t.as_tenant}`,
    states.length && `in ${states.length} state${states.length === 1 ? "" : "s"}`,
    t.open_obstacles && `${t.open_obstacles} open obstacle${t.open_obstacles === 1 ? "" : "s"}`,
  ].filter(Boolean).join(" · ");
  /* Two readings of the same campuses (`company.profile`): as buyer, each campus
   * credited to whoever buys it, as the Capex page counts — and as builder, every
   * campus it builds, whole. They differ for a builder that leases out what it
   * builds: xAI read "0 MW" beside Colossus at 2 GW. The page opens on the larger
   * reading when the buyer one is under half of it, and says which it shows. */
  const b = c.builds || null;
  const builderDiffers = !!b && b.campuses > 0 && Math.abs((b.mw_planned || 0) - (t.mw_planned || 0)) > 0.5;
  const view = !builderDiffers ? "buyer"
    : basis || ((t.mw_planned || 0) < 0.5 * (b.mw_planned || 0) ? "builder" : "buyer");
  const asBuilder = view === "builder";
  const figures = asBuilder
    ? { planned: b.mw_planned, built: b.mw_built, stages: b.stages, supply: b.supply }
    : { planned: t.mw_planned, built: t.mw_built, stages: c.stages, supply: c.supply };
  /* Megawatts by how far along they are (`company._by_stage`), drawn as one bar:
   * the parts add up to the planned figure in the header. The client reads a
   * company by its megawatts, and a count of campuses says nothing about size. */
  const stageMw = (figures.stages || {}).mw || {};
  const stageN = (figures.stages || {}).campuses || {};
  const STAGES = [
    ["running", "running", PHASE_TOKEN.operational],
    ["unstated", "running, how much not stated", "--muted-foreground"],
    ["construction", "under construction", PHASE_TOKEN.construction],
    ["planned", "planned or permitting", PHASE_TOKEN.permitting],
    ["expansion", "still to come at operating campuses", PHASE_TOKEN.announced],
  ].filter(([k]) => (stageMw[k] || 0) > 0.5);
  const supply = figures.supply || null;
  /* Which rule the two capacity figures follow, and the parts a reader can find
   * on the Capex page (`tracker/company.py`): its row there, and the campuses it
   * builds that name no buyer, which Capex files under "(no named customer)". */
  const parts = t.counting || {};
  const inRow = parts.capex_row?.mw_planned || 0;
  const unnamed = parts.no_named_buyer?.mw_planned || 0;
  const builderNote = "Counted as the builder: every campus it builds, whole, whoever buys it — each campus once, "
    + "paused, cancelled and denied campuses left out. These are not the Capex page's figures, which credit each campus to its buyer"
    + (t.mw_planned > 0.5 ? ` (${gw(t.mw_planned)} planned as buyer).` : "; as a buyer it is credited with none.");
  const countedNote = "Planned and running are counted as on the Capex page: each campus once, "
    + "paused, cancelled and denied campuses left out, and a tenant credited only with its own buildings"
    + ([inRow && `${gw(inRow)} is its Capex row`,
        unnamed && `${gw(unnamed)} is campuses it builds with no named buyer, which Capex lists as “(no named customer)”`]
      .filter(Boolean).map((s, i) => (i ? "; " : " — ") + s).join("")) + ".";
  /* What one campus adds to those figures, said only when it is not all of it. */
  const countedHere = (r) => {
    const k = r.counted || {};
    const others = (k.for || []).join(", ") || "another buyer";
    if (k.status === "stopped") return ` · not counted: ${r.phase}`;
    if (k.status === "duplicate") return k.of ? ` · not counted: #${k.of} is the same campus` : " · not counted: a suspected duplicate";
    if (k.status === "shared") return ` · not counted: one of several buyers named${(k.with || []).length ? ` with ${k.with.join(", ")}` : ""}, and nothing divides the campus between them`;
    if (k.status === "elsewhere") return ` · counted for ${others}`;
    if (k.status === "part") return ` · ${fmtMw(k.mw_planned)} MW counted here, the rest for ${others}`;
    return "";
  };
  // The server lists the late campuses by id, most overdue first, and every one is
  // already a row above — looked up, not sent twice.
  const lateIds = (c.suspected_delays || {}).project_ids || [];
  const byId = new Map(c.projects.map((r) => [r.id, r]));
  const lateRows = lateIds.map((id) => byId.get(id)).filter((r) => r && r.suspected_delay);
  const lateMw = (c.suspected_delays || {}).mw_planned || 0;

  return html`
    <div class="dc-view dc-rise" style=${{ display: "grid", gap: 22, padding: "22px 26px 72px" }}>
      <button type="button" class="dc-linkish" onClick=${() => onGoto("projects")}
              style=${{ justifySelf: "start" }}>← every project</button>

      <section class="dc-co-hero">
        <div class="dc-co-id">
          <${CompanyMark} slug=${c.slug} name=${c.name} />
          <div style=${{ minWidth: 0, display: "grid", gap: 4 }}>
            <span class="dc-co-eyebrow">company</span>
            <h1 class="dc-co-name">${c.name}</h1>
            <div class="dc-co-meta">
              ${c.domain && html`
                <a href=${`https://${c.domain}`} target="_blank" rel="noopener noreferrer"
                   class="dc-co-site">${c.domain} ↗</a>`}
              <span>${summary}</span>
            </div>
            ${/* The company as an entity (migration 0043): whose subsidiary it is, which
                  are its, and the other ways sources write its name. */ ""}
            ${(c.parent || (c.subsidiaries || []).length > 0 || (c.also_written || []).length > 0) && html`
              <div class="dc-co-family">
                ${c.parent && html`<span>Part of <${CompanyLink} co=${c.parent} onOpenCompany=${onOpenCompany} /></span>`}
                ${(c.subsidiaries || []).length > 0 && html`<span>Subsidiaries: ${c.subsidiaries.map((s, i) => html`${i ? ", " : ""}<${CompanyLink}
                  key=${s.slug} co=${s} onOpenCompany=${onOpenCompany} />`)}</span>`}
                ${(c.also_written || []).length > 0 && html`<span class="dc-quiet">Also written ${c.also_written.join(" · ")}</span>`}
              </div>`}
          </div>
          ${c.allow_watch && html`
            <button type="button" class=${`dc-star dc-star--wide${c.watching ? " dc-star--on" : ""}`}
                    style=${{ marginLeft: "auto", alignSelf: "flex-start" }}
                    aria-pressed=${c.watching} disabled=${busy} onClick=${toggleWatch}
                    title=${c.watching ? "You watch this company. Click to stop." : "Watch every campus of this company"}>
              <span aria-hidden="true">${c.watching ? "★" : "☆"}</span>
              <span>${c.watching ? "Watching" : "Watch company"}</span>
            </button>`}
        </div>
        ${builderDiffers && html`
          <div class="dc-seg" role="group" aria-label="Count megawatts as" style=${{ justifySelf: "start" }}>
            ${[["buyer", "as buyer (Capex)"], ["builder", "as builder"]].map(([k, label]) => html`
              <button key=${k} type="button" class="dc-seg-btn"
                      aria-pressed=${view === k} onClick=${() => setBasis(k)}>${label}</button>`)}
          </div>`}
        <div class="dc-co-stats">
          ${stat(gw(figures.planned || 0), "planned", asBuilder ? "every campus it builds, whole" : "each campus once, as on Capex")}
          ${stat(gw(figures.built || 0), "running", "energised and serving today")}
          ${stat(gw(stageMw.construction || 0), "under construction", "not yet running, on campuses being built")}
          ${stat(gw(supply ? supply.total_mw : 0), "due in the next three years",
                 supply && supply.high_risk_mw > 0
                   ? `${gw(supply.high_risk_mw)} of it at high delay risk`
                   : "not yet running, by expected online date")}
        </div>
        <p style=${{ margin: 0, fontSize: 12.5, lineHeight: "18px", color: "var(--muted-foreground)" }}>
          ${asBuilder ? builderNote : countedNote}
          ${!asBuilder && builderDiffers && ` As the builder of ${b.campuses} campus${b.campuses === 1 ? "" : "es"}, whoever buys them: ${gw(b.mw_planned)} planned.`}</p>
      </section>

      <div class="dc-co-body">
        <div class="dc-co-card" style=${{ minWidth: 0 }}>
          <div style=${{ padding: "16px 18px 6px" }}>
            <${SectionHead} title="Campuses" count=${c.projects.length}>
              Biggest first. A campus it rents rather than builds says who the builder is.
            <//>
          </div>
          <div style=${{ overflowX: "auto" }}>
            <${Table} density="compact">
              <${TableHeader}><${TableRow}>
                <${TableHead}>campus<//>
                <${TableHead}>phase<//>
                <${TableHead}>planned<//>
                <${TableHead} align="right">running<//>
                <${TableHead} align="right">obstacles<//>
              <//><//>
              <${TableBody}>
                ${c.projects.map((r) => html`
                  <tr key=${r.id} class="dc-row" role="button" tabindex="0"
                      onClick=${() => onOpen(r.id)}
                      onKeyDown=${(e) => { if (e.key === "Enter") onOpen(r.id); }}>
                    <td style=${{ minWidth: 220 }}>
                      <div style=${{ fontWeight: 600 }}>${r.name}</div>
                      <div style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
                        ${[r.city || r.county, r.state].filter(Boolean).join(", ")}
                        <span class="dc-co-role">${role(r.via)}${r.via !== "operator" && r.company ? ` · built by ${companyName(r)}` : ""}${countedHere(r)}</span>
                      </div>
                    </td>
                    <td><span style=${chip(PHASE_TOKEN[r.phase] || "--muted-foreground")}>${r.phase}</span></td>
                    <td style=${{ minWidth: 150 }}>
                      ${r.mw_planned != null
                        ? html`<div class="dc-co-mw">
                            <span class="dc-num">${fmtMw(r.mw_planned)} MW</span>
                            <span class="dc-co-bar"><span style=${{ width: `${Math.max(3, (100 * r.mw_planned) / maxMw)}%` }}></span></span>
                          </div>`
                        : html`<span style=${{ color: "var(--muted-foreground)" }}>not stated</span>`}
                    </td>
                    <td class="dc-num" style=${{ textAlign: "right" }}>${r.mw_built != null ? fmtMw(r.mw_built) : "—"}</td>
                    <td class="dc-num" style=${{ textAlign: "right",
                        color: r.open_obstacles ? "var(--warning)" : "var(--muted-foreground)" }}>
                      ${r.open_obstacles || "—"}</td>
                  </tr>`)}
              <//>
            <//>
          </div>
        </div>

        <aside class="dc-co-aside">
          <div class="dc-co-card dc-co-panel">
            <span class="dc-co-aside-title">Where</span>
            ${states.map(([st, n]) => html`
              <div key=${st} class="dc-co-staterow">
                <span class="dc-num">${st}</span>
                <span class="dc-co-bar"><span style=${{ width: `${(100 * n) / stateMax}%` }}></span></span>
                <span class="dc-num" style=${{ textAlign: "right" }}>${n}</span>
              </div>`)}
          </div>
          <div class="dc-co-card dc-co-panel">
            <span class="dc-co-aside-title">Stage, in megawatts</span>
            ${STAGES.length > 0 ? html`
              <div class="dc-co-stack" role="img"
                   aria-label=${STAGES.map(([k, label]) => `${fmtMw(stageMw[k])} MW ${label}`).join(", ")}>
                ${STAGES.map(([k, label, token]) => html`
                  <span key=${k} title=${`${fmtMw(stageMw[k])} MW ${label}`}
                        style=${{ flex: stageMw[k], background: `var(${token})` }}></span>`)}
              </div>
              <div style=${{ display: "grid", gap: 5 }}>
                ${STAGES.map(([k, label, token]) => html`
                  <div key=${k} style=${{ display: "grid", gridTemplateColumns: "10px minmax(0,1fr) auto",
                       gap: 8, alignItems: "center", fontSize: 12.5 }}>
                    <span style=${{ width: 8, height: 8, borderRadius: 2, background: `var(${token})` }}></span>
                    <span>${label} <span style=${{ color: "var(--muted-foreground)" }}>
                      · ${stageN[k]} campus${stageN[k] === 1 ? "" : "es"}</span></span>
                    <span class="dc-num">${gw(stageMw[k])}</span>
                  </div>`)}
              </div>`
            : html`<span style=${{ fontSize: 12.5, color: "var(--muted-foreground)" }}>
                ${asBuilder ? "No capacity is stated for the campuses it builds." : "No capacity is credited to this company."}</span>`}
          </div>
        </aside>
      </div>

      <${CompanySupply} s=${supply} name=${c.name} onOpen=${onOpen} asBuilder=${asBuilder} />

      ${lateRows.length > 0 && html`
        <div class="dc-co-card" style=${{ minWidth: 0 }}>
          <div style=${{ padding: "16px 18px 6px" }}>
            <${SectionHead} title="Suspected delays" count=${lateRows.length}>
              Campuses whose own online date has passed — the whole month, quarter or year
              it names — with nothing reported since saying they run${lateMw > 0
                ? `, holding ${gw(lateMw)} planned between them` : ""}. Most overdue first;
              hover a row for the reason.
            <//>
          </div>
          <div style=${{ overflowX: "auto" }}>
            <${Table} density="compact">
              <${TableHeader}><${TableRow}>
                <${TableHead}>campus<//>
                <${TableHead}>expected online<//>
                <${TableHead}>late by<//>
                <${TableHead}>phase<//>
              <//><//>
              <${TableBody}>
                ${lateRows.map((r) => html`
                  <tr key=${r.id} class="dc-row" role="button" tabindex="0"
                      title=${r.suspected_delay.reason}
                      onClick=${() => onOpen(r.id)}
                      onKeyDown=${(e) => { if (e.key === "Enter") onOpen(r.id); }}>
                    <td style=${{ minWidth: 220 }}>
                      <div style=${{ fontWeight: 600 }}>${r.name}</div>
                      <div style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
                        ${[r.city || r.county, r.state].filter(Boolean).join(", ")}</div>
                    </td>
                    <td class="dc-num">${r.suspected_delay.stated}</td>
                    <td><${DelayChip} delay=${r.suspected_delay} compact=${true} /></td>
                    <td><span style=${chip(PHASE_TOKEN[r.phase] || "--muted-foreground")}>${r.phase}</span></td>
                  </tr>`)}
              <//>
            <//>
          </div>
        </div>`}

      ${c.new_parties && html`
        <${NewPartiesPanel} payload=${c.new_parties} onOpen=${onOpen}
                            scope=${`one of these campuses (${c.name} itself left out)`}
                            when=${`in the last ${c.new_parties.days} days`} />`}

      <div style=${{ display: "grid", gap: 12 }}>
        <${SectionHead} title="Reported in the last two months" count=${c.updates.length}>
          Milestones and obstacles on these campuses, most material first.
        <//>
        ${!c.updates.length && html`<div style=${{ fontSize: 13, color: "var(--muted-foreground)" }}>
          Nothing reported about these campuses in the last two months.</div>`}
        ${c.updates.map((s, i) => html`<${SignalCard} key=${s.key || i} signal=${s} onOpen=${onOpen} />`)}
      </div>
    </div>`;
}

/* The next three years of a company's supply, and the campuses that could slip.
 *
 * The client's request (2026-10-21): read the company in megawatts, and say when
 * one large campus is a big share of its near-term supply and at risk of delay.
 * Everything here is computed on the server (`tracker/supply.py`) — the years,
 * the shares and each campus's delay-risk level with the evidence it rests on —
 * because a level the page worked out would be a second definition of "at risk".
 *
 * Colour is reserved for the two levels that mean something may be wrong, and
 * every level is also written as a word, never carried by hue alone. */
const RISK_TONE = { high: "--danger", elevated: "--warning", low: "--muted-foreground" };

function CompanySupply({ s, name, onOpen, asBuilder = false }) {
  if (!s || !(s.total_mw > 0 || s.later_mw > 0 || s.undated_mw > 0)) return null;
  const gw = (mw) => (mw >= 1000 ? `${(mw / 1000).toFixed(1).replace(/\.0$/, "")} GW` : `${fmtMw(mw)} MW`);
  const top = Math.max(1, ...s.years.map((y) => y.mw));
  const byId = Object.fromEntries(s.campuses.map((r) => [r.id, r]));
  const callouts = (s.concentrated || []).map((id) => byId[id]).filter(Boolean);
  const pct = (x) => `${Math.round(x * 100)}%`;
  const firstYear = s.years.length ? s.years[0].year : null;
  const lastYear = s.years.length ? s.years[s.years.length - 1].year : null;

  return html`
    <div class="dc-co-card" style=${{ minWidth: 0 }}>
      <div style=${{ padding: "16px 18px 6px" }}>
        <${SectionHead} title=${`Supply, ${firstYear}–${lastYear}`} count=${gw(s.total_mw)}>
          ${asBuilder ? `Capacity on the campuses ${name} builds` : `Capacity ${name} is credited with`}
          ${" "}that is not yet running, by the year each campus is due. A campus whose stated period has passed with nothing running is
          overdue: still expected, and nobody has said when.
        <//>
      </div>

      ${callouts.map((r) => html`
        <div key=${r.id} role="note"
             style=${{ margin: "4px 18px 10px", padding: "10px 12px", borderRadius: 10,
                       border: `1px solid color-mix(in oklab, var(${RISK_TONE[r.risk.level]}) 40%, transparent)`,
                       background: `color-mix(in oklab, var(${RISK_TONE[r.risk.level]}) 8%, transparent)`,
                       fontSize: 13.5, lineHeight: "20px" }}>
          <strong>
            <button type="button" class="dc-linkish" onClick=${() => onOpen(r.id)}>${r.name}</button>
            ${" "}is ${pct(r.share)} of this supply</strong>
          ${" "}(${fmtMw(r.mw)} of ${fmtMw(s.total_mw)} MW), and is at
          ${" "}<span style=${chip(RISK_TONE[r.risk.level])}>${r.risk.level} delay risk</span>:
          ${" "}${r.risk.reasons.join("; ")}.
        </div>`)}

      <div style=${{ display: "grid", gap: 8, padding: "6px 18px 12px" }}>
        ${s.years.map((y) => {
          const overdue = y.year === firstYear ? s.overdue_mw : 0;
          return html`
            <div key=${y.year} style=${{ display: "grid", gridTemplateColumns: "48px minmax(0,1fr) 150px",
                 alignItems: "center", gap: 12 }}>
              <span class="dc-num" style=${{ fontSize: 13 }}>${y.year}</span>
              <div style=${{ display: "flex", height: 10, borderRadius: 4, overflow: "hidden",
                   background: "var(--border)" }}
                   role="img" aria-label=${`${y.year}: ${fmtMw(y.mw)} MW${overdue ? `, ${fmtMw(overdue)} MW of it overdue` : ""}`}>
                ${overdue > 0 && html`<span title=${`${fmtMw(overdue)} MW overdue`}
                  style=${{ width: `${(100 * overdue) / top}%`, background: "var(--warning)" }}></span>`}
                <span style=${{ width: `${(100 * (y.mw - overdue)) / top}%`, background: "var(--chart-5)",
                                marginLeft: overdue > 0 ? 2 : 0 }}></span>
              </div>
              <span class="dc-num" style=${{ fontSize: 13, textAlign: "right" }}>
                ${fmtMw(y.mw)} MW${overdue > 0 ? html`<span style=${{ color: "var(--muted-foreground)", fontSize: 12 }}>
                  ${" "}· ${fmtMw(overdue)} overdue</span>` : ""}</span>
            </div>`;
        })}
        ${(s.later_mw > 0 || s.undated_mw > 0 || s.running_unknown_mw > 0) && html`
          <span style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
            ${[s.later_mw > 0 && `${gw(s.later_mw)} due after ${lastYear}`,
               s.undated_mw > 0 && `${gw(s.undated_mw)} with no date`,
               s.running_unknown_mw > 0 && `${gw(s.running_unknown_mw)} on running campuses no source gives a running figure for`,
            ].filter(Boolean).join(" · ")}
            ${" "}— not in the figures above.</span>`}
      </div>

      ${s.campuses.length > 0 && html`
        <div style=${{ overflowX: "auto" }}>
          <${Table} density="compact">
            <${TableHeader}><${TableRow}>
              <${TableHead}>campus<//>
              <${TableHead}>due<//>
              <${TableHead} align="right">not yet running<//>
              <${TableHead} align="right">share<//>
              <${TableHead}>delay risk<//>
            <//><//>
            <${TableBody}>
              ${s.campuses.map((r) => html`
                <tr key=${r.id} class="dc-row" role="button" tabindex="0"
                    onClick=${() => onOpen(r.id)}
                    onKeyDown=${(e) => { if (e.key === "Enter") onOpen(r.id); }}>
                  <td style=${{ minWidth: 200 }}>
                    <div style=${{ fontWeight: 600 }}>${r.name}</div>
                    <div style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>${r.phase}</div>
                  </td>
                  <td class="dc-num" style=${{ whiteSpace: "nowrap" }}>
                    ${r.overdue ? html`<span style=${{ color: "var(--warning)" }}>overdue</span>` : r.year}</td>
                  <td class="dc-num" style=${{ textAlign: "right" }}>${fmtMw(r.mw)} MW</td>
                  <td class="dc-num" style=${{ textAlign: "right" }}>${pct(r.share)}</td>
                  <td style=${{ minWidth: 220 }}>
                    <span style=${chip(RISK_TONE[r.risk.level])}>${r.risk.level}</span>
                    ${r.risk.reasons.length > 0 && html`
                      <div style=${{ fontSize: 12, lineHeight: "17px", color: "var(--muted-foreground)",
                                     marginTop: 4, maxWidth: "52ch" }}>${r.risk.reasons.join("; ")}</div>`}
                  </td>
                </tr>`)}
            <//>
          <//>
        </div>`}
    </div>`;
}

function SourcesTab({ data, p, limit = null, onAll = null }) {
  const all = p.sources || [];
  const rows = limit ? all.slice(0, limit) : all;
  const more = limit && all.length > limit && onAll ? html`
    <button type="button" class="dc-linkish" style=${{ justifySelf: "start", fontSize: 14 }}
            onClick=${onAll}>
      View all ${all.length} citations →</button>` : null;
  return html`
    <div style=${{ display: "grid", gap: 14 }}>
      <p style=${{ margin: 0, fontSize: 14, lineHeight: "22px", color: "var(--muted-foreground)", maxWidth: "88ch" }}>
        Every value above comes from one of these. One source alone caps confidence at 2, however good it
        is — two articles on the same website still count as one voice.
      </p>
      ${rows.map((s, i) => {
        const placeholder = s.url.includes("PLACEHOLDER");
        const fields = (s.fields || "").split(",").filter(Boolean);
        const quotes = s.quotes || {};
        /* A Census place-code lookup is stored as `government_doc` because it is
         * served from a .gov host, and it renders as a green weight-3 official
         * citation — which reads as "a government document supports this
         * project". It supports a county and a pair of coordinates, derived
         * deterministically, and nobody wrote it about this campus.
         *
         * The scores are unaffected: corroboration is counted over KEY_FIELDS,
         * which a geocode never claims, so this was only ever a label. Fixed as
         * a label rather than by re-tagging the rows — a migration to correct a
         * chip would be a lot of moving parts for a word. */
        const derived = (s.extractor || "").startsWith("derived:");
        return html`
          <${Card} key=${i}>
            <div style=${{ display: "flex", alignItems: "center", gap: 10, padding: "14px 20px",
                           borderBottom: "1px solid var(--border)", flexWrap: "wrap" }}>
              <span style=${chip(derived ? "--muted-foreground"
                : ["company_filing", "government_doc"].includes(s.source_type) ? "--success"
                : s.source_type === "iso_queue" ? "--warning" : "--chart-1")}>
                ${derived ? "reference data" : s.source_type}</span>
              <span style=${{ fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--muted-foreground)" }}
                    title=${derived ? "Derived from a reference table, not reported about this project. It cannot corroborate a capacity, a date or a customer." : undefined}>
                ${derived ? "derived — corroborates nothing"
                          : `weight ${data.sourceWeight[s.source_type] || 1}`}</span>
              <span style=${{ flex: 1 }} />
              <span style=${{ fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--muted-foreground)" }}>
                ${String(s.fetched_at).slice(0, 10)}</span>
            </div>
            <div style=${{ display: "grid", gap: 12, padding: "15px 20px 18px" }}>
              <a href=${s.url} target="_blank" rel="noreferrer"
                 style=${{ fontFamily: "var(--font-mono)", fontSize: 12, lineHeight: "20px", wordBreak: "break-all" }}>
                ${s.url}</a>
              ${placeholder && html`
                <p style=${{ margin: 0, padding: "10px 13px", fontSize: 12, lineHeight: "18px",
                  background: "color-mix(in oklab, var(--danger) 10%, transparent)",
                  border: "1px solid color-mix(in oklab, var(--danger) 28%, transparent)",
                  borderRadius: 12, color: "var(--danger)" }}>
                  This is a PLACEHOLDER URL. A placeholder is not a citation and is dropped before any
                  weighting — without that rule a first-party weight on a URL that does not exist would
                  hand a real project confidence 3 on the strength of nothing.</p>`}
              ${s.excerpt && html`
                <blockquote style=${{ margin: 0, padding: "11px 14px", background: "var(--muted)",
                  borderLeft: "2px solid var(--primary)", borderRadius: "0 10px 10px 0",
                  fontSize: 16, lineHeight: "24px" }}>${s.excerpt}</blockquote>`}
              <div style=${{ display: "grid", gap: 7 }}>
                <span style=${{ fontSize: 12, fontWeight: 500, textTransform: "uppercase",
                                letterSpacing: "0.08em", color: "var(--muted-foreground)" }}>supports</span>
                <div style=${{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                  ${fields.map((name) => html`
                    <span key=${name} style=${chip("--success")} title=${quotes[name] || ""}>
                      ${name}${quotes[name] ? " ❝" : ""}</span>`)}
                  ${fields.length === 0 && html`<span style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>nothing</span>`}
                </div>
                ${s.unconfirmed_fields && html`
                  <span style=${{ fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--warning)" }}>
                    not quotable, kept as 待确认: ${s.unconfirmed_fields}</span>`}
                ${Object.keys(quotes).length > 0 && html`
                  <span style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
                    ❝ marks a field with its own recorded sentence; hover the chip to read it.</span>`}
              </div>
            </div>
          <//>`;
      })}
      ${more}
    </div>`;
}

/* ---- Map ----------------------------------------------------------------- */

/* In `views-map.js`. */

/* ---- Operations views ---------------------------------------------------- */

/* Crawl one queued article.
 *
 * Two-step rather than the typed-command-name confirmation `sync` uses. That
 * ceremony is proportionate to 25 LLM calls and absurd for one; a click, then a
 * confirm, is the same guarantee at the right size — a stray click still cannot
 * spend anything. The server-side rule is unchanged: it still requires the
 * confirmation string, and this supplies it only after the operator has said yes.
 */
function dupeLabel(dupes, ids) {
  const key = ids.join("-");
  const found = (dupes.group_evidence || []).find((g) => g.ids.join("-") === key);
  return found ? found.label : "";
}

/* One suspected duplicate group, as a reading rather than an action.
 *
 * It used to carry the merge: a radio to pick the survivor, the typed-name
 * confirmation, and a POST to /api/run. Folding rows is a CLI job now
 * (`tracker duplicates`, then `tracker merge`), so what is left is the part a
 * reader needs — that these rows may be one campus, how much capacity is claimed
 * twice between them, and *why* the backend raised the pair.
 *
 * Keeping the panel rather than deleting it with the button is deliberate. The
 * capex totals above it are the reason it is on this page at all: a duplicate is
 * how a number gets counted twice, and a reader looking at a total deserves to
 * know one is suspected even though this page cannot fix it. */
function DuplicateGroup({ ids, byId, evidence, label }) {
  const rows = ids.map((id) => byId[id]).filter(Boolean);

  // A row missing from `byId` means the dataset is older than the group.
  if (rows.length < 2) return null;
  const mw = rows.reduce((sum, p) => sum + (p.mw_planned || 0), 0);

  return html`
    <div style=${{ borderTop: "1px solid var(--border)", padding: "14px 20px", display: "grid", gap: 10 }}>
      <div style=${{ display: "flex", flexWrap: "wrap", gap: "4px 12px", alignItems: "baseline" }}>
        <span style=${{ fontSize: 13, fontWeight: 600 }}>
          ${rows[0].city || rows[0].county || "—"}${rows[0].state ? ", " + rows[0].state : ""}
        </span>
        <span class="dc-num" style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
          ${rows.length} rows · ${Math.round(mw).toLocaleString()} MW claimed between them
        </span>
        ${label && html`<${Badge} variant="outline">${label}<//>`}
      </div>

      ${/* Why each pair was raised, in the backend's own words. "These look similar"
            is not something a reader can check; "both hold tranche horizon-1, a key
            that appears in no other town" is. A group of three is three separate
            questions and one of them is often the wrong one. */ ""}
      ${(() => {
        const lines = [];
        for (let i = 0; i < ids.length; i += 1) {
          for (let j = i + 1; j < ids.length; j += 1) {
            const [a, b] = ids[i] < ids[j] ? [ids[i], ids[j]] : [ids[j], ids[i]];
            const found = (evidence || {})[`${a}-${b}`];
            if (found) lines.push(html`<div key=${`${a}-${b}`}>#${a} + #${b}: ${found.why}</div>`);
          }
        }
        return lines.length > 0 && html`
          <div class="dc-num" style=${{ fontSize: 11.5, color: "var(--muted-foreground)",
                                        display: "grid", gap: 2 }}>${lines}</div>`;
      })()}

      <div style=${{ display: "grid", gap: 0 }}>
        ${rows.map((p) => html`
          <div key=${p.id} class="dc-dupe-row">
            <span class="dc-num" style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>#${p.id}</span>
            <span style=${{ minWidth: 0 }}>
              <span style=${{ fontSize: 13, fontWeight: 500 }} title=${p.company}>${companyName(p)}</span>
              <span style=${{ fontSize: 13, color: "var(--muted-foreground)" }}> — ${p.name}</span>
            </span>
            <span class="dc-num" style=${{ fontSize: 12, textAlign: "right", whiteSpace: "nowrap" }}>
              ${p.mw_planned == null ? "—" : Math.round(p.mw_planned).toLocaleString() + " MW"}
            </span>
            <span style=${chip(PHASE_TOKEN[p.phase] || "--muted-foreground")}>${p.phase}</span>
            <span class="dc-num" style=${{ fontSize: 12, color: "var(--muted-foreground)", whiteSpace: "nowrap" }}
                  title=${`${p.n_sources} citation(s), last updated ${String(p.updated_at).slice(0, 10)}`}>
              ${p.n_sources} src · ${String(p.updated_at).slice(0, 10)}
            </span>
          </div>`)}
      </div>

    </div>`;
}

/* The buyer-position twin of InsightPanel: streamed from the capex overview
 * endpoint, cut at the sentinel server-side, cached by content so re-hovering a
 * buyer whose data has not moved is free. Same honesty framing — a model's
 * reading, never stored, never evidence. */
function CapexInsight({ posKey, allowAi, aiOff }) {
  const [state, setState] = useState({ status: "idle", text: "" });

  useEffect(() => {
    if (!allowAi) { setState({ status: "unavailable", text: "" }); return; }
    const controller = new AbortController();
    setState({ status: "writing", text: "" });
    apiStream("/api/capex/overview/stream", { key: posKey, confirm: "overview" }, (event) => {
      if (event.type === "text") {
        setState((s) => ({ ...s, status: "writing", text: s.text + event.text }));
      } else if (event.type === "end") {
        setState((s) => ({ status: "done", text: event.text || s.text,
                           model: event.model, cached: event.cached }));
      } else if (event.type === "error") {
        setState((s) => ({ ...s, status: "failed", error: event.error }));
      }
    }, controller.signal).catch((e) => {
      if (e.name !== "AbortError") setState({ status: "failed", text: "", error: e.message });
    });
    return () => controller.abort();
  }, [posKey, allowAi]);

  const streaming = state.status === "writing";
  const shown = useTypewriter(state.text, streaming);
  const visible = state.text.slice(0, shown);
  const body = visible.trim()
    ? renderMarkdown(streaming ? tidyPartialMarkdown(visible) : visible)
    : null;

  return html`
    <section class="dc-ai" aria-label="Model-written reading of this buyer" style=${{ marginTop: 10 }}>
      <div class="dc-ai-head">
        <span class="dc-ai-spark" aria-hidden="true">✦</span>
        <span class="dc-ai-label">AI reading</span>
        ${streaming && html`<span class="dc-ai-dots" aria-live="polite" aria-label="writing"><i /><i /><i /></span>`}
      </div>
      ${state.status === "unavailable" && html`
        <p class="dc-ai-quiet">${aiOff || "The AI panels are not available here."}</p>`}
      ${state.status === "failed" && html`<p class="dc-ai-quiet">${state.error}</p>`}
      ${streaming && !body && html`
        <div class="dc-ai-wait" aria-hidden="true">
          ${[92, 70].map((w) => html`<span key=${w} style=${{ width: w + "%" }} />`)}
        </div>`}
      ${body && html`
        <div class=${"dc-ai-body is-open" + (streaming ? " is-writing" : "")}>${body}</div>`}
      ${body && !streaming && html`
        <div class="dc-ai-foot">
          <span>Written by a model from the table's own rows — not stored, not evidence.</span>
        </div>`}
    </section>`;
}

/* The hover card: instant deterministic facts on top, the model's reading
 * streaming underneath. Fixed-position like QuotePopover, but interactive —
 * the reader can mouse into it, so it holds itself open. */
function CapexHoverCard({ hover, position, allowAi, aiOff, onHold, onRelease }) {
  if (!hover || !position) return null;
  const facts = [
    [`${position.projects}`, position.projects === 1 ? "site" : "sites"],
    position.self_built > 0 && [`${position.self_built}`, "attributed from ownership"],
    position.mw_duplicate_skipped > 0 &&
      [`${Math.round(position.mw_duplicate_skipped).toLocaleString()} MW`, "set aside as duplicates"],
    position.investment_excluded_usd > 0 &&
      [fmtUSD(position.investment_excluded_usd), "claimed, never confirmed"],
    position.investment_out_of_scope_usd > 0 &&
      [fmtUSD(position.investment_out_of_scope_usd), "a programme's, not this site's"],
  ].filter(Boolean);
  return html`
    <div class="dc-pop" onMouseEnter=${onHold} onMouseLeave=${onRelease}
         style=${{ position: "fixed", zIndex: 70, left: hover.x, top: hover.y,
                   width: "min(430px, 88vw)", maxHeight: "62vh", overflowY: "auto",
                   padding: "13px 15px", background: "var(--surface)",
                   border: "1px solid var(--border)", borderRadius: 14,
                   boxShadow: "var(--shadow-pop)" }}>
      <div style=${{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>${position.customer}</div>
      <div style=${{ display: "flex", flexWrap: "wrap", gap: "4px 16px" }}>
        ${facts.map(([big, label]) => html`
          <div key=${label} style=${{ display: "grid" }}>
            <span class="dc-num" style=${{ fontSize: 15, fontWeight: 600 }}>${big}</span>
            <span style=${{ fontSize: 10.5, color: "var(--muted-foreground)" }}>${label}</span>
          </div>`)}
      </div>
      <${CapexInsight} posKey=${position.key} allowAi=${allowAi} aiOff=${aiOff} />
      <div style=${{ marginTop: 8, fontSize: 10.5, color: "var(--muted-foreground)" }}>
        click any number in the row to see the sites it is made of
      </div>
    </div>`;
}

/* The breakdown under a clicked cell.
 *
 * One component, seven views, because "8 sites", "$185B" and "MW at risk" are
 * three different questions and one generic site list answers none of them well.
 * Every figure here is a stored per-project value — the panel never sums, so a
 * reader adding the rows up must arrive at the cell they clicked. Where they
 * cannot (a site with no cited capacity), the row says so instead of showing a
 * zero that would balance the arithmetic and misstate the world. */
function CapexBreakdown({ position, col, byId, bucket, grain, onOpenProject }) {
  const sites = (position.project_ids || []).map((id) => byId[id]).filter(Boolean);
  const skipped = (position.duplicate_skipped_ids || []).map((id) => byId[id]).filter(Boolean);
  const yearOf = (s) => (s.expected_online ? String(s.expected_online).slice(0, 4) : null);
  const quarterOf = (s) => {
    if (!s.expected_online) return null;
    const m = Number(String(s.expected_online).slice(5, 7));
    return `${String(s.expected_online).slice(0, 4)}Q${Math.floor((m - 1) / 3) + 1}`;
  };

  const label = { fontFamily: "var(--font-mono)", fontSize: 10.5, textTransform: "uppercase",
                  letterSpacing: "0.08em", color: "var(--muted-foreground)", margin: "8px 0 4px" };
  const row = { display: "flex", flexWrap: "wrap", gap: "2px 10px", alignItems: "baseline" };
  const idTag = { color: "var(--muted-foreground)", fontSize: 11 };
  const where = (s) => `${s.city || s.county || "?"}, ${s.state}`;

  // A clickable site line: opens the project's own drawer, so the drill-down
  // bottoms out at the citations rather than at another aggregate.
  const site = (s, extra) => html`
    <div key=${s.id} style=${{ ...row, cursor: "pointer" }}
         onClick=${() => onOpenProject && onOpenProject(s)}
         title="open this project's citations">
      <span class="dc-num" style=${idTag}>#${s.id}</span>
      <span style=${{ fontWeight: 600 }}>${companyName(s)} — ${s.name}</span>
      <span style=${{ color: "var(--muted-foreground)" }}>${where(s)}</span>
      ${extra}
    </div>`;

  const mw = (v) => v ? Math.round(v).toLocaleString() + " MW" : null;
  const missing = (text) => html`<span class="dc-v dc-v--missing">${text}</span>`;

  let heading = "";
  let body = null;

  if (col === "sites") {
    heading = `every site counted for ${position.customer}`;
    body = sites
      .slice()
      .sort((a, b) => (b.mw_planned || 0) - (a.mw_planned || 0))
      .map((s) => site(s, html`
        <span class="dc-num">${mw(s.mw_planned) || missing("unsized")}</span>
        <span style=${{ color: "var(--muted-foreground)" }}>${s.phase}</span>
        ${s.expected_online && html`
          <span style=${{ color: "var(--muted-foreground)" }}>online ${yearOf(s)}</span>`}`));
  } else if (col === "planned" || col === "running") {
    const field = col === "planned" ? "mw_planned" : "mw_built";
    const have = sites.filter((s) => s[field]).sort((a, b) => b[field] - a[field]);
    const without = sites.filter((s) => !s[field]);
    const top = have.length ? have[0][field] : 0;
    heading = col === "planned"
      ? `planned capacity, site by site — adds to ${Math.round(position.mw_planned).toLocaleString()} MW`
      : `capacity a source says is running — adds to ${Math.round(position.mw_built).toLocaleString()} MW`;
    body = html`
      ${have.map((s) => site(s, html`
        <span class="dc-num" style=${{ fontWeight: 600 }}>${mw(s[field])}</span>
        <span aria-hidden="true" style=${{ display: "inline-block", height: 6, borderRadius: 3,
              minWidth: 2, width: Math.max(2, Math.round((s[field] / top) * 90)) + "px",
              background: "var(--chart-2)" }}></span>`))}
      ${without.length > 0 && html`
        <div style=${{ ...label, marginTop: 8 }}>
          ${without.length} site(s) contribute nothing to this figure</div>
        ${without.map((s) => site(s, missing(
          col === "planned" ? "no cited capacity" : "nothing cited as running")))}`}`;
  } else if (col === "money") {
    const have = sites.filter((s) => s.investment_usd)
      .sort((a, b) => b.investment_usd - a.investment_usd);
    const without = sites.filter((s) => !s.investment_usd);
    heading = "investment, site by site — only figures a source confirmed are summed";
    body = html`
      ${have.map((s) => {
        const why = (s.unconfirmed_because || {}).investment_usd;
        return site(s, html`
          <span class="dc-num" style=${{ fontWeight: 600,
                ...(why ? { color: "var(--muted-foreground)" } : {}) }}>
            ${fmtUSD(s.investment_usd)}</span>
          ${why && html`<span style=${chip("--warning")} title=${why}>claimed, not counted</span>`}`);
      })}
      ${without.length > 0 && html`
        <div style=${{ ...label, marginTop: 8 }}>${without.length} site(s) with no cited investment</div>
        ${without.map((s) => site(s, missing("nobody has said")))}`}`;
  } else if (col === "risk") {
    const atRisk = sites.filter((s) => (s.risks || []).some((r) => r.status === "open"));
    heading = "what is obstructing this buyer's sites";
    body = atRisk.length === 0
      ? html`<div style=${{ color: "var(--muted-foreground)" }}>no open obstacle on any counted site</div>`
      : atRisk.map((s) => html`
        <div key=${s.id} style=${{ marginBottom: 6 }}>
          ${site(s, html`<span class="dc-num">${mw(s.mw_planned) || missing("unsized")}</span>`)}
          ${(s.risks || []).filter((r) => r.status === "open").map((r, i) => html`
            <div key=${i} style=${{ paddingLeft: 18, fontSize: 12, display: "flex",
                  flexWrap: "wrap", gap: "2px 8px", alignItems: "baseline" }}>
              <span style=${chip(r.severity === "blocking" ? "--danger" : "--warning")}>
                ${r.category}/${r.severity}</span>
              <span style=${{ color: "var(--muted-foreground)" }}>${r.summary}</span>
            </div>`)}
        </div>`);
  } else if (col === "delays") {
    /* `delays` rather than a scan of `events`: the index that feeds this view
       carries the slipped dates and not the whole history, because the whole
       history of four hundred projects is a megabyte this page never draws. */
    const slipped = sites.filter((s) => (s.delays || []).length > 0);
    heading = "sites whose expected online date has moved later";
    body = slipped.length === 0
      ? html`<div style=${{ color: "var(--muted-foreground)" }}>no recorded slip on any counted site</div>`
      : slipped.map((s) => html`
        <div key=${s.id} style=${{ marginBottom: 6 }}>
          ${site(s, s.expected_online
            ? html`<span class="dc-num">now online ${yearOf(s)}</span>` : null)}
          ${(s.delays || []).map((e, i) => html`
            <div key=${i} style=${{ paddingLeft: 18, fontSize: 12, color: "var(--muted-foreground)" }}>
              ${e.description}</div>`)}
        </div>`);
  } else if (col === "bucket") {
    const inBucket = sites.filter((s) =>
      (grain === "quarter" ? quarterOf(s) : yearOf(s)) === bucket && s.mw_planned);
    heading = `capacity dated ${bucket} — a site contributes only if it cites both a capacity and a date`;
    body = inBucket.length === 0
      ? html`<div style=${{ color: "var(--muted-foreground)" }}>
          nothing this buyer holds is dated ${bucket}</div>`
      : inBucket.sort((a, b) => b.mw_planned - a.mw_planned).map((s) => site(s, html`
          <span class="dc-num" style=${{ fontWeight: 600 }}>${mw(s.mw_planned)}</span>
          <span style=${{ color: "var(--muted-foreground)" }}>
            online ${String(s.expected_online)}</span>
          <span style=${{ color: "var(--muted-foreground)" }}>${s.phase}</span>`));
  }

  return html`
    <div style=${{ display: "grid", gap: 3, fontSize: 12.5, padding: "2px 0 6px" }}>
      <div style=${label}>${heading}</div>
      ${body}
      ${col === "sites" && skipped.length > 0 && html`
        <div style=${{ color: "var(--muted-foreground)" }}>
          <div style=${label}>set aside as suspected duplicates — not counted anywhere above</div>
          ${skipped.map((s) => html`
            <div key=${s.id} style=${row}>
              <span class="dc-num" style=${{ fontSize: 11 }}>#${s.id}</span>
              <span>${companyName(s)} — ${s.name}</span>
              <span class="dc-num">${mw(s.mw_planned) || "unsized"}</span>
            </div>`)}
        </div>`}
      <div style=${{ fontSize: 10.5, color: "var(--muted-foreground)", marginTop: 4 }}>
        click any site to open its page
      </div>
    </div>`;
}

/* The rollup arrives on its own request, and this is the wait.
 *
 * It used to be a key on `/api/dataset`, which meant every visit to every other
 * view paid 304ms for a rollup it does not draw — three quarters of the whole
 * payload's build time for one view of six. Fetched here instead, with the wait
 * shown rather than hidden: a skeleton in the shape of what is coming, because a
 * blank card for half a second reads as "there is nothing here". */
function CapexView({ data, allowAi, aiOff, onOpen }) {
  const [capex, setCapex] = useState(null);
  const [failed, setFailed] = useState(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setFailed(null);
    api("/api/capex")
      .then((payload) => { if (!cancelled) setCapex(payload); })
      .catch((err) => { if (!cancelled) setFailed(err.message || "could not read the rollup"); })
    return () => { cancelled = true; };
  }, [attempt]);

  if (failed) {
    return html`
      <div class="dc-view dc-rise" style=${{ display: "grid", gap: 16, padding: "22px 26px 60px" }}>
        <${Alert} variant="danger"><div>
          <div class="mrd-alert-title">The rollup could not be read</div>
          <div class="mrd-alert-desc">
            ${failed}${" "}
            <button type="button" class="dc-intro-toggle"
                    onClick=${() => setAttempt((n) => n + 1)}>try again</button>
          </div>
        </div><//>
      </div>`;
  }
  if (!capex) {
    return html`
      <div class="dc-view dc-rise" style=${{ display: "grid", gap: 16, padding: "22px 26px 60px" }}
           aria-busy="true">
        <${Skeleton} className="mrd-shimmer" style=${{ height: 38, maxWidth: 520 }} />
        <${Skeleton} className="mrd-shimmer" style=${{ height: 104 }} />
        <${Skeleton} className="mrd-shimmer" style=${{ height: 320 }} />
        <${Skeleton} className="mrd-shimmer" style=${{ height: 180 }} />
      </div>`;
  }
  return html`<${CapexBody} data=${data} capex=${capex} allowAi=${allowAi} aiOff=${aiOff} onOpen=${onOpen} />`;
}

function CapexBody({ data, capex, allowAi, aiOff, onOpen }) {
  const cover = capex.coverage;
  const dupes = capex.duplicates;
  const byId = useMemo(
    () => Object.fromEntries(data.projects.map((p) => [p.id, p])), [data.projects]);
  const reviewRef = useRef(null);

  // Which periods get a column is a judgement — years as a continuous range so a
  // gap year shows as an empty column, quarters data-only — so the server computes
  // it (capex.year_columns) and this component only renders it.
  const [grain, setGrain] = useState("year");
  const buckets = grain === "quarter"
    ? (capex.quarter_columns || [])
    : (capex.year_columns || []).map(String);
  const bucketOf = (p, b) =>
    grain === "quarter" ? (p.mw_by_quarter || {})[b] : p.mw_by_year[b];
  const attributed = Math.round((cover.attributed_pct / 100) * cover.projects);
  // Sums of server-sent disclosures — arithmetic, not a judgement of our own.
  const skippedMW = capex.positions.reduce((t, p) => t + (p.mw_duplicate_skipped || 0), 0);
  const excludedUSD = capex.positions.reduce((t, p) => t + (p.investment_excluded_usd || 0), 0);
  const outOfScopeUSD = capex.positions.reduce(
    (t, p) => t + (p.investment_out_of_scope_usd || 0), 0);
  // Which kind of megawatt each stored capacity is. The server counts these; the
  // share is the only arithmetic done here.
  const bases = capex.basis_census || {};
  const basesTotal = Object.values(bases).reduce((t, n) => t + n, 0);
  const basisUnrecorded = bases[capex.basis_unrecorded_key || "unrecorded"] || 0;
  const programmes = capex.programme_figures || [];

  const num = (v, suffix = "") =>
    v ? Math.round(v).toLocaleString() + suffix : html`<span class="dc-v dc-v--missing">—</span>`;

  // Headline sums of server-sent values — arithmetic only, per the rule that the
  // browser never computes a judgement of its own.
  const totalPlanned = capex.positions.reduce((t, p) => t + (p.mw_planned || 0), 0);
  // Bars scale to the biggest row, not to the total — see `ShareBar`.
  const maxPlanned = capex.positions.reduce((m, p) => Math.max(m, p.mw_planned || 0), 0);
  const totalBuilt = capex.positions.reduce((t, p) => t + (p.mw_built || 0), 0);
  const totalUSD = capex.positions.reduce((t, p) => t + (p.investment_usd || 0), 0);
  const skippedUSD = capex.positions.reduce(
    (t, p) => t + (p.investment_duplicate_skipped_usd || 0), 0);
  const gw = (mw) => mw >= 1000
    ? `${(mw / 1000).toLocaleString(undefined, { maximumFractionDigits: 1 })} GW`
    : `${Math.round(mw).toLocaleString()} MW`;
  const groupHead = {
    fontSize: 10, fontFamily: "var(--font-mono)", fontWeight: 500,
    textTransform: "uppercase", letterSpacing: "0.08em",
    color: "var(--muted-foreground)", textAlign: "center",
    padding: "8px 8px 0", whiteSpace: "nowrap",
  };
  /* The qualifications this table carries, in column order, each with the
   * columns it attaches to. Only the ones that actually apply to this dataset
   * are built, so a clean database shows no markers rather than five notes
   * saying nothing happened. */
  const notes = [
    { key: "floor", cols: ["planned", "running", "confirmed $"],
      body: html`<span><b>Every number here is a minimum.</b>${" "}If nobody has said how big a
        project is, it counts as zero — so a buyer really has at least this much, usually
        more.</span>` },
    { key: "attribution", cols: ["buyer"],
      body: html`<span>We can name a buyer for ${Math.round(cover.attributed_pct)}% of projects:
        ${" "}${Math.round(cover.named_tenant_pct)}% because a source said so, and
        ${" "}${Math.round(cover.self_built_pct)}% worked out from who owns the site — those are
        marked <b>*</b>. Biggest first, with the "(no named customer)" row pinned to the bottom; it is a
        leftover, not a buyer.</span>` },
    { key: "money", cols: ["confirmed $"],
      body: html`<span><b>Trust the megawatts before the dollars.</b>${" "}This column sums only
        figures some source confirmed for that site.
        ${excludedUSD > 0 && html`<span>${" "}${fmtUSD(excludedUSD)} more was claimed but never
        confirmed — usually a headline number for a whole programme ("OpenAI's $500 billion
        Stargate") attached to one site — and is excluded and disclosed, not summed.</span>`}
        ${outOfScopeUSD > 0 && html`<span>${" "}A further ${fmtUSD(outOfScopeUSD)} is quoted
        correctly and is not this site's money: the article calls it a programme, a region's
        economic impact, or the operator's whole estate. Also excluded.</span>`}
        ${" "}Open a project to see which of its numbers are flagged.</span>` },
    basesTotal > 0 && basisUnrecorded > 0 && { key: "basis", cols: ["planned", "running"],
      body: html`<span><b>Not every megawatt is the same megawatt.</b>${" "}A campus can be quoted
        as its computing load, as the whole site's power draw, or as a nearby power plant's
        rating — three numbers 30% or more apart.
        ${" "}${Math.round((basisUnrecorded / basesTotal) * 100)}% of the stored capacities
        (${basisUnrecorded.toLocaleString()} of ${basesTotal.toLocaleString()}) do not record
        which, so those are not comparable with the ones that do. A figure marked in the table
        above is one the article measured differently.</span>` },
    programmes.length > 0 && { key: "programme", cols: ["confirmed $"],
      body: html`<span><b>${programmes.length}
        ${programmes.length === 1 ? "figure" : "figures"} may be a programme, not a site.</b>
        ${" "}The same amount stands as the cost of several of one operator's campuses at once,
        which a single site's cost cannot be:
        ${" "}${programmes.slice(0, 4).map((f, i) => html`<span key=${f.operator + f.investment_usd}
          >${i > 0 ? ", " : ""}${f.operator} ${fmtUSD(f.investment_usd)} on ${f.sites} sites</span>`)}${programmes.length > 4 ? `, and ${programmes.length - 4} more` : ""}.
        ${" "}These are still counted above — correcting one is a person's call.</span>` },
  ].filter(Boolean);

  /* column name -> the note numbers on it, so a heading can carry more than one. */
  const noteMarks = {};
  notes.forEach((n, i) => n.cols.forEach((c) => {
    (noteMarks[c] = noteMarks[c] || []).push(i + 1);
  }));

  const head = (label, why, align) => {
    const marks = noteMarks[label] || [];
    return html`
      <${TableHead} align=${align}>
        <span title=${why}>${label}</span>${marks.length
          ? html`<sup style=${{ marginLeft: 2, fontSize: 9, fontWeight: 400,
                                color: "var(--muted-foreground)" }}
                      title=${`see note ${marks.join(" and ")} below the table`}
                  >${marks.join(",")}</sup>`
          : null}
      <//>`;
  };

  // Every number in this table opens. `open` is {key, col}: which buyer, and
  // which column the reader clicked — because "8 sites" and "$185B" and "MW at
  // risk" want three different breakdowns, and showing one generic list for all
  // of them is how a drill-down becomes decoration. Clicking a second column on
  // the same row switches the view; clicking the same one closes it.
  const [open, setOpen] = useState(null);
  const isOpen = (p, col) => open && open.key === p.key && open.col === col;
  const toggle = (p, col) => setOpen(isOpen(p, col) ? null : { key: p.key, col });
  // A cell that opens something. Deliberately not a <button>: it must not break
  // the numeric alignment the whole table depends on.
  const openable = (p, col, title) => ({
    style: { textAlign: "right", cursor: "pointer",
             ...(isOpen(p, col) ? { background: "var(--accent)" } : {}) },
    title,
    onClick: () => toggle(p, col),
  });
  const [hover, setHover] = useState(null);
  const hoverTimer = useRef(null);
  const leaveTimer = useRef(null);
  useEffect(() => () => { clearTimeout(hoverTimer.current); clearTimeout(leaveTimer.current); }, []);
  const startHover = (event, p) => {
    clearTimeout(hoverTimer.current);
    clearTimeout(leaveTimer.current);
    const r = event.currentTarget.getBoundingClientRect();
    const W = 430, H = 280;
    const below = r.bottom + H + 16 < window.innerHeight;
    const coords = {
      key: p.key,
      x: Math.max(10, Math.min(r.left, window.innerWidth - W - 12)),
      y: below ? r.bottom + 6 : Math.max(10, r.top - H - 6),
    };
    hoverTimer.current = setTimeout(() => setHover(coords), 450);
  };
  const endHover = () => {
    clearTimeout(hoverTimer.current);
    leaveTimer.current = setTimeout(() => setHover(null), 250);
  };
  const holdHover = () => clearTimeout(leaveTimer.current);
  const hovered = hover === null ? null : capex.positions.find((p) => p.key === hover.key);

  return html`
    <div class="dc-view dc-rise" style=${{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16,
                     padding: "22px 26px 60px" }}>
      <${Eyebrow} figure="fig. 03 — capex" title="Who is actually paying for it">
        Each row is one ${html`<b>buyer</b>`} — the company all that capacity is ultimately for, which is
        often not the company on the building: Meta builds its own campuses, OpenAI mostly rents from
        developers like Crusoe. Read a row left to right: how many sites, how much capacity is planned
        and already running, the confirmed money behind it, and when the megawatts are expected to
        arrive. ${html`<b>*</b>`} means the buyer was worked out from who owns the site, because no
        source named a tenant. ${html`<b>Every number here opens</b>`} — click any figure in a row and
        it breaks down into the sites that make it up, and clicking a site opens its citations. Hover a
        buyer's name for a model's short reading of the position.
      <//>

      ${/* The page in five numbers, before any column has to be decoded. */ ""}
      <${Card}>
        <div class="dc-capex-cover">
          ${[[gw(totalPlanned), "planned or building",
              "capacity in the pipeline across every buyer below; a project nobody has sized counts zero"],
             [gw(totalBuilt), "already running",
              "megawatts a source says are energised and serving"],
             [fmtUSD(totalUSD) || "$0", "confirmed spend",
              "only figures a source confirmed for that specific site"],
             [fmtUSD(excludedUSD + skippedUSD) || "$0", "claimed, not counted",
              "programme-wide totals and duplicate rows — disclosed below, never summed"],
             [`${Math.round(cover.attributed_pct)}%`, "have a named buyer",
              "the rest sit in the bottom row as capacity nobody has claimed"],
            ].map(([big, label, why]) => html`
            <div key=${label} class="dc-kpi">
              <span class="dc-kpi-value dc-num">${big}</span>
              <span class="dc-kpi-label">${label}</span>
              <span class="dc-kpi-why" title=${why}>${why}</span>
            </div>`)}
        </div>
      <//>

      ${dupes.groups.length > 0 && html`
        <${Alert} variant="warning">
          <div>
            <div class="mrd-alert-title">
              ${dupes.groups.length === 1
                ? "One campus is stored more than once"
                : `${dupes.groups.length} campuses are stored more than once`}
            </div>
            <div class="mrd-alert-desc">
              One campus usually has a builder, a landowner and an occupier, and each name a source
              picks becomes its own row. This table counts one row per suspected campus and sets
              ${" "}${Math.round(skippedMW).toLocaleString()} MW aside — skipped, not merged, so the
              rows are still there.
              ${" "}
              <button type="button" class="dc-link"
                      onClick=${() => reviewRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })}>
                See them below
              </button>; merging them into one row is done by whoever maintains the tracker,
              not from this page.
            </div>
          </div>
        <//>`}

      <${Card}>
        <div style=${{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "8px 14px",
                       padding: "14px 20px 0" }}>
          <span style=${{ fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--muted-foreground)" }}>
            pipeline by
          </span>
          <div class="dc-seg" style=${{ padding: 3 }}>
            ${[["year", "year"], ["quarter", "quarter"]].map(([key, label]) => html`
              <button key=${key} type="button" class="dc-seg-btn" aria-pressed=${grain === key}
                      onClick=${() => setGrain(key)}>${label}</button>`)}
          </div>
          ${grain === "quarter" && html`
            <span style=${{ fontSize: 12, color: "var(--warning)" }}>
              a shape, not a schedule — ${Math.round(capex.date_precision?.year_only_pct || 0)}% of
              dated projects land on 1 January, which is where "sometime in 2027" normalises to
            </span>`}
        </div>
        <div style=${{ minWidth: 0 }}>
          <${Table} density="compact">
            <${TableHeader}>
              ${/* Group row first: the year columns mean nothing until the reader
                    knows they are megawatts arriving. Raw <th> so colSpan is
                    guaranteed to survive; the real column row stays Meridian. */ ""}
              <tr>
                <th colSpan=${2}></th>
                <th colSpan=${2} style=${groupHead}>capacity, MW</th>
                <th></th>
                <th colSpan=${buckets.length} style=${groupHead}>MW arriving, by ${grain}</th>
                <th colSpan=${3} style=${groupHead}>trouble</th>
              </tr>
              <${TableRow}>
                ${head("buyer", "the company the capacity is ultimately for")}
                ${head("sites", "projects attributed to this buyer", "right")}
                ${head("planned", "capacity a source states is planned or building", "right")}
                ${head("running", "energised and serving today", "right")}
                ${head("confirmed $", "investment some source confirmed for that specific site", "right")}
                ${buckets.map((b) => html`
                  <${TableHead} key=${b} align="right">
                    <span title=${`planned MW expected online in ${b}`}>${b}</span><//>`)}
                ${head("MW at risk", "planned MW on projects with an open obstacle", "right")}
                ${head("delays", "projects whose online date has moved later", "right")}
                ${head("biggest obstacle", "the most severe open obstacle across this buyer's sites")}
              <//>
            <//>
            <${TableBody}>
              ${capex.positions.map((p, i) => {
                const residual = p.key === "";
                if (!p.projects) {
                  // A buyer whose every row was set aside as a suspected duplicate.
                  // A rank of dashes here read as broken data; say what happened.
                  return html`
                    <tr key=${p.key || "__none"} style=${{ color: "var(--muted-foreground)" }}>
                      <td class="dc-cell dc-cell--wide">
                        <span style=${{ fontSize: 13 }}>${p.customer}</span></td>
                      <td colSpan=${7 + buckets.length} style=${{ fontSize: 12, padding: "6px 10px" }}>
                        nothing counted — ${Math.round(p.mw_duplicate_skipped).toLocaleString()} MW${" "}
                        ${p.investment_duplicate_skipped_usd
                          ? `and ${fmtUSD(p.investment_duplicate_skipped_usd)} `
                          : ""}set aside as duplicate rows of a campus counted above
                      </td>
                    </tr>`;
                }
                const anyOpen = open && open.key === p.key;
                return html`
                  <tr key=${p.key || "__none"} class=${i < 12 ? "dc-enter" : undefined}
                      style=${{ ...(i < 12 ? { "--i": i } : {}),
                                ...(residual ? { color: "var(--muted-foreground)" } : {}) }}>
                    <td class="dc-cell dc-cell--wide" style=${{ cursor: "pointer" }}
                        title="click for every site counted for this buyer"
                        onClick=${() => toggle(p, "sites")}
                        onMouseEnter=${(e) => startHover(e, p)}
                        onMouseLeave=${endHover}>
                      <span aria-hidden="true" style=${{ color: "var(--muted-foreground)",
                            fontSize: 10, marginRight: 5 }}>${anyOpen ? "▾" : "▸"}</span>
                      <span style=${{ fontWeight: residual ? 400 : 600, fontSize: 13 }}>${p.customer}</span>
                      ${p.self_built > 0 && html`
                        <span title=${`${p.self_built} of ${p.projects} attributed from ownership rather than a cited tenant`}
                              style=${{ color: "var(--muted-foreground)" }}>
                          ${p.self_built === p.projects ? " *" : ` (${p.self_built}*)`}</span>`}
                    </td>
                    <td class="dc-num" ...${openable(p, "sites", "the sites behind this count")}>
                      ${p.projects}</td>
                    <td class="dc-num" ...${openable(p, "planned", "which sites make up this capacity")}
                        style=${{ textAlign: "right", fontWeight: 600, cursor: "pointer", minWidth: 92,
                                  ...(isOpen(p, "planned") ? { background: "var(--accent)" } : {}) }}>
                      ${num(p.mw_planned)}
                      <${ShareBar} value=${p.mw_planned} max=${maxPlanned}
                        title=${`${Math.round(((p.mw_planned || 0) / (totalPlanned || 1)) * 100)}% of the ${gw(totalPlanned)} on this page`} />
                    </td>
                    <td class="dc-num" ...${openable(p, "running", "which sites are actually running")}>
                      ${num(p.mw_built)}</td>
                    <td class="dc-num" ...${openable(p, "money", "the investment figure site by site")}
                        style=${{ textAlign: "right", whiteSpace: "nowrap", cursor: "pointer",
                                  ...(isOpen(p, "money") ? { background: "var(--accent)" } : {}) }}>
                      ${p.investment_usd ? fmtUSD(p.investment_usd) : html`<span class="dc-v dc-v--missing">—</span>`}
                      ${p.investment_excluded_usd > 0 && html`<span
                            title="claimed by a source but confirmed by none — usually a programme-wide total quoted in an article about one site; disclosed, never summed"
                            style=${{ color: "var(--muted-foreground)", fontWeight: 400, fontSize: 11 }}>
                          ${" "}+${fmtUSD(p.investment_excluded_usd)} claimed</span>`}
                    </td>
                    ${buckets.map((b) => html`
                      <td key=${b} class="dc-num"
                          style=${{ textAlign: "right", cursor: "pointer",
                                    ...(open && open.key === p.key && open.col === "bucket:" + b
                                        ? { background: "var(--accent)" } : {}) }}
                          title=${`which sites land in ${b}`}
                          onClick=${() => toggle(p, "bucket:" + b)}>
                        ${num(bucketOf(p, b))}</td>`)}
                    <td class="dc-num" ...${openable(p, "risk", "what is obstructing these sites")}
                        style=${{ textAlign: "right", cursor: "pointer",
                                  color: p.mw_at_risk ? "var(--warning)" : undefined,
                                  ...(isOpen(p, "risk") ? { background: "var(--accent)" } : {}) }}>
                      ${num(p.mw_at_risk)}</td>
                    <td class="dc-num" ...${openable(p, "delays", "which sites have slipped")}>
                      ${p.slipped || ""}</td>
                    <td style=${{ fontSize: 12, whiteSpace: "nowrap", cursor: "pointer" }}
                        title="what is obstructing these sites"
                        onClick=${() => toggle(p, "risk")}>
                      ${p.worst_open_risk
                        ? (() => {
                            const [cat, sev] = p.worst_open_risk.split("/");
                            return html`<span style=${chip(sev === "blocking" ? "--danger" : "--warning")}
                                  title=${`${riskLabel(cat)} — severity: ${sev}`}>
                              ${riskLabel(cat)}${sev === "blocking" ? " · blocking" : ""}</span>`;
                          })()
                        : ""}</td>
                  </tr>
                  ${anyOpen && html`
                    <tr key=${(p.key || "__none") + ":open"}>
                      <td colSpan=${8 + buckets.length}
                          style=${{ padding: "2px 16px 14px", borderTop: "none" }}>
                        <${CapexBreakdown} position=${p}
                          col=${open.col.startsWith("bucket:") ? "bucket" : open.col}
                          bucket=${open.col.startsWith("bucket:") ? open.col.slice(7) : null}
                          grain=${grain} byId=${byId}
                          onOpenProject=${(s) => onOpen && onOpen(s.id)} />
                      </td>
                    </tr>`}`;
              })}
            <//>
          <//>
          ${capex.positions.length === 0 && html`
            <div style=${{ padding: "8px 20px 20px" }}>
              <${EmptyState} variant="dashed" title="Nothing to attribute yet"
                description="Load some projects and this becomes the other axis on them." />
            </div>`}
        </div>

        ${/* Numbered notes, anchored to the columns they qualify.
              These were five paragraphs stacked under the table. Each one is true
              and each one is about a *specific column*, so as prose the reader had
              to hold all five in their head while scanning upward and work out for
              themselves which applied where. A marker in the heading and a
              numbered note below is the ordinary way a table carries a
              qualification, and it costs one character per column.

              `notes` is built above so the heading markers and this list cannot
              disagree about the numbering. */ ""}
        <div style=${{ padding: "12px 20px 16px", borderTop: "1px solid var(--border)",
                       display: "grid", gap: 7, fontSize: 12, lineHeight: "18px",
                       color: "var(--muted-foreground)" }}>
          ${notes.map((n, i) => html`
            <div key=${n.key} id=${`capex-note-${i + 1}`}
                 style=${{ display: "grid", gridTemplateColumns: "18px minmax(0,1fr)", gap: 6 }}>
              <span class="dc-num" style=${{ fontSize: 11, color: "var(--muted-foreground)" }}
                >${i + 1}</span>
              <span>${n.body}</span>
            </div>`)}
        </div>
      <//>

      <${CapexHoverCard} hover=${hover} position=${hovered} allowAi=${allowAi} aiOff=${aiOff}
        onHold=${holdHover} onRelease=${endHover} />

      <${Card}>
        <${CardHeader}>
          <${CardTitle}>How much of the data this page covers<//>
          <${CardDescription}>We can name a buyer for ${attributed} of ${cover.projects} projects.
            The rest sit in the last row. Worth knowing before you quote a number off this table.<//>
        <//>
        <div class="dc-capex-cover">
          ${[["we know the buyer", cover.attributed_pct, "for the rest, nobody has said who it is for"],
             ["a source named them", cover.named_tenant_pct, "someone wrote down who the tenant is"],
             ["worked out from owner", cover.self_built_pct, "the operator builds for itself, so it is the buyer"],
             ["size is known", cover.with_capacity_pct, "the rest count as zero MW here"],
             ["size and date known", cover.in_timeline_pct, "only these can appear in a year column"],
            ].map(([label, pct, why]) => html`
            <div key=${label} class="dc-kpi">
              <span class="dc-kpi-value dc-num">
                ${Math.round(pct)}%</span>
              <span class="dc-kpi-label">${label}</span>
              <span class="dc-kpi-why" title=${why}>${why}</span>
            </div>`)}
        </div>
      <//>

      ${(capex.shared || []).length > 0 && html`
        <${Card}>
          <${CardHeader}>
            <${CardTitle}>${capex.shared.length} campus${capex.shared.length === 1 ? "" : "es"} name several buyers<//>
            <${CardDescription}>Their sources name more than one company as the tenant and say
              nothing about how the campus divides between them — a lease chain like Oracle and
              OpenAI, or tenants still in talks. None is credited with the whole campus: a tranche
              that names its buyer still counts for that buyer, and the rest is in "${capex.unattributed}"
              above. Splitting it evenly would invent a ratio no source states.<//>
          <//>
          <div style=${{ display: "grid", gap: 0 }}>
            ${capex.shared.map((s) => {
              const p = byId[s.id];
              return html`
                <div key=${s.id} style=${{ display: "flex", flexWrap: "wrap", gap: "2px 10px", alignItems: "baseline",
                     padding: "9px 20px", borderTop: "1px solid var(--border)", fontSize: 13 }}>
                  <span class="dc-num" style=${{ color: "var(--muted-foreground)", fontSize: 12 }}>#${s.id}</span>
                  <span style=${{ fontWeight: 600 }}>${p ? `${companyName(p)} — ${p.name}` : `project ${s.id}`}</span>
                  ${p && p.mw_planned != null && html`<span class="dc-num">${fmtMw(p.mw_planned)} MW</span>`}
                  <span style=${{ color: "var(--muted-foreground)" }}>buyers named:</span>
                  <span>${s.buyers.join(", ")}</span>
                </div>`;
            })}
          </div>
        <//>`}

      ${capex.suspect.length > 0 && html`
        <${Card}>
          <${CardHeader}>
            <${CardTitle}>${capex.suspect.length} project(s) list a builder as the customer<//>
            <${CardDescription}>These name a company we track as an operator as if it were the tenant,
              which is usually a mix-up — a developer builds for other people, it does not rent from
              them. Flagged, not corrected, because occasionally it is genuinely true.<//>
          <//>
          <div style=${{ display: "grid", gap: 0 }}>
            ${capex.suspect.map((s) => html`
              <div key=${s.id} style=${{ display: "flex", flexWrap: "wrap", gap: "2px 10px", alignItems: "baseline",
                   padding: "9px 20px", borderTop: "1px solid var(--border)", fontSize: 13 }}>
                <span class="dc-num" style=${{ color: "var(--muted-foreground)", fontSize: 12 }}>#${s.id}</span>
                <span>${s.operator}</span>
                <span style=${{ color: "var(--muted-foreground)" }}>→ customer</span>
                <span style=${{ fontWeight: 600 }}>${s.customer}</span>
              </div>`)}
          </div>
        <//>`}

      <div ref=${reviewRef}>
        <${Card}>
          <${CardHeader}>
            <${CardTitle}>One campus, several rows<//>
            <${CardDescription}>Rows that look like the same site, with the reason each pair was
              raised. ${html`<b>Read this before trusting a total above</b>`} — a suspected duplicate is
              how capacity gets counted twice. Until a group is settled, the table above counts one
              row of it. Merging rows cannot be undone, so it is done by whoever maintains the
              tracker, not from the console.<//>
          <//>
          ${dupes.groups.map((ids) => html`
            <${DuplicateGroup} key=${ids.join("-")} ids=${ids} byId=${byId}
                               evidence=${dupes.evidence} label=${dupeLabel(dupes, ids)} />`)}
          ${dupes.groups.length === 0 && html`
            <div style=${{ padding: "4px 20px 20px" }}>
              <${EmptyState} variant="dashed" size="sm" title="No suspected duplicates"
                description="No two rows in one locality look like the same site." />
            </div>`}
        <//>
      </div>
    </div>`;
}

/* How far back the Updates page reaches, by report date: `feed.REPORT_WINDOW_DAYS`.
   The server enforces it; this only asks for all of it. */
const REPORT_WINDOW_DAYS = 60;

/* Narrowing inside that, by report date. There is no "today": articles are dated
   by their publishers, and a day's window over publish dates is mostly empty for
   reasons that have nothing to do with what happened. */
const WINDOWS = [
  [7, "week"],
  [30, "month"],
  [60, "2 months"],
];

/* Green for good, red for bad, quiet for neither — the semantic tones, not a hue
 * chosen here, so a theme switch cannot leave one of them unreadable. */
const SIGN_TONE = {
  good: { color: "var(--success)", soft: "var(--success-soft)", mark: "+" },
  bad: { color: "var(--danger)", soft: "var(--danger-soft)", mark: "−" },
  neutral: { color: "var(--muted-foreground)", soft: "var(--muted)", mark: "·" },
};

/* A crawl that died looks exactly like a quiet week on a page like this, so the
 * header says when the last citation was fetched and complains past this. Two
 * days, because the ingest runs nightly: one missed night is a hiccup, two is a
 * fault worth a person's attention. */
const STALE_HOURS = 48;

function hoursSince(iso) {
  if (!iso) return null;
  const then = new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  return Number.isNaN(then.getTime()) ? null : (Date.now() - then.getTime()) / 3.6e6;
}

function shortDate(iso) {
  return iso ? iso.slice(0, 10) : null;
}

/* What you can watch, offered rather than guessed at.
 *
 * The first version of this was a bare text box, which is a demand that you
 * already know what the database calls things. Everything it needs to answer that
 * is in `/api/dataset`, which the page is holding anyway: 300 projects, their
 * operators, and the tenants they are being built for.
 *
 * **Three kinds of candidate, because a watch has three shapes.** A company covers
 * everything it builds; a tenant covers what others build *for* it (the server
 * matches `project.customer` and per-block customers, so this is not a courtesy —
 * it is the case where the interesting news is filed under a developer's name); a
 * project narrows to one campus. The row says which, because "xAI" and
 * "xAI | Colossus" are different subscriptions and the difference is not visible
 * from the text alone.
 *
 * **Grouped by the company, never by how a row spells it.** Each row arrives with
 * its company's key (as `company_slug`, the key written for a URL) and its one
 * name (`company_name`), both from the server: grouping the stored strings
 * offered NTT eight times, each "operator" covering a fraction of its campuses.
 * Already-watched is likewise the server's own answer — each watchlist entry
 * ships the `project_ids` it resolved to, and a candidate is covered when its
 * projects are in that set. Reimplementing `dedup.company_key` here, with its
 * suffix stripping and alias table, would drift from the Python that decides. */
function watchCandidates(projects) {
  const companies = new Map();
  const tenants = new Map();
  for (const p of projects) {
    const company = companyName(p);
    const companyId = p.company_slug || (p.company || "").trim().toLowerCase();
    if (company && companyId) {
      const row = companies.get(companyId) || { kind: "company", label: company, entry: company, ids: [], mw: 0, spellings: new Set() };
      row.ids.push(p.id);
      row.mw += p.mw_planned || 0;
      // Every spelling stays searchable: "aws" still finds Amazon.
      if (p.company) row.spellings.add(p.company);
      companies.set(companyId, row);
    }
    /* Tenants only where somebody else is building: a company that is its own
       customer is already offered above, and listing it twice would suggest the
       two entries do different things. A tenant described without a name ("an
       undisclosed hyperscaler") has no key, so it is not offered: it names nobody
       a watch could follow. */
    const tenant = customerName(p);
    if (tenant && p.customer_slug && p.customer_slug !== p.company_slug) {
      const row = tenants.get(p.customer_slug) || { kind: "tenant", label: tenant, entry: tenant, ids: [], mw: 0, spellings: new Set() };
      row.ids.push(p.id);
      row.mw += p.mw_planned || 0;
      if (p.customer) row.spellings.add(p.customer);
      tenants.set(p.customer_slug, row);
    }
  }
  const byCount = (a, b) => b.ids.length - a.ids.length || b.mw - a.mw || a.label.localeCompare(b.label);
  return [
    ...[...companies.values()].sort(byCount),
    ...[...tenants.values()].sort(byCount),
    ...projects
      .map((p) => ({
        kind: "project",
        label: `${companyName(p)} — ${p.name}`,
        entry: `${companyName(p)} | ${p.name}`,
        where: place(p),
        ids: [p.id],
        mw: p.mw_planned || 0,
        project: p,
      }))
      .sort((a, b) => b.mw - a.mw || a.label.localeCompare(b.label)),
  ];
}

const WATCH_KIND_LABEL = { company: "operator", tenant: "tenant", project: "project" };

/* Rank on where the query hit, not merely whether it did.
 *
 * "meta" has to put the operator Meta above a project whose blocker sentence
 * happens to mention it, and a company above the twelve projects it contains,
 * because the company is the subscription that covers all twelve. Word-wise like
 * word-wise, so "meta ohio" narrows here the same way it narrows the table —
 * where the same rule is now applied by `webui/query.py`, in SQL. */
function rankWatchCandidates(candidates, query, coveredIds) {
  const q = query.trim().toLowerCase();
  const kindRank = { company: 0, tenant: 1, project: 2 };
  const scored = [];
  for (const c of candidates) {
    const covered = c.ids.length > 0 && c.ids.every((id) => coveredIds.has(id));
    if (!q) {
      // The resting state teaches what is in there: the biggest operators, then
      // the biggest tenants. Projects are not offered until asked for — 300 of
      // them is the wall the pickers in Commands were built to avoid.
      if (c.kind === "project") continue;
      scored.push({ ...c, covered, score: kindRank[c.kind] * 1000 - c.ids.length });
      continue;
    }
    const hay = c.kind === "project"
      ? [c.project.name, companyName(c.project), c.project.company, customerName(c.project), c.project.customer,
         c.project.city, c.project.county, c.project.state]
          .filter(Boolean).join(" ").toLowerCase()
      : [c.label, ...(c.spellings || [])].join(" ").toLowerCase();
    const words = q.split(/\s+/);
    if (!words.every((w) => hay.includes(w))) continue;
    const primary = c.label.toLowerCase();
    const at = primary.indexOf(words[0]);
    const exact = primary === q ? -400 : 0;
    const prefix = at === 0 ? -200 : at > 0 ? -100 : 0;
    scored.push({ ...c, covered, score: exact + prefix + kindRank[c.kind] * 10 - Math.min(c.ids.length, 9) });
  }
  scored.sort(
    (a, b) =>
      Number(a.covered) - Number(b.covered) ||
      a.score - b.score ||
      a.label.localeCompare(b.label),
  );
  return scored;
}

const WATCH_LIMIT = 30;

function WatchPicker({ projects, watchlist, disabled, onAdd, error }) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const box = useRef(null);
  const list = useRef(null);

  const candidates = useMemo(() => watchCandidates(projects), [projects]);
  const coveredIds = useMemo(
    () => new Set((watchlist || []).flatMap((w) => w.project_ids || [])),
    [watchlist],
  );
  const hits = useMemo(
    () => rankWatchCandidates(candidates, query, coveredIds).slice(0, WATCH_LIMIT),
    [candidates, query, coveredIds],
  );

  const firstOpen = hits.findIndex((h) => !h.covered);
  useEffect(() => { setActive(firstOpen < 0 ? 0 : firstOpen); }, [query, firstOpen]);

  // A click anywhere else closes it, or the list stays over whatever you were
  // reaching for next.
  useEffect(() => {
    if (!open) return;
    const away = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);

  // Keep the keyboard selection on screen. Without this, holding ↓ walks the
  // highlight off the bottom of a 260px scroller and you are steering blind.
  useEffect(() => {
    const row = list.current?.querySelector('[data-active="true"]');
    if (row) row.scrollIntoView({ block: "nearest" });
  }, [active, open]);

  /* The whole candidate, not its text: a project picked from the list is watched
     by id, so it means that campus and not every name containing it. */
  const take = (candidate) => {
    if (!candidate || candidate.covered) return;
    onAdd(candidate);
    setQuery("");
    setOpen(false);
  };

  /* Typed text that matches nothing is still a legitimate watch: setting one
     before the project is tracked is the normal case for a campus somebody read
     about this morning, and the server says so too. So Enter takes it verbatim
     rather than refusing, and the empty state says that is what will happen. */
  const submitTyped = () => {
    const typed = query.trim();
    if (!typed) return;
    onAdd({ kind: "typed", entry: typed });
    setQuery("");
    setOpen(false);
  };

  const onKeyDown = (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      setOpen(true);
      if (!hits.length) return;
      const step = e.key === "ArrowDown" ? 1 : -1;
      // Skips rows already watched. They are shown — "you have this one" is worth
      // knowing while you type — but walking onto one gives you a keystroke that
      // does nothing, which reads as the picker being broken.
      setActive((i) => {
        for (let n = 1; n <= hits.length; n += 1) {
          const next = (i + step * n + hits.length * n) % hits.length;
          if (!hits[next].covered) return next;
        }
        return i;
      });
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (open && hits[active] && !hits[active].covered) return take(hits[active]);
      // A covered highlight means the list has nothing left to offer for this
      // text. Taking the text verbatim is still a real request — "Vantage | VA14"
      // when VA13 is watched — so it goes to the server, which decides.
      return submitTyped();
    }
    if (e.key === "Escape") { setOpen(false); e.stopPropagation(); }
  };

  return html`
    <div ref=${box} style=${{ position: "relative", maxWidth: 420 }}>
      <div style=${{ display: "flex", gap: 8, alignItems: "center" }}>
        <${Input} size="sm" value=${query} disabled=${disabled}
                  role="combobox" aria-expanded=${open} aria-autocomplete="list"
                  placeholder="watch a company, a tenant, or one project…"
                  onFocus=${() => setOpen(true)}
                  onChange=${(e) => { setQuery(e.target.value); setOpen(true); }}
                  onKeyDown=${onKeyDown} />
        <${Button} size="sm" variant="outline" disabled=${disabled || !query.trim()}
                   onClick=${() => (hits[active] && !hits[active].covered ? take(hits[active]) : submitTyped())}>
          Watch<//>
      </div>

      ${error && html`
        <div style=${{ fontSize: 12, color: "var(--danger)", paddingTop: 5 }}>${error}</div>`}

      ${open && !disabled && html`
        <div class="dc-picker" ref=${list} role="listbox">
          ${!query.trim() && html`
            <div class="dc-picker-empty">
              the operators and tenants with the most projects — or type a project name
            </div>`}
          ${!hits.length && html`
            <div class="dc-picker-empty">
              nothing here matches <b>${query.trim()}</b> — Enter watches it anyway, and it
              starts reporting as soon as a project appears
            </div>`}
          ${hits.map((c, i) => html`
            <button key=${`${c.kind}:${c.entry}`} type="button" role="option"
                    aria-selected=${i === active} data-active=${i === active}
                    class="dc-picker-row"
                    disabled=${c.covered}
                    style=${{ opacity: c.covered ? 0.5 : 1,
                              background: i === active && !c.covered ? "var(--accent-soft)" : undefined }}
                    onMouseEnter=${() => setActive(i)}
                    onClick=${() => take(c)}>
              <span class="dc-picker-id">${WATCH_KIND_LABEL[c.kind]}</span>
              <span class="dc-picker-name">
                ${c.label}
                ${c.kind === "project" && c.where
                  ? html`<span class="dc-picker-where"> · ${c.where}</span>`
                  : null}
              </span>
              <span class="dc-picker-where">
                ${c.covered
                  ? "watching"
                  : c.kind === "project"
                  ? (c.mw ? `${fmtMw(c.mw)} MW` : "")
                  : `${c.ids.length} project${c.ids.length === 1 ? "" : "s"}`}
              </span>
            </button>`)}
          ${hits.length > 0 && firstOpen < 0 && html`
            <div class="dc-picker-empty">
              you already watch everything matching <b>${query.trim()}</b>
            </div>`}
          ${hits.length === WATCH_LIMIT && html`
            <div class="dc-picker-empty">first ${WATCH_LIMIT} shown — keep typing to narrow it</div>`}
        </div>`}
    </div>`;
}

/* One watched entity as a chip: what it is and how its window went.
 *
 * The counts are the point of the strip — "xAI, 3 updates, 1 bad" is the whole
 * page in one line, and it is what makes the list below skippable on a quiet day.
 * The arrows carry a title and an accessible label because a bare ▼ beside a
 * number is a glyph, not a fact.
 *
 * Clicking it filters the list to that entity, which is the question a chip
 * invites and the first thing tried on it. Read-only: the list is edited on
 * Monitor. */
function WatchChip({ entity, tally, onFilter, filtered }) {
  const bad = tally?.bad || 0;
  const good = tally?.good || 0;
  const projects = entity.project_ids.length;
  const parts = [
    `${projects} project${projects === 1 ? "" : "s"}`,
    tally ? `${tally.total} update${tally.total === 1 ? "" : "s"} in this window` : null,
    bad ? `${bad} bad` : null,
    good ? `${good} good` : null,
    entity.note || null,
  ].filter(Boolean);

  return html`
    <span class=${`dc-watch${filtered ? " dc-watch--on" : ""}`}>
      <button type="button" class="dc-watch-body" title=${parts.join(" · ")}
              aria-pressed=${filtered}
              onClick=${() => onFilter(filtered ? null : entity.entry)}>
        <b style=${{ fontWeight: 500 }}>${entity.entry}</b>
        <span class="dc-watch-num" aria-label=${`${projects} projects`}>${projects}p</span>
        ${bad
          ? html`<span class="dc-watch-num" style=${{ color: "var(--danger)" }}
                       aria-label=${`${bad} bad`} title=${`${bad} bad`}>▼${bad}</span>`
          : null}
        ${good
          ? html`<span class="dc-watch-num" style=${{ color: "var(--success)" }}
                       aria-label=${`${good} good`} title=${`${good} good`}>▲${good}</span>`
          : null}
        ${!projects
          ? html`<span class="dc-watch-num" style=${{ color: "var(--warning)" }}
                       title="nothing in the database matches this yet">no match</span>`
          : null}
      </button>
    </span>`;
}

/* Per watch entry, how its window went. From the signals on the page rather than
   the server's tally, because the window is now chosen here (see UpdatesView). */
function tallies(signals, held) {
  const out = {};
  const row = (entry) => out[entry] || (out[entry] = { good: 0, bad: 0, neutral: 0, held: 0, total: 0 });
  for (const s of signals) {
    if (!s.entry) continue;
    const t = row(s.entry);
    t[s.sign] = (t[s.sign] || 0) + 1;
    t.total += 1;
  }
  for (const s of held) {
    if (s.entry) row(s.entry).held += 1;
  }
  return out;
}

/* The watches as filters, on Updates. Editing moved to Monitor: this page is about
   what changed, and a list editor at its top pushed the changes below the fold. */
function WatchFilter({ watchlist, tally, filter, onFilter, onGoto, signedIn, watchAll, projectsWatched }) {
  const entities = watchlist || [];
  return html`
    <div style=${{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
      ${entities.map((e) => html`
        <${WatchChip} key=${`${e.project_id ?? ""}:${e.entry}`} entity=${e} tally=${tally[e.entry]}
                      filtered=${filter === e.entry} onFilter=${onFilter} />`)}
      ${!entities.length && html`<span style=${{ fontSize: 13, color: "var(--muted-foreground)" }}>
        ${!signedIn
          ? html`Everything — ${projectsWatched ?? 0} projects. A watchlist belongs to an account;
                 sign in to keep one.`
          : watchAll
            ? html`Watching everything — ${projectsWatched ?? 0} projects.`
            : "Watching nothing yet."}
      </span>`}
      ${filter && html`<button type="button" class="dc-linkish" style=${{ fontSize: 12 }}
                               onClick=${() => onFilter(null)}>show all watches</button>`}
      ${signedIn && html`<button type="button" class="dc-linkish" style=${{ fontSize: 12 }}
                                 onClick=${() => onGoto("monitor")}>
        ${entities.length ? "Edit the list on Monitor →" : "Choose what to watch on Monitor →"}</button>`}
    </div>`;
}

/* The watchlist, and the box that edits it — on Monitor.
 *
 * Editable from the page deliberately, and it is the console's *only* write: a
 * `watch` row says whose news to show, nothing derives from it, and the person
 * whose list it is is sitting in front of the published page rather than at a
 * terminal.
 *
 * **One row per entry, not a chip.** The list is what this part of the page is
 * for, so each entry says what it is — a company, a typed project name matched
 * loosely, or one project followed by id from its star — how many projects it
 * reaches, and when it was added. A typed entry matching nothing says so rather
 * than reading as a quiet one.
 *
 * Passed into Monitor from here (`MonitorView`'s `ListEditor`), because the picker
 * it is built on lives in this file and views-monitor.js cannot import app.js. */
function WatchlistEditor({ payload, projects, onChanged, onOpen, onOpenCompany }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const entities = payload?.watchlist || [];
  const editable = !!payload?.allow_watch;

  const send = async (body) => {
    setBusy(true);
    setError(null);
    try {
      await api("/api/watch", { method: "POST", body });
      await onChanged();
    } catch (err) {
      // Inline, under the box that caused it. A page-level banner for a rejected
      // entry puts the complaint nowhere near the thing being complained about.
      setError(err.message || "that did not work");
    } finally {
      setBusy(false);
    }
  };
  const add = (candidate) =>
    send(candidate.kind === "project"
      ? { action: "add", project_id: candidate.ids[0] }
      : { action: "add", entry: candidate.entry });
  const remove = (e) =>
    send(e.project_id != null
      ? { action: "remove", project_id: e.project_id }
      : { action: "remove", entry: e.entry });
  const kind = (e) => (e.project_id != null ? "this project" : e.project_key ? "project name" : "company");
  /* Where an entry's name leads: the project, when the entry is one campus — a
     star, or a typed name that matches exactly one — and otherwise the company,
     whose page lists everything the entry covers. */
  const open = (e) => {
    if (e.project_id != null && onOpen) return onOpen(e.project_id);
    if (e.project_key && e.project_ids.length === 1 && onOpen) return onOpen(e.project_ids[0]);
    if (e.company_slug && onOpenCompany) return onOpenCompany(e.company_slug);
    return null;
  };

  return html`
    <div style=${{ display: "grid", gap: 12 }}>
      ${!editable && html`<div style=${{ fontSize: 13, color: "var(--muted-foreground)" }}>
        A watchlist belongs to an account; sign in to keep one.</div>`}
      ${editable && !entities.length && html`<div style=${{ fontSize: 13, color: "var(--muted-foreground)" }}>
        ${payload?.watch_all
          ? "Watching everything. Name a company to narrow it."
          : html`Watching nothing yet. Name a company or a project below, press ☆ on any row of
                 Projects, or take all ${projects?.length ?? 0} of them.`}
      </div>`}

      ${!!entities.length && html`
        <ul class="dc-wl">
          ${entities.map((e) => html`
            <li key=${`${e.project_id ?? ""}:${e.entry}`} class="dc-wl-row">
              <span class="dc-wl-kind">${kind(e)}</span>
              <span class="dc-wl-entry">
                <button type="button" class="dc-linkish dc-wl-name" onClick=${() => open(e)}
                        title=${e.project_id != null || (e.project_key && e.project_ids.length === 1)
                          ? "Open this project" : `Every campus of ${e.entry.split("|")[0].trim()}`}>
                  ${e.entry}</button>
                ${e.note && html`<span class="dc-wl-meta"> · ${e.note}</span>`}
              </span>
              <span class="dc-wl-meta dc-num"
                    style=${!e.project_ids.length ? { color: "var(--warning)" } : undefined}
                    title=${!e.project_ids.length ? "nothing in the database matches this yet" : undefined}>
                ${e.project_ids.length
                  ? `${e.project_ids.length} project${e.project_ids.length === 1 ? "" : "s"}`
                  : "no match yet"}
              </span>
              <span class="dc-wl-meta dc-num">${e.added_at ? `added ${e.added_at.slice(0, 10)}` : ""}</span>
              ${editable && html`
                <button type="button" class="dc-watch-x" disabled=${busy}
                        aria-label=${`Stop watching ${e.entry}`} title=${`Stop watching ${e.entry}`}
                        onClick=${() => remove(e)}>✕</button>`}
            </li>`)}
        </ul>`}

      ${editable && html`
        <div style=${{ display: "flex", gap: 14, alignItems: "flex-start", flexWrap: "wrap" }}>
          <div style=${{ flex: "1 1 320px", maxWidth: 420 }}>
            <${WatchPicker} projects=${projects} watchlist=${entities} disabled=${busy}
                            error=${error} onAdd=${add} />
          </div>
          <button type="button" class="dc-linkish" style=${{ fontSize: 12, paddingTop: 7 }}
                  disabled=${busy}
                  onClick=${() => send({ action: "watch_all", value: !payload?.watch_all })}>
            ${payload?.watch_all ? "watch only my list" : "watch everything"}
          </button>
        </div>`}
    </div>`;
}

/* One thing that changed.
 *
 * The order of the lines is the argument: what happened, what it means for the
 * five tracks, the sentence somebody published, then the dates and the publisher.
 * A reader who stops after two lines has still had the finding.
 *
 * **When it was reported, and when it happened if that differs.** The report
 * date is what put it on this page — the article's publish date, else the fact's
 * own date — and a milestone a fresh article reports from three months back
 * should read as exactly that. When we happened to find it is not shown: it is
 * the one date a reader cannot act on. */
function SignalCard({ signal, onOpen }) {
  const tone = SIGN_TONE[signal.sign] || SIGN_TONE.neutral;
  const happened = shortDate(signal.happened);
  const reported = shortDate(signal.reported);
  return html`
    <article style=${{ display: "grid", gap: 6, padding: "14px 16px",
                       borderLeft: `3px solid ${tone.color}`, background: "var(--card)",
                       borderRadius: "0 var(--radius) var(--radius) 0" }}>
      <div style=${{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap" }}>
        <span aria-hidden="true" style=${{ color: tone.color, fontWeight: 600 }}>${tone.mark}</span>
        ${/* `headline` rather than `label`: the category alone made a resolved
             obstacle read as a live one, because the sentence under it is the
             obstacle's own summary. Composed server-side so the CLI says the
             same thing. */ ""}
        <b style=${{ fontWeight: 500 }}>${signal.headline}</b>
        <button type="button" class="dc-linkish" onClick=${() => onOpen(signal.project_id)}>
          ${signal.company} — ${signal.project}
        </button>
        ${signal.expected &&
        html`<span style=${{ fontSize: 11, textTransform: "uppercase", letterSpacing: "0.08em",
                             color: "var(--warning)" }}>expected, not reached</span>`}
        ${signal.unblocks &&
        html`<span style=${{ fontSize: 11, textTransform: "uppercase", letterSpacing: "0.08em",
                             color: "var(--success)" }}>the blocker moved</span>`}
        ${/* From the mailer's own ledger, not a guess from dates: this reader
             was sent it. "worth emailing" is the bar a morning email applies. */ ""}
        ${signal.emailed
          ? html`<span title="this was in one of your morning emails"
                       style=${chip("--success")}>✓ emailed</span>`
          : signal.notify &&
            html`<span title="this crosses the bar the morning email applies"
                       style=${{ fontSize: 11, fontFamily: "var(--font-mono)",
                                 color: "var(--muted-foreground)" }}>worth emailing</span>`}
      </div>

      ${signal.effect &&
      html`<div style=${{ fontSize: 13, color: signal.unblocks ? "var(--foreground)" : "var(--muted-foreground)",
                          fontWeight: signal.unblocks ? 500 : 400 }}>${signal.effect}</div>`}

      <div style=${{ fontSize: 14, lineHeight: "22px" }}>${signal.detail}</div>

      ${signal.quote &&
      html`<blockquote style=${{ margin: 0, paddingLeft: 12, borderLeft: "1px solid var(--border)",
                                 fontSize: 13, color: "var(--muted-foreground)" }}>
        ${signal.quote}
      </blockquote>`}

      <div class="dc-num" style=${{ display: "flex", gap: 10, flexWrap: "wrap", fontSize: 12,
                                    color: "var(--muted-foreground)" }}>
        <span>${reported ? `reported ${reported}` : "undated"}</span>
        ${happened && signal.happened !== signal.reported && html`<span>· ${
          signal.expected ? "due" : "happened"} ${happened}</span>`}
        ${signal.publisher && html`<span>· ${signal.publisher}</span>`}
        ${signal.entry && html`<span>· watching ${signal.entry}${
          signal.via && !["operator", "project"].includes(signal.via) ? ` (as ${signal.via.replace(/_/g, " ")})` : ""
        }</span>`}
        ${signal.restatements
          ? html`<span title="the same moment, reported again elsewhere">· +${signal.restatements} more report${signal.restatements > 1 ? "s" : ""}</span>`
          : null}
      </div>
    </article>`;
}

/* Stored times are naive UTC. Read as local, so "today" and "yesterday" are the
   reader's days — the same days the 8 a.m. email is sent on. */
function localDate(iso) {
  if (!iso) return null;
  const d = new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  return Number.isNaN(d.getTime()) ? null : d;
}

function dayKey(iso) {
  const d = localDate(iso);
  if (!d) return "undated";
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function dayLabel(key) {
  if (key === "undated") return "date unknown";
  const [y, m, d] = key.split("-").map(Number);
  const day = new Date(y, m - 1, d);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const diff = Math.round((today - day) / 864e5);
  const named = day.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
  if (diff === 0) return `Today · ${named}`;
  if (diff === 1) return `Yesterday · ${named}`;
  return named;
}

function whenLabel(iso) {
  const d = localDate(iso);
  if (!d) return "";
  return d.toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short",
                                       hour: "2-digit", minute: "2-digit" });
}

/* A section heading inside the page: small caps, a count, and a line of why. */
function SectionHead({ title, count, children }) {
  return html`
    <div style=${{ display: "grid", gap: 3 }}>
      <div style=${{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap" }}>
        <h2 style=${{ margin: 0, fontFamily: "var(--font-mono)", fontSize: 12, fontWeight: 500,
                      textTransform: "uppercase", letterSpacing: "0.12em" }}>${title}</h2>
        ${count != null && html`<span class="dc-num" style=${{ fontSize: 12,
                                  color: "var(--muted-foreground)" }}>${count}</span>`}
      </div>
      ${children && html`<div style=${{ fontSize: 13, color: "var(--muted-foreground)" }}>${children}</div>`}
    </div>`;
}

/* Filters the signal list by which way it cuts. "worth emailing" is the morning
   email's bar, so a reader can see exactly what would be sent. */
const TONES = [
  ["all", "all"],
  ["bad", "needs attention"],
  ["good", "good news"],
  ["email", "worth emailing"],
];

const SEVERITY_TONE = { blocking: "--danger", material: "--warning", watch: "--muted-foreground" };

/* One row per watch: how its window went, what is still open, and where it stands.
 *
 * The table a reader wants after the list, not before it: "which of my companies
 * had the bad week, and which is stuck" — the question the list cannot answer
 * without reading every card. Tallies are counted from the windowed list, and what
 * is open comes from `/api/monitor`, the same report the email is built from. */
function Scoreboard({ watchlist, tally, watch, onFilter, onGoto }) {
  const rows = useMemo(() => {
    const byEntry = new Map();
    for (const project of watch?.projects || []) {
      const key = project.entry || "";
      const row = byEntry.get(key) || { blockers: 0, worst: null, lead: null };
      row.blockers += project.blockers.length;
      if (!row.lead && project.blockers.length) row.lead = project;
      const rank = { blocking: 2, material: 1, watch: 0 };
      if (project.worst && (row.worst == null || rank[project.worst] > rank[row.worst])) row.worst = project.worst;
      byEntry.set(key, row);
    }
    return (watchlist || []).map((e) => ({
      entry: e.entry,
      projects: e.project_ids.length,
      ...(tally[e.entry] || { good: 0, bad: 0 }),
      open: byEntry.get(e.entry) || { blockers: 0 },
    }));
  }, [watchlist, tally, watch]);
  if (!rows.length) return null;
  const standing = (lead) => {
    const sign = lead?.signposts?.[0];
    if (!sign) return lead ? lead.stage || "" : "nothing open";
    return `${sign.track_label}: waiting on ${sign.milestone_label}`;
  };
  return html`
    <div style=${{ display: "grid", gap: 10 }}>
      <${SectionHead} title="By company" count=${`${rows.length} watch${rows.length === 1 ? "" : "es"}`}>
        How each watch's window went, and what is still holding it.
        <button type="button" class="dc-linkish" style=${{ marginLeft: 6 }}
                onClick=${() => onGoto("monitor")}>Everything on Monitor →</button>
      <//>
      <div style=${{ overflowX: "auto" }}>
        <${Table}>
          <${TableHeader}><${TableRow}>
            <${TableHead}>watch<//>
            <${TableHead} style=${{ textAlign: "right" }}>projects<//>
            <${TableHead} style=${{ textAlign: "right" }}>needs attention<//>
            <${TableHead} style=${{ textAlign: "right" }}>good<//>
            <${TableHead} style=${{ textAlign: "right" }}>open blockers<//>
            <${TableHead}>where it stands<//>
          <//><//>
          <${TableBody}>
            ${rows.map((r) => html`
              <${TableRow} key=${r.entry}>
                <td>
                  <button type="button" class="dc-linkish" onClick=${() => onFilter(r.entry)}>${r.entry}</button>
                </td>
                <td class="dc-num" style=${{ textAlign: "right" }}>${r.projects}</td>
                <td class="dc-num" style=${{ textAlign: "right",
                    color: r.bad ? "var(--danger)" : "var(--muted-foreground)" }}>${r.bad ? `▼ ${r.bad}` : "—"}</td>
                <td class="dc-num" style=${{ textAlign: "right",
                    color: r.good ? "var(--success)" : "var(--muted-foreground)" }}>${r.good ? `▲ ${r.good}` : "—"}</td>
                <td class="dc-num" style=${{ textAlign: "right" }}>
                  ${r.open.blockers
                    ? html`<span style=${chip(SEVERITY_TONE[r.open.worst] || "--muted-foreground")}>${r.open.blockers}</span>`
                    : html`<span style=${{ color: "var(--muted-foreground)" }}>0</span>`}
                </td>
                <td style=${{ fontSize: 13, color: "var(--muted-foreground)" }}>
                  ${standing(r.open.lead)}
                </td>
              <//>`)}
          <//>
        <//>
      </div>
    </div>`;
}

/* A signal's report date as a local-midnight time, for windowing and grouping.
   `reported` is a plain date, so it is read as the reader's own calendar day. */
function reportedTime(s) {
  if (!s.reported) return 0;
  const [y, m, d] = s.reported.split("-").map(Number);
  return new Date(y, m - 1, d).getTime();
}

/* The landing page, attention first.
 *
 * **It leads with what needs a decision, not with a feed.** Four numbers — new
 * since your last email, needing attention, good news, still open — then the new
 * items, then the rest of the window grouped by the day it was reported, then the
 * per-company table. A reader who stops after the tiles has had the week.
 *
 * **"New" is decided by when a thing was reported, never by when we found it.**
 * The server returns everything reported in the last two months
 * (`feed.REPORT_WINDOW_DAYS`) and nothing older — an article from 2015 that the
 * crawler read last night is not here at all. The week / month / two months
 * control narrows that by report date, here, so changing it costs no request and
 * "new since your email" can still see the whole two months.
 *
 * **"New since your last email" is the mailer's own record.** `last_email` and
 * each signal's `emailed` come from the ledger the morning run writes, so the split
 * is exactly what arrived in the inbox and what did not — never a guess from
 * dates. With no email yet it means the last day, which is the rule the email
 * itself uses. */
function UpdatesView({ data, onOpen, onGoto }) {
  const [days, setDays] = useState(7);
  const [payload, setPayload] = useState(null);
  const [watch, setWatch] = useState(null);
  const [failed, setFailed] = useState(null);
  const [showHeld, setShowHeld] = useState(false);
  /* Which watch the list is narrowed to, if any. Held here rather than in the
     chip strip because the signal list below is what it filters. */
  const [only, setOnly] = useState(null);
  const [tone, setTone] = useState("all");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setFailed(null);
    api(`/api/updates?days=${REPORT_WINDOW_DAYS}`)
      .then((body) => { if (!cancelled) setPayload(body); })
      .catch((err) => { if (!cancelled) setFailed(err.message || "could not read the updates"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  /* The per-company "where it stands" column. Its own request, and a failure is
     only a missing column: the updates are the page. */
  useEffect(() => {
    let cancelled = false;
    api("/api/monitor")
      .then((body) => { if (!cancelled) setWatch(body); })
      .catch(() => { if (!cancelled) setWatch(null); });
    return () => { cancelled = true; };
  }, []);

  /* Companies newly named on any campus, over the window the page shows. Asked for
     per window rather than all two months at once: a week is a third of the bytes,
     and the server caches each. A failure is only a missing section. */
  const [newParties, setNewParties] = useState(null);
  const [newPartiesLoading, setNewPartiesLoading] = useState(true);
  useEffect(() => {
    let cancelled = false;
    setNewPartiesLoading(true);
    api(`/api/new-parties?days=${days}`)
      .then((body) => { if (!cancelled) setNewParties(body); })
      .catch(() => { if (!cancelled) setNewParties(null); })
      .finally(() => { if (!cancelled) setNewPartiesLoading(false); });
    return () => { cancelled = true; };
  }, [days]);

  const stale = hoursSince(payload?.last_crawl);
  const lastEmail = payload?.last_email;
  const cutoff = useMemo(() => {
    const d = localDate(lastEmail?.at);
    return d ? d.getTime() : Date.now() - 864e5;
  }, [lastEmail]);
  const windowStart = useMemo(() => {
    const d = new Date();
    d.setHours(0, 0, 0, 0);
    return d.getTime() - days * 864e5;
  }, [days]);

  const all = payload?.signals || [];
  const allHeld = payload?.held || [];
  const inWindow = (s) => reportedTime(s) >= windowStart;
  const signals = useMemo(() => all.filter(inWindow), [all, windowStart]);
  const held = useMemo(() => allHeld.filter(inWindow), [allHeld, windowStart]);
  const tally = useMemo(() => tallies(signals, held), [signals, held]);

  const matches = useCallback(
    (s) =>
      (!only || s.entry === only) &&
      (tone === "all" ||
        (tone === "bad" && s.sign === "bad") ||
        (tone === "good" && s.sign === "good") ||
        (tone === "email" && s.notify)),
    [only, tone],
  );
  /* New since your email: from the whole two months, not the window — something
     reported three weeks ago that reached us this morning is new to you whichever
     window is showing. */
  const freshAll = useMemo(
    () => all.filter((s) => (localDate(s.at)?.getTime() ?? 0) > cutoff), [all, cutoff]);
  const fresh = useMemo(() => freshAll.filter(matches), [freshAll, matches]);
  const freshKeys = useMemo(() => new Set(freshAll.map((s) => s.key)), [freshAll]);
  const shown = useMemo(() => signals.filter(matches), [signals, matches]);
  const earlier = useMemo(() => {
    const groups = new Map();
    for (const s of shown) {
      if (freshKeys.has(s.key)) continue;
      const key = s.reported || "undated";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(s);
    }
    return [...groups.entries()].sort((a, b) => (a[0] < b[0] ? 1 : -1));
  }, [shown, freshKeys]);

  const counts = {
    bad: signals.filter((s) => s.sign === "bad").length,
    good: signals.filter((s) => s.sign === "good").length,
  };
  const open = payload?.watch;
  const windowWord = days === 7 ? "this week" : days === 30 ? "this month" : `the last ${days / 30} months`;
  const tile = (label, value, hint, onClick, color) => html`
    <button type="button" class="dc-tile" onClick=${onClick} disabled=${!onClick}
            style=${{ textAlign: "left" }}>
      <span class="dc-tile-label">${label}</span>
      <span class="dc-tile-value dc-num" style=${{ color: color || "var(--foreground)" }}>${value}</span>
      <span class="dc-tile-hint">${hint}</span>
    </button>`;

  return html`
    <div class="dc-view dc-rise" style=${{ display: "grid", gap: 24, padding: "26px 26px 60px" }}>
      <${Eyebrow} figure="fig. 00 — updates" title="What changed on what you are watching">
        What moved on the companies and projects on your list, and whether it was good or
        bad. Only what was <em>reported</em> in the last two months counts — an old article
        the crawler only just found is history, not news, and is left out. Each line carries
        the date it was reported and, where different, the date it happened. A morning email
        goes out at 8:00 with everything <b>worth emailing</b> you have not already been sent.
      <//>

      <div class="dc-band">
        <${WatchFilter} watchlist=${payload?.watchlist} tally=${tally}
                        filter=${only} onFilter=${setOnly} onGoto=${onGoto}
                        signedIn=${!!data.allow_watch} watchAll=${payload?.watch_all}
                        projectsWatched=${payload?.projects_watched} />
      </div>

      ${payload && html`
        <div class="dc-tiles">
          ${tile(
            lastEmail ? "New since your last email" : "New in the last day",
            freshAll.length,
            lastEmail ? `email went ${whenLabel(lastEmail.sent_at || lastEmail.at)}` : "no email sent to you yet",
          )}
          ${tile("Needs attention", counts.bad, `obstacles and slips reported ${windowWord}`,
                 counts.bad ? () => setTone(tone === "bad" ? "all" : "bad") : null,
                 counts.bad ? "var(--danger)" : undefined)}
          ${tile("Good news", counts.good, `milestones and cleared obstacles reported ${windowWord}`,
                 counts.good ? () => setTone(tone === "good" ? "all" : "good") : null,
                 counts.good ? "var(--success)" : undefined)}
          ${tile("Still open", open?.blockers ?? 0,
                 open ? `obstacles reported in two months, on ${open.blocked} of ${open.projects} projects`
                      : "obstacles on the projects you follow",
                 () => onGoto("monitor"),
                 open?.severity?.blocking ? "var(--danger)" : open?.blockers ? "var(--warning)" : undefined)}
        </div>`}

      <div class="dc-band" style=${{ display: "flex", gap: 14, alignItems: "center",
                                     flexWrap: "wrap", paddingBottom: 18 }}>
        <div class="dc-seg" aria-label="reported in">
          ${WINDOWS.map(([n, label]) => html`
            <button key=${n} type="button" class="dc-seg-btn" aria-pressed=${days === n}
                    onClick=${() => setDays(n)}>${label}</button>`)}
        </div>
        <div class="dc-seg" aria-label="which updates">
          ${TONES.map(([key, label]) => html`
            <button key=${key} type="button" class="dc-seg-btn" aria-pressed=${tone === key}
                    onClick=${() => setTone(key)}>${label}</button>`)}
        </div>
        ${loading && html`<span style=${{ fontSize: 13, color: "var(--muted-foreground)" }}>counting…</span>`}
        <span style=${{ flex: "1 1 20px" }} />
        ${payload &&
        html`<span style=${{ fontSize: 12, color: stale != null && stale > STALE_HOURS
                                                    ? "var(--warning)" : "var(--muted-foreground)" }}>
          ${payload.last_crawl
            ? `last crawl ${payload.last_crawl.replace("T", " ").slice(0, 16)}${
                stale != null && stale > STALE_HOURS ? ` — ${Math.floor(stale / 24)} days ago` : ""
              }`
            : "nothing has ever been fetched into this database"}
        </span>`}
      </div>

      ${failed && html`
        <${Alert} variant="warning"><div>
          <div class="mrd-alert-title">Updates</div>
          <div class="mrd-alert-desc">${failed}</div>
        </div><//>`}

      ${loading && !payload && !failed &&
      html`<div style=${{ display: "grid", gap: 12 }}>
        ${[0, 1, 2].map((i) => html`<${Skeleton} key=${i} style=${{ height: 96 }} />`)}
      </div>`}

      ${payload && !signals.length && !fresh.length &&
      html`<${EmptyState} variant="dashed" title=${`Nothing reported ${windowWord}`}
                          description=${payload.last_crawl
                            ? "Nothing on your list was reported in this window. Widen it, add a company on Monitor, or see what is still open there."
                            : "No citation has ever been fetched, so there is nothing to compare against."} />`}

      ${payload && !!(signals.length || fresh.length) && !shown.length && !fresh.length &&
      html`<${EmptyState} variant="dashed"
                          title=${only ? `Nothing for ${only} ${windowWord}` : "Nothing matches this filter"}
                          description=${only
                            ? "Other watches did move. Click the chip again to see everything."
                            : "Pick “all” to read everything in the window."} />`}

      ${payload && !!(shown.length || fresh.length) && html`
        <div style=${{ display: "grid", gap: 12 }}>
          <${SectionHead}
            title=${lastEmail ? "New since your last email" : "New in the last day"}
            count=${fresh.length}>
            ${lastEmail
              ? html`Reached us after your email of ${whenLabel(lastEmail.at)}, and reported in the last two months. What is worth it goes in tomorrow's.`
              : "Nothing has been emailed to you yet, so this is what reached us in the last 24 hours."}
          <//>
          ${!!fresh.length && html`<div class="dc-flow">
            ${fresh.map((s, i) => html`
              <${SignalCard} key=${s.key || `${s.project_id}-${s.kind}-${s.label}-${i}`} signal=${s} onOpen=${onOpen} />`)}
          </div>`}
          ${!fresh.length && html`
            <div style=${{ fontSize: 13, color: "var(--muted-foreground)", padding: "4px 0 8px" }}>
              Nothing new since then${earlier.length ? " — the rest of the window is below" : ""}.
            </div>`}
        </div>`}

      ${payload && !!earlier.length && html`
        <div style=${{ display: "grid", gap: 12 }}>
          <${SectionHead} title=${`Reported ${windowWord}`}
                          count=${earlier.reduce((n, [, group]) => n + group.length, 0)}>
            Grouped by the day it was reported. A tick means it was in one of your emails.
          <//>
          ${earlier.map(([key, group]) => html`
            <div key=${key} style=${{ display: "grid", gap: 10 }}>
              <div class="dc-dayhead">
                <span>${dayLabel(key)}</span>
                <span class="dc-num">
                  ${group.length} update${group.length === 1 ? "" : "s"}
                  ${group.some((s) => s.sign === "bad") ? html` · <span style=${{ color: "var(--danger)" }}>▼ ${group.filter((s) => s.sign === "bad").length}</span>` : null}
                  ${group.some((s) => s.sign === "good") ? html` · <span style=${{ color: "var(--success)" }}>▲ ${group.filter((s) => s.sign === "good").length}</span>` : null}
                  ${group.some((s) => s.emailed) ? ` · ${group.filter((s) => s.emailed).length} emailed` : ""}
                </span>
              </div>
              <div class="dc-flow">
                ${group.map((s, i) => html`
                  <${SignalCard} key=${s.key || `${key}-${i}`} signal=${s} onOpen=${onOpen} />`)}
              </div>
            </div>`)}
        </div>`}

      ${(newParties || newPartiesLoading) && html`
        <${NewPartiesPanel} payload=${newParties} loading=${newPartiesLoading} onOpen=${onOpen}
                            scope="any campus tracked, not only those on your list,"
                            when=${days === 7 || days === 30 ? windowWord : `in the last ${days / 30} months`} />`}

      ${payload && html`<${Scoreboard} watchlist=${payload.watchlist} tally=${tally} watch=${watch}
                                         onFilter=${(entry) => { setOnly(entry); window.scrollTo({ top: 0, behavior: "smooth" }); }}
                                         onGoto=${onGoto} />`}

      ${/* Held back rather than hidden. These are signals the evidence gate could
           not confirm — the model asserted them and no quote stood up — and the
           console's standing rule is that a model's answer is not a fact. Counting
           them beside the confirmed ones would quietly abandon that; leaving them
           out entirely would hide work waiting for `tracker risks confirm`. */ ""}
      ${payload && !!held.length &&
      html`<div class="dc-band" style=${{ paddingBottom: 0 }}>
        <button type="button" class="dc-linkish" onClick=${() => setShowHeld((v) => !v)}>
          ${showHeld ? "Hide" : "Show"} ${held.length} unconfirmed —
          nobody could quote ${held.length === 1 ? "it" : "them"}
        </button>
        ${showHeld &&
        html`<div style=${{ display: "grid", gap: 12, opacity: 0.75 }}>
          ${held.map((s, i) => html`
            <${SignalCard} key=${`held-${s.key || i}`} signal=${s} onOpen=${onOpen} />`)}
        </div>`}
      </div>`}
    </div>`;
}

/* One console now, and it reads.
 *
 * There used to be two faces on one bundle: `/` for reading the dataset and
 * `/dev` for working — the queue, the runs, the command palette. The runner is
 * gone (the database is changed from the CLI, by one person, on the host), so the
 * `/dev` set went with it and `window.DC_MODE` with that.
 *
 * Help is no longer a view: it is the reader documentation, its own site
 * (`webui/docsite.py`), and the header's Help button goes to it through `/help`.
 *
 * Kept in step with `server.READ_VIEWS`, which decides which paths are pages
 * rather than 404s; a test asserts the two agree. */
const VIEWS = [
  ["updates", "Updates"], ["monitor", "Monitor"], ["projects", "Projects"],
  ["rules", "Rules"], ["sources", "Sources"], ["map", "Map"], ["capex", "Capex"],
];

/* Pages about the reader's account rather than the data, reached from the header
   rather than the nav: `server.ACCOUNT_VIEWS`, the same two names. */
const ACCOUNT_VIEWS = ["account", "admin"];

/* One cited article, opened.
 *
 * **The frame will be blank for a lot of publishers, and that is not a bug we can
 * fix.** `frame-src https:` is set on our side, but a site that sends
 * `X-Frame-Options: DENY` or its own `frame-ancestors` refuses, and no header of
 * ours overrides theirs. The browser gives us no reliable event for it either —
 * `onload` fires for a refusal too — so rather than guess, everything we already
 * hold about the URL sits beside the frame permanently. If the frame comes up
 * empty, that panel is the answer; if it loads, the panel is the provenance.
 *
 * `Dialog` comes from the design bundle rather than another hand-rolled overlay:
 * Escape and body-scroll locking are already in it. */
/* One citation, opened.
 *
 * **Reader view first, the live page second, and that order was measured.**
 * Across the fifteen most-cited publishers, ten refuse to be framed —
 * `X-Frame-Options` or `frame-ancestors` — and those ten carry 388 of their 689
 * citations, `datacenterdynamics.com` (the most-cited of all) among them. No
 * header of ours can override a publisher's, so a frame-first modal shows
 * "refused to connect" more often than it shows an article.
 *
 * So the first tab is what every read-later tool does with this problem: the
 * readability algorithm over the publisher's own HTML, rendered under our
 * stylesheet, with the stored quotes marked in it. Structure survives —
 * headings, paragraphs, images, links — and a live page that may have been
 * edited since it was cited is not the thing the reader wanted anyway.
 *
 * **The frame is sandboxed with no `allow-` tokens.** It loads same-origin, so
 * the document could otherwise script *our* page; `sandbox=""` gives it an
 * opaque origin and no script at all. That is the second of three guards, after
 * sanitising the HTML server-side and before the document's own
 * `default-src 'none'`. */
function ArticleModal({ article: listed, onClose }) {
  const [pane, setPane] = useState("read");
  /* The list carries an address and the fields it supports; the sentence behind each
     and the excerpt come when the article is opened. They were 70% of what a search
     sent, for articles nobody opened. Until they land the panel shows what the list
     had, and if they never do it stays that way. */
  const [opened, setOpened] = useState(null);
  const url = listed?.url;
  useEffect(() => {
    setPane("read");
    setOpened(null);
    if (!url) return undefined;
    let cancelled = false;
    api(`/api/articles?url=${encodeURIComponent(url)}`)
      .then((payload) => { if (!cancelled) setOpened(payload.article); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [url]);

  if (!listed) return null;
  const article = opened && opened.url === url ? opened : listed;
  const fields = (article.fields || "").split(",").filter(Boolean);
  const quotes = article.quotes || {};
  const dark = document.documentElement.classList.contains("dark")
    || document.documentElement.getAttribute("data-theme") === "dark";
  const readerSrc = `/api/article?url=${encodeURIComponent(article.url)}`
    + (dark ? "&theme=dark" : "");
  return html`
    <${Dialog} open=${true} onOpenChange=${(v) => !v && onClose()}>
      <${DialogContent} className="dc-article">
        <div class="dc-article-head">
          <div style=${{ minWidth: 0 }}>
            <div style=${{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <span style=${chip("--chart-1")}>${article.publisher}</span>
              <span style=${chip(article.source_type === "company_filing"
                || article.source_type === "government_doc" ? "--success" : "--muted-foreground")}
                >${article.source_type}</span>
              <span style=${{ fontFamily: "var(--font-mono)", fontSize: 12,
                              color: "var(--muted-foreground)" }}>
                ${article.published_at
                  ? "published " + String(article.published_at).slice(0, 10)
                  : "crawled " + String(article.fetched_at).slice(0, 10)}</span>
            </div>
            <a href=${article.url} target="_blank" rel="noreferrer" class="dc-article-url"
               >${article.url}</a>
          </div>
          <button type="button" class="dc-xbtn" onClick=${onClose} aria-label="Close">✕</button>
        </div>

        <div class="dc-article-tabs">
          <div class="dc-seg">
            <button type="button" class="dc-seg-btn" aria-pressed=${pane === "read"}
                    onClick=${() => setPane("read")}>Reader</button>
            <button type="button" class="dc-seg-btn" aria-pressed=${pane === "live"}
                    onClick=${() => setPane("live")}>Live page</button>
          </div>
          <span class="dc-article-via">
            ${pane === "read"
              ? "The publisher's own article, extracted and rendered here — most refuse to be framed."
              : "The publisher's live page. Ten of our fifteen most-cited refuse this; a blank panel is the site declining."}
          </span>
          <a href=${article.url} target="_blank" rel="noreferrer" class="dc-article-out"
             >open in a new tab ↗</a>
        </div>

        <div class="dc-article-body">
          ${pane === "live"
            ? html`<iframe class="dc-article-frame" src=${article.url} title=${article.url}
                           referrerpolicy="no-referrer" loading="lazy" />`
            : html`<iframe class="dc-article-frame" src=${readerSrc} sandbox=""
                           title=${"Reader view of " + article.url} />`}
          <aside class="dc-article-side">
            ${fields.length > 0 && html`
              <div>
                <div class="dc-article-h">supports</div>
                ${fields.map((f) => html`
                  <div key=${f} style=${{ marginBottom: 10 }}>
                    <span style=${chip("--success")}>${f}</span>
                    ${quotes[f] && html`
                      <p class="dc-article-quote">“${quotes[f]}”</p>`}
                  </div>`)}
              </div>`}
            ${article.excerpt && html`
              <div>
                <div class="dc-article-h">excerpt</div>
                <p class="dc-article-quote">${article.excerpt}</p>
              </div>`}
            <div>
              <div class="dc-article-h">cited by</div>
              ${article.projects.map((p) => html`
                <div key=${p.id} style=${{ fontSize: 13, marginBottom: 4 }}>
                  <span style=${{ fontFamily: "var(--font-mono)", fontSize: 11,
                                  color: "var(--muted-foreground)" }}>#${p.id}</span>
                  ${" "}${p.name}
                </div>`)}
            </div>
          </aside>
        </div>
      <//>
    <//>`;
}

/* Every publisher, every article, and what each one actually decided.
 *
 * Two requests, each answering half of it. `/api/articles` groups the citations
 * by publisher — it used to be done here, over every project's `sources[]`, which
 * is why those citations had to be in the list payload at all: 75.6 KB of a
 * 252 KB fixture response, carried on every visit to every view so that this one
 * could regroup it. `/api/publishers` adds the measured record — how many stored
 * values each publisher's claims actually decided — and costs ~0.24s, so it
 * stays separate and the list paints without waiting for it.
 *
 * **URLs are deduplicated, and by the server now.** One article routinely cites
 * several projects — 2,758 source rows over 1,928 distinct URLs — and the page
 * wants the article once, carrying the list of projects that rest on it. Moving
 * that server-side also fixed a real defect: the grouping key here was "strip
 * `www.`, keep the last two labels", which turns `bbc.co.uk` into `co.uk`, while
 * the record beside it was keyed by the CLI's registrable domain. They are now
 * the same function.
 *
 * At rest this holds a count per publisher and no articles at all. A card's
 * articles arrive when it is opened. A search arrives with its articles, the newest
 * hundred and how many there are: one letter used to bring back all 20,445 matching
 * it, 26 MB, as the reader typed. */
function SourcesView({ data }) {
  const [open, setOpen] = useState(null);
  const [expanded, setExpanded] = useState(null);
  const [query, setQuery] = useState("");
  const [trust, setTrust] = useState(null);
  const [corpus, setCorpus] = useState(null);
  const [failed, setFailed] = useState(null);
  const [pending, setPending] = useState(false);
  const [loaded, setLoaded] = useState({});

  /* The publisher list — a name, a count and a date each, and no articles.
     Searching goes back to the server because the search reaches inside the
     articles, which are not here: a filter that could only see what had been
     loaded would quietly stop finding things. */
  const needle = useDebounced(query.trim(), 250);
  useEffect(() => {
    let cancelled = false;
    const ctl = new AbortController();
    setFailed(null);
    setPending(true);
    api(`/api/articles${needle ? `?q=${encodeURIComponent(needle)}` : ""}`, { signal: ctl.signal })
      .then((payload) => { if (!cancelled) { setCorpus(payload); setPending(false); } })
      .catch((err) => {
        if (cancelled || ctl.signal.aborted || err.name === "AbortError") return;
        setPending(false);
        setFailed(err.message || "could not read the citations");
      });
    return () => { cancelled = true; ctl.abort(); };
  }, [needle]);

  /* One publisher's articles, fetched when its card is opened and kept after.
     Shipping all of them so that one card can be expanded is the same mistake
     this view was built to undo, one level down — 1.25 MB on a 437-project fleet
     to show what a click needs 40 KB of. A search result's card already has its
     articles, and asks only if it is still open once the search is cleared. */
  const expand = (host) => setExpanded((current) => (current === host ? null : host));
  const missing = expanded && loaded[expanded] === undefined && (corpus?.publishers || [])
    .some((g) => g.host === expanded && !g.loaded) ? expanded : null;
  useEffect(() => {
    if (!missing) return;
    setLoaded((cur) => ({ ...cur, [missing]: null }));  // null: asked for, not yet here
    api(`/api/articles?host=${encodeURIComponent(missing)}`)
      .then((payload) => {
        const group = (payload.publishers || []).find((g) => g.host === missing);
        setLoaded((cur) => ({ ...cur, [missing]: (group && group.loaded) || [] }));
      })
      .catch(() => setLoaded((cur) => ({ ...cur, [missing]: [] })));
  }, [missing]);

  /* The publisher record rides on `/api/publishers` rather than `/api/dataset`,
     because the survey costs ~0.24s and the dataset is refetched after every run.
     The list below paints from data already in hand; this only fills in the
     "decided" column when it arrives. */
  useEffect(() => {
    let cancelled = false;
    api("/api/publishers")
      .then((payload) => { if (!cancelled) setTrust(payload); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  const publishers = useMemo(() => {
    /* Grouped by the server; ranked here, because the ranking depends on the
       second request. The measured record is keyed onto the same publisher
       identity the CLI prints, and is absent for a host that has decided
       nothing yet — which is most of them. */
    const stats = new Map((trust?.sources?.deciding || []).map((h) => [h.host, h]));
    return (corpus?.publishers || [])
      .map((g) => ({ ...g, stat: stats.get(g.host) || null }))
      .sort((a, b) => (b.stat?.decisive || 0) - (a.stat?.decisive || 0)
        || b.articles - a.articles
        || a.host.localeCompare(b.host));
  }, [corpus, trust]);

  if (failed) {
    return html`
      <div class="dc-view dc-rise" style=${{ display: "grid", gap: 16, padding: "22px 26px 60px" }}>
        <${Alert} variant="danger"><div>
          <div class="mrd-alert-title">The citations could not be read</div>
          <div class="mrd-alert-desc">${failed}</div>
        </div><//>
      </div>`;
  }
  if (!corpus) {
    /* Six placeholder publisher cards. The shape of the answer while it is on
       its way — not a spinner, which says "something is happening" and nothing
       about what. */
    return html`
      <div class="dc-view dc-rise" style=${{ display: "grid", gap: 16, padding: "22px 26px 60px" }}
           aria-busy="true">
        <${Skeleton} className="mrd-shimmer" style=${{ height: 38, maxWidth: 520 }} />
        <${Skeleton} className="mrd-shimmer" style=${{ height: 96 }} />
        ${[0, 1, 2, 3, 4, 5].map((i) => html`
          <${Skeleton} key=${i} className="mrd-shimmer" style=${{ height: 62 }} />`)}
      </div>`;
  }

  const shown = publishers;
  const totals = corpus.totals || {};
  const articles = totals.articles || 0;
  // What is on screen is a search's answer, not the resting list: said by the answer,
  // since the box may already hold the next question.
  const searched = totals.matched != null;
  const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
  /* How much of the dataset rests on its single largest publisher.
   *
   * The list was ordered by decided values and said so — but ordering answers
   * "which is biggest" and the question a reader of a citation list actually has
   * is "how much of this is one outlet". That is a ratio, and a ranked list
   * cannot show a ratio. Measured on this project's own history it is the number
   * that mattered: one outlet once decided 72% of the editorial citations.
   *
   * Of every value any citation decided, as the survey counted them — never the sum
   * over the publishers on screen, which a search narrows. */
  const decidedTotal = trust?.sources?.decisions || 0;
  const leader = trust?.sources?.deciding?.[0];
  const maxDecided = leader ? leader.decisive : 0;
  const share = (n) => (decidedTotal > 0 ? Math.round((n / decidedTotal) * 100) : 0);

  return html`
    <div class="dc-view dc-rise" style=${{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)",
                     gap: 16, padding: "22px 26px 60px" }}>
      <${Eyebrow} figure="fig. 06 — sources" title="Everything this rests on">
        ${!searched && `${plural(articles, "article")} across ${plural(publishers.length, "publisher")}. `}Ordered by how many
        stored values each publisher's claims actually decided — not by how often it is cited,
        which is a measure of how much we read rather than how much it was worth reading.
        Open one to read it; what it supports is listed beside it either way.
      <//>

      ${/* The three numbers a citation list is actually asked for, before the
            list itself. Same tile row the capex page opens with. They are about
            all of it, so a search puts them away. */ ""}
      ${!searched && decidedTotal > 0 && html`
        <${Card}>
          <div class="dc-capex-cover">
            ${[[`${share(maxDecided)}%`, "rests on one publisher",
                `${leader ? leader.host : "the largest"} decided ${maxDecided} of the ${decidedTotal} values any citation decided — a dataset concentrated on one outlet inherits that outlet's mistakes`],
               [publishers.length.toLocaleString(), "publishers in all",
                "distinct domains; corroboration counts per domain, so two articles from one outlet are one source"],
               [decidedTotal.toLocaleString(), "values resting on them",
                "stored values where some citation's claim is the one that won — a publisher deciding nothing is being read without being used"],
              ].map(([big, label, why]) => html`
              <div key=${label} class="dc-kpi">
                <span class="dc-kpi-value dc-num">${big}</span>
                <span class="dc-kpi-label">${label}</span>
                <span class="dc-kpi-why" title=${why}>${why}</span>
              </div>`)}
          </div>
        <//>`}

      <${Card}>
        <div style=${{ padding: "12px 20px" }}>
          <${Input} placeholder="Filter by publisher or URL…" value=${query}
                    onInput=${(e) => setQuery(e.target.value)} />
          ${searched && totals.matched > 0 && html`
            <p class="dc-num" aria-live="polite"
               style=${{ margin: "8px 0 0", fontSize: 12, color: "var(--muted-foreground)" }}>
              ${totals.shown < totals.matched
                ? `The first ${totals.shown} of ${plural(totals.matched, "article")} that match, newest first. Type more to narrow it.`
                : `${plural(totals.matched, "article")} match${totals.matched === 1 ? "es" : ""}.`}
            </p>`}
        </div>
      <//>

      ${shown.map((p) => html`
        <div key=${p.host} class=${`dc-paged${pending ? " dc-paged--stale" : ""}`}>
        <${Card}>
          <button type="button" class="dc-disclose"
                  aria-expanded=${expanded === p.host}
                  onClick=${() => expand(p.host)}>
            <span style=${{ display: "grid", gap: 3, minWidth: 0, flex: 1 }}>
              <span style=${{ fontSize: 15, fontWeight: 500 }}>${p.host}</span>
              <span style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
                ${p.stat && p.stat.decisive
                  ? html`<b style=${{ fontWeight: 600, color: "var(--foreground)" }}
                      >${p.stat.decisive}</b> stored value${p.stat.decisive === 1 ? " rests" : "s rest"} on
                      it${share(p.stat.decisive) ? ` · ${share(p.stat.decisive)}% of all` : ""}`
                  : trust ? "nothing here rests on it yet" : "counting what rests on it"}
                ${" · "}${!searched ? `${plural(p.articles, "article")} read`
                  : totals.shown < totals.matched ? `${p.articles} of the first ${totals.shown}`
                  : `${plural(p.articles, "article")} matching`}
                ${p.stat && p.stat.contested > 0 && html`<span style=${{ color: "var(--warning)" }}
                  title="values where this publisher's figure won over a different figure from somebody else — the citations most worth checking"
                  >${" · "}${p.stat.contested} over a disagreeing source</span>`}</span>
              ${maxDecided > 0 && html`<div style=${{ maxWidth: 260 }}>
                <${ShareBar} value=${(p.stat && p.stat.decisive) || 0} max=${maxDecided}
                  title=${`${(p.stat && p.stat.decisive) || 0} of ${decidedTotal} decided values`} />
              </div>`}
            </span>
            <span style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
              ${expanded === p.host ? "hide" : "show"}</span>
          </button>
          ${expanded === p.host && html`
            <div style=${{ padding: "0 16px 12px" }}>
              ${/* Asked for and not yet here: placeholder rows in the shape of
                   the list, rather than a card that opens onto nothing. */ ""}
              ${!(p.loaded || loaded[p.host]) && [0, 1, 2, 3].map((i) => html`
                <${Skeleton} key=${i} className="mrd-shimmer"
                             style=${{ height: 26, margin: "6px 0" }} />`)}
              ${(p.loaded || loaded[p.host] || []).map((a) => html`
                <button key=${a.url} type="button" class="dc-srcrow"
                        onClick=${() => setOpen(a)}>
                  <span class="dc-num" style=${{ fontSize: 11, color: "var(--muted-foreground)" }}>
                    ${(a.published_at || a.fetched_at || "").slice(0, 10)}</span>
                  <span style=${{ minWidth: 0 }}>
                    <span class="dc-srcurl">${a.url}</span>
                    ${(a.fields || "") && html`
                      <span style=${{ display: "block", fontSize: 11,
                                      color: "var(--muted-foreground)", marginTop: 2 }}>
                        supports ${a.fields}</span>`}
                  </span>
                  <span style=${{ fontSize: 11, color: "var(--muted-foreground)",
                                  whiteSpace: "nowrap" }}>
                    ${a.projects.length} project${a.projects.length === 1 ? "" : "s"}</span>
                </button>`)}
            </div>`}
        <//>
        </div>`)}

      ${shown.length === 0 && html`
        <${EmptyState} variant="dashed" title="Nothing matches"
          description="No publisher or URL contains that." />`}

      <${ArticleModal} article=${open} onClose=${() => setOpen(null)} />
    </div>`;
}

/* One Lucide icon, drawn from `window.lucide` (`vendor/lucide-icons.js`, a subset:
 * a name not in it draws nothing, and `scripts/subset_icons.py` adds it). */
function Icon({ name, size = 18 }) {
  const node = (window.lucide || {})[name];
  if (!node) return null;
  return React.createElement(
    "svg",
    { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
      strokeWidth: 1.9, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true,
      className: "dc-icon" },
    ...node.map(([tag, attrs], i) => React.createElement(tag, { key: i, ...attrs })),
  );
}

const VIEW_ICONS = {
  updates: "Newspaper", monitor: "Eye", projects: "Table2", rules: "Scale",
  sources: "BookOpen", map: "Map", capex: "Wallet",
};

/* Sign out, and say so when it did not happen.
 *
 * A plain fetch rather than `api()`, whose 401 handling would bounce an already
 * expired session through the sign-in page with this page as `next`. The server
 * answers a sign-out 200 whatever the cookie holds, so anything but ok means the
 * request never landed — and the control says so instead of pretending.
 *
 * Only ever a replace to `/signin?out=1`, never a reload: reloading /projects/42
 * signed out is the server's redirect to /signin?next=/projects/42, which would
 * show the next person at this computer where the last one was. */
function useSignOut() {
  const [failed, setFailed] = useState(false);
  const signOut = async () => {
    try {
      const res = await fetch("/api/logout", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      if (res.ok) {
        window.location.replace("/signin?out=1");
        return;
      }
    } catch {
      // A network error: the same as a refusal, as far as the reader is concerned.
    }
    setFailed(true);
  };
  return [signOut, failed];
}

const SIGN_OUT_FAILED = "Couldn't sign out. Check your connection, then try again.";

/* One row of the frame's navigation: an icon and a label, the current page marked
 * with `aria-current`, which the CSS draws as the honey bar. */
function NavItem({ icon, label, active, onClick, title }) {
  return html`
    <button type="button" class="dc-nav-item" aria-current=${active ? "page" : undefined}
            title=${title || label} onClick=${onClick}>
      <${Icon} name=${icon} /><span class="dc-nav-label">${label}</span>
    </button>`;
}

/* The reader's own controls, the same list in the sidebar's foot and the phone's
 * More sheet. `after` runs once a choice is made — the sheet closes itself. */
function OwnItems({ view, goto, data, dark, setDark, after = () => {} }) {
  const [signOut, failed] = useSignOut();
  const account = data.account;
  const go = (key) => { after(); goto(key); };
  return html`
    ${account && account.admin && html`
      <${NavItem} icon="ShieldCheck" label="Admin" active=${view === "admin"} onClick=${() => go("admin")} />`}
    <${NavItem} icon="CircleHelp" label="Help" onClick=${() => { window.location.href = "/help"; }} />
    <${NavItem} icon=${dark ? "Sun" : "Moon"} label=${dark ? "Light theme" : "Dark theme"}
                onClick=${() => { setDark((d) => !d); after(); }} />
    ${account && html`
      <${NavItem} icon="CircleUser" label=${account.name || account.email}
                  title=${`${account.email} — your account and password`}
                  active=${view === "account"} onClick=${() => go("account")} />
      <${NavItem} icon="LogOut" label=${failed ? "Retry sign-out" : "Sign out"}
                  title=${failed ? SIGN_OUT_FAILED : "Sign out"} onClick=${signOut} />`}`;
}

/* The frame, on a screen wide enough for one: every page, then the reader's own
 * controls at the foot. It replaced a top bar whose seven tabs, counts and account
 * controls needed 1,535px and wrapped below that. Between 768 and 1,023px it is a
 * rail of icons with the labels as tooltips; below 768 it is hidden and `TabBar`
 * takes over. */
function Sidebar(props) {
  const { view, goto, data } = props;
  return html`
    <aside class="dc-side" aria-label="Pages">
      <button type="button" class="dc-brand" onClick=${() => goto("updates")}
              aria-label="dc-tracker, Updates">
        <${Mark} /><span class="dc-brand-word">dc-tracker</span>
      </button>
      <nav class="dc-nav">
        ${VIEWS.map(([key, label]) => html`
          <${NavItem} key=${key} icon=${VIEW_ICONS[key]} label=${label}
                      active=${view === key} onClick=${() => goto(key)} />`)}
      </nav>
      <div class="dc-nav dc-nav--foot">
        <${OwnItems} ...${props} />
        <div class="dc-side-meta dc-num" title="The version running, and the campuses it holds">
          v${data.version} · ${(data.totals.projects || 0).toLocaleString("en-US")} campuses
        </div>
      </div>
    </aside>`;
}

/* The frame on a phone: the four pages a thumb reaches for most, and More for the
 * rest and the account. A sheet of 44px rows rather than a menu, because that is
 * what a thumb can hit; Escape, the backdrop and every choice close it. */
const TAB_VIEWS = ["updates", "monitor", "projects", "map"];

function TabBar(props) {
  const { view, goto } = props;
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  const close = () => setOpen(false);
  const labels = Object.fromEntries(VIEWS);
  const rest = VIEWS.filter(([key]) => !TAB_VIEWS.includes(key));
  return html`
    ${open && html`<div class="dc-sheet-backdrop" onClick=${close} />`}
    ${open && html`
      <div class="dc-sheet" role="dialog" aria-label="More pages">
        ${rest.map(([key, label]) => html`
          <${NavItem} key=${key} icon=${VIEW_ICONS[key]} label=${label} active=${view === key}
                      onClick=${() => { close(); goto(key); }} />`)}
        <div class="dc-sheet-rule" />
        <${OwnItems} ...${props} after=${close} />
      </div>`}
    <nav class="dc-tabbar" aria-label="Pages">
      ${TAB_VIEWS.map((key) => html`
        <button key=${key} type="button" class="dc-tab" aria-current=${view === key ? "page" : undefined}
                onClick=${() => { close(); goto(key); }}>
          <${Icon} name=${VIEW_ICONS[key]} size=${20} /><span>${labels[key]}</span>
        </button>`)}
      <button type="button" class="dc-tab" aria-expanded=${open}
              aria-current=${!TAB_VIEWS.includes(view) ? "page" : undefined} onClick=${() => setOpen(!open)}>
        <${Icon} name="Ellipsis" size=${20} /><span>More</span>
      </button>
    </nav>`;
}

function App() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  /* The URL is the view. `window.DC_VIEW` is stamped into the shell by whichever
     path the server was asked for, so a deep link opens on the right page rather
     than painting the default and swapping — which reads as a flash of the wrong
     screen. */
  const [view, setView] = useState(() => window.DC_VIEW || "updates");
  /* The project whose page is open, or null for a list view. Stamped the same way
     `DC_VIEW` is, so `/projects/12` opens on that project rather than painting
     the table and replacing it.

     This used to be `openId` and it used to be state only — a drawer with no URL.
     It is a route now, which is the whole change: a project can be linked,
     refreshed and reached with the back button, like every other page here. */
  const [projectId, setProjectId] = useState(() => window.DC_PROJECT || null);
  /* `/projects/<id>/sources` and `/companies/<slug>`, stamped the same way. */
  const [projectSub, setProjectSub] = useState(() => window.DC_SUB || "");
  const [companySlug, setCompanySlug] = useState(() => window.DC_COMPANY || "");
  const [dark, setDark] = useState(false);
  const watch = useWatchState(data?.allow_watch);

  const load = useCallback(() => api("/api/dataset").then((payload) => {
    setData(payload);
    setError(null);
    // The whole error object, not just its message: `unreachable` is what lets
    // the page say "nothing answered" instead of blaming the database. A network
    // failure (fetch rejects outright, no response at all) is unreachable too.
  }).catch((e) => setError({
    message: e.message || "the request failed before it reached the server",
    unreachable: e.unreachable === undefined ? e.name === "TypeError" : e.unreachable,
    // `status` as well, and for the same reason: the panel distinguishes a
    // console whose own modules disagree (503) from one that could not read the
    // data, and dropping the code here left it unable to tell.
    status: e.status,
  })), []);
  const goto = useCallback((key, { push = true } = {}) => {
    setView(key);
    setProjectId(null);
    setProjectSub("");
    setCompanySlug("");
    /* `pushState`, not a real navigation: the bundle and the dataset are already
       in memory, so re-fetching either to change tab would be slower than the tab
       switch it replaces. The URL is kept honest so refresh, back and a pasted
       link all land where the reader expects. */
    if (push && window.location.pathname !== "/" + key) {
      window.history.pushState({ view: key }, "", "/" + key);
    }
  }, []);

  /* Open one project's page. Same mechanism as `goto` — the URL is the state —
     and the reason every caller switched to it: the drawer this replaces was
     React state with no URL, so a project was the one thing in the console you
     could not link to. */
  const openProject = useCallback((id, { push = true, sub = "" } = {}) => {
    if (id == null) return;
    setView("projects");
    setProjectId(id);
    setProjectSub(sub);
    setCompanySlug("");
    const path = `/projects/${id}${sub ? `/${sub}` : ""}`;
    if (push && window.location.pathname !== path) {
      window.history.pushState({ view: "projects", project: id }, "", path);
    }
    window.scrollTo({ top: 0 });
  }, []);

  /* One company's page: every campus it builds or occupies. */
  const openCompany = useCallback((slug, { push = true } = {}) => {
    if (!slug) return;
    setView("company");
    setProjectId(null);
    setProjectSub("");
    setCompanySlug(slug);
    const path = `/companies/${slug}`;
    if (push && window.location.pathname !== path) {
      window.history.pushState({ view: "company", company: slug }, "", path);
    }
    window.scrollTo({ top: 0 });
  }, []);

  /* Back and forward. `push: false` so replaying history does not re-push it.
     Unlike before, the path is matched rather than trusted: an unrecognised one
     used to fall through every view guard and render a blank page. */
  useEffect(() => {
    const onPop = () => {
      const path = window.location.pathname;
      const match = /^\/projects\/(\d+)(\/sources)?$/.exec(path);
      if (match) return openProject(Number(match[1]), { push: false, sub: match[2] ? "sources" : "" });
      const company = /^\/companies\/([a-z0-9][a-z0-9-]*)$/.exec(path);
      if (company) return openCompany(company[1], { push: false });
      const key = path.replace(/^\//, "");
      const known = VIEWS.some(([v]) => v === key) || ACCOUNT_VIEWS.includes(key);
      goto(known ? key : "updates", { push: false });
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [goto, openProject, openCompany]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { document.documentElement.classList.toggle("dark", dark); }, [dark]);

  if (error) {
    // Three different failures, and telling a reader the wrong one costs them a
    // debugging session: nothing answering at all, the server answering that its
    // own code is inconsistent, and the server failing to read the data. Only the
    // last is about the database.
    //
    // The middle case was added after it cost exactly that. A console published
    // the night before answered `/api/dataset` with "internal error"; this page
    // said "could not read the database"; the database was fine and had been read
    // on that very request. The tree had been merged underneath a running process,
    // so a module loaded at startup and one imported after the merge disagreed.
    // The server now names that case — see `Handler._stale_source`.
    const unreachable = !!error.unreachable;
    const stale = error.status === 503 && /source changed on disk/.test(error.message || "");
    return html`<div style=${{ padding: 40, maxWidth: "70ch" }}>
      <${Alert} variant=${unreachable || stale ? "warning" : "danger"}><div>
        <div class="mrd-alert-title">
          ${unreachable
            ? "The console is not answering"
            : stale
            ? "The console is running code that has since changed"
            : "The console could not read the database"}
        </div>
        <div class="mrd-alert-desc" style=${{ whiteSpace: "pre-wrap" }}>${error.message}</div>
        ${unreachable && html`
          <div class="mrd-alert-desc" style=${{ marginTop: 8 }}>
            Nothing is wrong with the data — this page just cannot reach the server. If you
            restarted it, give it a few seconds.
            ${" "}
            <button type="button" class="dc-link" onClick=${() => window.location.reload()}>
              Try again
            </button>.
          </div>`}
      </div><//>
    </div>`;
  }
  if (!data) {
    return html`<div style=${{ padding: 26, display: "grid", gap: 12 }}>
      ${[88, 72, 80, 64].map((w, i) => html`
        <${Skeleton} key=${i} className="mrd-shimmer" height=${18} width=${w + "%"} />`)}
    </div>`;
  }

  return html`
    <div class="dc-shell">
      <${Sidebar} view=${view} goto=${goto} data=${data} dark=${dark} setDark=${setDark} />
      <div class="dc-main" id="dc-page">
        <header class="dc-topbar">
          <button type="button" class="dc-brand" onClick=${() => goto("updates")}
                  aria-label="dc-tracker, Updates">
            <${Mark} /><span class="dc-brand-word">dc-tracker</span>
          </button>
          <span class="dc-topbar-meta dc-num">v${data.version}</span>
        </header>

        ${view === "updates" && html`<${UpdatesView} data=${data} onOpen=${openProject} onGoto=${goto} />`}
        ${view === "monitor" && html`<${MonitorView} api=${api} onOpen=${openProject} onGoto=${goto}
                                                  onOpenCompany=${openCompany}
                                                  ListEditor=${WatchlistEditor} projects=${data.projects}
                                                  onListChanged=${watch.refresh} />`}
        ${view === "company" && companySlug && html`
          <${CompanyPage} slug=${companySlug} data=${data} onOpen=${openProject}
                          onGoto=${goto} onListChanged=${watch.refresh} onOpenCompany=${openCompany} />`}
        ${/* One project's page, or the table. The page fetches its own detail, so it
              needs the id rather than a row out of the list payload. */ ""}
        ${view === "projects" && projectId != null && projectSub === "sources"
          ? html`<${ProjectSourcesPage} id=${projectId} data=${data}
                   onBack=${() => openProject(projectId)} />`
          : view === "projects" && projectId != null
          ? html`<${ProjectPage} id=${projectId} data=${data} watch=${watch} onGoto=${goto}
                   onOpenCompany=${openCompany}
                   onAllSources=${() => openProject(projectId, { sub: "sources" })}
                   onBack=${() => goto("projects")} />`
          : view === "projects" && html`<${ProjectsView} data=${data} onOpen=${openProject}
                                                         watch=${watch} onGoto=${goto} />`}
        ${view === "rules" && html`<${RulesView} api=${api} onOpen=${openProject} />`}
        ${view === "sources" && html`<${SourcesView} data=${data} />`}
        ${view === "map" && html`<${MapView} data=${data} api=${api} onOpen=${openProject}
                                            Eyebrow=${Eyebrow} />`}
        ${view === "capex" && html`
          <${CapexView} data=${data} allowAi=${data.allow_ai} aiOff=${data.ai_off} onOpen=${openProject} />`}
        ${view === "account" && html`<${AccountView} data=${data} api=${api} />`}
        ${view === "admin" && html`<${AdminView} data=${data} api=${api} />`}
      </div>
      <${TabBar} view=${view} goto=${goto} data=${data} dark=${dark} setDark=${setDark} />
    </div>`;
}

ReactDOM.createRoot(document.getElementById("root")).render(html`<${App} />`);
