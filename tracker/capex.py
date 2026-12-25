"""Capacity and spend by the company that is actually buying it.

The database is keyed on the *site*: `(operator, locality, state)`. The question
an analyst is paid to answer is on a different axis — how much capacity does Meta
have in flight, whose pipeline lands next year, whose is most exposed to delay —
and those two grains do not coincide, because a large share of hyperscaler
capacity is built by wholesale developers and leased.

Nothing here is stored. It is derived from `project`, `event` and `risk` on every
call, for the same reason `tracks.py` derives rather than stores: a cached rollup
can drift out of agreement with the citations underneath it.

**Attribution, and why it is not just `project.customer`.** That column is
populated on about one project in ten, so grouping by it alone answers the
question for a tenth of the database and silently drops the rest. Three rules,
applied in order:

1. A **named tenant** is the buyer. `customer` when it identifies somebody —
   `dedup.customer_key` folds Meta/Facebook and AWS/Amazon together and returns
   nothing for a hedge like "a Fortune 100 technology company".
2. Otherwise, if the **operator is an end user**, it is buying its own capacity.
   Meta building a Meta campus needs no tenant named; `gaps.py` already reports
   `customer` as unmeasurable for exactly this reason. Who counts as an end user
   comes from `seed/edgar-companies.toml`, which already classifies each company
   as hyperscaler, neocloud or landlord — one list, not a second one here to drift.
3. Otherwise the capacity is **unattributed**: a landlord building without a
   disclosed tenant, or an operator we know nothing about. Reported as its own
   row rather than hidden, because "how much is being built for nobody we can
   name" is itself one of the more interesting numbers on the page.

Every figure is a floor, never a total. A project whose capacity nobody has cited
contributes zero MW, so a customer's real position is at least what is shown and
usually more.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any, Final

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from tracker import dedup
from tracker.dedup import is_undisclosed, is_vocabulary_block_key
from tracker.models import Event, Project, Risk, Source
from tracker.vocab import (
    OPEN_RISK_STATUS,
    PHASE_TERMINAL,
    UNQUOTED_REASONS,
    severity_rank,
)

#: `dedup.company_key` and `dedup.customer_key`, remembered for the process.
#:
#: Both are pure functions of one string — NFKD folding, a regex, and a suffix
#: and alias table fixed at import — and this module's rollup side calls them
#: thousands of times per capex payload on a few hundred distinct names: every
#: buyer attribution, every tranche's tenant, every open risk's buyer, and the
#: coverage, suspect and programme sweeps. On a copy of production the payload
#: made ~13,800 calls to the pair of them, ~200 ms of its ~470. Bounded, because
#: the console runs for weeks.
#:
#: The duplicate finder does not use these. `suspected_duplicates` reaches the
#: key functions through `dedup` and `parties` directly, and how pairs are found
#: is not this module's rollup to change.
company_key = lru_cache(maxsize=8192)(dedup.company_key)
customer_key = lru_cache(maxsize=8192)(dedup.customer_key)
# A person's alias (`tracker company alias`) changes what a spelling keys to.
dedup.alias_listeners.extend([company_key.cache_clear, customer_key.cache_clear])

#: Attribution bucket for capacity with no identifiable buyer.
UNATTRIBUTED = "(no named customer)"

#: `kind` values in the company list that mean "buys capacity for its own use".
#: A landlord does not — it builds for whoever signs.
_END_USER_KINDS = frozenset({"hyperscaler", "neocloud"})

#: End users that file nothing with the SEC, so `edgar-companies.toml` cannot
#: know about them.
#:
#: That file answers "whose filings should we read", and using it alone to answer
#: "who buys capacity" quietly excludes every private company. Measured: OpenAI
#: with 3,200 MW and xAI with 2,000 MW were the second and third largest
#: unattributed operators in the database, both plainly buying for their own use.
#:
#: Kept deliberately short and only for companies that build or lease for their
#: own compute. A private *landlord* does not belong here — the test is who
#: consumes the capacity, not who is private.
_PRIVATE_END_USERS: dict[str, str] = {
    "openai": "OpenAI",
    "xai": "xAI",
    "anthropic": "Anthropic",
    "bytedance": "ByteDance",
    "tiktok": "ByteDance",
    "apple": "Apple",
    "nvidia": "NVIDIA",
    "tesla": "Tesla",
    "lambda": "Lambda",
    "crusoe": "Crusoe",
    "fluidstack": "Fluidstack",
    "core42": "Core42",
}


@lru_cache(maxsize=1)
def end_user_keys() -> dict[str, str]:
    """company_key -> display name, for operators that are their own customer.

    Read out of `seed/edgar-companies.toml` rather than hardcoded here, so the
    one place that says "Meta is an end user and Digital Realty is a landlord"
    also drives which filings get read. A missing or unreadable file is not a
    reason to fail a read-only report, so it degrades to rule 3 for everyone.
    """
    keys = dict(_PRIVATE_END_USERS)
    try:
        from tracker.ingest.edgar import load_companies

        companies, _phrases, _forms = load_companies()
    except Exception:
        return keys
    keys.update(
        {company_key(c.name): c.name for c in companies if c.kind.lower() in _END_USER_KINDS}
    )
    return keys


@dataclass
class Position:
    """One buyer's position across every project attributed to it."""

    name: str
    key: str
    projects: int = 0
    mw_planned: float = 0.0
    mw_built: float = 0.0
    investment_usd: int = 0
    #: Dollars a source asserted but none confirmed with a quote — most often a
    #: programme-wide total ("OpenAI's $500 billion Stargate") quoted in an article
    #: about one campus and demoted at ingest. Disclosed beside the sum, never
    #: inside it. See `unconfirmed_investment_ids`.
    investment_excluded_usd: int = 0
    #: Dollars counted in `investment_usd` that no quote backs, but which the gate
    #: had no positive reason to doubt — it simply was not quoted. Counted, unlike
    #: `investment_excluded_usd`, because excluding a figure that is very likely
    #: correct understates the one number this table exists to state; disclosed,
    #: because a sum whose composition a reader cannot see is one they must trust.
    #: See `unquoted_investment_ids`.
    investment_unquoted_usd: int = 0
    #: Dollars left out because the winning claim's `scope` says they are not this
    #: site's money — a programme this campus belongs to, a region's economic
    #: impact, or the operator's whole estate. Its own field rather than folded
    #: into `investment_excluded_usd`, because the two are refused by different
    #: mechanisms and a reader settling a row needs to know which: that one is the
    #: `$/MW` ratio ceiling catching an implausible figure, this one is the article
    #: saying in words what the figure is a figure of.
    investment_out_of_scope_usd: int = 0
    #: What the rows set aside as suspected duplicates would have added. The rollup
    #: counts one representative per suspected campus (`suspected_duplicates`);
    #: the others are skipped, never merged, and what they held is disclosed here —
    #: on the bucket their own attribution would have fed, so an Oracle row skipped
    #: in favour of an OpenAI one shows up under Oracle.
    duplicate_rows_skipped: int = 0
    mw_duplicate_skipped: float = 0.0
    investment_duplicate_skipped_usd: int = 0
    #: The rows behind the numbers, ids only — counted rows first, set-aside rows
    #: in their own list. This is what lets a reader click a buyer's `sites`
    #: figure and see the actual campuses, instead of trusting an aggregate. The
    #: page looks the ids up in the project payload it already has, the same
    #: discipline `suspected_duplicates` groups follow.
    project_ids: list[int] = field(default_factory=list)
    duplicate_skipped_ids: list[int] = field(default_factory=list)
    #: Planned MW by the year the project is expected online. Only projects that
    #: cite both a capacity and a date appear here, so it is a floor within a floor.
    mw_by_year: dict[int, float] = field(default_factory=dict)
    #: The same capacity bucketed by calendar quarter, "2026Q1".
    #:
    #: Worth having and worth distrusting in equal measure. "Whose pipeline lands
    #: next quarter" is the question this table exists to answer, and a year
    #: column cannot answer it. But an `expected_online` is very often a month or
    #: a year in the source — "the second half of 2026" normalises to a date, and
    #: that date then looks like a quarter it was never meant to name. Read the
    #: quarters as a shape and the years as the number.
    mw_by_quarter: dict[str, float] = field(default_factory=dict)
    #: Projects with at least one open obstacle, and the planned MW behind them.
    at_risk_projects: int = 0
    mw_at_risk: float = 0.0
    #: Of `at_risk_projects`, those whose *only* open obstacles are 待确认 — a
    #: source reported them and no quote stood up. They are counted in the two
    #: figures above, deliberately: understating exposure is the worse error, and
    #: an obstacle the model found is information even before it is evidenced.
    #: Disclosed rather than hidden, on the same principle as `*_skipped` — a
    #: total whose composition a reader cannot see is one they have to trust.
    at_risk_unconfirmed: int = 0
    #: Projects whose `expected_online` has moved later, per `event.delayed`.
    slipped: int = 0
    #: Projects the operator is building for an unnamed tenant. Counted only in
    #: the UNATTRIBUTED row, where it is the whole story.
    undisclosed: int = 0
    #: Attributed via rule 2 rather than a named tenant — i.e. self-built. Worth
    #: showing, because a reader should know which half of a number is inference
    #: from "who owns it" versus a source naming the tenant.
    self_built: int = 0
    phases: dict[str, int] = field(default_factory=dict)

    @property
    def mw_unbuilt(self) -> float:
        """Planned but not yet energised — the pipeline, not the installed base."""
        return max(0.0, self.mw_planned - self.mw_built)


def attribute(project: Project) -> tuple[str, str, bool]:
    """Who is buying this project's capacity. Returns ``(name, key, self_built)``.

    Four rules now, and the first is new: **a party in the `customer` role wins.**

    The three below it read `project.customer` and `project.company`, two columns
    that between them had to carry four roles — the prompt's definition of
    `company` is "who builds AND operates the site" — so a campus with a developer,
    an owner, an operator and a tenant arrived as at most two names and the rest
    were lost. `project_party` is where they live now, and the `customer` role is
    an *evidenced* statement that somebody occupies the site, where
    `project.customer` is whichever tenant name reached the column first.

    Only a confirmed party is allowed to decide this. An unconfirmed one is a
    company the article names with a role no sentence licenses, and attributing a
    buyer's whole position to an unevidenced role would be exactly the guess the
    待确认 tier exists to refuse. Such a row still raises duplicates, which is a
    question about identity and not about who is buying.

    `PARTY_ROLES_BUYING` keeps the utility and the contractor out. Entergy
    Louisiana is a party on Meta's Richland Parish campus and buys none of it.

    **Several named buyers are credited with none of the campus** (2026-10-21). The
    rule took the first confirmed customer party, and the parties are sorted by
    name — so Fermi America's 11 GW Amarillo campus, whose sources name TensorWave
    (a signed 222 MW first-phase lease), AMD (credit support for it) and Amazon (in
    talks), was Amazon's because "amazon" sorts first: 11 of Amazon's 29.6 GW. Nothing
    divides such a campus between its buyers, and dividing it evenly would be the
    invented ratio `block_shares` refuses for money. So the tranches that name a buyer
    still credit it, and the rest of the campus is filed with no named customer,
    listed on the Capex page with the buyers its sources name (`shared_buyers`).
    """
    from tracker import parties as parties_mod

    named = parties_mod.named_buyers(
        list(getattr(project, "parties", ()) or ()), parties_mod.current_customer(project)
    )
    if len(named) > 1:
        return UNATTRIBUTED, "", False
    if named:
        key = customer_key(named[0].name)
        if tenant_of_part(project, key):
            return UNATTRIBUTED, "", False
        return named[0].name, key, False

    # A tenant the row still names whose role here has ended (migration 0044):
    # Cyxtera's rejected lease at Comstock is history, not a buyer's position.
    tenant = parties_mod.current_customer(project)
    key = customer_key(tenant)
    if key and tenant_of_part(project, key):
        return UNATTRIBUTED, "", False
    if key:
        return tenant or key, key, False

    end_users = end_user_keys()
    # The operator party, then the column. Same ladder as before once the party
    # set is empty, so a row nothing has re-crawled attributes exactly as it did.
    operator_row = parties_mod.operator_party(
        [p for p in (getattr(project, "parties", ()) or ()) if p.unconfirmed is None]
    )
    if operator_row is not None and operator_row.party_key in end_users:
        return end_users[operator_row.party_key], operator_row.party_key, True

    operator = company_key(project.company)
    if operator in end_users:
        return end_users[operator], operator, True

    return UNATTRIBUTED, "", False


