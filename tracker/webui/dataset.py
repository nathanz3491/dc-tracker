"""The payload the console renders, assembled from the modules that own each part.

Nothing here restates a rule that lives elsewhere. Tracks come from `tracker.tracks`,
vocabularies from `tracker.vocab`, source weights from `tracker.confidence`, field
coverage from `tracker.gaps`, the queue from `tracker.ingest.discover`. If a rule
were copied into this file it would be a second definition free to drift from the
one the CLI enforces, and the whole value of the console is that it shows the same
judgements the commands make.

The shape is the mockup's, so the ported view code needs no translation layer.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any, Final

from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tracker import __version__
from tracker import delays as delays_mod
from tracker import parties as parties_mod
from tracker import required as required_list
from tracker.confidence import SOURCE_WEIGHTS, cited_fields
from tracker.dedup import company_key, company_slug, customer_key
from tracker.export import fetch_projects, iso, to_json_object
from tracker.gaps import measure as measure_gaps
from tracker.gaps import worst as worst_gaps
from tracker.models import IngestUrl
from tracker.supply import delay_risk, still_to_come
from tracker.tracks import RISK_TRACK, TRACK_LABELS, TRACK_MILESTONES, TRACKS
from tracker.upsert import agent_finds, any_claim, blocker_rationale
from tracker.vocab import (
    EVENT_TYPES,
    PHASES,
    RISK_CATEGORIES,
    RISK_SEVERITIES,
    SOURCE_TYPES,
    TRACKED_FIELDS,
)
from tracker.webui import faults

log = logging.getLogger(__name__)

#: How many queued candidates and failed URLs to ship. The queue is a triage
#: surface, not an archive; an operator who wants all of it has `tracker queue`.
QUEUE_LIMIT = 200


def _iso_of(project) -> str | None:
    """Which interconnection queue this project came out of, if any.

    Read off the ISO ingest's extractor stamp (`pjm:v3:sha256=…`) rather than
    guessed from the state. Several states are split between ISOs and one is
    served by none, so a state->ISO table would be an invention presented as a
    fact — the same objection `ingest geo` raises against guessing a county for a
    city that spans four.
    """
    for source in project.sources:
        if source.source_type != "iso_queue":
            continue
        stamp = (source.extractor or "").split(":", 1)[0].strip().lower()
        if stamp:
            return stamp.upper()
    return None


def _nulls(project) -> dict[str, dict[str, Any]]:
    """Why each empty tracked field is empty.

    A NULL is not always a gap, and the table has been unable to say so. Most of
    the dashes on screen are correct answers — `mw_built` on a project that has
    not broken ground, `customer` on a self-built campus — and rendering them
    identically to a genuinely unknown value makes the dataset look thin when it
    is merely honest.

    `gaps.for_project` already draws that line and nothing was reading it.
    """
    from tracker.gaps import FILLED, MISSING, for_project, unpublished
    from tracker.vocab import TRACKED_FIELDS

    searched_out = unpublished(project)
    out: dict[str, dict[str, Any]] = {}
    for state in for_project(project, TRACKED_FIELDS):
        if state.status == FILLED:
            continue
        if state.status == MISSING and state.field in searched_out:
            out[state.field] = _not_stated(project, state.field)
            continue
        out[state.field] = {"status": state.status, "reason": state.reason}
    return out


def _not_stated(project, field: str) -> dict[str, Any]:
    """A field searched for twice and set by nothing: "not stated", or a figure seen.

    The search agent may look for investment and never set it (`upsert.WITHHELD`), so
    a searched-out investment is either one nobody published or one only the agent
    found. The two read differently: the second is a lead for a person, not an
    absence.

    **Only a withheld field has such a find.** Everywhere else the agent's claim took
    part in the merge, so one that set nothing was ruled out or refused, and offering
    it as a lead would put back what a decision removed. Reading every field this way
    also stopped the whole Projects table from 2026-12-18: a searched-out online date
    is text, and formatting it as money raised on the first page's tenth row.

    A find is on the agent's own citation or, when the row cited the article already, on
    the article reader's; `upsert.agent_finds` knows both, and leaves out a figure this row
    has ruled out or refused anywhere.

    **"No source published one" is said only when none did.** On 2026-12-23 it was said of
    1,037 empty fields, and on 177 of them a citation on the row did give a value: on DOE's
    Paducah campus 34 give an investment, every one ruled out or refused.
    """
    seen = agent_finds(project, field)
    if seen:
        figures = ", ".join(f"${v / 1e9:,.1f}B" if v >= 1e9 else f"${v / 1e6:,.0f}M" for v in seen)
        return {
            "status": "unconfirmed_find",
            "reason": f"Searched twice and not set. The search agent found {figures}, "
            "which it may not set on its own; a person or the article reader has to "
            "confirm it is this campus's cost.",
        }
    what = "investment" if field == "investment_usd" else field.replace("_", " ")
    came_to = (
        "what its sources give was set aside: ruled out, out of date, about something else, "
        "or with no sentence behind it"
        if any_claim(project, field)
        else "no source published one"
    )
    return {
        "status": "not_stated",
        "reason": f"No {what} stated. Searched for twice, and {came_to}.",
    }


#: What each refusal means to somebody looking at the chip, and what it asks of
#: them. The distinction is the point: two of these send you to find a source,
#: and two send you to correct something you already have. `agent_only` is absent on
#: purpose: it is said of a figure no stored value rests on, and `_not_stated` says it.
_REASON_NOTES: dict[str, str] = {
    "no_quote": "the source asserted this and quoted nothing for it",
    "quote_unverified": "the quote offered for this is not in the article",
    "quote_off_target": "the article's sentence for this does not state this value",
    "out_of_scale": "quoted, but implausible for a site this size — usually a "
    "programme-wide total quoted in an article about one campus",
    "listing_date": "the only date given is a directory's own — when it listed, "
    "updated or first reported the site — not when the project was announced",
    "speculative": "quoted, but an extrapolation, a projection or somebody else's estimate, "
    "not a figure the builder committed to — never the campus's investment",
    "contract_value": "quoted, but the value of a customer contract, not money spent "
    "building the site — never the campus's investment",
    "purchase_price": "quoted, but what was paid for land, a building or a company, not "
    "money spent building the site — never the campus's investment",
    "financing": "quoted, but a loan or a financing round — the borrowed share of a cost, "
    "not the cost — never the campus's investment",
    "not_spending": "quoted, but a tax incentive, revenue or an economic-impact figure, not "
    "money spent building the site — never the campus's investment",
    "covers_more": "quoted, but a figure for more than this campus — several campuses, a "
    "county's total, or a power plant with it — never the campus's value",
    "build_out": "quoted, but the date the whole campus is finished, not the date it first "
    "comes online — never the campus's online date",
}


def _unconfirmed_because(project) -> dict[str, dict[str, str]]:
    """Why a 待确认 value is 待确认, as the ingest gate recorded it.

    One tier, several causes, and they call for opposite work. The usual one is
    that nothing quotable backs the value, and the answer is another source. The
    other is that the quote is real and the figure is not this site's — a
    programme total lifted from an article about one campus — and the answer is
    to correct it. Showing both as the same amber chip tells a reader to go
    looking for a citation that already exists.

    Read as the gate recorded it (`source.unconfirmed_reasons`, migration 0013),
    never recomputed: recomputing the ratio from the merged values would sometimes
    accuse a figure no gate ever demoted. This used to reconstruct the one reason it
    could by string-matching a marker in the project's notes, which could only ever
    see the scale demotion; the column is that seam made explicit. Read off the
    fact table's `reason` (`facts.Statements`), like the rest of the page's evidence.

    A source older than 0013 has no reason recorded, and gets no chip rather than
    a guessed one.
    """
    from tracker.facts import Statements

    said = Statements(project)
    out: dict[str, dict[str, str]] = {}
    for source in project.sources:
        for field_name, code in said.reasons(source):
            note = _REASON_NOTES.get(code)
            # An unrecognised code is a newer writer than this reader. Say
            # nothing rather than invent a gloss for it.
            if note and field_name not in out:
                out[field_name] = {"code": code, "note": note}
    return out


def _queue(session: Session) -> list[dict[str, Any]]:
    from tracker.ingest import discover

    identities = discover.project_identities(session)
    implied = discover.newsroom_companies()
    rows = discover.pending(session, limit=QUEUE_LIMIT)
    return [
        {
            "url": row.url,
            "title": row.title,
            "feed": row.feed,
            "published_at": row.published_at.isoformat() if row.published_at else None,
            "status": row.status,
            # `depth` is what the crawl path's depth-first ordering keys on: this
            # candidate is about a project already tracked, so reading it deepens a
            # row rather than adding another single-source one.
            "depth": discover.matches_known_project(
                row.url, row.title, identities, implied_companies=implied
            ),
        }
        for row in rows
    ]


def _failed(session: Session) -> list[dict[str, Any]]:
    """Unreadable URLs grouped by host, because the cause is almost always the host.

    34 separate 403s from one Cloudflare-fronted domain is one fact, not 34. Listing
    them individually buried the two hosts that were merely rate-limited and could
    be retried.
    """
    from urllib.parse import urlsplit

    from tracker.ingest import discover

    grouped: dict[str, dict[str, Any]] = {}
    for row in discover.failed(session, limit=QUEUE_LIMIT):
        host = urlsplit(row.url).netloc or "?"
        entry = grouped.setdefault(
            host,
            {"host": host, "count": 0, "http_status": row.http_status, "statuses": {}, "urls": []},
        )
        entry["count"] += 1
        if row.http_status:
            entry["statuses"][str(row.http_status)] = (
                entry["statuses"].get(str(row.http_status), 0) + 1
            )
        if len(entry["urls"]) < 5:
            entry["urls"].append({"url": row.url, "status": row.status, "error": row.error})
    for entry in grouped.values():
        if entry["statuses"]:
            entry["http_status"] = int(max(entry["statuses"], key=lambda k: entry["statuses"][k]))
    return sorted(grouped.values(), key=lambda e: (-e["count"], e["host"]))


def _gaps(session: Session) -> dict[str, Any]:
    gaps = measure_gaps(session)
    return {
        "fields": [
            {
                "field": g.field,
                "filled": g.filled,
                "applicable": g.applicable,
                "missing": g.missing,
                "pct": g.pct,
                "measurable": g.measurable,
                "note": g.note,
            }
            for g in gaps
        ],
        "worst": [g.field for g in worst_gaps(gaps)],
    }


def _capex(session: Session) -> dict[str, Any]:
    """Capacity by the company buying it, plus what would make it wrong.

    The duplicate warning ships with this and not with `gaps`, for the reason
    `capex.suspected_duplicates` gives: a row stored twice is a nuisance in a
    site listing and a wrong number the moment anything groups by end customer.
    Abilene was in the database four times, and 1.2 GW was counted four times
    against OpenAI until the rollup learned to skip the extra rows. The place to
    offer the real repair — the merge — is still next to the figure it corrupts.

    Groups carry ids only. Every project is already in the payload, so the page
    looks the rows up rather than being sent a second, driftable copy of them.

    `year_columns` / `quarter_columns` are computed here rather than in the
    browser: which years the grid shows — including an empty 2029 between a
    dated 2028 and 2030 — is a judgement, and the browser never re-implements a
    judgement (docs/architecture.md).

    **What it costs, and why it used to cost twice that.** Measured on a copy of
    production: ~1,000 ms and 2,031 statements before, because the duplicate
    finder ran twice (once here, once inside `rollup`), every buyer re-scanned
    every open risk for its worst one, and each helper lazy-loaded every
    project's relationships afresh. It is one finder run, one risk scan and one
    load of the rows now — see `capex.working_set` — for the same payload,
    byte for byte (`tests/test_capex.py` holds it to that).
    """
    return capex_bundle(session)[0]


def capex_bundle(session: Session) -> tuple[dict[str, Any], list[Any]]:
    """The capex payload, and the `capex.Position`s it was built from.

    One computation for both, because both readers want the same rollup: the
    view draws the payload, and the hover card's briefing needs one `Position`
    object. The console caches this pair (`webui/reads.py`), so a hover after
    the view has opened costs a lookup rather than a second rollup — and cannot
    describe a position the table is not showing.
    """
    from tracker import capex as capex_mod

    with capex_mod.working_set(session):
        pairs = capex_mod.suspected_duplicates(session)
        positions = capex_mod.rollup(session, pairs=pairs)
        return _capex_payload(session, pairs, positions), positions


def _capex_payload(session: Session, pairs: list[Any], positions: list[Any]) -> dict[str, Any]:
    from tracker import capex as capex_mod
    from tracker.company import display_names

    names = display_names(session)
    worst = capex_mod.blocking_risks(session)
    as_of = capex_mod.as_of()
    as_of_quarter = f"{as_of.year}Q{(as_of.month - 1) // 3 + 1}"
    return {
        "coverage": capex_mod.coverage(session),
        "years": capex_mod.horizon(positions),
        "quarters": capex_mod.quarters(positions),
        "year_columns": capex_mod.year_columns(positions, start=as_of.year),
        # What the width budget could not fit, so the page can say the year columns
        # do not sum to the planned total rather than publishing a total that
        # quietly does not add up. Empty whenever the grid fits.
        "year_columns_dropped": capex_mod.year_columns_dropped(positions, start=as_of.year),
        "quarter_columns": capex_mod.quarter_columns(positions, start=as_of_quarter),
        "date_precision": capex_mod.date_precision(session),
        # How many stored capacities say which KIND of megawatt they are. The
        # `unrecorded` bucket is the one to render: those figures are not
        # comparable with the ones that do say, and the share is the measurement
        # the axis was added to make. Counted here rather than in the page for
        # the reason this module opens with — two definitions of one number are
        # free to disagree.
        "basis_census": capex_mod.basis_census(session),
        "basis_unrecorded_key": capex_mod.BASIS_UNRECORDED,
        # One dollar figure standing as the cost of several of an operator's
        # campuses at once, which a site cost cannot be. Counted in the sums
        # above and flagged, on the same terms as a suspected duplicate: the
        # repair is a person correcting the figure or superseding the claim.
        "programme_figures": [
            {
                "operator": f.operator,
                "investment_usd": f.investment_usd,
                "sites": f.sites,
                "project_ids": list(f.project_ids),
            }
            for f in capex_mod.programme_figures(session)
        ],
        "as_of_year": as_of.year,
        "as_of_quarter": as_of_quarter,
        "unattributed": capex_mod.UNATTRIBUTED,
        "positions": [
            {
                "customer": p.name,
                "key": p.key,
                "projects": p.projects,
                "self_built": p.self_built,
                "undisclosed": p.undisclosed,
                "mw_planned": p.mw_planned,
                "mw_built": p.mw_built,
                "mw_unbuilt": p.mw_unbuilt,
                "investment_usd": p.investment_usd,
                "investment_excluded_usd": p.investment_excluded_usd,
                "investment_unquoted_usd": p.investment_unquoted_usd,
                # Money the article says is a programme's, a region's or the
                # operator's whole estate rather than this site's. Quoted
                # correctly and excluded from the sum, which is a different
                # statement from `investment_excluded_usd` above: that one is the
                # $/MW ceiling refusing an implausible figure, this one is the
                # article saying in words what the figure is a figure of.
                "investment_out_of_scope_usd": p.investment_out_of_scope_usd,
                "duplicate_rows_skipped": p.duplicate_rows_skipped,
                "mw_duplicate_skipped": p.mw_duplicate_skipped,
                "investment_duplicate_skipped_usd": p.investment_duplicate_skipped_usd,
                # Ids only, like the duplicate groups: the page looks the rows up
                # in the projects payload rather than being sent a second copy.
                "project_ids": p.project_ids,
                "duplicate_skipped_ids": p.duplicate_skipped_ids,
                "mw_by_year": {str(y): mw for y, mw in sorted(p.mw_by_year.items())},
                "mw_by_quarter": dict(sorted(p.mw_by_quarter.items())),
                "projects_at_risk": p.at_risk_projects,
                "mw_at_risk": p.mw_at_risk,
                "projects_at_risk_unconfirmed": p.at_risk_unconfirmed,
                "slipped": p.slipped,
                "worst_open_risk": worst.get(p.key) if p.key else None,
                "phases": p.phases,
            }
            for p in positions
        ],
        "suspect": [
            {"id": pid, "operator": names.company(operator), "customer": names.customer(customer)}
            for pid, operator, customer in capex_mod.suspect_attributions(session)
        ],
        # Campuses whose sources name several buyers and divide them nothing: none
        # is credited with the whole campus (`capex.attribute`), so each is listed
        # with the buyers it names rather than vanishing into "(no named customer)".
        "shared": [
            {"id": pid, "buyers": [names.customer(name) or name for _key, name in buyers]}
            for pid, buyers in capex_mod.shared_campuses(session)
        ],
        "duplicates": {
            "groups": capex_mod.duplicate_groups(pairs),
            "double_counted_mw": capex_mod.double_counted_mw(pairs),
            # The tranches two rows hold in common, keyed by the pair. A derived
            # `block_key` on both rows is far harder evidence than a name
            # resemblance, and an operator deciding whether to merge should see the
            # strongest argument rather than infer it.
            "shared_blocks": {
                f"{p.a_id}-{p.b_id}": list(p.shared_blocks) for p in pairs if p.shared_blocks
            },
            # What raised each pair, and what each group is best described by, both
            # named by the backend. There are five evidence classes and they are not
            # equal — one carries an unattended merge and another is a word — so the
            # page has to be able to say which without deriving it, per the rule in
            # `docs/architecture.md`: a judgement is computed once and drawn twice.
            # `capex.strongest_evidence` is the same function the CLI's report calls.
            "evidence": {
                f"{p.a_id}-{p.b_id}": {"kinds": list(p.kinds), "why": p.why} for p in pairs
            },
            "group_evidence": [
                {
                    "ids": ids,
                    "kind": capex_mod.strongest_evidence(pairs, ids),
                    "label": capex_mod.EVIDENCE_LABELS.get(
                        capex_mod.strongest_evidence(pairs, ids), "same locality"
                    ),
                }
                for ids in capex_mod.duplicate_groups(pairs)
            ],
        },
    }


def _required(session: Session, projects) -> dict[str, Any]:
    wanted = required_list.load()
    matches = required_list.match(projects, wanted)
    return {
        "path": str(required_list.default_path()),
        "target": 30,
        "entries": [{"entry": m.entry, "id": m.project_id, "met": m.met} for m in matches],
    }


def _feeds() -> list[dict[str, Any]]:
    from tracker.ingest import discover

    try:
        feeds, _filter = discover.load_config()
    except Exception:
        # A broken or missing feeds.toml is a discovery problem, not a reason the
        # projects table should fail to render.
        log.warning("could not read the feed configuration; the feeds panel will be empty")
        return []
    return [
        {
            "name": f.name,
            "url": f.url,
            "source_type": f.source_type,
            "topic_implied": f.topic_implied,
        }
        for f in feeds
    ]


def _risk_exposure(projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cited capacity behind each open obstacle category.

    A project appears under every category obstructing it, so these do not sum to a
    fleet total — the same caveat `tracker exposure` prints, carried here because a
    bar chart invites exactly that misreading. `no_mw` counts the projects with an
    open risk and no cited capacity: excluded from the total rather than treated as
    zero, which would understate the exposure while looking precise.
    """
    buckets: dict[str, dict[str, Any]] = {}
    for project in projects:
        open_risks = [r for r in project["risks"] if r["status"] == "open"]
        for risk in open_risks:
            entry = buckets.setdefault(
                risk["category"],
                {
                    "category": risk["category"],
                    "track": RISK_TRACK.get(risk["category"]),
                    "projects": 0,
                    "mw": 0.0,
                    "no_mw": 0,
                    "by_severity": dict.fromkeys(RISK_SEVERITIES, 0.0),
                },
            )
            entry["projects"] += 1
            if project["mw_planned"] is None:
                entry["no_mw"] += 1
            else:
                entry["mw"] += project["mw_planned"]
                entry["by_severity"][risk["severity"]] += project["mw_planned"]
    return sorted(buckets.values(), key=lambda e: (-e["mw"], -e["projects"], e["category"]))


