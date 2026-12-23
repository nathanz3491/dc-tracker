"""Search, filter, sort and page the projects table, on the server.

The console used to download every project and do all four in the browser. That
works until it doesn't: the whole payload has to land before the first row can be
drawn, and it grows with the database. This module is the other half of the fix —
the table asks a question and gets back thirty rows and a count.

**Two steps, and the order is the point.** The filtered, sorted *id list* is
resolved first; only the ids on the requested page are then hydrated into rows.
That is what makes the count honest — `total` is the length of the id list, not
of what was sent — and it is what keeps a filter this module cannot express in
SQL from silently paging wrong. Filtering after `LIMIT` would page a filtered
view of an unfiltered slice, which looks like data loss.

**The browser's answers must not change.** Every predicate here mirrors one the
front end applied to the same rows last week, and a reader who gets different
rows for the same query has caught us lying. This module now owns the search
rule outright — `matchesProject` in `static/app.js` was its only other definition
and is deleted, because two of them would drift — so the behaviours it inherited
are pinned by name in `tests/test_webui.py`: every word must appear somewhere in
the row, `#42` is the id and nothing else, and a bare `42` stays a substring
match because it is also a capacity, a year, and part of a name.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Select, cast, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.types import String

from tracker.models import Project, Risk
from tracker.vocab import TRACKED_FIELDS

log = logging.getLogger(__name__)

#: Rows per request. Thirty fills a laptop's first screen with a little to
#: spare, which is what a scroll-to-load wants: enough that the sentinel is
#: below the fold, few enough that the first page is cheap.
PAGE = 30

#: A caller may not ask for an unbounded page. The cap is not about the server —
#: it is that `limit=100000` is how a client accidentally reinstates the whole
#: download this module exists to remove.
MAX_PAGE = 200

#: Sort keys that are not a column. `days_late` is how long a suspected delay has
#: been late (`delays.assess`), which is decided from a row's tranches and
#: milestones as well as its date, so it is computed for the fleet and ordered in
#: Python. The rest of `SORTABLE` is a real column and sorts as `ORDER BY`.
COMPUTED_SORTS: frozenset[str] = frozenset({"days_late"})

#: Columns the table may sort by: its twelve tracked fields, the audit columns
#: behind the "all fields" switch, the id, and the computed keys above.
#:
#: A whitelist rather than a `getattr`, because `?sort=` arrives from a URL. An
#: unknown key is a 400 and not a silent fallback to a default ordering: a table
#: that says "sorted by investment" while showing something else is worse than an
#: error.
SORTABLE: frozenset[str] = frozenset(
    {
        "id",
        *TRACKED_FIELDS,
        "h200_equivalent",
        "county",
        "lat",
        "lon",
        "confidence",
        "last_verified_at",
        "updated_at",
        "created_at",
        *COMPUTED_SORTS,
    }
)

#: Searched by the free-text box, in the order `matchesProject` joins them. The
#: id is included as text, so `42` finds project 42 as well as any row with 42 in
#: it — the front end's behaviour, deliberately kept.
SEARCH_FIELDS: tuple[str, ...] = (
    "name",
    "company",
    "customer",
    "city",
    "county",
    "state",
    "blocker",
)

#: Tiers that fail "Quoted only". A value with no provenance row at all reads as
#: `reported`, matching the front end's `provOf(p, key)?.tier || "reported"`, and
#: an *empty* field is not a failure — most dashes in the table are correct
#: answers, not unquoted ones.
UNQUOTED_TIERS: frozenset[str] = frozenset({"unconfirmed", "inferred", "defaulted"})


@dataclass(frozen=True)
class Filters:
    """One table query. Every field mirrors a control in the filter card."""

    q: str = ""
    state: str = ""
    phase: str = ""
    conf: int | None = None
    risk: str = ""
    severity: str = ""
    quoted: bool = False
    #: Only campuses that are a suspected delay (`delays.assess`).
    delayed: bool = False
    sort: str = "confidence"
    direction: str = "desc"

    @property
    def needs_provenance(self) -> bool:
        return self.quoted

    @property
    def needs_delays(self) -> bool:
        return self.delayed or self.sort == "days_late"


class BadQuery(ValueError):
    """A query string the table could not have produced. Answered with a 400."""


def parse(query: dict[str, list[str]]) -> tuple[Filters, int, int]:
    """Read `?q=&state=…&offset=&limit=` into a query, or refuse it.

    Refuses rather than repairs. A clamped `limit` is a kindness — the caller
    still gets rows — but a misspelled `sort` or a negative `offset` means the
    caller and this module disagree about what was asked, and the honest answer
    to that is an error.
    """

    def one(name: str, default: str = "") -> str:
        return (query.get(name) or [default])[0].strip()

    def number(name: str, default: int) -> int:
        raw = one(name)
        if not raw:
            return default
        try:
            return int(raw)
        except ValueError:
            raise BadQuery(f"{name} must be a whole number, not {raw!r}") from None

    sort = one("sort", "confidence") or "confidence"
    if sort not in SORTABLE:
        raise BadQuery(f"cannot sort by {sort!r}")
    direction = (one("dir", "desc") or "desc").lower()
    if direction not in {"asc", "desc"}:
        raise BadQuery(f"dir must be asc or desc, not {direction!r}")

    conf_raw = one("conf")
    conf = None
    if conf_raw:
        try:
            conf = int(conf_raw)
        except ValueError:
            raise BadQuery(f"conf must be a whole number, not {conf_raw!r}") from None

    offset = number("offset", 0)
    if offset < 0:
        raise BadQuery("offset cannot be negative")
    limit = number("limit", PAGE)
    if limit < 1:
        raise BadQuery("limit must be at least 1")
    limit = min(limit, MAX_PAGE)

    filters = Filters(
        q=one("q"),
        state=one("state"),
        phase=one("phase"),
        conf=conf,
        risk=one("risk"),
        severity=one("severity"),
        quoted=one("quoted").lower() in {"1", "true", "yes"},
        delayed=one("delayed").lower() in {"1", "true", "yes"},
        sort=sort,
        direction=direction,
    )
    return filters, offset, limit


def _like(word: str) -> str:
    """A LIKE pattern matching `word` anywhere, with its wildcards defanged.

    A reader searching for `50%` means the two characters, not "anything". Left
    unescaped, `%` and `_` in a query turn a search into a much wider one and the
    table quietly returns rows that do not contain what was typed.
    """
    escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _search(
    stmt: Select[Any], q: str, shown: tuple[dict[str, str], dict[str, str]] | None = None
) -> Select[Any]:
    """`matchesProject`, in SQL.

    Two behaviours worth naming because they are not accidents: `#42` is an exact
    id and nothing else, so a reader who knows the id can reach it past a name
    that happens to contain the digits; and every word must appear *somewhere* in
    the row, so "meta ohio" narrows rather than widens.

    "In the row" includes the company's name as the table prints it (`shown`:
    every stored operator and tenant spelling, mapped to that name). A row stored
    as "AWS" reads "Amazon" on the screen, and a search for what is on the screen
    has to find it.
    """
    if q.startswith("#"):
        wanted = q[1:].strip()
        if not wanted.isdigit():
            # `#` with no number matches nothing, exactly as the browser's
            # `String(p.id) === q.slice(1)` did. Not "everything".
            return stmt.where(Project.id.is_(None))
        return stmt.where(Project.id == int(wanted))

    companies, customers = shown or ({}, {})
    haystack = [cast(Project.id, String), *(getattr(Project, f) for f in SEARCH_FIELDS)]
    for word in q.lower().split():
        pattern = _like(word)
        anywhere = [func.lower(column).like(pattern, escape="\\") for column in haystack]
        named = [raw for raw, name in companies.items() if word in name.lower()]
        if named:
            anywhere.append(Project.company.in_(named))
        tenants = [raw for raw, name in customers.items() if word in name.lower()]
        if tenants:
            anywhere.append(Project.customer.in_(tenants))
        stmt = stmt.where(or_(*anywhere))
    return stmt


def _shown_names(session: Session) -> tuple[dict[str, str], dict[str, str]]:
    """Every stored operator and tenant spelling, and the name the table prints for it."""
    from tracker.company import display_names

    names = display_names(session)
    companies = {
        raw: names.company(raw) or raw
        for raw in session.scalars(select(Project.company).distinct())
        if raw
    }
    customers = {
        raw: names.customer(raw) or raw
        for raw in session.scalars(select(Project.customer).distinct())
        if raw
    }
    return companies, customers


def _where(
    stmt: Select[Any], filters: Filters, shown: tuple[dict[str, str], dict[str, str]] | None = None
) -> Select[Any]:
    if filters.q:
        stmt = _search(stmt, filters.q, shown)
    if filters.state:
        stmt = stmt.where(Project.state == filters.state)
    if filters.phase:
        stmt = stmt.where(Project.phase == filters.phase)
    if filters.conf is not None:
        stmt = stmt.where(Project.confidence >= filters.conf)
    # Both obstacle filters ask about an *open* risk, which is what the table's
    # two selects say on the tin. A resolved permitting fight is history, not a
    # reason to list the project under permitting risk today.
    if filters.risk:
        stmt = stmt.where(
            select(Risk.id)
            .where(
                Risk.project_id == Project.id,
                Risk.status == "open",
                Risk.category == filters.risk,
            )
            .exists()
        )
    if filters.severity:
        stmt = stmt.where(
            select(Risk.id)
            .where(
                Risk.project_id == Project.id,
                Risk.status == "open",
                Risk.severity == filters.severity,
            )
            .exists()
        )
    return stmt


def _order(stmt: Select[Any], filters: Filters) -> Select[Any]:
    """Sort, with empties last in both directions and the id as a tiebreak.

    Nulls last regardless of direction is the front end's rule and the right one:
    a column sorted ascending should open with the smallest figure somebody
    cited, not with sixty dashes. `NULLS LAST` is avoided in favour of a boolean
    key, which every SQLite this runs on understands.

    The id tiebreak is not cosmetic — it is what makes paging safe. Two rows with
    equal confidence in an unspecified order can both appear on page one and page
    two, or neither.

    A computed key is left in id order here and sorted by `_by_days_late`.
    """
    if filters.sort in COMPUTED_SORTS:
        return stmt.order_by(Project.id.asc())
    column = getattr(Project, filters.sort)
    primary = column.desc() if filters.direction == "desc" else column.asc()
    return stmt.order_by(column.is_(None), primary, Project.id.asc())


def _by_days_late(found: list[int], late: dict[int, Any], direction: str) -> list[int]:
    """Most overdue first (or least), the campuses that are not late after them.

    The same rule as a column: a row with nothing to sort on goes last in both
    directions, and the id breaks ties so a page boundary cannot split a tie twice.
    """
    sign = -1 if direction == "desc" else 1

    def key(pid: int) -> tuple[int, int, int]:
        found_delay = late.get(pid)
        if found_delay is None:
            return (1, 0, pid)
        return (0, sign * found_delay.days_late, pid)

    return sorted(found, key=key)


def ids(session: Session, filters: Filters) -> list[int]:
    """Every project matching `filters`, in the requested order."""
    shown = _shown_names(session) if filters.q and not filters.q.startswith("#") else None
    stmt = _order(_where(select(Project.id), filters, shown), filters)
    found = list(session.scalars(stmt))
    if filters.needs_provenance:
        allowed = _quoted_ids(session)
        found = [pid for pid in found if pid in allowed]
    if filters.needs_delays:
        # The one definition every surface reads, for the fleet in three queries.
        # Not memoised like the quoted set: it is milliseconds, and it changes at
        # midnight as well as on a commit, which a data fingerprint cannot see.
        from tracker import delays

        late = delays.suspected(session)
        if filters.delayed:
            found = [pid for pid in found if pid in late]
        if filters.sort == "days_late":
            found = _by_days_late(found, late, filters.direction)
    return found


def page(
    session: Session,
    filters: Filters,
    *,
    offset: int = 0,
    limit: int = PAGE,
    built: dict[int, dict[str, Any]] | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    """`(total, rows)` — the count for the whole filter, and one page of it.

    `built` is rows already made, by project id, valid for the database as it is
    now; rows it lacks are made and added to it. A row is the same for every
    reader and costs ~17ms to build on production data, nearly all of a page's
    time, so the console keeps one such map per database version
    (`Handler._projects`) and a page anyone has scrolled past comes back at once.
    """
    matching = ids(session, filters)
    wanted = matching[offset : offset + limit]
    if not wanted:
        return len(matching), []

    cache = rows(session, wanted, built if built is not None else {})
    # In the order the page asked for, not the order the database returned them
    # in: `fetch_projects` orders by content for the export's sake, and a page
    # sorted by investment must arrive sorted by investment.
    return len(matching), [cache[pid] for pid in wanted if pid in cache]


def rows(
    session: Session, wanted: list[int], built: dict[int, dict[str, Any]]
) -> dict[int, dict[str, Any]]:
    """`built`, with the rows of `wanted` it lacked made and added."""
    from tracker.company import display_names
    from tracker.export import fetch_projects
    from tracker.webui.dataset import table_row

    missing = [pid for pid in wanted if pid not in built]
    if missing:
        # Counted once for the page rather than once per row.
        names = display_names(session)
        for project in fetch_projects(session, only=missing):
            built[project.id] = table_row(project, names=names)
    return built


# --- "Quoted only" ----------------------------------------------------------
#
# The one filter that cannot be a WHERE clause. Provenance is not stored: a
# field's tier is derived from the project's sources every time it is asked for
# (`gaps.provenance`), so there is no column to compare and no index to use.
#
# So it is a set of ids, computed by hydrating every project and asking `gaps` —
# around 0.9s for 437 projects, which is far too slow to pay per keystroke and
# perfectly affordable once. It is computed only when the switch is on, which is
# not the resting state, and memoised against a fingerprint of the data rather
# than a clock: the console refetches after every run, and a cache that expired
# on a timer would sometimes answer with the tiers of a database two ingests ago.


@dataclass
class _Memo:
    fingerprint: tuple[int, str | None] | None = None
    allowed: frozenset[int] = field(default_factory=frozenset)


_memo = _Memo()


def _fingerprint(session: Session) -> tuple[int, str | None]:
    """Cheap evidence that the data has not changed: how many rows, and when.

    Sources rather than projects, because a project's tiers change when a
    citation arrives even though its own row may not be touched.
    """
    from tracker.models import Source

    count = session.scalar(select(func.count(Source.id))) or 0
    latest = session.scalar(select(func.max(Project.updated_at)))
    return int(count), str(latest) if latest is not None else None


def _quoted_ids(session: Session) -> frozenset[int]:
    """Projects where every populated tracked field rests on a quote or a lookup.

    Each field's tier as the project page and the API's `fields` label it: read off
    the fact table (`facts.Statements`), so the filter cannot keep a campus whose
    page shows a value as 待确认.
    """
    from tracker.export import fetch_projects
    from tracker.facts import Statements
    from tracker.gaps import provenance

    stamp = _fingerprint(session)
    if _memo.fingerprint == stamp:
        return _memo.allowed

    allowed = set()
    for project in fetch_projects(session):
        said = Statements(project)
        by_field = said.claims_by_field()
        for name in TRACKED_FIELDS:
            value = getattr(project, name, None)
            if value is None or value == "":
                continue
            prov = provenance(project, name, by_field, said)
            if (prov.tier if prov is not None else "reported") in UNQUOTED_TIERS:
                break
        else:
            allowed.add(project.id)
    _memo.fingerprint = stamp
    _memo.allowed = frozenset(allowed)
    log.debug("quoted-only set rebuilt: %d of the fleet", len(allowed))
    return _memo.allowed