#: Below this share of the campus, a buyer every source ties to particular tranches
#: is a tenant of those tranches, not the buyer of the campus.
TENANT_OF_PART_SHARE: Final = 0.5


def tenant_of_part(project: Project, key: str) -> bool:
    """Whether every source naming this buyer ties it to tranches well short of the campus.

    A buyer is credited with the whole campus because a source says it occupies the
    site; nothing else divides a campus between names. But a source can say less:
    "DreamHost ... the first tenant in RagingWire's new data center campus in
    Ashburn", read in 2012 as a 3.6 MW first phase. Credited whole, that tenant held
    the 224 MW NTT Ashburn campus on the Capex page fourteen years on.

    So a buyer holds the campus only when some source names it without sizing what
    it takes — a campus-level statement. When every source naming it also gives the
    tranches it takes, and those add up to under half the campus's planned capacity,
    it is a tenant of a part: its tranches still credit it where their capacity is
    confirmed (`block_shares`), and the rest of the campus has no named customer. A
    tranche with no stated capacity sizes nothing, so a buyer named only on one
    keeps the campus, as before.
    """
    planned = float(project.mw_planned or 0.0)
    if not key or planned <= 0:
        return False
    # Read off each citation, not off `project_party`: that table keeps one row per
    # buyer and role, citing one source, so it cannot say whether another article
    # names the same buyer for the whole campus.
    naming = {
        source.id
        for source in getattr(project, "sources", ()) or ()
        if key in _customers_named(source)
    }
    if not naming:
        return False
    sized: dict[str, float] = {}
    for source_id in naming:
        theirs = [
            block
            for block in getattr(project, "blocks", ()) or ()
            if block.source_id == source_id
            and customer_key(block.customer) == key
            and block.mw is not None
        ]
        if not theirs:
            return False
        for block in theirs:
            sized[block.block_key] = max(sized.get(block.block_key, 0.0), float(block.mw))
    return sum(sized.values()) < TENANT_OF_PART_SHARE * planned


def _customers_named(source: Any) -> set[str]:
    """Customer keys one citation names: in its parties, or as the `customer` it claims."""
    import json

    keys: set[str] = set()
    try:
        parties = json.loads(source.parties or "[]")
        claims = json.loads(source.claims or "{}")
    except (TypeError, ValueError):
        return keys
    for party in parties if isinstance(parties, list) else ():
        if isinstance(party, dict) and party.get("role") == "customer":
            keys.add(customer_key(party.get("name")))
    if isinstance(claims, dict) and claims.get("customer"):
        keys.add(customer_key(str(claims["customer"])))
    keys.discard("")
    return keys


def shared_buyers(project: Project) -> list[tuple[str, str]]:
    """`(key, name)` of every buyer a campus names, when it names more than one.

    Empty for a campus with one buyer or none. See `attribute`: such a campus is
    credited to none of them, and the Capex page lists it with these names.
    """
    from tracker import parties as parties_mod

    named = parties_mod.named_buyers(
        list(getattr(project, "parties", ()) or ()), parties_mod.current_customer(project)
    )
    if len(named) < 2:
        return []
    return [(customer_key(p.name), p.name) for p in named]


def shared_campuses(session: Session) -> list[tuple[int, list[tuple[str, str]]]]:
    """Every live campus that names several buyers: `(project_id, shared_buyers)`."""
    out: list[tuple[int, list[tuple[str, str]]]] = []
    for project in session.scalars(
        select(Project).options(selectinload(Project.parties)).order_by(Project.id)
    ):
        if project.phase in PHASE_TERMINAL:
            continue
        buyers = shared_buyers(project)
        if buyers:
            out.append((project.id, buyers))
    return out


@dataclass(frozen=True)
class BlockShare:
    """One buyer's slice of one campus, taken from a tranche that names them."""

    name: str
    key: str
    mw_planned: float
    mw_built: float
    #: The tranche's own date, not the campus's. This is most of the value: a
    #: campus with one date cannot say that 60 MW landed last year and 378 MW
    #: lands next.
    online: _dt.date | None


def block_shares(project: Project) -> tuple[list[BlockShare], float]:
    """Per-tranche capacity by buyer, and the campus capacity left over.

    This is why `customer` sits on a block at all. Attributing a whole campus to
    one buyer was adequate when a campus had one; Lake Mariner has 378 MW being
    built for Fluidstack beside 60 MW already serving Core42, and putting all 750
    against whichever name reached `project.customer` first is simply wrong.

    Only confirmed capacities are shared out, for the same reason `rollup` will not
    sum an unquoted figure: a number nobody stated must not become a buyer's
    position. Everything not accounted for by a tranche stays with the campus and is
    attributed the old way, so the total is conserved rather than replaced.

    Megawatts are split and money is not. A tranche states its capacity often and
    its share of the investment almost never, so splitting the money would mean
    inventing a ratio — which is the sort of quiet fabrication this codebase spends
    most of its effort refusing.

    **Read down the campus's tranche tree** (`blocks.tree_shares`): a building inside
    a campus-wide tranche leased to one buyer is that buyer's unless it names
    another, and the two are credited once between them. A tranche ruled the same as
    another, superseded or another campus's credits nobody.
    """
    from tracker import blocks as blocks_mod

    blocks = list(getattr(project, "blocks", ()) or ())
    if not blocks:
        return [], float(project.mw_planned or 0.0)

    from tracker import parties as parties_mod

    # A tenant whose role on this campus has ended (migration 0044) holds none of
    # it, whichever tranche still names it; that capacity stays with the campus.
    gone = {
        customer_key(p.name)
        for p in parties_mod.former(list(getattr(project, "parties", ()) or ()))
        if p.role == "customer"
    }
    by_key: dict[str, dict[str, Any]] = {}
    for share in blocks_mod.tree_shares(blocks_mod.tranche_tree(project)):
        key = customer_key(share.customer)
        if not key or key in gone or share.mw_planned <= 0:
            continue
        entry = by_key.setdefault(
            key, {"name": share.customer or key, "planned": 0.0, "built": 0.0, "online": None}
        )
        entry["planned"] += share.mw_planned
        entry["built"] += share.mw_built
        # Earliest tranche date, so a buyer's capacity is booked when it first
        # arrives rather than when the last building finishes.
        if share.online and (entry["online"] is None or share.online < entry["online"]):
            entry["online"] = share.online

    shares = [
        BlockShare(
            name=entry["name"],
            key=key,
            mw_planned=entry["planned"],
            mw_built=entry["built"],
            online=entry["online"],
        )
        for key, entry in by_key.items()
    ]
    claimed = sum(s.mw_planned for s in shares)
    planned = float(project.mw_planned or 0.0)
    running = float(project.mw_built) if project.mw_built is not None else planned
    if project.mw_planned is not None and claimed > planned + 0.5:
        # The tranches naming buyers still describe more than the campus once the
        # tree has had its say — two phases describing one, nobody has yet ruled
        # which — so they are not a partition of it, and summing them credited buyers
        # past the campus: 7,870 MW across nine campuses on the 10-21 copy, Doña Ana's
        # 2,500 MW crediting Oracle 4,500 (`invariants.company_sums_campuses`). One
        # buyer named across them holds the campus, no more; several cannot be told
        # apart without a ratio nobody stated, so the campus is credited whole, the
        # way `attribute` credits a campus without tranches.
        if len(shares) == 1:
            only = shares[0]
            return [replace(only, mw_planned=planned, mw_built=min(only.mw_built, running))], 0.0
        return [], planned
    if len(shares) == 1 and shares[0].mw_built > running + 0.5:
        # Tranches marked live past what the campus runs: the campus's own figure is
        # the one every surface shows (`blocks.delivering`), so the buyer gets that.
        shares = [replace(shares[0], mw_built=running)]
    return shares, max(0.0, planned - claimed)


def campus_split(project: Project) -> tuple[list[BlockShare], float, float]:
    """One campus's megawatts as `rollup` divides them: `(shares, planned, built)`.

    The tranches named buyers hold, and the planned and running capacity left with
    the campus's own buyer (`attribute`). Running megawatts move to a tranche's
    buyer only when the tranche accounts for them; otherwise the campus's running
    figure would drop below what is built for reasons that have nothing to do with
    what is built.
    """
    shares, planned = block_shares(project)
    claimed_built = sum(s.mw_built for s in shares)
    return shares, planned, max(0.0, float(project.mw_built or 0.0) - claimed_built)


def credits(project: Project) -> dict[str, tuple[float, float]]:
    """Buyer key -> `(planned, running)` megawatts `rollup` credits on one campus.

    The campus's own buyer gets what its tranches leave, and each tranche's buyer
    its tranches; `""` is the `(no named customer)` row. Only meaningful for a
    campus the rollup counts — not paused or cancelled, and not a suspected
    duplicate's second row (`Tally`).

    For a page that shows one company's figures: read from here, they are the
    Capex page's figures campus by campus, rather than a second sum of the same
    rows that could disagree with it.
    """
    _name, key, _self_built = attribute(project)
    shares, planned, built = campus_split(project)
    out: dict[str, tuple[float, float]] = {key: (planned, built)}
    for share in shares:
        held = out.get(share.key, (0.0, 0.0))
        out[share.key] = (held[0] + share.mw_planned, held[1] + share.mw_built)
    return out


@dataclass(frozen=True)
class Tally:
    """What one rollup counted, by row: which campuses, in which positions.

    `set_aside` maps each suspected duplicate's set-aside row to the row counted
    in its place (None only if the group's representative is itself not counted,
    which `rollup` never produces). Built from the positions and the duplicate
    groups rather than by running the rollup again, so a caller holding the
    console's cached rollup pays nothing for it.
    """

    positions: dict[str, Position]
    counted: frozenset[int]
    set_aside: dict[int, int | None]


def counting(session: Session) -> Tally:
    """Run the rollup the Capex page runs, and read it back as rows (`tally`).

    For a caller with no cached rollup to hand; the console passes its own.
    """
    with working_set(session):
        pairs = suspected_duplicates(session)
        positions = rollup(session, pairs=pairs)
    return tally(positions, duplicate_groups([p for p in pairs if p.holds_rows_out]))


def tally(positions: list[Position], groups: list[list[int]]) -> Tally:
    """Read a `rollup` result back as rows: what it counted and what it set aside."""
    counted = frozenset(pid for p in positions for pid in p.project_ids)
    skipped = {pid for p in positions for pid in p.duplicate_skipped_ids}
    set_aside: dict[int, int | None] = {}
    for group in groups:
        kept = [pid for pid in group if pid in counted and pid not in skipped]
        for pid in group:
            if pid in skipped:
                set_aside[pid] = kept[0] if kept else None
    for pid in skipped - set(set_aside):  # pragma: no cover - a skip always has a group
        set_aside[pid] = None
    return Tally(
        positions={p.key: p for p in positions},
        counted=counted,
        set_aside=set_aside,
    )