def _split_serving(payload: dict[str, Any]) -> None:
    """Move the utility's plant out of the campus list, into its own.

    Hyperion (#10) records 5,962 MW of Entergy gas units, a solar farm and a
    nuclear uprate as tranches of the campus — including a reactor 250 miles away.
    Every *sum* has excluded them since `blocks.is_generation` was written, so the
    figures are right; the tranche list is where they are still filed wrongly, and
    a reader looking at eighteen rows has no way to tell six of them are a
    different quantity.

    They are moved rather than dropped. Entergy building 2,262 MW of gas *for this
    campus* is one of the most important facts about it — it belongs under power,
    not under capacity, and deleting it would lose the fact to fix the filing.

    Split with the predicate the sums use, on each row's own label. Never a second
    copy of that word list: a display that disagreed with the arithmetic about what
    counts as generation would put a plant in one place and its megawatts in
    another — which is what the console does today, adding Entergy's running gas
    units into the campus's "delivering" figure while the reconciliation three rows
    below correctly excludes them.

    Both lists are split, not just one. `blocks` is what the tab counts and what it
    sums into the bar; `sections` is what it draws as rows. Splitting either alone
    leaves the two disagreeing.

    Only one of the two halves is kept. The generation rows pulled out of `blocks`
    used to ship as `serving_blocks` beside the ones pulled out of `sections`, and
    nothing ever read them — the plant list on the page is drawn from `serving`.
    Two copies of one fact, one of them dead weight in every payload.
    """
    from tracker import blocks as blocks_mod

    def generation(row: dict[str, Any]) -> bool:
        return blocks_mod.is_generation(row.get("label"), row.get("parent"))

    for key, moved_to in (("blocks", None), ("sections", "serving")):
        rows = payload.get(key) or []
        payload[key] = [r for r in rows if not generation(r)]
        if moved_to is not None:
            payload[moved_to] = [r for r in rows if generation(r)]