@contextmanager
def working_set(session: Session) -> Iterator[list[Project]]:
    """Hold every project, with what the rollup reads, for a block of work.

    **Held, not merely loaded, and that is the whole point.** A session's identity
    map references its rows weakly, so each helper here — `rollup`,
    `suspected_duplicates`, `out_of_scope_investment_ids`, `coverage`, each of
    which runs its own `select(Project)` — found the previous helper's rows already
    freed, and lazy-loaded every project's tranches, parties and citations again,
    one query per project per helper. Measured on a copy of production: 2,031
    statements for one visit to the capex view, and the same count on a second
    pass in the same session, because nothing had been kept.

    Inside this block those `select(Project)` calls return the instances loaded
    here, relationships and all, so a relationship is read once per payload.
    Nothing a helper computes changes — this decides only how often the database
    is asked — and the collections load in the same order either way: a lazy load
    and a `selectinload` both read through the `project_id` index, so rows arrive
    in id order, which matters where the first party or tranche names a buyer.
    """
    projects = list(
        session.scalars(
            select(Project).options(
                selectinload(Project.blocks),
                selectinload(Project.nesting),
                selectinload(Project.parties),
                selectinload(Project.sources),
            )
        ).all()
    )
    yield projects


def rollup(
    session: Session,
    *,
    include_terminal: bool = False,
    pairs: list[DuplicatePair] | None = None,
) -> list[Position]:
    """Every buyer's position, largest planned capacity first.

    Args:
        include_terminal: count cancelled and paused projects. Off by default —
            a cancelled campus is not part of anybody's forward pipeline, and
            leaving it in overstates the very number this table exists to give.
        pairs: `suspected_duplicates(session)`, when the caller has it already.
            Finding the pairs is the expensive half of this function, and the
            console's payload needs them for its duplicate warning too — it ran
            the finder twice per request, the second time 227 ms on the
            production copy. Must be the unparked list; None finds it here.
    """
    projects = session.scalars(select(Project)).all()

    open_risk_ids = {
        pid
        for (pid,) in session.execute(
            select(Risk.project_id).where(Risk.status == OPEN_RISK_STATUS).distinct()
        )
    }
    # Projects whose obstacles are *all* unconfirmed. A project with one quoted
    # obstacle and one 待确认 one is not in doubt, so it does not belong in a
    # disclosure about doubt.
    cited_risk_ids = {
        pid
        for (pid,) in session.execute(
            select(Risk.project_id)
            .where(Risk.status == OPEN_RISK_STATUS, Risk.unconfirmed.is_(None))
            .distinct()
        )
    }
    vague_risk_ids = open_risk_ids - cited_risk_ids
    slipped_ids = {
        pid
        for (pid,) in session.execute(
            select(Event.project_id).where(Event.event_type == "delayed").distinct()
        )
    }

    # One representative per suspected campus. A duplicate is merely untidy in a
    # site-keyed listing; grouped by buyer it becomes a wrong number, because every
    # extra row adds its full capacity again — Abilene was stored four times and
    # 1.2 GW counted four times. Rows are skipped, never merged (`tracker merge`
    # stays a human decision), and everything skipped lands in the `*_skipped`
    # disclosure fields. The representative is the row a merge would most likely
    # keep: a named tenant first, then the largest capacity, then the oldest id.
    # Taking per-field maxima across the group instead was rejected — it invents a
    # synthetic row no citation backs.
    eligible = {p.id: p for p in projects if include_terminal or p.phase not in PHASE_TERMINAL}
    skip_ids: set[int] = set()
    if pairs is None:
        pairs = suspected_duplicates(session)
    # A group an operator has already contradicted holds nothing out.
    #
    # `suspected_duplicates` drops a parked pair, but `duplicate_groups` unions
    # transitively: parking (A, B) leaves (A, C) and (B, C), which still weld A and
    # B into one group, so B — a campus somebody declared a separate site — was set
    # aside and its megawatts disclosed as `duplicate_skipped` rather than counted.
    # `pairs.py` says parking exists precisely so that a false pair cannot remove a
    # real campus's capacity from a number somebody quotes, and for any group of
    # three or more it did not.
    #
    # At most one of (A, C) and (B, C) can be right, and nothing here can tell which,
    # so the whole group is counted and left to `tracker duplicates`. Over-counting
    # is visible and disclosed; under-counting is silent, and this module has already
    # chosen which way to be wrong (`DuplicatePair.holds_rows_out`).
    #
    # The parked set is read only when a group is big enough to need it. A group of
    # two comes from one pair, and `suspected_duplicates` has already dropped every
    # parked pair, so there is nothing to check — which keeps the console payload's
    # statement count exactly where it was.
    from itertools import combinations

    from tracker.pairs import canonical, parked_keys

    parked: set[tuple[int, int]] | None = None
    for group in duplicate_groups([p for p in pairs if p.holds_rows_out]):
        members = [eligible[pid] for pid in group if pid in eligible]
        if len(members) < 2:
            continue
        if len(members) >= 3:
            if parked is None:
                parked = parked_keys(session)
            if any(canonical(a.id, b.id) in parked for a, b in combinations(members, 2)):
                continue
        representative = max(
            members,
            key=lambda p: (bool(customer_key(p.customer)), float(p.mw_planned or 0.0), -p.id),
        )
        skip_ids.update(p.id for p in members if p.id != representative.id)

    # One pass for both halves. `unconfirmed_investment_ids` and
    # `unquoted_investment_ids` each run the same scan of every citation and keep
    # one half of its answer, so calling both here read the table twice.
    demoted_investment, unquoted_investment = _demoted_investment(session)
    out_of_scope_investment = out_of_scope_investment_ids(session)

    positions: dict[str, Position] = {}
    for project in projects:
        if not include_terminal and project.phase in PHASE_TERMINAL:
            continue
        name, key, self_built = attribute(project)
        bucket = positions.setdefault(key or UNATTRIBUTED, Position(name=name, key=key))

        if project.id in skip_ids:
            # Another row already speaks for this campus. Nothing else about the
            # row is counted — not its phases, its year, its tranches or its risk —
            # because all of it describes the same building the representative
            # already described.
            bucket.duplicate_rows_skipped += 1
            bucket.mw_duplicate_skipped += float(project.mw_planned or 0.0)
            bucket.investment_duplicate_skipped_usd += int(project.investment_usd or 0)
            bucket.duplicate_skipped_ids.append(project.id)
            continue

        bucket.projects += 1
        bucket.project_ids.append(project.id)
        bucket.self_built += int(self_built)
        bucket.undisclosed += int(is_undisclosed(project.customer))
        bucket.phases[project.phase] = bucket.phases.get(project.phase, 0) + 1

        # Capacity a tranche assigns to a named buyer goes to that buyer; the rest of
        # the campus stays here. A project with no blocks has no shares, so `planned`
        # is its whole capacity and this is exactly the previous behaviour. Built
        # megawatts are only reassigned when a tranche accounts for them — see
        # `campus_split`, which `credits` divides by too.
        shares, planned, built = campus_split(project)
        bucket.mw_planned += planned
        bucket.mw_built += built
        money = int(project.investment_usd or 0)
        if money and project.id in demoted_investment:
            # Asserted by a source, confirmed by none — read back from what the
            # ingest gate decided rather than re-judging the figure here.
            bucket.investment_excluded_usd += money
        elif money and project.id in out_of_scope_investment:
            # Perfectly quoted, and about something else. The `scope` axis has
            # said so since migration 0015 and nothing read it until now.
            bucket.investment_out_of_scope_usd += money
        else:
            bucket.investment_usd += money
            if money and project.id in unquoted_investment:
                bucket.investment_unquoted_usd += money

        if project.expected_online and planned:
            year = project.expected_online.year
            bucket.mw_by_year[year] = bucket.mw_by_year.get(year, 0.0) + planned
            quarter = f"{year}Q{(project.expected_online.month - 1) // 3 + 1}"
            bucket.mw_by_quarter[quarter] = bucket.mw_by_quarter.get(quarter, 0.0) + planned

        for share in shares:
            # A buyer with a tranche here genuinely holds a position at this campus,
            # so it counts as one of their projects — which means the `projects`
            # column can now exceed the row count of the database. That is the
            # honest reading: two buyers at one campus is two positions.
            theirs = positions.setdefault(share.key, Position(name=share.name, key=share.key))
            if theirs is not bucket:
                theirs.projects += 1
                theirs.project_ids.append(project.id)
                theirs.phases[project.phase] = theirs.phases.get(project.phase, 0) + 1
            theirs.mw_planned += share.mw_planned
            theirs.mw_built += share.mw_built
            if share.online and share.mw_planned:
                year = share.online.year
                theirs.mw_by_year[year] = theirs.mw_by_year.get(year, 0.0) + share.mw_planned
                quarter = f"{year}Q{(share.online.month - 1) // 3 + 1}"
                theirs.mw_by_quarter[quarter] = (
                    theirs.mw_by_quarter.get(quarter, 0.0) + share.mw_planned
                )
            if project.id in open_risk_ids:
                if theirs is not bucket:
                    theirs.at_risk_projects += 1
                    if project.id in vague_risk_ids:
                        theirs.at_risk_unconfirmed += 1
                # A tranche's megawatts are at risk whoever holds them, and that
                # includes the campus's own buyer: the guard below used to skip the
                # share entirely when the tranche named the same buyer as the campus,
                # so the trailing block added only what the tranches had left and a
                # 1,000 MW campus with an open obstacle reported one project at risk
                # and none of its megawatts. `credits` has always divided the campus
                # this way; exposure now follows it.
                theirs.mw_at_risk += share.mw_planned
            if project.id in slipped_ids and theirs is not bucket:
                theirs.slipped += 1

        if project.id in open_risk_ids:
            bucket.at_risk_projects += 1
            bucket.mw_at_risk += planned
            if project.id in vague_risk_ids:
                bucket.at_risk_unconfirmed += 1
        if project.id in slipped_ids:
            bucket.slipped += 1

    # Each buyer under the one name every other page prints for it. A row used to be
    # named by whichever spelling reached it first, so on a copy of production Amazon
    # read "Amazon Web Services", Google "Alphabet" and CyrusOne "CyrusOne
    # (leaseback)" here and something else on the company page.
    from tracker.company import display_names

    names = display_names(session)
    for position in positions.values():
        if position.key:
            position.name = names.of_key(position.key, position.name) or position.name

    ordered = sorted(
        positions.values(),
        # Unattributed last regardless of size: it is a residual, not a buyer, and
        # it is often large enough to head the table and read as one.
        key=lambda p: (p.key == "", -p.mw_planned, -p.projects, p.name),
    )
    return ordered


def horizon(positions: list[Position]) -> list[int]:
    """Every year any position expects capacity online, ascending."""
    years: set[int] = set()
    for position in positions:
        years.update(position.mw_by_year)
    return sorted(years)


def quarters(positions: list[Position]) -> list[str]:
    """Every quarter any position expects capacity online, ascending."""
    seen: set[str] = set()
    for position in positions:
        seen.update(position.mw_by_quarter)
    return sorted(seen)


#: The most bucket columns any surface renders. Six covers the live 2026-2030 span
#: with room to grow; wider pushes the risk columns off the page.
MAX_YEAR_COLUMNS = 6