def _kw_per_h200() -> float:
    from tracker.compute import kw_per_h200

    return kw_per_h200()


def _names(project: Any, names: Any) -> Any:
    """The fleet's company names (`company.display_names`), or the ones passed in.

    A list asks once and passes them to every row; a single project asks here.
    """
    if names is not None:
        return names
    from sqlalchemy.orm import object_session

    from tracker.company import Names, display_names

    session = object_session(project)
    return display_names(session) if session is not None else Names()


def _former_customer(project: Any, names: Any) -> dict[str, Any] | None:
    """The tenant the `customer` field still names whose role here has ended, or None.

    The page then names nobody as the buyer and says who was, and until when —
    the reading Capex, the company pages and a watch make (`parties.current_customer`).
    """
    from tracker.parties import former_customer

    party = former_customer(project)
    if party is None:
        return None
    return {
        "name": names.customer(party.name) or party.name,
        "ended_on": party.ended_on.isoformat() if party.ended_on else None,
        "reason": party.ended_reason,
    }


def _name_buyers(payload: dict[str, Any], named: list[Any], names: Any) -> None:
    """Say who buys the campus the way the summary and Capex do, wherever it is printed.

    `customer` is one stored string, the tenant most publishers name; the summary and
    Capex read every named buyer (`parties.named_buyers`). Stargate Abilene's header
    and Buyer field said "Oracle" while its summary named Microsoft, OpenAI and Oracle
    and said Capex credits none of them. With several named, the name every surface
    prints is all of them, `customer_shared` says so, and no single company is linked.
    """
    payload["customer_shared"] = len(named) > 1
    if len(named) > 1:
        payload["customer_name"] = ", ".join(names.customer(p.name) or p.name for p in named)
        payload["customer_slug"] = None