def year_columns(
    positions: list[Position], *, start: int, limit: int = MAX_YEAR_COLUMNS
) -> list[int]:
    """The year grid: continuous from the first dated year to the last.

    `horizon` reports only the years that carry data, and a table built from that
    silently skips a year — 2028 and 2030 render side by side and 2029 vanishes,
    which reads as "nothing lands in 2029" when the truth is "nothing is *dated*
    2029". An empty column is the honest rendering of a gap.

    Years before `start` (the current year) are dropped rather than gridded: an
    expected-online in the past is a data-quality signal, not a pipeline. Computed
    here rather than in each surface, so the CLI, the dataset payload and the
    browser cannot disagree about which years exist.
    """
    years = [year for year in horizon(positions) if year >= start]
    if not years:
        return []
    return list(range(years[0], years[-1] + 1))[:limit]


def year_columns_dropped(
    positions: list[Position], *, start: int, limit: int = MAX_YEAR_COLUMNS
) -> list[int]:
    """The dated years `year_columns` could not fit, ascending.

    `MAX_YEAR_COLUMNS` is a width budget, and `year_columns` honours it by cutting
    the grid off — which is fine for the *shape* of a table and wrong for its
    arithmetic: a buyer whose pipeline runs 2026-2032 renders six columns, the
    2032 megawatt figure is simply absent, and the year columns no longer sum to
    the buyer's planned capacity with nothing anywhere saying so.

    This is what the grid left out, so a surface can disclose it rather than
    quietly publish a total that does not add up. Empty whenever the grid fits,
    which is the ordinary case.
    """
    years = [year for year in horizon(positions) if year >= start]
    if not years:
        return []
    return list(range(years[0], years[-1] + 1))[limit:]


def quarter_columns(
    positions: list[Position], *, start: str, limit: int = MAX_YEAR_COLUMNS
) -> list[str]:
    """Quarter columns — data-bearing quarters only, deliberately not continuous.

    The live span gridded by quarter is ~18 columns, and truncating a continuous
    grid at `limit` would spend the whole width on empty quarters. The quarter
    view is read as a shape rather than a schedule (see `Position.mw_by_quarter`),
    and a shape survives gaps; the year view is the number, so it gets the
    continuous treatment in `year_columns`.
    """
    return [quarter for quarter in quarters(positions) if quarter >= start][:limit]


def unconfirmed_investment_ids(session: Session) -> set[int]:
    """Projects whose `investment_usd` the gate judged not to be this site's money.

    Reads back what ingest decided rather than recomputing it: the crawl gate
    records a reason in `Source.unconfirmed_reasons` when it refuses a figure, and
    recomputing the ratio here would accuse figures no gate ever demoted, since a
    merge can legitimately put a large number beside a small capacity.

    **Only `out_of_scale` is excluded**, which is the whole point of storing the
    reason. That is the programme-wide total — "OpenAI's $500 billion Stargate"
    quoted in an article about one campus — caught by the `$/MW` ceiling, and it
    genuinely is not this site's money. A figure that merely went unquoted is a
    different thing: it is very likely correct and nobody sourced it, and dropping
    it from the sum understates the one number this table exists to state. Those
    are reported by `unquoted_investment_ids` instead, disclosed separately.

    Sources written before migration 0013 have no reason recorded, and are treated
    as excluded — the conservative reading, and the behaviour this replaces.

    A project no source mentions at all is *not* in the set, and no longer needs to
    be: a figure no live claim states is emptied by the next recompute
    (`upsert.CLAIM_OWNED_FIELDS`), so it has nothing left to count. It used to keep
    counting as "a hand-entered figure", and there was no such thing — every one was
    a figure a re-extraction or a ruling had taken the citation away from, $487B of
    them on the snapshot that fixed it.
    """
    return _demoted_investment(session)[0]


def unquoted_investment_ids(session: Session) -> set[int]:
    """Projects whose `investment_usd` is merely unquoted — counted, and disclosed.

    The other half of what `unconfirmed_investment_ids` used to return in one
    undifferentiated set. See its docstring for why the split matters.
    """
    return _demoted_investment(session)[1]


#: Scopes that mean an investment figure is not this site's money.
#:
#: `unnamed` is deliberately NOT here, and the distinction decides most of the
#: table. It is the envelope's default — "the article states the figure and does
#: not say what it is a figure of" — so excluding it would drop the majority of
#: the database's capex on the grounds that nobody wrote a qualifier. The three
#: listed are positive statements that the money is somebody else's object: a
#: programme this campus belongs to, a region's economic impact, an operator's
#: whole estate.
OUT_OF_SCOPE_SCOPES: frozenset[str] = frozenset({"programme", "region", "portfolio"})


def out_of_scope_investment_ids(session: Session) -> set[int]:
    """Projects whose *winning* investment claim is about something else.

    **This axis has been stored and unread since migration 0015.** That migration
    added `scope` for exactly this case — Hyperion holding $10B for the buildout,
    $27B for the campus joint venture and $50B of regional impact including roads
    and sewage — and closed by saying nothing would consult it "until the
    measurements say they carry information". Meanwhile `capex` excluded only
    `out_of_scale`, the `$/MW` ratio ceiling, so a figure the gate had already
    labelled `programme` still counted in a buyer's position whenever the ratio
    happened not to fire.

    The scope is asked of `gaps.provenance` rather than re-derived here. For a
    field two sources disagree on, "the strongest source" and "the source whose
    number won" are different rows, and reading the loser's envelope would exclude
    a figure the project does not hold. Re-deriving that order once reported 73
    rows as drifted when nothing had drifted.
    """
    from tracker.gaps import provenance

    out: set[int] = set()
    # `provenance` reads the project's citations. Its one caller is `rollup`, and
    # the console and `tracker capex` both reach that inside a `working_set`, which
    # has already loaded them — so on those paths this is one query and no lazy
    # loads, and a `selectinload` here would only emit a second one.
    for project in session.scalars(select(Project)).all():
        if project.investment_usd is None:
            continue
        got = provenance(project, "investment_usd")
        if got is not None and got.scope in OUT_OF_SCOPE_SCOPES:
            out.add(project.id)
    return out


def _demoted_investment(session: Session) -> tuple[set[int], set[int]]:
    """(implausible, merely unquoted) project ids, each net of any confirmation."""
    out_of_scale: set[int] = set()
    unquoted: set[int] = set()
    confirmed: set[int] = set()
    for pid, fields, unconfirmed, reasons in session.execute(
        select(
            Source.project_id,
            Source.fields,
            Source.unconfirmed_fields,
            Source.unconfirmed_reasons,
        )
    ):
        # A field listed as both quoted and unconfirmed is unconfirmed: a ruling
        # (`superseded`) marks the claim without always clearing `fields`, and Riot
        # Corsicana's two ruled-out figures were reading as confirmation that kept its
        # extrapolated $8.3B in Capex.
        if _names_field(fields, "investment_usd") and not _names_field(
            unconfirmed, "investment_usd"
        ):
            confirmed.add(pid)
        if not _names_field(unconfirmed, "investment_usd"):
            continue
        why = _reason_for(reasons, "investment_usd")
        # No reason recorded means a source older than migration 0013. Read as
        # out_of_scale, which is exactly the behaviour this split replaced: the
        # old code excluded every unconfirmed figure, so treating the unknown as
        # excluded cannot change any number that was already being reported.
        #
        # The two buckets are "excluded from the sum" (out_of_scale) and "counted
        # even though nothing quotes it" (unquoted), so the classification decides
        # a published number.
        #
        # `misread` is listed on the excluded side deliberately rather than by
        # falling through: a figure about a different building or a whole programme
        # must not be summed as this site's capex, which is exactly what
        # out_of_scale means. The bucket's *wording* is loose for it — a source
        # confirmed the figure perfectly well, just about another object — and that
        # is a reporting nicety, not a number.
        #
        # Spelled out as a membership test on both sides so that the next decision
        # reason added to `DECIDED_REASONS` has to be classified here on purpose.
        # Left as an else-branch it would join the excluded pile silently, and the
        # silence is the danger, not the destination.
        # The `vocab.READING_REFUSALS` (`crawl.money_kind`, `crawl.wider_kind`) are
        # excluded on purpose: a figure somebody extrapolated, a price paid, a loan,
        # what a customer will pay over years, a figure for more than the campus —
        # quoted and still not this site's capital spending. Since 2026-11-11 the merge
        # never stores one (`upsert._not_this_figure`), so this only meets them on a
        # row not re-derived since. `agent_only` likewise: only the search agent found
        # it, and a figure it alone vouches for is never the campus's.
        if why in UNQUOTED_REASONS:
            unquoted.add(pid)
        else:  # out_of_scale, READING_REFUSALS, agent_only, misread, superseded, pre-0013
            out_of_scale.add(pid)
    return out_of_scale - confirmed, unquoted - confirmed - out_of_scale


def _reason_for(blob: str | None, name: str) -> str | None:
    """One field's refusal reason out of a source's JSON reason map."""
    if not blob:
        return None
    try:
        parsed = json.loads(blob)
    except (TypeError, ValueError):
        return None
    value = parsed.get(name) if isinstance(parsed, dict) else None
    return value if isinstance(value, str) else None


def _names_field(comma_list: str | None, name: str) -> bool:
    """Whether a comma-joined field list names `name` exactly."""
    return name in {token.strip() for token in (comma_list or "").split(",")}