def _without_evidence(project: Any, *, claims: bool) -> dict[str, Any]:
    """`export.to_json_object`'s shape from the campus's own columns, nothing derived.

    What a campus is shown as when that object cannot be built at all. Every value it
    holds reads 待确认: who vouches for a value is the thing that could not be read, and
    a figure must never look quoted because its evidence failed to load.
    """
    columns = (
        "id", "name", "company", "customer", "city", "county", "state", "country", "lat",
        "lon", "mw_planned", "mw_built", "mw_planned_basis", "mw_built_basis",
        "h200_equivalent", "investment_usd", "phase", "blocker", "notes", "confidence",
        "dedup_key",
    )  # fmt: skip
    dates = ("first_announced", "expected_online", "created_at", "updated_at", "last_verified_at")
    held = [f for f in TRACKED_FIELDS if getattr(project, f, None) is not None]
    unread = {
        "tier": "unconfirmed",
        "quote": None,
        "quote_is_exact": False,
        "source_url": None,
        "source_index": None,
        "via": "the evidence behind it could not be read",
    }
    return {
        **{name: getattr(project, name) for name in columns},
        **{name: iso(getattr(project, name)) for name in dates},
        "basis": dict.fromkeys(held, "unconfirmed"),
        "prov": {field: dict(unread) for field in held},
        **({"claims_by_field": {}} if claims else {}),
        "standing": {"tracks": [], "binding_blocker": None, "watch_for": None, "timeline": []},
        "company_key": None,
        "suspected_delay": None,
        "accounting": None,
        **{name: [] for name in ("sources", "events", "risks", "blocks", "parties", "sections")},
    }


def project_payload(project: Any, *, claims: bool = False, names: Any = None) -> dict[str, Any]:
    """One project as the console reads it: the export shape, plus what the page adds.

    **Shared by the list and the single-project route on purpose.** `/api/dataset`
    sends every project for the table and `/api/project` sends one for its own
    page, and both have to agree about what a project *is* — two copies of this
    decoration would drift, and the page would then show a different `filled`
    count or a different obstacle rationale than the row the reader clicked.

    **Each part is built on its own** (`faults.part`), so one that fails costs this
    campus that part and not the table: from 2026-12-18 to 12-23 one campus's note
    could not be worded and the Projects page failed for everybody. `short` then lists
    what the campus is shown without, and is absent otherwise. Each part's keys are set
    first to what they read as when it is missing, since the page draws every one.

    `claims` is the one thing they legitimately differ on. `claims_by_field` is
    48% of the list payload — 9.2 MB of 19 MB across 300 projects — for a table
    that renders one project at a time, so the list omits it and the page, which
    is about exactly one project, includes it.

    `names` is `company.display_names(session)`, which a caller building many rows
    passes in rather than have every row count the fleet's spellings again.
    """
    names = _names(project, names)
    try:
        payload = to_json_object(project, claims=claims)
    except SQLAlchemyError:
        raise
    except Exception as exc:
        payload = _without_evidence(project, claims=claims)
        faults.lost(project, payload, "evidence and history", exc)
    payload["iso"] = None
    with faults.part(project, payload, "the grid operator"):
        payload["iso"] = _iso_of(project)
    payload["nulls"] = {}
    with faults.part(project, payload, "the reasons for empty fields"):
        payload["nulls"] = _nulls(project)
    payload["unconfirmed_because"] = {}
    with faults.part(project, payload, "the reasons for unconfirmed values"):
        payload["unconfirmed_because"] = _unconfirmed_because(project)
    payload["filled"] = sum(1 for f in TRACKED_FIELDS if getattr(project, f, None) is not None)
    # Whether the accelerator count is a source's own figure rather than a
    # restatement of capacity. Asked of the citations, which are where the answer
    # is, rather than recomputed in the browser: the page had `h200FromMw` doing
    # the same arithmetic in JavaScript, where `Math.round` takes a half up and
    # Python's `round` takes it to even — so a 16.25 MW campus was labelled "stated
    # by a source" on the strength of a rounding difference. One question, one
    # answer, asked where the evidence is.
    payload["h200_cited"] = False
    with faults.part(project, payload, "the origin of the accelerator count"):
        payload["h200_cited"] = "h200_equivalent" in cited_fields(
            getattr(project, "sources", ()) or ()
        )
    # Why this obstacle and not the other twenty-six. Computed by the module
    # that picked it, so the explanation cannot name a different risk than the
    # column holds.
    payload["blocker_rationale"] = None
    with faults.part(project, payload, "the choice of main obstacle"):
        payload["blocker_rationale"] = blocker_rationale(project)
    payload["company_slug"] = payload["customer_slug"] = None
    payload["company_name"], payload["customer_name"] = project.company, project.customer
    payload["customer_former"] = None
    with faults.part(project, payload, "the names companies go by"):
        # Where the company names link: `/companies/<slug>` (`tracker.company`). From
        # the same key a watchlist entry matches on, so the link and a watch on that
        # name lead to the same campuses.
        payload["company_slug"] = company_slug(company_key(project.company))
        payload["customer_slug"] = (
            company_slug(customer_key(project.customer)) if customer_key(project.customer) else None
        )
        # What the page prints for them: one name per company, however this row's
        # source spelled it. `company` and `customer` stay the source's own words —
        # the project page shows them beside the name when they differ.
        payload["company_name"] = names.company(project.company)
        payload["customer_name"] = names.customer(project.customer)
        payload["customer_former"] = _former_customer(project, names)
        # Every party under its company's one name too: "DPR" and "DPR Construction" on
        # one campus are one party (`parties._folded`), and it reads as the company the
        # rest of the console names. The source's spelling rides along for the popover.
        for party in payload.get("parties") or ():
            shown = names.of_key(party.get("key"), party.get("name"))
            if shown and shown != party.get("name"):
                party["spelling"], party["name"] = party.get("name"), shown
    payload["delay_risk"] = {"level": "unknown", "reasons": ["This could not be worked out."]}
    payload["still_to_come"] = payload["expected_online_stated"] = None
    with faults.part(project, payload, "the delay reading"):
        # The page's summary (client review, 2026-10-21): how likely the campus is to
        # miss its date, and every buyer the site names. Both are the readings the
        # company page and Capex already make — `supply.delay_risk` and
        # `parties.named_buyers` — so the project page cannot call a campus low risk
        # while its company's supply table calls it high, or name one buyer where
        # Capex declined to choose between three.
        today = delays_mod.as_of()
        late = delays_mod.suspected_delay(project, today=today)
        payload["delay_risk"] = delay_risk(project, today=today, suspected=late).as_json()
        payload["still_to_come"] = still_to_come(project, today=today, suspected=late)
        # The online date as its source stated it ("Q3 2026"), which the page cannot
        # rebuild from a stored first-of-the-period day without guessing the period.
        payload["expected_online_stated"] = (
            delays_mod.stated(project.expected_online, project.expected_online_precision)
            if project.expected_online is not None
            else None
        )
    payload["buyers"], payload["customer_shared"] = [], False
    with faults.part(project, payload, "the buyers"):
        named = parties_mod.named_buyers(project.parties, parties_mod.current_customer(project))
        payload["buyers"] = [
            {"name": names.customer(party.name), "slug": company_slug(customer_key(party.name))}
            for party in named
        ]
        _name_buyers(payload, named, names)
    # The relationships this campus does not yet close (勾稽关系, `tracker/invariants.py`),
    # read from the campus alone: tranches that describe it twice, a phase naming no
    # facility, dates out of order. Held ones are refused on write and never appear.
    from tracker import invariants as invariants_mod

    payload["relations"] = []
    with faults.part(project, payload, "the check of how figures relate"):
        payload["relations"] = [
            {
                "key": invariant.key,
                "statement": invariant.statement,
                "zh": invariant.zh,
                "detail": violation.detail,
                "mw": round(violation.mw, 1),
            }
            for invariant, violation in invariants_mod.campus_breaks(
                project, kind=invariants_mod.REPORTED
            )
        ]
    payload["serving"] = []
    with faults.part(project, payload, "power plants set apart from tranches"):
        _split_serving(payload)
    return payload