def date_precision(session: Session) -> dict[str, float]:
    """How much of `expected_online` is precise enough to bucket by quarter.

    The honest companion to the quarter columns. A date normalised from "2026"
    lands on the 1st of January and is indistinguishable, downstream, from one a
    source pinned to a day — so the quarter view would silently pile a year's
    worth of vagueness into Q1. Counting the January-1st and month-start dates is
    the closest available measure of how much of that is happening.

    **Counted in SQL.** This used to materialise every project to add up three
    counters, which is 437 ORM objects for a footer: 7.9 ms a call, against 0.12 ms
    for the aggregate below — and it is called once per console payload. The
    numbers are identical, and `tests/test_capex.py` pins them.
    """
    total_projects, dated, jan1, month_start = session.execute(
        select(
            select(func.count()).select_from(Project).scalar_subquery(),
            func.count(),
            # `coalesce`, because `sum` over no rows is NULL and not 0. A database
            # with no dated-and-planned campus — a fresh install, every test
            # fixture — made both percentages `None / 1`, which raised inside the
            # console's capex payload and took the whole page down with it. The
            # Python loop this replaced could not fail that way, which is why no
            # test caught it: every one of them had data.
            func.coalesce(
                func.sum(
                    case(
                        (func.strftime("%m-%d", Project.expected_online) == "01-01", 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(case((func.strftime("%d", Project.expected_online) == "01", 1), else_=0)),
                0,
            ),
        ).where(Project.expected_online.is_not(None), Project.mw_planned.is_not(None))
    ).one()
    total = dated or 1
    return {
        "dated": float(dated),
        "projects": float(total_projects),
        "year_only_pct": jan1 / total * 100,
        "month_start_pct": month_start / total * 100,
    }


def blocking_risks(session: Session) -> dict[str, str]:
    """The most severe open obstacle per buyer key, for every buyer at once.

    `blocking_risk` asks this one key at a time, and the capex payload asked it
    once per position — re-reading every open risk in the database and
    re-normalising every company name each time: 70 identical scans, 153 ms, on a
    copy of production. One scan answers every key identically: the same rows in
    the same order, and the same tie-break, because `max` keeps the first of equal
    maxima and so does replacing a held answer only on a strictly worse severity.

    Keyed as `blocking_risk` matches — the tenant's key, else the operator's — so
    a key with no open obstacle is simply absent.
    """
    from tracker.models import PartyTenure

    rows = session.execute(
        select(Risk.category, Risk.severity, Project.id, Project.company, Project.customer)
        .join(Project, Risk.project_id == Project.id)
        .where(Risk.status == OPEN_RISK_STATUS)
    ).all()
    # A tenant whose role on the campus has ended carries none of its obstacles —
    # the same rule `attribute` applies to its megawatts (`parties.current_customer`).
    gone = set(
        session.execute(
            select(PartyTenure.project_id, PartyTenure.party_key).where(
                PartyTenure.role == "customer"
            )
        ).all()
    )
    worst: dict[str, tuple[str, str]] = {}
    for category, severity, project_id, company, customer in rows:
        tenant = customer_key(customer)
        if tenant and (project_id, tenant) in gone:
            tenant = ""
        key = tenant or company_key(company)
        held = worst.get(key)
        if held is None or severity_rank(severity) > severity_rank(held[1]):
            worst[key] = (category, severity)
    return {key: f"{category}/{severity}" for key, (category, severity) in worst.items()}


def blocking_risk(session: Session, key: str) -> str | None:
    """The most severe open obstacle across one buyer's projects.

    One scan per call. For more than one buyer, `blocking_risks` answers all of
    them in the same scan.
    """
    return blocking_risks(session).get(key)


def suspect_attributions(session: Session) -> list[tuple[int, str, str]]:
    """Projects whose `customer` names somebody we track as an *operator*.

    Returns ``(project_id, operator, customer)``.

    A wholesale developer is nobody's tenant. Observed live: one project carried
    `customer = "Aligned Data Centers"`, and Aligned builds its own campuses
    elsewhere in this same table — so either the extractor read the developer's
    name out of a sentence about who is building, or two companies were conflated.

    Surfaced rather than corrected, for the reason `dedup.py` gives about
    cross-granularity duplicates: a wrong merge is invisible and a flagged
    ambiguity is not. A landlord genuinely can lease from another landlord, so
    this is a question for a human and not a rule.
    """
    projects = session.scalars(select(Project)).all()
    operators = {company_key(p.company) for p in projects if p.company}
    end_users = end_user_keys()

    out: list[tuple[int, str, str]] = []
    for project in projects:
        key = customer_key(project.customer)
        if not key or key in end_users:
            continue
        if key == company_key(project.company):
            continue  # the operator is its own tenant, which is ordinary
        if key in operators:
            out.append((project.id, project.company, project.customer or ""))
    return out


#: How a pair was raised, strongest evidence first. The order is the sort order of
#: the report and is a claim about how much each signal is worth:
#:
#: * an **exact** match is the same company and the same name, outright. Two rows
#:   agreeing on both of the fields a person reads first are not a resemblance;
#: * a **tranche** both rows hold under one derived key, where that key appears in
#:   no locality but theirs, is two readings of one building;
#: * a **party** in common means one company string names the *other's* operator —
#:   "OpenAI/Oracle" against "Oracle" — which is how one campus becomes four rows.
#:   Two spellings of one company is not this signal; see
#:   `dedup.shared_parties_across_companies`;
#: * an **identity** match is structural rather than textual: the two dedup keys
#:   describe the same place at different granularity. It is a strong statement
#:   about *place* and a weak one about *building*, which is why it sorts below the
#:   two signals that name a building and why it cannot carry a merge on its own.
#:   Measured on the live database it pairs NTT's Itasca campus with NTT's Chicago
#:   one, 31.7 km apart: same company, same county, two buildings;
#: * a **county** in common, with the same figure or a distinctive name word, is the
#:   pair every other pass misses: two towns of one county under two companies, as
#:   Project Jupiter was (Oracle in Las Cruces, BorderPlex in Santa Teresa, the same
#:   $165B). A statement about place, like `identity`, so it carries no merge alone
#:   and holds no row out of a total until a judge has said "same";
#: * a **name** token in common is the weakest — it is a word, and words recur.
#:
#: **The order changed, and the reason is what a reader can act on.** `identity`
#: led this list on the strength of being structural, and the report therefore
#: opened with 31 of its 49 pairs — every one of them a class that no automated
#: path can settle, because `dupresolve.merge_blocked` refuses granularity alone.
#: The classes something can be done about now sort first.
EVIDENCE_ORDER: tuple[str, ...] = ("exact", "tranche", "party", "identity", "county", "name")

#: What each class is called where a person reads it. One table, because the CLI and
#: the console must not name the same evidence differently — the console's whole
#: contract is that a judgement is made once and drawn twice
#: (`docs/architecture.md`), and a label is part of the judgement when the classes
#: are unequal enough that one carries a merge and another is a word.
EVIDENCE_LABELS: dict[str, str] = {
    "exact": "same name",
    "tranche": "same tranche",
    "party": "shared operator",
    "identity": "city vs county",
    "county": "same county",
    "name": "name overlap",
}


def strongest_evidence(pairs: list[DuplicatePair], ids: list[int]) -> str:
    """The class a group is best described by: its strongest pair's strongest signal.

    Computed here rather than in the browser or twice, for the reason
    `docs/architecture.md` gives about the port: the moment two implementations of
    one rule exist they are free to disagree and nothing says when they start.
    """
    inside = [p for p in pairs if p.a_id in ids and p.b_id in ids and p.kinds]
    if not inside:
        return ""
    return min(inside, key=lambda p: p.rank).kinds[0]


@dataclass(frozen=True)
class DuplicatePair:
    """Two rows that look like one campus. Plain values, not ORM instances.

    Detached ORM objects raise the moment a caller touches an attribute after the
    session closes, and every caller of this is a report that renders later.
    """

    a_id: int
    a_company: str
    a_name: str
    b_id: int
    b_company: str
    b_name: str
    locality: str
    state: str
    #: Planned MW on the second row — what stops being double-counted if merged.
    b_mw: float
    #: Tranches both rows hold under the same key. Much harder evidence than a name
    #: resemblance: `block_key` is derived, so two rows carrying `stingray` are two
    #: readings of one building rather than two similarly-named campuses. Three rows
    #: in Andrews, TX each ended up holding the same 70 MW AWS tranche.
    shared_blocks: tuple[str, ...] = ()
    #: Parties both rows name, from two sources unioned: the company strings
    #: themselves — "OpenAI/Oracle" against "Oracle" — and each row's
    #: `project_party` rows, which reach the case a string comparison cannot,
    #: where four articles each named one of the four parties on one campus.
    shared_parties: tuple[str, ...] = ()
    #: Name words that survive the generic and locality filters.
    shared_tokens: tuple[str, ...] = ()
    #: Dedup keys the two rows share once each is expanded to every granularity it
    #: could be written at, or the reason a cross-granularity match was declared.
    #: This is the signal the locality bucketing structurally cannot see, because
    #: the two rows are in different buckets by construction.
    shared_keys: tuple[str, ...] = ()
    #: Same company and same name, character for character once normalized. Its own
    #: field rather than something a reader infers from the two labels, because
    #: `dupresolve` trusts it for a merge and a rail has to read a value.
    exact: bool = False
    #: The county both rows sit in, when the county pass raised them; and the
    #: figures both state ("$165B", "2,450 MW") when that was the second signal.
    shared_county: str = ""
    shared_figures: tuple[str, ...] = ()

    @property
    def kinds(self) -> tuple[str, ...]:
        """Which signals raised this pair, strongest first."""
        got = {
            "exact": self.exact,
            "identity": bool(self.shared_keys),
            "tranche": bool(self.shared_blocks),
            "party": bool(self.shared_parties),
            "county": bool(self.shared_county),
            "name": bool(self.shared_tokens),
        }
        return tuple(k for k in EVIDENCE_ORDER if got[k])

    @property
    def holds_rows_out(self) -> bool:
        """Whether this pair sets a row aside in the totals before anyone has judged it.

        Every pair does except one the county pass raised on place and a word or a
        figure alone: of the 55 it raised on the 10-30 copy, 50 rested on nothing
        more, and a false pair is not free — `rollup` would hold a real campus out of
        the buyer table until somebody parked it. The other five also share a party,
        Project Jupiter's two rows among them, and count at once.
        """
        return not ("county" in self.kinds and not set(self.kinds) - {"county", "name"})

    @property
    def rank(self) -> int:
        """Sort key: 0 is the strongest evidence available."""
        kinds = self.kinds
        return EVIDENCE_ORDER.index(kinds[0]) if kinds else len(EVIDENCE_ORDER)

    @property
    def why(self) -> str:
        """One line naming the evidence, for a reader deciding whether to merge."""
        parts: list[str] = []
        if self.exact:
            parts.append("same company and the same name")
        if self.shared_blocks:
            listed = ", ".join(self.shared_blocks[:3])
            parts.append(
                f"both hold tranche {listed}"
                + (f" (+{len(self.shared_blocks) - 3} more)" if len(self.shared_blocks) > 3 else "")
            )
        if self.shared_parties:
            parts.append(f"both name {', '.join(self.shared_parties[:3])}")
        if self.shared_keys:
            parts.append(f"same place at different granularity ({self.shared_keys[0]})")
        if self.shared_county:
            figures = (
                f", both stating {' and '.join(self.shared_figures)}" if self.shared_figures else ""
            )
            parts.append(f"both in {self.shared_county}{figures}")
        if self.shared_tokens:
            parts.append(f"both names carry {', '.join(sorted(self.shared_tokens)[:3])}")
        return "; ".join(parts) or "same locality"

    def as_json(self) -> dict[str, Any]:
        return {
            "a_id": self.a_id,
            "a": f"{self.a_company} — {self.a_name}",
            "b_id": self.b_id,
            "b": f"{self.b_company} — {self.b_name}",
            "locality": f"{self.locality}, {self.state}",
            "b_mw": self.b_mw,
            "evidence": list(self.kinds),
            "shared_keys": list(self.shared_keys),
            "shared_county": self.shared_county,
            "why": self.why,
        }


def identifying_block_keys(projects) -> dict[int, set[str]]:
    """Per project, the tranche keys that could identify a *building*.

    Two filters, and the second is the one that matters.

    **Generic labels are dropped**, as they always were: `phase-1` is held by 26
    rows in 25 different towns, and pairing on it would pair every row in a city
    with every other.

    **A key that turns up in more than one locality is vocabulary, not identity.**
    `generic` is decided from the label's own words, so it cannot catch `existing`,
    `expansion`, `hyperscale` or `planned` — real words that name a kind of tranche
    and no particular one. Measured on the live database, `existing` alone paired
    Element Critical's Houston One with Switch's Houston campus: two unrelated
    operators, one shared word, and a false pair sitting above the two real ones.

    Rarity is measured across localities rather than across rows on purpose. A
    campus stored four times — Abilene was — has four rows holding `building-1`,
    and a count-based rule would throw the flagship case away. All four are in
    Abilene, so the locality test keeps it and still discards a key that shows up
    in Ashburn and Corsicana as well.

    **Rarity has moved out of this function**, to :func:`shared_identity_keys`,
    because "appears in one locality" and "appears in no locality but these two"
    are the same rule asked of one row and of a pair — and only the second can see
    a cross-granularity duplicate, which is two localities by construction. What
    stays here is the judgement that does not depend on a pair: whether the key
    names a building at all. `dedup.is_vocabulary_block_key` is the third filter
    the paragraph above asks for, since `generic` reads a label's own words and
    cannot know that `IAD3` is an airport.
    """
    per_project: dict[int, set[str]] = {}
    for project in projects:
        localities = {
            (project.city or "").strip().lower(),
            (project.county or "").strip().lower(),
        }
        per_project[project.id] = {
            b.block_key
            for b in (getattr(project, "blocks", ()) or ())
            if (not b.generic or b.parent)
            and not is_vocabulary_block_key(b.block_key, localities=localities)
        }
    return per_project


def block_key_localities(projects) -> dict[str, set[tuple[str, str]]]:
    """Which localities each tranche key appears in. The rarity denominator."""
    where: dict[str, set[tuple[str, str]]] = {}
    for project in projects:
        locality = (project.city or project.county or "").strip().lower()
        for block in getattr(project, "blocks", ()) or ():
            where.setdefault(block.block_key, set()).add((locality, project.state))
    return where


def shared_identity_keys(
    a, b, keys: dict[int, set[str]], where: dict[str, set[tuple[str, str]]]
) -> tuple[str, ...]:
    """Tranche keys two rows share that appear in no locality except their own.

    The rule the old one could not express. `identifying_block_keys` kept a key
    only when it appeared in exactly *one* locality, which is right for two rows in
    one town and is precisely backwards for the case that matters most: a campus
    stored once as a city and once as the county containing it holds its tranche
    key in two localities, so the evidence that would settle it was thrown away for
    being evidence. Measured on the live database, eight suspected pairs shared a
    real tranche key that this function reports and the old filter discarded —
    among them Stargate Abilene (#3) against Stargate Shackelford County (#182) on
    `county.shackelford`, and the IREN/Iris Energy Sweetwater rename.

    Asking it of a pair rather than of a row costs nothing and collapses two rules
    into one: when both rows sit in the same locality, "no locality but ours" *is*
    "exactly one locality", so pass one keeps the behaviour it had.

    The pair is also the only place a facility number can be judged. Two rows in
    one market holding `va-4` are one building; two rows in different markets
    holding `iad-3` share an airport. See `dedup.is_facility_number`.
    """
    from tracker.dedup import is_facility_number

    a_locality = ((a.city or a.county or "").strip().lower(), a.state)
    b_locality = ((b.city or b.county or "").strip().lower(), b.state)
    one_market = a_locality == b_locality
    return tuple(
        sorted(
            k
            for k in keys[a.id] & keys[b.id]
            if where.get(k, set()) <= {a_locality, b_locality}
            and (one_market or not is_facility_number(k))
        )
    )


def _shared_name_tokens(a, b) -> tuple[str, ...]:
    """Name words two rows have in common that identify a site rather than a place.

    Both rows' localities are dropped, not just one. Within a locality bucket that
    is the same thing, but a cross-granularity pair has two localities by
    construction — "Gainesville" against "Prince William County" — and keeping
    either row's town would let the town's own name look like identity.

    **The operator's name goes too, but only when both rows have the same one.**
    Every STACK project is called "STACK something", so on a pair that already
    shares an operator the word is tautological — it was the whole of the `name`
    evidence pairing `STACK Portland Expansion` with `STACK Infrastructure Hillsboro
    Campus`, two towns apart. Where the companies differ the word is doing real
    work, and dropping it unconditionally cost three genuine pairs: an operator's
    name is sometimes the *site's* name too. `Crusoe — Stargate Abilene` against
    `Stargate — Stargate Abilene` shares "stargate", which is one row's company and
    the other's campus; `Illinois Quantum and Microelectronics Park` is a project
    whose developer is named after it.
    """
    from tracker.dedup import company_key, distinctive_name_tokens

    places = " ".join(part for part in (a.city, a.county, b.city, b.county) if part)
    one_operator = company_key(a.company) == company_key(b.company)
    firms = a.company if one_operator else None
    return tuple(
        sorted(
            distinctive_name_tokens(a.name, locality=places, company=firms)
            & distinctive_name_tokens(b.name, locality=places, company=firms)
        )
    )


def suspected_duplicates(session: Session, *, include_parked: bool = False) -> list[DuplicatePair]:
    """Pairs of rows in one locality that are probably one campus.

    **Why this warning belongs on the capex table specifically.** A duplicate is
    mildly annoying in a site-keyed listing — two rows where there should be one.
    Grouping by end customer used to turn it into a wrong number: the Abilene
    Stargate campus was stored four times, once per company attached to it, and
    1.2 GW was counted four times against OpenAI. `rollup` now counts one row per
    suspected group and sets the others aside in the `*_skipped` disclosure
    fields, so the wrong number is prevented rather than merely flagged — but the
    rows are still there, and `tracker merge` remains the only real repair.

    Flagged and never merged, per `dedup.looks_like_the_same_site`.

    **Blocks are a second, stronger signal.** Two rows holding the same derived
    `block_key` are two readings of one building, not two campuses whose names
    happen to resemble each other — and since a block's megawatts are summed, an
    unmerged pair now double-counts at the tranche grain as well as the campus one.
    So a shared tranche both raises a pair the name test would have missed and is
    reported as the evidence for the pairs it already found. Which keys count is
    `identifying_block_keys`, and it is stricter than it was.

    **A pair an operator has ruled out is gone from here**, not merely marked. That
    is deliberate and it is the reason parking exists at all: `rollup` reads this
    function, so a false pair does not just clutter a report — it holds a real
    campus out of the buyer table. `include_parked=True` shows them anyway, which
    is what `tracker duplicates --parked` uses to let somebody review their own
    past decisions.
    """
    from tracker.pairs import canonical, parked_keys

    # `_pair_evidence` reads each row's tranches, parties, nesting and citations, so
    # this wants a `working_set` around it: the console and `tracker capex` already
    # hold one, and `tracker duplicates` pays one lazy load per project per
    # collection without it. A `selectinload` here would instead emit four extra
    # queries on the two paths that are already loaded.
    projects = session.scalars(select(Project)).all()
    by_locality = _locality_buckets(projects)

    keys = identifying_block_keys(projects)
    where = block_key_localities(projects)
    parked = set() if include_parked else parked_keys(session)

    def evidence(a: Project, b: Project) -> dict[str, Any]:
        return _pair_evidence(a, b, keys, where)

    pairs: list[DuplicatePair] = []
    for (locality, state), group in by_locality.items():
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                if canonical(a.id, b.id) in parked:
                    continue
                found = evidence(a, b)
                if not any(found.values()):
                    continue
                pairs.append(
                    DuplicatePair(
                        a_id=a.id,
                        a_company=a.company,
                        a_name=a.name,
                        b_id=b.id,
                        b_company=b.company,
                        b_name=b.name,
                        locality=a.city or a.county or locality,
                        state=state,
                        b_mw=float(b.mw_planned or 0.0),
                        **found,
                    )
                )
    # --- The pairs the locality bucket structurally cannot see -----------------
    #
    # Everything above compares rows *within* one `(city or county, state)` bucket.
    # That is exactly what a cross-granularity duplicate is not: Hyperion is stored
    # four times as `richland parish`, `holly ridge`, `richland` and `richmond
    # parish`, so the four rows sit in four buckets and no amount of name or
    # tranche evidence is ever consulted. `tracker duplicates` found none of them.
    #
    # `dedup.all_keys` and `is_cross_granularity_match` already answer this, and
    # `upsert._find_duplicate_candidate` already calls them at ingest time — it
    # wrote "possible duplicate of project #284" into row #10's notes. The read
    # path simply never asked. So this is a second pass, unioned rather than
    # substituted: measured against the live database the structural pass alone
    # finds 259 pairs but LOSES 225 of the 230 the locality pass finds, because it
    # cannot see the same-locality/different-company case that made `capex` need
    # this in the first place.
    from tracker.dedup import all_keys, is_cross_granularity_match

    seen = {canonical(p.a_id, p.b_id) for p in pairs}
    expanded = {p.id: set(all_keys(p.company, p.city, p.county, p.state)) for p in projects}
    by_company: dict[tuple[str, str], list[Project]] = {}
    for project in projects:
        # Bucketed on the company/state prefix of the key rather than on locality,
        # which is the whole point — locality is the axis that disagrees.
        stem = next(iter(expanded[project.id]), "").split("|")[0]
        if stem:
            by_company.setdefault((stem, project.state), []).append(project)

    for group in by_company.values():
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                key = canonical(a.id, b.id)
                if key in seen or key in parked:
                    continue
                overlap = tuple(sorted(expanded[a.id] & expanded[b.id]))
                # Both take *keys*. A row knowing only its city and one knowing
                # only its county never share a key, so the granularity test is
                # the only thing that connects them — it is what pairs #10
                # (`county:richland`) with #929 (`city:richland`).
                cross = any(
                    is_cross_granularity_match(one, other)
                    for one in expanded[a.id]
                    for other in expanded[b.id]
                )
                if not overlap and not cross:
                    continue
                seen.add(key)
                pairs.append(
                    DuplicatePair(
                        a_id=a.id,
                        a_company=a.company,
                        a_name=a.name,
                        b_id=b.id,
                        b_company=b.company,
                        b_name=b.name,
                        locality=a.city or a.county or "",
                        state=a.state,
                        b_mw=float(b.mw_planned or 0.0),
                        shared_keys=overlap or ("city and county granularity differ",),
                        # Everything the locality pass would have asked, asked here
                        # too. Granularity is what *raised* the pair; it is not all
                        # that is known about it, and recording it alone is what
                        # left 31 pairs on the live database with one evidence class
                        # and no route to a decision.
                        **evidence(a, b),
                    )
                )

    # --- The pairs neither key comparison can reach: one tranche, two localities ---
    #
    # Both passes above start from a *key*: pass one compares rows filed under one
    # locality, pass two rows whose dedup keys describe one place at two
    # granularities. A campus stored once as a city and once as a county whose names
    # do not match is in neither — `is_cross_granularity_match` needs the locality
    # names to agree once the "County" word is dropped, and "Abilene" is not
    # "Shackelford". So Stargate, stored as Crusoe's Abilene row and Oracle's
    # Shackelford County row, was invisible to the report while both rows carried
    # the tranche key `county.shackelford`.
    #
    # Starting from the tranche key instead reaches it, and `shared_identity_keys`
    # is what makes that safe: the key must appear in no locality but these two, it
    # must not be industry vocabulary, and across two markets it must not be a
    # facility number — which is `IAD3` held by two operators sixty kilometres
    # apart. Measured on the live database this pass finds nine pairs, seven of
    # them real, including Cipher's Stingray facility filed under both `andrews`
    # and `andrews county` and the IREN/Iris Energy Sweetwater rename.
    by_key: dict[str, list[Project]] = {}
    for project in projects:
        for block_key in keys[project.id]:
            by_key.setdefault(block_key, []).append(project)

    for group in by_key.values():
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                key = canonical(a.id, b.id)
                if key in seen or key in parked or a.state != b.state:
                    continue
                found = evidence(a, b)
                if not found["shared_blocks"]:
                    continue
                seen.add(key)
                pairs.append(
                    DuplicatePair(
                        a_id=a.id,
                        a_company=a.company,
                        a_name=a.name,
                        b_id=b.id,
                        b_company=b.company,
                        b_name=b.name,
                        locality=a.city or a.county or "",
                        state=a.state,
                        b_mw=float(b.mw_planned or 0.0),
                        **found,
                    )
                )

    # --- The pairs no place can reach: one campus, one name, filed twice ------
    #
    # Every pass above starts from a place or from a tranche, and a campus whose
    # two rows disagree about the place and share no tranche is invisible to all of
    # them. Measured on the snapshot this pass was written for: xAI's Colossus as
    # `Memphis` and as `孟菲斯`, TeraWulf's Lake Mariner under its real county and
    # under a town in it, Applied Digital's Polaris Forge 1 under Ellendale and
    # under McLean County, CyrusOne Thad Hill as a town and as its county, and
    # Project Jupiter filed by two of the companies building it. Same name, same
    # state, not one of them ever reported.
    #
    # The name has to carry a word that is neither a place nor industry vocabulary
    # nor the state: "Santa Clara Data Center" is held by two operators in Santa
    # Clara and names nothing, and a false pair is not free — `rollup` holds one row
    # of every group out of the buyer table. Whatever `evidence` then finds is what
    # the pair carries, so a same-company pair is `exact` and the rails and the
    # judges treat it exactly as they treat one found by a place.
    from tracker.dedup import _slug, distinctive_name_tokens
    from tracker.normalize import state_name

    by_name: dict[tuple[str, str], list[Project]] = {}
    for project in projects:
        slug = _slug(project.name or "")
        if slug:
            by_name.setdefault((slug, project.state), []).append(project)
    for (_slug_key, state), group in by_name.items():
        if len(group) < 2:
            continue
        state_words = set(_slug(state_name(state) or "").split())
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                key = canonical(a.id, b.id)
                if key in seen or key in parked:
                    continue
                places = " ".join(part for part in (a.city, a.county, b.city, b.county) if part)
                if not distinctive_name_tokens(a.name, locality=places) - state_words:
                    continue
                found = evidence(a, b)
                if not any(found.values()):
                    continue
                seen.add(key)
                pairs.append(
                    DuplicatePair(
                        a_id=a.id,
                        a_company=a.company,
                        a_name=a.name,
                        b_id=b.id,
                        b_company=b.company,
                        b_name=b.name,
                        locality=a.city or a.county or "",
                        state=state,
                        b_mw=float(b.mw_planned or 0.0),
                        **found,
                    )
                )

    # --- The pairs one county holds under two towns and two companies ----------
    #
    # Project Jupiter is Oracle's row under Las Cruces and BorderPlex's under Santa
    # Teresa: the same 2,450 MW and $165B, both in Doña Ana County. No pass above
    # reaches it — no shared town, company stem, tranche or name — so capex counted
    # it twice. Berry Hill likewise, one row's county reading "Danville and
    # Pittsylvania", which is why a county text naming several counts as each.
    #
    # A county is a large place, so it takes a second signal: the same investment
    # ($100M or more), the same planned capacity (50 MW or more), or a distinctive
    # name word. And it holds no row out of a total until it is judged
    # (`DuplicatePair.holds_rows_out`).
    by_county: dict[tuple[str, str], list[Project]] = {}
    for project in projects:
        for county in _counties(project.county):
            by_county.setdefault((project.state, county), []).append(project)
    for (state, county), group in by_county.items():
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                key = canonical(a.id, b.id)
                if key in seen or key in parked:
                    continue
                figures = _shared_figures(a, b)
                found = evidence(a, b)
                if not figures and not found["shared_tokens"]:
                    continue
                seen.add(key)
                label = next(
                    (p.county for p in (a, b) if p.county and _counties(p.county) == {county}),
                    county,
                )
                pairs.append(
                    DuplicatePair(
                        a_id=a.id,
                        a_company=a.company,
                        a_name=a.name,
                        b_id=b.id,
                        b_company=b.company,
                        b_name=b.name,
                        locality=a.city or a.county or "",
                        state=state,
                        b_mw=float(b.mw_planned or 0.0),
                        shared_county=label,
                        shared_figures=figures,
                        **found,
                    )
                )

    # Strongest evidence first, so the pair most worth merging is the one on
    # screen. `looks_like_the_same_site` decided the same things in the same order
    # and threw the reason away; nothing is detected differently here.
    return sorted(pairs, key=lambda p: (p.rank, p.a_id, p.b_id))


def _counties(text: str | None) -> set[str]:
    """Each county a row's county text names, folded: "Danville and Pittsylvania"
    is two, "Doña Ana County" is `dona ana`."""
    from tracker.dedup import _slug

    out: set[str] = set()
    for part in re.split(r"\s+and\s+|/|,|&|;", text or ""):
        words = [w for w in _slug(part).split() if w not in _PLACE_KIND_WORDS and w != "city"]
        if words:
            out.add(" ".join(words))
    return out


def _shared_figures(a: Project, b: Project) -> tuple[str, ...]:
    """The figures two rows both state, at a size that is unlikely to be chance."""
    out: list[str] = []
    if (
        a.investment_usd
        and a.investment_usd == b.investment_usd
        and a.investment_usd >= 100_000_000
    ):
        usd = a.investment_usd
        out.append(f"${usd / 1e9:,.1f}B" if usd >= 1e9 else f"${usd / 1e6:,.0f}M")
    if (
        a.mw_planned
        and b.mw_planned
        and a.mw_planned >= 50
        and abs(a.mw_planned - b.mw_planned) < 0.5
    ):
        out.append(f"{a.mw_planned:,.0f} MW")
    return tuple(out)


def _pair_evidence(a: Project, b: Project, keys, where) -> dict[str, Any]:
    """Every signal that holds for one pair.

    One function for every pass, and for `twin_pairs`. The second pass used to
    record `shared_keys` and nothing else, so a cross-granularity duplicate carried
    exactly one evidence class however much evidence existed — measured on the live
    database, 12 of those pairs shared a distinctive name token, 8 shared a real
    tranche key, and 6 were byte-identical in name and company. None of it reached
    the report, and `dupresolve.merge_blocked` refused all of them for having only
    granularity to go on.
    """
    from tracker import parties as parties_mod
    from tracker.dedup import exact_identity, shared_parties_across_companies

    return {
        "exact": exact_identity(a.name, a.company, b.name, b.company),
        "shared_blocks": shared_identity_keys(a, b, keys, where),
        # Two sources for one signal, unioned. The string form reads the two
        # `company` values, which is the only place a party lives on a row nothing
        # has re-crawled since migration 0023; the party rows reach the shape it
        # structurally cannot — four articles each naming one party, which
        # `docs/duplicate-shapes.md` measures as 48 of 90 folds. Both keep the
        # same-company guard; see `parties.shared_across_companies`.
        "shared_parties": tuple(
            sorted(
                shared_parties_across_companies(a.company, b.company)
                | parties_mod.shared_across_companies(a, b)
            )
        ),
        "shared_tokens": _shared_name_tokens(a, b),
    }


def _place_words(project: Project) -> set[str]:
    """Both of a row's localities, folded as pass one folds one."""
    from tracker.dedup import _slug

    out: set[str] = set()
    for place in (project.city, project.county):
        words = _slug(place or "").split()
        while words and words[-1] in _PLACE_KIND_WORDS:
            words.pop()
        if words:
            out.add(" ".join(words))
    return out


def twin_pairs(session: Session, project_ids: list[int]) -> list[DuplicatePair]:
    """For each of these rows, the existing row most likely to be the same campus.

    **One question per new row, wherever its twin is filed.** `suspected_duplicates`
    compares rows within one city-or-county bucket, or within one company, so a
    campus filed once under its town and once under its county by two names for one
    operator meets neither test. On 2026-10-05 the night's new row "SoftBank / SB
    Energy — PORTS Technology Campus" in Piketon sat beside "SB Energy — PORTS-Pike
    Technology Campus" in Pike County, the same 10 GW site, and was never paired.

    So for each row this looks wider: any other row in the state that shares a
    locality at either granularity — the town of one, the county of the other — or
    sits within the merge rail's 25 km. A candidate still needs real evidence from
    the same test every pass uses (`_pair_evidence`); a place alone pairs nothing.
    The strongest candidate is returned, by the detector's own ranking, then by how
    much evidence it carries, then by distance. A row with none is simply checked.

    Pairs already ruled out are skipped, as everywhere else.

    **Distances are read as what they are.** Most stored coordinates are a town's
    Census centre, so the rail allows for that (`dupresolve.distance_limit`): Crusoe's
    campus filed under Amarillo and under Claude is 44 km of centroid from itself.
    And **one operator in one state is a candidate on its own**: two rows of one
    company within that reach are asked about even when nothing else connects them,
    since the operator is exactly what a twin shares — on 2026-10-19 Menlo Digital's
    campus sat filed under Phoenix and under Ahwatukee, a Phoenix neighbourhood, with
    no word in common to raise it.
    """
    from tracker.dedup import same_operator
    from tracker.dupresolve import FAR_APART_KM, centroid_ids, distance_limit, km_apart
    from tracker.pairs import canonical, parked_keys

    projects = session.scalars(select(Project)).all()
    by_id = {p.id: p for p in projects}
    keys = identifying_block_keys(projects)
    where = block_key_localities(projects)
    parked = parked_keys(session)
    raised = {canonical(p.a_id, p.b_id): p for p in suspected_duplicates(session)}
    centroids = centroid_ids(session)

    out: list[DuplicatePair] = []
    asked: set[tuple[int, int]] = set()
    for pid in sorted(set(project_ids)):
        row = by_id.get(pid)
        if row is None:
            continue
        places = _place_words(row)
        best: tuple[tuple[Any, ...], DuplicatePair] | None = None
        for other in projects:
            if other.id == pid or other.state != row.state:
                continue
            pair_key = canonical(pid, other.id)
            if pair_key in parked:
                continue
            distance = km_apart(row, other)
            if distance is not None and distance > distance_limit(row, other, centroids):
                continue
            pair = raised.get(pair_key)
            if pair is None:
                shared_place = places & _place_words(other)
                operator = same_operator(row.company, other.company)
                if not shared_place and distance is None and not operator:
                    continue
                found = _pair_evidence(row, other, keys, where)
                if not shared_place and distance is None and not found["shared_tokens"]:
                    # Unplaced, so only a name can connect them: one operator naming
                    # one project in one state. Galaxy's Helios under "Afton" and under
                    # Dickens County, TeraWulf's Chesapeake under "Newburg" and under
                    # Charles County — towns the Census file does not list, so nothing
                    # ever placed them near each other.
                    continue
                if not any(found.values()) and not operator:
                    continue
                a, b = (row, other) if row.id < other.id else (other, row)
                granularity: tuple[str, ...] = (
                    ("city and county granularity differ",)
                    if shared_place and (a.city is None) != (b.city is None)
                    else ()
                )
                if operator and not granularity and not any(found.values()):
                    # Nothing but the operator and the place: say so, in the field a
                    # reading judge is allowed to act on (`identity`), with the
                    # measure that raised it.
                    reach = "in one place" if distance is None else f"{distance:.0f} km apart"
                    granularity = (f"one operator, {reach}",)
                pair = DuplicatePair(
                    a_id=a.id,
                    a_company=a.company,
                    a_name=a.name,
                    b_id=b.id,
                    b_company=b.company,
                    b_name=b.name,
                    locality=a.city or a.county or "",
                    state=a.state,
                    b_mw=float(b.mw_planned or 0.0),
                    shared_keys=granularity,
                    **found,
                )
            weight = (
                pair.rank,
                -len(pair.kinds),
                distance if distance is not None else FAR_APART_KM,
                other.id,
            )
            if best is None or weight < best[0]:
                best = (weight, pair)
        # Once per pair: two rows both created in the window are each the other's
        # likeliest twin, and on 2026-10-19 such pairs were asked twice a night.
        if best is not None and canonical(best[1].a_id, best[1].b_id) not in asked:
            asked.add(canonical(best[1].a_id, best[1].b_id))
            out.append(best[1])
    return out


#: Trailing words that say what kind of place a locality is, not which one.
#: `county` alone was already folded by `dedup.county_key`; the plurals and the
#: township forms were not, so "Loudoun and Prince William" and "... counties" were
#: two buckets holding one Yondr campus twice.
_PLACE_KIND_WORDS: frozenset[str] = frozenset(
    {"county", "counties", "parish", "parishes", "borough", "township", "twp"}
)


def _locality_word(project: Project) -> str:
    """A row's locality as pass one compares it: accents, case and kind words folded.

    It used to be the raw `city or county` string lowercased, so "Doña Ana" and
    "Doña Ana County" were two places and two rows of Project Jupiter never met.
    """
    from tracker.dedup import _slug

    words = _slug(project.city or project.county or "").split()
    while words and words[-1] in _PLACE_KIND_WORDS:
        words.pop()
    return " ".join(words)


def _one_edit_apart(a: str, b: str) -> bool:
    """Whether two words differ by one letter changed, added, dropped or swapped."""
    if a == b or abs(len(a) - len(b)) > 1:
        return a == b
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
        if len(diff) == 1:
            return True
        return (
            len(diff) == 2
            and diff[1] == diff[0] + 1
            and a[diff[0]] == b[diff[1]]
            and (a[diff[1]] == b[diff[0]])
        )
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1 :] == short for i in range(len(long_)))


def _locality_buckets(projects: list[Project]) -> dict[tuple[str, str], list[Project]]:
    """Pass one's buckets: rows by folded locality and state, typos joined.

    **A misspelt town is still the town.** Stargate Michigan was stored six times,
    and two of the rows spelt Saline as "Salien" — one swapped pair of letters, so
    they sat in their own bucket and were never compared with the four that did not.
    Within one state, two folded localities of five or more letters that are one
    edit apart are treated as one place. That only decides which rows get
    *compared*: a pair still needs a signal from `evidence` before it is reported,
    so two genuinely different towns a letter apart cost a comparison, not a pair.
    """
    by_word: dict[tuple[str, str], list[Project]] = {}
    for project in projects:
        word = _locality_word(project)
        if word:
            by_word.setdefault((word, project.state), []).append(project)

    parent: dict[tuple[str, str], tuple[str, str]] = {key: key for key in by_word}

    def root(key: tuple[str, str]) -> tuple[str, str]:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    by_state: dict[str, list[str]] = {}
    for word, state in by_word:
        by_state.setdefault(state, []).append(word)
    for state, words in by_state.items():
        words.sort()
        for i, a in enumerate(words):
            for b in words[i + 1 :]:
                if min(len(a), len(b)) >= 5 and _one_edit_apart(a, b):
                    parent[root((b, state))] = root((a, state))

    out: dict[tuple[str, str], list[Project]] = {}
    for key, rows in by_word.items():
        out.setdefault(root(key), []).extend(rows)
    return out


def duplicate_groups(pairs: list[DuplicatePair]) -> list[list[int]]:
    """Collapse overlapping pairs into one group per campus, largest first.

    Four rows for one site produce six pairs, and an operator wants one decision
    rather than six. Pairs sharing an id are transitively the same building, so
    they are unioned — which is also what makes the group safe to hand to
    `tracker merge`, an operation that takes one survivor and any number of rows
    to fold into it.
    """
    groups: list[set[int]] = []
    for pair in pairs:
        touching = [g for g in groups if pair.a_id in g or pair.b_id in g]
        merged = {pair.a_id, pair.b_id}
        for group in touching:
            merged |= group
            groups.remove(group)
        groups.append(merged)
    return sorted((sorted(g) for g in groups), key=lambda g: (-len(g), g))


def double_counted_mw(pairs: list[DuplicatePair]) -> float:
    """Planned MW stored redundantly — the payoff of merging each pair.

    This measures duplicate *storage*, not what the capex table over-counts:
    `rollup` skips the non-representative rows itself, and the table's own
    exclusions are the `*_skipped` fields on `Position`. The two numbers differ
    by design — this one counts the second row of every pair whatever its phase;
    the skip tally counts live rows a representative displaced.

    Counts the second row of each pair once, however many pairs it appears in —
    four rows for one campus make six pairs but only three redundant rows.
    """
    seen: set[int] = set()
    total = 0.0
    for pair in pairs:
        if pair.b_id in seen:
            continue
        seen.add(pair.b_id)
        total += pair.b_mw
    return total


def coverage(session: Session) -> dict[str, float]:
    """How much of the database this view can actually speak for.

    The honest companion to the table: a rollup that silently covers a third of
    the projects looks authoritative and is not.

    **Attribution is measured the way the table attributes.** It used to read the
    `customer` and `company` columns directly, which counts a campus the table
    credits to nobody: one whose sources name several buyers, and one whose only
    named buyer is a tenant of part of the site (`attribute` returns `UNATTRIBUTED`
    for both). The footer therefore reported a higher attributed share than the
    table printed above it — the worst arrangement, because the number a reader
    checks against is the one that disagrees.

    The denominator stays the whole database, which is what "how much can this view
    speak for" means; the numerator is what the table actually credits.

    Both callers hold the rows in a `working_set`, which loads the parties,
    tranches, nesting and citations `attribute` reads — so this is one query and no
    lazy loads, and adding a `selectinload` here would only emit four more.
    """
    projects = session.scalars(select(Project)).all()
    total = len(projects) or 1
    named = self_built = 0
    for project in projects:
        _name, key, is_self_built = attribute(project)
        if not key:
            continue
        if is_self_built:
            self_built += 1
        else:
            named += 1
    with_mw = sum(1 for p in projects if p.mw_planned)
    with_date = sum(1 for p in projects if p.expected_online and p.mw_planned)
    return {
        "projects": float(total),
        "named_tenant_pct": named / total * 100,
        "self_built_pct": self_built / total * 100,
        "attributed_pct": (named + self_built) / total * 100,
        "with_capacity_pct": with_mw / total * 100,
        "in_timeline_pct": with_date / total * 100,
    }


def as_of() -> _dt.date:
    from tracker.models import utcnow

    return utcnow().date()


#: The bucket for a capacity figure whose basis nothing records.
#:
#: One bucket rather than two, and the reason is a rule in `crawl._claim_axes`: a
#: default `basis` is counted and never stored, because `unspecified` is the
#: answer for most capacity figures and writing it would attach an envelope to
#: nearly all of them, making the measured coverage of every *other* axis look
#: near-total. So a NULL here means either "the sentence was read and did not say"
#: or "nothing has read it yet", and the stored column cannot tell them apart.
#:
#: The number that separates them is `backfill.derive_basis`'s report, which
#: counts `unspecified` without storing it — which is why the disclosure points a
#: reader at that command rather than at a second bucket here.
BASIS_UNRECORDED = "unrecorded"


def basis_census(session: Session) -> dict[str, int]:
    """How many stored capacity figures sit at each `basis`. Read-only, free.

    The number this axis was added to put on the table. Three quantities arrive in
    `mw_planned` — the computing load, the whole facility's draw, and a
    generator's nameplate — and they differ by 30% and more, so a column that
    cannot say which it holds is a column whose sums are not comparable across
    rows.

    `unrecorded` will dominate, and that is the finding rather than a defect in
    the measurement: most articles write "a 200 MW campus" and never say which of
    the three they mean. `tracker backfill basis` reports the breakdown that
    separates "did not say" from "not yet read", for free.

    Reported in the `capex` footer and deliberately **not** a `tracker clean` tier
    condition: adding one would move every row's tier in a single commit and bury
    the signal it exists to raise.
    """
    counts: dict[str, int] = {}
    for project in session.scalars(select(Project)).all():
        for name in ("mw_planned", "mw_built"):
            if getattr(project, name, None) is None:
                continue
            got = getattr(project, f"{name}_basis", None) or BASIS_UNRECORDED
            counts[got] = counts.get(got, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


#: How many distinct projects must carry one operator's identical figure before it
#: reads as a programme total rather than a site cost.
#:
#: Two, and the reason it is not three: the shape being caught is a pledge quoted
#: in an article about each campus it covers, and a programme with exactly two
#: named sites is the ordinary small case, not an edge one.
PROGRAMME_FIGURE_MIN_SITES: int = 2

#: Dollars below which a repeated figure is a coincidence rather than a pledge.
#:
#: Two $50M fit-outs by one operator in one year is unremarkable and would be
#: reported as a false positive on a report nobody can act on. A repeated figure
#: at this scale is not a coincidence: there are only so many round numbers above
#: a billion, and an operator quoting the same one about two different campuses is
#: describing a programme in both.
PROGRAMME_FIGURE_MIN_USD: int = 1_000_000_000


@dataclass(frozen=True)
class ProgrammeFigure:
    """One dollar figure standing as the cost of several of one operator's sites."""

    operator: str
    investment_usd: int
    project_ids: tuple[int, ...]

    @property
    def sites(self) -> int:
        return len(self.project_ids)


def programme_figures(session: Session) -> list[ProgrammeFigure]:
    """Identical money on several of one operator's campuses. No LLM, no network.

    **Why this exists at all, given `scope` already has a `programme` value.**
    Because that value never fired. `docs/plan-claim-envelope.md` records the
    measurement and it is unambiguous: across the whole corpus `investment_usd`
    came back "44 `this_site`, 4 `unnamed`, 1 `block:VA13` — and zero `region`,
    zero `programme`." The two labels that would have solved the case were never
    produced once, on the very example the axis was designed for. The conclusion
    on record is that the distinction "needs a different mechanism than asking the
    model for a label", and this is that mechanism.

    The mechanism is arithmetic over what is already stored, which is the other
    thing that has been shown to work here — `quotes` works because a string is
    either in the article or it is not, and `block:VA13` was the one `scope` value
    that held because it resolved against a real tranche. So: **the same rounded
    figure, for the same operator, standing as the winning `investment_usd` on two
    or more distinct projects.** "OpenAI's $500 billion Stargate" gets quoted in a
    piece about each campus it covers, and each of those pieces is about one site.
    A site's own cost cannot be identical to another site's by construction.

    Reported, never applied. It names rows for a person to look at, on the same
    terms as `suspected_duplicates`: the repair is correcting the figure or
    superseding the claim, and neither is arithmetic's to decide.

    **Pre-registered kill criterion, recorded here before the first run rather
    than after it.** If this returns nothing on the production database it is
    decoration and must not become load-bearing — it should stay a disclosure, or
    be deleted, and no reader should be told it is protecting them from anything.
    That is exactly the discipline that caught `scope` before it was built on, and
    the reason that failure cost a measurement instead of a published number.
    """
    from tracker.company import display_names

    projects = session.scalars(select(Project)).all()
    by_figure: dict[tuple[str, int], set[int]] = {}
    names = display_names(session)
    for project in projects:
        # The operator, not the buyer: a programme is announced by whoever is
        # spending, and `attribute` would fold several operators' campuses onto
        # one tenant and manufacture a match.
        key = company_key(project.company)
        if not key:
            continue
        money = int(project.investment_usd or 0)
        if money < PROGRAMME_FIGURE_MIN_USD:
            continue
        by_figure.setdefault((key, money), set()).add(project.id)

    out = [
        ProgrammeFigure(
            operator=names.of_key(key, key) or key,
            investment_usd=money,
            project_ids=tuple(sorted(ids)),
        )
        for (key, money), ids in by_figure.items()
        if len(ids) >= PROGRAMME_FIGURE_MIN_SITES
    ]
    return sorted(out, key=lambda f: (-f.investment_usd * f.sites, f.operator))


__all__ = [
    "BASIS_UNRECORDED",
    "MAX_YEAR_COLUMNS",
    "OUT_OF_SCOPE_SCOPES",
    "PROGRAMME_FIGURE_MIN_SITES",
    "PROGRAMME_FIGURE_MIN_USD",
    "UNATTRIBUTED",
    "Position",
    "ProgrammeFigure",
    "Tally",
    "as_of",
    "attribute",
    "basis_census",
    "blocking_risk",
    "blocking_risks",
    "campus_split",
    "counting",
    "coverage",
    "credits",
    "date_precision",
    "double_counted_mw",
    "duplicate_groups",
    "end_user_keys",
    "horizon",
    "out_of_scope_investment_ids",
    "programme_figures",
    "quarter_columns",
    "quarters",
    "rollup",
    "shared_buyers",
    "shared_campuses",
    "suspect_attributions",
    "suspected_duplicates",
    "tally",
    "unconfirmed_investment_ids",
    "unquoted_investment_ids",
    "working_set",
    "year_columns",
    "year_columns_dropped",
]