def build(session: Session, *, db_path: str, schema_version: int) -> dict[str, Any]:
    """The whole console payload for one request."""
    from tracker.company import display_names

    rows = fetch_projects(session)
    names = display_names(session)
    projects = [project_payload(project, claims=False, names=names) for project in rows]

    citations = sum(len(p["sources"]) for p in projects)
    queued = session.scalar(select(IngestUrl.id).where(IngestUrl.status == "discovered").limit(1))

    return {
        "schema": "tracker/webui-1",
        "db": db_path,
        "schema_version": schema_version,
        "version": __version__,
        "projects": projects,
        "totals": {
            "projects": len(projects),
            "citations": citations,
            "states": len({p["state"] for p in projects}),
            "mw_planned": sum(p["mw_planned"] or 0 for p in projects),
            "mw_cited_projects": sum(1 for p in projects if p["mw_planned"] is not None),
            "investment_usd": sum(p["investment_usd"] or 0 for p in projects),
            "queue_has_work": queued is not None,
        },
        "exposure": _risk_exposure(projects),
        "capex": _capex(session),
        "queue": _queue(session),
        "failed": _failed(session),
        "gaps": _gaps(session),
        "required": _required(session, rows),
        "feeds": _feeds(),
        # --- reference data, every entry owned by another module -------------
        "tracks": [
            {"key": t, "label": TRACK_LABELS[t], "milestones": list(TRACK_MILESTONES[t])}
            for t in TRACKS
        ],
        "riskTrack": dict(RISK_TRACK),
        "riskCategories": list(RISK_CATEGORIES),
        "riskSeverities": list(RISK_SEVERITIES),
        "phases": list(PHASES),
        "eventTypes": list(EVENT_TYPES),
        "sourceTypes": list(SOURCE_TYPES),
        "sourceWeight": dict(SOURCE_WEIGHTS),
        "trackedFields": list(TRACKED_FIELDS),
        # The conversion the H200 column rests on, so the page can say which
        # assumption a derived count carries. It does not recompute with it:
        # whether a count is derived or a source's own is `h200_cited` on the row,
        # because two roundings of one figure must not read as two provenances.
        "kwPerH200": _kw_per_h200(),
    }


__all__ = ["build"]

# --- what the console asks for, as against what the terminal UI asks for -----
#
# `build()` above is the whole database in one object. It is still exactly right
# for `tracker/tui/data.py`, which calls it in-process with the database beside
# it and pays no wire cost for anything it does not draw.
#
# The browser is the other case. Measured on a 26-project fixture, `build()` is
# 252 KB of JSON — 9.7 KB per project — of which two thirds is per-project detail
# no list view can show: every citation, every milestone, every tranche, every
# party. At 437 projects that is over 4 MB before the page can paint, and the
# number only grows. So the console gets three narrower answers instead: a light
# index of every project (below), a page of full-fidelity table rows
# (`webui/query.py`), and one project whole (`project_payload`).


#: What a table row does not carry, and why each is safe to leave out.
#:
#: Measured by reading every consumer, not by guessing: `events` is the project
#: page's timeline, `blocks`/`sections`/`serving`/`accounting` are its tranche
#: tab, `parties` its who-is-involved card, `basis` has no reader in the browser
#: at all (only `tracker/tui/data.py`), `blocker_rationale` is the sentence
#: under the obstacle on the page, and `delay_risk`, `buyers`, `still_to_come`
#: and `expected_online_stated` are the page's summary. All of them arrive with `/api/project`.
#:
#: `notes` is the project's audit log — every duplicate warning and derivation
#: the write path explained — and nothing in the browser reads it. It was the
#: heaviest thing left in a row: 4.4 KB at the median on a copy of production,
#: so a 200-row page was 433 KB gzipped with it and 198 KB without.
#:
#: Anything added to a project payload lands in the table row by default. That is
#: deliberate: a new key the table cannot use should have to be named here, where
#: a reader can see the claim that nothing reads it.
LIST_OMITS: tuple[str, ...] = (
    "events",
    "blocks",
    "sections",
    "serving",
    "accounting",
    "parties",
    "basis",
    "blocker_rationale",
    "claims_by_field",
    "notes",
    "delay_risk",
    "buyers",
    "still_to_come",
    "expected_online_stated",
    "relations",
)

#: The four fields the table's obstacle filters and the map's markers read. The
#: rest of a risk row — its quote, its source, its dates — is read on the project
#: page and nowhere else.
RISK_LIST_FIELDS: tuple[str, ...] = ("status", "severity", "category", "summary")

#: Dropped from `standing` for the row. `timeline` is the full milestone history
#: the project page draws; the table draws `tracks`. `binding_blocker` has no
#: reader anywhere — it stays in the file export, where the guarantee is that
#: everything is in the file, and goes no further.
STANDING_OMITS: tuple[str, ...] = ("timeline", "binding_blocker")


def table_row(project: Any, *, names: Any = None) -> dict[str, Any]:
    """One row of the projects table.

    **Built by subtraction from `project_payload`, never as a second builder.**
    The page and the row have to agree about what a project is — a row saying
    "9 of 12" beside a page saying "8 of 12" is a contradiction with no visible
    cause — so there is one definition and this removes from it. What it removes
    is `LIST_OMITS`, and `tests/test_webui.py` holds the subtraction to that
    exact set in both directions.
    """
    payload = project_payload(project, claims=False, names=names)
    for key in LIST_OMITS:
        payload.pop(key, None)
    standing = payload.get("standing")
    if isinstance(standing, dict):
        payload["standing"] = {k: v for k, v in standing.items() if k not in STANDING_OMITS}
    payload["risks"] = [
        {k: risk[k] for k in RISK_LIST_FIELDS if k in risk} for risk in payload.get("risks") or []
    ]
    # A count, not the array. 75.6 KB of that 252 KB fixture payload was
    # citations, and the table shows their number. The articles themselves are
    # the sources view's subject, and it asks for them separately.
    payload["n_sources"] = len(payload.pop("sources", None) or [])
    return payload


#: Every scalar the light index carries. Identity, location, the headline
#: numbers. No quote, no tier, no citation — a reader who wants those has
#: clicked a row by then.
INDEX_FIELDS: tuple[str, ...] = (
    "id",
    "name",
    "company",
    "customer",
    "city",
    "county",
    "state",
    "phase",
    "lat",
    "lon",
    "mw_planned",
    "mw_built",
    "investment_usd",
    "confidence",
    "blocker",
)


def index_rows(session: Session) -> list[dict[str, Any]]:
    """Every project, in the ~0.7 KB per row the maps and the pickers need.

    **This is what the page's `data.projects` is, and it cannot be emptied.** The
    Map view (`static/views-map.js`) plots every row at once and reads `risks` to
    say when an obstacle is blocking a campus, so every row here carries `risks`,
    even when it is empty, and the test suite pins that.

    **Open obstacles only.** The map and the capex breakdown are the two readers of
    the list, and both ask only what is open; a closed one is drawn on the campus's own
    page, which loads its own. Obstacles were half of this payload, and 1,656 of the
    6,008 sent were closed.

    Read with a bare select rather than `export.fetch_projects`, which eagerly
    loads sources, events, blocks and parties — the four things this deliberately
    does not send.
    """
    from tracker.models import Event, Project, ProjectParty, Risk, Source
    from tracker.vocab import OPEN_RISK_STATUS

    projects = list(
        session.scalars(
            select(Project).order_by(Project.state, Project.company, Project.name, Project.id)
        )
    )
    risks: dict[int, list[dict[str, Any]]] = {}
    said = [getattr(Risk, field) for field in RISK_LIST_FIELDS]
    for project_id, *values in session.execute(
        select(Risk.project_id, *said).where(Risk.status == OPEN_RISK_STATUS).order_by(Risk.id)
    ):
        risks.setdefault(project_id, []).append(dict(zip(RISK_LIST_FIELDS, values, strict=True)))
    counts = dict(
        session.execute(
            select(Source.project_id, func.count(Source.id)).group_by(Source.project_id)
        ).all()
    )
    # Only the slipped dates, because only the slipped dates are drawn from a list
    # view: the capex breakdown's "delays" column names the sites whose expected
    # online date has moved. The rest of the history is the project page's
    # timeline.
    delays: dict[int, list[dict[str, Any]]] = {}
    for event in session.scalars(select(Event).where(Event.event_type == "delayed")):
        delays.setdefault(event.project_id, []).append(
            {
                "event_date": iso(event.event_date),
                "description": event.description,
            }
        )
    # The campuses whose own online date has passed with nothing saying they run,
    # by the rule every other surface reads (`delays.assess`) — but in three queries
    # for the fleet rather than a hydration per row, which is what this index exists
    # to avoid. The projects view counts them beside its filter.
    late = delays_mod.suspected(session)

    from tracker.company import display_names

    names = display_names(session)
    # Tenants whose role has ended (migration 0044), in one query rather than the
    # party list of every row: `_former_customer` reads them off this stand-in.
    gone: dict[int, list[Any]] = {}
    customers: dict[int, list[Any]] = {}
    for party in session.scalars(select(ProjectParty).where(ProjectParty.role == "customer")):
        customers.setdefault(party.project_id, []).append(party)
        if party.ended_reason is not None:
            gone.setdefault(party.project_id, []).append(party)
    rows = []
    for project in projects:
        row: dict[str, Any] = {field: getattr(project, field) for field in INDEX_FIELDS}
        row["expected_online"] = iso(project.expected_online)
        row["first_announced"] = iso(project.first_announced)
        row["updated_at"] = iso(project.updated_at)
        row["risks"] = risks.get(project.id, [])
        row["delays"] = delays.get(project.id, [])
        row["n_sources"] = counts.get(project.id, 0)
        # Built on their own, as in `project_payload`: every view opens with this list,
        # so one campus it cannot word would otherwise close the whole console.
        row["suspected_delay"] = None
        with faults.part(project, row, "the delay reading"):
            found = late.get(project.id)
            row["suspected_delay"] = found.as_json() if found is not None else None
        row["company_name"], row["customer_name"] = project.company, project.customer
        row["company_slug"] = row["customer_slug"] = row["customer_former"] = None
        with faults.part(project, row, "the names companies go by"):
            # Who the company is, not how this row's source spelled it: the name every
            # page prints, and the key (as its slug) the watch picker groups on. The
            # picker grouped the stored strings and offered NTT eight times.
            tenant = customer_key(project.customer)
            row["company_name"] = names.company(project.company)
            row["company_slug"] = company_slug(company_key(project.company))
            row["customer_name"] = names.customer(project.customer)
            row["customer_slug"] = company_slug(tenant) if tenant else None
            row["customer_former"] = (
                _former_customer(
                    SimpleNamespace(customer=project.customer, parties=gone[project.id]), names
                )
                if project.id in gone
                else None
            )
        row["customer_shared"] = False
        with faults.part(project, row, "the buyers"):
            stored = None if row["customer_former"] else project.customer
            _name_buyers(
                row, parties_mod.named_buyers(customers.get(project.id, []), stored), names
            )
        rows.append(row)
    return rows


def shown_without(session: Session, ids: list[int]) -> dict[int, set[str]]:
    """What each of these campuses goes without now, anywhere it is shown.

    On its own page, which is built from all the table's row is and words every claim
    besides, and in the index. The row alone would call a campus mended that a reader
    still finds short. One no longer in the database is left out.
    """
    from tracker.company import display_names

    names = display_names(session)
    index = {row["id"]: row.get("short", ()) for row in index_rows(session)}
    out: dict[int, set[str]] = {}
    for project in fetch_projects(session, only=ids):
        page = project_payload(project, claims=True, names=names)
        out[project.id] = {*page.get("short", ()), *index.get(project.id, ())}
    return out


def light(session: Session, *, schema_version: int) -> dict[str, Any]:
    """The shell payload: the light index, the aggregates, and the vocabularies.

    Everything here is either one number for the whole fleet or a list the front
    end needs before it can draw anything. What is *not* here, and why:

    - **per-project detail** — the table asks `/api/projects` for a page of 30
    - **`capex`** — the costliest thing `build()` computes, for one view of six. It
      moved to `/api/capex`, which that view asks for when it opens. (It was 304 ms
      of a 406 ms build when it moved; see `_capex` for what it costs now.)
    - **`db`**, the database's absolute path, which `build()` carries for the
      terminal interface. Nothing in the page read it, and on a published console
      it told every reader the host's directory layout, user name included.
    - **`queue`, `failed`, `feeds`, `required` and `exposure`**, which `build()`
      carries for the terminal interface's panes. Nothing in `app.js` or the
      vendored map code reads them — views the console once had — and on a copy of
      production they were 113 KB of every load. `tests/test_webui.py` checks the
      front end for them before anybody puts one back.
    """
    from tracker.models import Source

    rows = index_rows(session)
    citations = session.scalar(select(func.count(Source.id))) or 0
    queued = session.scalar(select(IngestUrl.id).where(IngestUrl.status == "discovered").limit(1))

    return {
        "schema": "tracker/webui-1",
        "schema_version": schema_version,
        "version": __version__,
        "projects": rows,
        "totals": {
            "projects": len(rows),
            "citations": citations,
            "states": len({r["state"] for r in rows}),
            "mw_planned": sum(r["mw_planned"] or 0 for r in rows),
            "mw_cited_projects": sum(1 for r in rows if r["mw_planned"] is not None),
            "investment_usd": sum(r["investment_usd"] or 0 for r in rows),
            "queue_has_work": queued is not None,
        },
        "gaps": _gaps(session),
        # --- reference data, every entry owned by another module -------------
        "tracks": [
            {"key": t, "label": TRACK_LABELS[t], "milestones": list(TRACK_MILESTONES[t])}
            for t in TRACKS
        ],
        "riskTrack": dict(RISK_TRACK),
        "riskCategories": list(RISK_CATEGORIES),
        "riskSeverities": list(RISK_SEVERITIES),
        "phases": list(PHASES),
        "eventTypes": list(EVENT_TYPES),
        "sourceTypes": list(SOURCE_TYPES),
        "sourceWeight": dict(SOURCE_WEIGHTS),
        "trackedFields": list(TRACKED_FIELDS),
        "kwPerH200": _kw_per_h200(),
    }


def capex(session: Session) -> dict[str, Any]:
    """The capex rollup on its own, for the one view that draws it.

    Its own route because it was most of the shell payload's cost, and every visit
    to every other view was paying for a rollup it never shows. See `_capex` for
    what it costs now.
    """
    return _capex(session)


#: Articles one search sends, the newest first. Without a limit one letter typed into the
#: box matched 20,445 of the 20,448 articles and sent 26 MB, 5 MB of it on the wire
#: (2026-12-23).
SEARCH_SHOWN: Final = 100

#: What an article's row in a list carries. Neither its sentences nor its excerpt: a list
#: shows an address and what it supports, and the sentences were 70% of what a search
#: sent. Both come with the article once it is opened (:func:`article`). The excerpt *is*
#: searched, because the browser's filter searched it and a search that silently stopped
#: looking somewhere is a search that lies.
ARTICLE_FIELDS: tuple[str, ...] = ("url", "source_type", "fields")

#: Addresses per `IN (...)`, under SQLite's bound-parameter limit.
_CHUNK: Final = 500


def _article_rows(session: Session, urls: list[str]) -> list[dict[str, Any]]:
    """The articles at `urls`, each once, with every campus that rests on it.

    One article routinely cites several projects — 25,931 citations over 20,448
    addresses — and the page wants the article once.
    """
    from sqlalchemy.orm import selectinload

    from tracker.company import display_names
    from tracker.models import Source
    from tracker.sources import host_of

    names = display_names(session)
    by_url: dict[str, dict[str, Any]] = {}
    for start in range(0, len(urls), _CHUNK):
        for source in session.scalars(
            select(Source)
            .options(selectinload(Source.project))
            .where(Source.url.in_(urls[start : start + _CHUNK]))
            .order_by(Source.url, Source.id)
        ):
            row = by_url.get(source.url)
            if row is None:
                row = {field: getattr(source, field) for field in ARTICLE_FIELDS}
                row["published_at"] = iso(source.published_at)
                row["fetched_at"] = iso(source.fetched_at)
                row["publisher"] = host_of(source.url)
                row["projects"] = []
                by_url[source.url] = row
            project = source.project
            if project is not None:
                name = f"{names.company(project.company)} — {project.name}"
                row["projects"].append({"id": project.id, "name": name})
    return list(by_url.values())


def _written(row: dict[str, Any]) -> str:
    """When an article was published, else when we read it."""
    return row["published_at"] or row["fetched_at"] or ""


def articles(session: Session, *, q: str = "", host: str = "") -> dict[str, Any]:
    """The citations view's data, in the two sizes it actually needs.

    **Without `host`: the publisher list and nothing else** — a name, a count and
    a date per outlet. That is what the view paints at rest, and it is a few
    kilobytes for a database whose citations are a megabyte.

    **With `host`: that publisher's articles in full**, fetched when a reader
    expands the card. The alternative — shipping every article so one card can be
    opened — is the same mistake this whole change is undoing, one level down:
    measured on a 437-project fleet it is 1.25 MB to show what a click needs 40 KB
    of.

    `q` searches across publishers, so it has to reach the articles either way; it
    returns the matching ones already expanded, because a search result that has
    to be clicked open is not a result. The first :data:`SEARCH_SHOWN` of them, with
    how many matched in all (`totals.matched`, `totals.shown`), and found by the
    database rather than by reading every citation here. A publisher needs no search
    of its own: its name is part of the address.

    **An article is an address, not a citation.** Counted as citations the list said
    25,931 articles where there are 20,448, and named census.gov, 1,612 citations of
    one page, the publisher read most.

    **Grouped by `sources.host_of`, which is what the CLI prints.** The browser had
    its own rule — strip `www.`, keep the last two labels — and a comment claiming
    it matched the CLI's. It does not, for any publisher under a two-part suffix
    (`bbc.co.uk` became `co.uk`), so the measured record shown beside a host could
    be attached to the wrong host. One definition, and it is the one
    `confidence.registrable_domain` already owns.
    """
    from tracker.models import Source
    from tracker.sources import host_of
    from tracker.webui.query import like

    needle, wanted = q.strip().lower(), host.strip().lower()
    at = func.max(func.coalesce(Source.published_at, Source.fetched_at))
    stmt = select(Source.url, at).group_by(Source.url).order_by(at.desc(), Source.url)
    if needle:
        stmt = stmt.where(
            or_(
                Source.url.like(like(needle), escape="\\"),
                Source.excerpt.like(like(needle), escape="\\"),
            )
        )
    if wanted:
        stmt = stmt.where(Source.url.like(like(wanted), escape="\\"))
    found = session.execute(stmt).all()
    if wanted:
        found = [(url, when) for url, when in found if host_of(url) == wanted]

    if not needle and not wanted:
        # At rest: counts, not content.
        tallies: dict[str, dict[str, Any]] = {}
        for url, when in found:
            publisher = host_of(url)
            # Newest first, so the first one met is the publisher's latest.
            tally = tallies.setdefault(
                publisher,
                {"host": publisher, "articles": 0, "last_at": iso(when), "loaded": None},
            )
            tally["articles"] += 1
        publishers = list(tallies.values())
        matched = shown = None
    else:
        sent = _article_rows(
            session, [url for url, _ in (found[:SEARCH_SHOWN] if needle else found)]
        )
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in sent:
            grouped.setdefault(row["publisher"], []).append(row)
        publishers = [
            {
                "host": publisher,
                "articles": len(rows),
                "last_at": max(map(_written, rows)),
                "loaded": sorted(rows, key=lambda row: (_written(row), row["url"])),
            }
            for publisher, rows in grouped.items()
        ]
        matched, shown = len(found), len(sent)
    return {
        "publishers": sorted(publishers, key=lambda g: (-g["articles"], g["host"])),
        "totals": {
            "publishers": len(publishers),
            "articles": len(found),
            "matched": matched,
            "shown": shown,
        },
    }


def article(session: Session, url: str) -> dict[str, Any] | None:
    """One cited article, opened: its row, what every citation of it supports with the
    sentence behind each field, and the excerpt. None when nothing cites `url`."""
    from tracker.models import Source
    from tracker.webui.article import stored_quotes

    row = next(iter(_article_rows(session, [url])), None)
    if row is None:
        return None
    citing = list(session.scalars(select(Source).where(Source.url == url).order_by(Source.id)))
    supports = [name for source in citing for name in (source.fields or "").split(",") if name]
    return {
        **row,
        "fields": ",".join(dict.fromkeys(supports)),
        "quotes": stored_quotes(citing),
        "excerpt": max((source.excerpt or "" for source in citing), key=len) or None,
    }
