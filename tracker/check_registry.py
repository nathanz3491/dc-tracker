"""The checks a proposed rule is built from, and what a rule would do before it is.

Every stored value rests on statements: a figure, a date or a stage quoted from a
cited source (`fact`, where `held` marks the ones the row's value rests on). A
*check* is a named test of one statement: its sentence, the kind of site that
published it, its figure against the campus's other figures or the audit's band,
the same figure stored on another campus, a figure already ruled out on the row, a
milestone already on the row. A *rule* is a check with its settings, the fields it
guards, and what it does to a value whose every statement the check names:

* ``empty`` refuses those statements for good, as a money-kind refusal does: the
  value is emptied, or falls to another statement left on the row;
* ``hold`` sets them aside until a person rules: the row reads as it would under
  ``empty`` meanwhile, and every value it touches waits for that ruling;
* ``flag`` changes nothing and puts the value in front of a person.

**Counts come before rules, because the answer key alone misleads.** On 2026-11-11
the first check tried, refusing any sentence with a hedge word, fixed 7 of the 13
wrong investment figures in the answer key and lost none of the 32 right. Across the
database it would also have emptied 86 of 628 stored investment figures, about half
of them right: permit filings' construction values, developers' own estimates. The
second number is the one that stopped it, and nothing but a hand count produced it.
So `evaluate` gives both: on the answer key, the wrong values a rule fixes and the
right ones it loses; across the database, how many stored values it touches; and an
estimate of how many of those are right, the share right among the answer-key
values it touches stretched over all of them. That share rests on a few answers at
most, so the estimate carries its 95% interval and the number of answers behind it.

**What "falls to another statement" means.** A value falls to another statement when
one left on the row is not named, whatever its tier: the counting `answers try` has
always done, kept so its five first checks count exactly as before. A statement the
evidence gate could not confirm (待确认) counts as left, though the merge no longer
lets one set these fields (`upsert.unsupported`), so a value counted as moving to one
would in fact be emptied: the emptied and touched counts are floors. Where the value
lands is listed, not scored: the merge decides which statement wins.

Reads only. A person runs it as `tracker answers try`; the morning analyst planned
for the director rebuild's stage 4 calls `evaluate` in-process.
"""

from __future__ import annotations

import datetime as dt
import json
import random
import re
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from tracker import answer_key
from tracker.models import Event, Fact, Project, Source

#: Statement tiers a stored value can rest on; `ruled_out` is a ruling against it.
STANDING: Final = ("confirmed", "directory", "derived", "inferred", "unconfirmed")

#: What a rule does to a value whose every statement its check names.
ACTIONS: Final[dict[str, str]] = {
    "empty": "refuse the statements for good: the value empties, or falls to another "
    "statement on the row",
    "hold": "set the statements aside until a person rules: the row reads as under "
    "empty meanwhile, and the value waits for the ruling",
    "flag": "change nothing: put the value in front of a person",
}

#: Fields a rule may guard: those whose stored value must rest on a statement
#: (`upsert.CLAIM_OWNED_FIELDS`), in the order a report lists them.
FIELDS: Final = (
    "investment_usd",
    "mw_planned",
    "mw_built",
    "expected_online",
    "first_announced",
    "phase",
    "customer",
)
#: Where a check that reads any field runs when none is named: the answer key's.
KEY_FIELDS: Final = tuple(f for f in FIELDS if f in answer_key.FIELDS)

# --- the five first checks: a word test on the sentence, or a reader's verdict ----

#: Words of a guess, a condition or a ceiling. The blunt first candidate.
HEDGE: Final = re.compile(
    r"\b(could|would|might|may|estimat\w*|project(?:ed|ions?)|potential\w*|up to|as much as|"
    r"rang(?:e|es|ing)|model|assum\w*|over time|over the next|over \d+ years|expandable|"
    r"expansion path|full build-?out|all phases|total capital needs)\b",
    re.I,
)

#: Words of a figure that covers more than the campus.
WIDE: Final = re.compile(
    r"\b(two|three|four|several|multiple)\s+(?:data center\s+)?campuses\b|\bcampuses\b|"
    r"\b(power|energy|generation|gas-fired|power plant|site readiness|infrastructure)\b",
    re.I,
)


@dataclass(frozen=True)
class Param:
    """One setting of a check, typed, with the value it takes unless a rule says."""

    name: str
    kind: type
    default: Any
    help: str
    choices: tuple[str, ...] = ()

    def coerce(self, raw: Any) -> Any:
        """`raw` as this setting's type, or `ValueError` saying what it should be.

        Numbers take thousands separators and a k, m or b suffix ("0.3m" is 300,000),
        because the dollar bands are unreadable written out.
        """
        if self.kind is bool:
            if isinstance(raw, bool):
                return raw
            text = str(raw).strip().lower()
            if text in ("true", "yes", "on", "1"):
                return True
            if text in ("false", "no", "off", "0"):
                return False
            raise ValueError(f"{self.name} is yes or no, not {raw!r}")
        if self.kind in (int, float):
            number = _number(raw)
            if number is None:
                raise ValueError(f"{self.name} is a number, not {raw!r}")
            if self.kind is int:
                if not number.is_integer():
                    raise ValueError(f"{self.name} is a whole number, not {raw!r}")
                return int(number)
            return number
        text = str(raw).strip()
        if self.choices and text not in self.choices:
            raise ValueError(f"{self.name} is one of {', '.join(self.choices)}, not {raw!r}")
        return text

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.kind.__name__,
            "default": self.default,
            "help": self.help,
            "choices": list(self.choices),
        }


_SCALE: Final = {"k": 1e3, "m": 1e6, "b": 1e9}


def _number(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    found = re.fullmatch(r"\s*([-+]?[\d,_]*\.?\d+(?:e[-+]?\d+)?)\s*([kmb])?\s*", str(raw), re.I)
    if not found:
        return None
    try:
        number = float(found.group(1).replace(",", "").replace("_", ""))
    except ValueError:
        return None
    return number * _SCALE.get((found.group(2) or "").lower(), 1.0)


# --- what a check reads ------------------------------------------------------------


class Context:
    """What the checks read beyond one statement, loaded once per evaluation."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._statements: dict[tuple[int, str], list[Fact]] = {}
        self._events: dict[int, list[Event]] = {}
        self._read_on: dict[int, dict[int, dt.date]] = {}
        self._stored: dict[tuple[str, str], dict[str, list[tuple[int, float]]]] = {}

    def statements(self, project_id: int, name: str) -> list[Fact]:
        """Every statement of one campus field, ruled out or not, in the order written."""
        key = (project_id, name)
        if key not in self._statements:
            self._statements[key] = list(
                self.session.scalars(
                    select(Fact)
                    .where(
                        Fact.project_id == project_id, Fact.entity == "campus", Fact.field == name
                    )
                    .order_by(Fact.id)
                )
            )
        return self._statements[key]

    def source(self, source_id: int | None) -> Source | None:
        return self.session.get(Source, source_id) if source_id else None

    def read_on(self, source: Source) -> dt.date | None:
        """The day this citation's page was last read (`expiry.last_reads`)."""
        from tracker.expiry import last_reads

        if source.project_id not in self._read_on:
            cited = select(Source).where(Source.project_id == source.project_id)
            read = last_reads(self.session, list(self.session.scalars(cited)))
            self._read_on[source.project_id] = {pid: at.date() for pid, at in read.items()}
        return self._read_on[source.project_id].get(source.id)

    def events(self, project_id: int) -> list[Event]:
        """The campus's milestones whose sentence the gate confirmed."""
        if project_id not in self._events:
            self._events[project_id] = list(
                self.session.scalars(
                    select(Event).where(Event.project_id == project_id, Event.unconfirmed.is_(None))
                )
            )
        return self._events[project_id]

    def stored(self, name: str, within: str) -> dict[str, list[tuple[int, float]]]:
        """Every campus's stored figure for `name`, grouped by company, state or not at all."""
        key = (name, within)
        if key not in self._stored:
            groups: dict[str, list[tuple[int, float]]] = {}
            column = getattr(Project, name)
            for project in self.session.scalars(select(Project).where(column.is_not(None))):
                value = _number(getattr(project, name))
                if value is not None:
                    groups.setdefault(_group(project, within), []).append((project.id, value))
            self._stored[key] = groups
        return self._stored[key]


def _group(project: Project, within: str) -> str:
    if within == "company":
        return str(project.company_id or (project.company or "").strip().casefold())
    if within == "state":
        return project.state or ""
    return ""


class Claim:
    """One statement a stored value can rest on, as a check reads it."""

    def __init__(self, project: Project, fact: Fact, ctx: Context) -> None:
        self.project = project
        self.fact = fact
        self._ctx = ctx

    @property
    def field(self) -> str:
        return self.fact.field

    @property
    def value(self) -> str | None:
        """The value as the statement records it, as text: what the first checks read."""
        return self.fact.value

    @property
    def number(self) -> float | None:
        return self.fact.number

    @property
    def quote(self) -> str:
        return self.fact.quote or ""

    @cached_property
    def source(self) -> Source | None:
        return self._ctx.source(self.fact.source_id)

    @cached_property
    def axes(self) -> dict[str, Any]:
        return _axes(self.fact)

    @cached_property
    def domain(self) -> str:
        from tracker.confidence import registrable_domain

        return registrable_domain(self.source.url) if self.source is not None else ""


def _axes(fact: Fact) -> dict[str, Any]:
    try:
        got = json.loads(fact.axes) if fact.axes else {}
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


@dataclass(frozen=True)
class Check:
    """A named test of one statement, its settings, and the fields it applies to."""

    name: str
    description: str
    fields: tuple[str, ...]
    test: Callable[[Claim, Context, Mapping[str, Any]], bool]
    params: tuple[Param, ...] = ()
    #: Fields a rule guards when it names none; `fields` when None.
    defaults: tuple[str, ...] | None = None
    #: The five checks `answers try` knew before the registry. They run on any field
    #: (a field they do not read simply touches nothing) and on investment by default,
    #: as they always did.
    any_field: bool = False

    @property
    def default_fields(self) -> tuple[str, ...]:
        return self.defaults or self.fields

    def settings(self, given: Mapping[str, Any]) -> dict[str, Any]:
        """Every setting, the rule's where it gives one, typed; `ValueError` if unknown."""
        known = {p.name: p for p in self.params}
        unknown = sorted(set(given) - set(known))
        if unknown:
            offered = ", ".join(known) or "none"
            raise ValueError(
                f"{self.name} has no setting {', '.join(unknown)}; its settings: {offered}"
            )
        return {
            name: p.coerce(given[name]) if name in given else p.default for name, p in known.items()
        }

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "fields": list(self.fields),
            "default_fields": list(self.default_fields),
            "params": [p.as_json() for p in self.params],
        }


# --- the tests -----------------------------------------------------------------------


def _hedge(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    return bool(HEDGE.search(c.quote))


def _wide(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    return bool(WIDE.search(c.quote))


def _either(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    return _hedge(c, ctx, p) or _wide(c, ctx, p)


def _kind(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    """The money reader (`crawl.money_kind`). Weighed here and put in force on
    2026-11-11: it fixed 2 of the 8 wrong investment figures, lost none of the 37
    right, and moved 35 of 593 stored figures, every one a purchase price, a loan, a
    contract's value or somebody else's estimate."""
    from tracker.ingest.crawl import money_kind

    return c.field == "investment_usd" and money_kind(c.quote, c.value) is not None


def _covers(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    """The scope reader (`crawl.wider_kind`). In force since 2026-11-11: it fixed 2
    more, lost none, and moved 4 investment figures and 2 planned capacities, each a
    figure for more than the campus."""
    from tracker.ingest.crawl import wider_kind

    return wider_kind(c.quote, c.value, c.field) is not None


#: The words of each money kind, for a rule that reads them anywhere in the sentence
#: rather than where the money reader looks (`reading=words`).
_MONEY_WORDS: Final[dict[str, re.Pattern[str]]] = {
    "purchase_price": re.compile(
        r"\b(acquir\w*|acquisition|purchas\w*|bought|buy(?:s|ing)?|sold|sell(?:s|ing)?|sale|"
        r"paid|pays?|paying|transaction)\b",
        re.I,
    ),
    "financing": re.compile(
        r"\b(loans?|financ\w*|credit facilit(?:y|ies)|debt|borrow\w*|bonds?|raised?|raising)\b",
        re.I,
    ),
    "speculative": re.compile(
        r"\b(estimat\w*|model(?:led|ed|s)?|projected|projections?|extrapolat\w*|analysts?|"
        r"assum\w*|forecast\w*)\b",
        re.I,
    ),
}


def _money(kind: str) -> Callable[[Claim, Context, Mapping[str, Any]], bool]:
    """A test for one kind of money that is not a campus's construction spending.

    `exact` is the money reader as it runs live (`crawl.money_kind`), which names the
    first kind it finds, so the three kinds never count one sentence twice.
    """

    def test(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
        if c.field != "investment_usd":
            return False
        if p["reading"] == "words":
            return bool(_MONEY_WORDS[kind].search(c.quote))
        from tracker.ingest.crawl import money_kind

        return money_kind(c.quote, c.value) == kind

    return test


_READING: Final = Param(
    "reading",
    str,
    "exact",
    "exact: where the money reader looks, as it runs live; words: any of the kind's "
    "words anywhere in the sentence",
    ("exact", "words"),
)

#: Words that put a figure on more than the campus. Not the extraction gate's scope
#: markers (`crawl._SCOPE_MARKERS`), which license a label and include "county" and
#: "in the state": every second sentence about a campus names its county.
SCOPE_WORDS: Final = (
    "programme,program,nationwide,statewide,across the state,regional,to the region,"
    "portfolio,company-wide,companywide,across all,all of its"
)


@lru_cache(maxsize=64)
def _words_pattern(words: str) -> re.Pattern[str] | None:
    listed = _listed(words)
    if not listed:
        return None
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in listed) + r")\b", re.I)


def _listed(text: str) -> tuple[str, ...]:
    return tuple(w.strip().lower() for w in str(text or "").split(",") if w.strip())


def _scope_words(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    words = _words_pattern(p["words"])
    if words is None or not c.quote:
        return False
    if p["where"] == "sentence":
        return bool(words.search(c.quote))
    claimed = c.number
    if not claimed or claimed <= 0:
        return False
    from tracker.ingest.crawl import _clause_figures, _dollar_signs

    text = " ".join(c.quote.lower().split())
    if c.field == "investment_usd":
        text = _dollar_signs(text)
    return any(
        words.search(f"{before} {after}")
        for amount, before, after in _clause_figures(text, c.field)
        if abs(amount - claimed) <= 0.05 * claimed
    )


def _per_mw(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    if c.field == "investment_usd":
        usd, mw = c.number, c.project.mw_planned
    elif c.field == "mw_planned":
        usd, mw = c.project.investment_usd, c.number
    else:
        return False
    if not usd or not mw or mw < p["min_mw"]:
        return False
    per_mw = usd / mw
    return per_mw < p["lo"] or per_mw > p["hi"]


def _secondhand(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    """The citation's site is on the directory list (`confidence.TERTIARY_DOMAINS`),
    or among the extra sites the rule names, read the same way ("www." and paths go)."""
    from tracker.confidence import TERTIARY_DOMAINS, registrable_domain

    extra = {registrable_domain(d) for d in _listed(p["domains"])}
    return bool(c.domain) and (c.domain in TERTIARY_DOMAINS or c.domain in extra)


def _repeat(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    """The figure was ruled out on another of the row's citations, and is printed again.

    As `expiry.carry_misreads` reads a repeat, less its answer-key exemption, which
    would let the key score a rule it helped decide: the same number, or one its sentence
    rounds, and not on an agent's word about a directory's line.
    """
    if c.number is None:
        return False
    from tracker import confidence
    from tracker.conflicts import ruling_of
    from tracker.expiry import _reaches, _repeats

    listing = c.source is not None and confidence.is_tertiary(c.source)
    reasons = _listed(p["reasons"])
    read = ctx.read_on(c.source) if c.source is not None else None
    for other in ctx.statements(c.project.id, c.field):
        if other.tier != "ruled_out" or other.reason not in reasons:
            continue
        if other.source_id == c.fact.source_id:
            continue
        if not _repeats(c.field, c.number, c.quote, other.number):
            continue
        ruled = ctx.source(other.source_id)
        ruling = ruling_of(ruled, c.field)
        if ruling is not None and not _reaches(ruling, ruled, c.field, listing=listing):
            continue
        if p["after_ruling"]:
            if ruling is None or read is None:
                continue
            if ruling.on is not None and not ruling.on < read:
                continue
        if p["unless_change"] and _reports_change(c):
            continue
        return True
    return False


def _reports_change(c: Claim) -> bool:
    from tracker.ingest.crawl import reports_change

    source = c.source
    day = None
    for raw in (
        c.axes.get("as_of"),
        getattr(source, "published_at", None),
        getattr(source, "fetched_at", None),
    ):
        day = _day(raw)
        if day is not None:
            break
    return reports_change(c.quote, c.value, c.field, day.year if day else None)


def _day(raw: Any) -> dt.date | None:
    if isinstance(raw, dt.datetime):
        return raw.date()
    if isinstance(raw, dt.date):
        return raw
    if isinstance(raw, str) and raw:
        try:
            return dt.date.fromisoformat(raw[:10])
        except ValueError:
            return None
    return None


def _kilowatts(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    """Far above the campus's other whole-site capacities, or above a ceiling.

    The audit's reading (`audit.same_figure_two_units`, `campus_exceeds_worlds_largest`):
    the small figure is almost always right. One building's figure is left out of the
    comparison, since a campus is rightly a hundred times one of its buildings.
    """
    if c.field not in ("mw_planned", "mw_built") or not c.number or c.number <= 0:
        return False
    if p["ceiling"] and c.number > p["ceiling"]:
        return True
    others = [
        f.number
        for name in ("mw_planned", "mw_built")
        for f in ctx.statements(c.project.id, name)
        if f.id != c.fact.id
        and f.tier != "ruled_out"
        and f.number is not None
        and f.number > 0
        and _axes(f).get("scope") != "building"
    ]
    return bool(others) and c.number >= p["ratio"] * min(others)


def _elsewhere(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    claimed = c.number
    if not claimed or claimed <= 0:
        return False
    group = ctx.stored(c.field, p["within"]).get(_group(c.project, p["within"]), ())
    return any(
        pid != c.project.id and abs(value - claimed) <= p["tolerance"] * max(value, claimed)
        for pid, value in group
    )


def _date_after_events(c: Claim, ctx: Context, p: Mapping[str, Any]) -> bool:
    if c.field != "first_announced":
        return False
    day = _day(c.value)
    if day is None:
        return False
    precision = c.axes.get("date_precision")
    start = answer_key.span(day, precision if precision in answer_key.PRECISIONS else None)[0]
    latest = start - dt.timedelta(days=p["slack_days"])
    return any(e.event_date < latest for e in ctx.events(c.project.id))


def _registry() -> dict[str, Check]:
    from tracker.audit import _UNIT_SUSPECT_FLOOR, USD_PER_MW_CEILING, USD_PER_MW_FLOOR

    checks = [
        Check(
            "hedge",
            "The sentence has a word of a guess, a condition or a ceiling: could, "
            "estimated, up to, full build-out.",
            FIELDS,
            _hedge,
            defaults=("investment_usd",),
            any_field=True,
        ),
        Check(
            "wide",
            "The sentence has a word of something bigger than the campus: campuses, "
            "power, energy, infrastructure.",
            FIELDS,
            _wide,
            defaults=("investment_usd",),
            any_field=True,
        ),
        Check(
            "either",
            "The sentence has a word of either kind above.",
            FIELDS,
            _either,
            defaults=("investment_usd",),
            any_field=True,
        ),
        Check(
            "kind",
            "The money reader says the figure is not money spent building this campus: "
            "somebody else's estimate, a contract's value, a price paid, a loan, a tax "
            "incentive. Applied every night since 2026-11-11.",
            ("investment_usd",),
            _kind,
            any_field=True,
        ),
        Check(
            "covers",
            "The scope reader says the figure is for more than this campus: several "
            "campuses, a county's total, a power plant built with it, a later "
            "expansion's ceiling. Applied every night since 2026-11-11.",
            ("investment_usd", "mw_planned"),
            _covers,
            defaults=("investment_usd",),
            any_field=True,
        ),
        Check(
            "scope_words",
            "The figure's clause names a wider scope: programme, statewide, regional, "
            "portfolio, company-wide.",
            ("investment_usd", "mw_planned"),
            _scope_words,
            (
                Param("words", str, SCOPE_WORDS, "the words, comma-separated"),
                Param(
                    "where",
                    str,
                    "clause",
                    "clause: only beside the stored figure; sentence: anywhere in it",
                    ("clause", "sentence"),
                ),
            ),
            defaults=("investment_usd",),
        ),
        Check(
            "purchase",
            "The figure is a price paid for land, a building or a company, not what "
            "building the campus costs.",
            ("investment_usd",),
            _money("purchase_price"),
            (_READING,),
        ),
        Check(
            "financing",
            "The figure is a loan or a financing round: the borrowed share of a cost, "
            "not the cost.",
            ("investment_usd",),
            _money("financing"),
            (_READING,),
        ),
        Check(
            "estimate",
            "The figure is somebody else's estimate, a model's or an extrapolation, not "
            "one the builder or a filing gave.",
            ("investment_usd",),
            _money("speculative"),
            (_READING,),
        ),
        Check(
            "per_mw",
            "The investment over the campus's planned megawatts falls outside a "
            "dollars-per-megawatt band: the audit's $0.3M to $60M unless set.",
            ("investment_usd", "mw_planned"),
            _per_mw,
            (
                Param("lo", float, float(USD_PER_MW_FLOOR), "fewest dollars per megawatt"),
                Param("hi", float, float(USD_PER_MW_CEILING), "most dollars per megawatt"),
                Param("min_mw", float, 5.0, "campuses planned below this many MW are left alone"),
            ),
            defaults=("investment_usd",),
        ),
        Check(
            "secondhand",
            "The source is a directory, wiki or digest restating other coverage, not a "
            "report of its own; a value it touches rests on nothing else.",
            FIELDS,
            _secondhand,
            (Param("domains", str, "", "more sites to count as second-hand, comma-separated"),),
            defaults=KEY_FIELDS,
        ),
        Check(
            "repeat_ruled_out",
            "The figure repeats one already ruled a misreading on this campus, printed "
            "again by an article read after the ruling.",
            ("investment_usd", "mw_planned", "mw_built"),
            _repeat,
            (
                Param(
                    "reasons",
                    str,
                    "misread",
                    "the rulings whose figures count, comma-separated: misread, superseded",
                ),
                Param("after_ruling", bool, True, "only articles read after the ruling, as live"),
                Param(
                    "unless_change",
                    bool,
                    True,
                    "not when the sentence says the figure changed, as live",
                ),
            ),
            defaults=("investment_usd", "mw_planned"),
        ),
        Check(
            "kilowatts",
            "The capacity is far above the campus's other capacity figures: kilowatts "
            "read as megawatts.",
            ("mw_planned", "mw_built"),
            _kilowatts,
            (
                Param(
                    "ratio",
                    float,
                    float(_UNIT_SUSPECT_FLOOR),
                    "how many times the smallest other figure counts as far above",
                ),
                Param(
                    "ceiling",
                    float,
                    0.0,
                    "any figure above this many MW counts too; 0 is off (the audit uses 8,000)",
                ),
            ),
        ),
        Check(
            "same_figure_elsewhere",
            "The same figure is stored on another campus of the same company: a "
            "programme's or a state's total restated on each.",
            ("investment_usd", "mw_planned"),
            _elsewhere,
            (
                Param(
                    "within",
                    str,
                    "company",
                    "where the other campus is: same company, same state, or anywhere",
                    ("company", "state", "any"),
                ),
                Param("tolerance", float, 0.005, "how close counts as the same, as a share"),
            ),
            defaults=("investment_usd",),
        ),
        Check(
            "date_after_events",
            "The first-announced date falls after a milestone already on the campus: a "
            "directory's listing date or a later article.",
            ("first_announced",),
            _date_after_events,
            (Param("slack_days", int, 30, "days a milestone may come first before it counts"),),
        ),
    ]
    return {c.name: c for c in checks}


#: Every check, by name, in the order `answers try --list` prints them.
CHECKS: Final[dict[str, Check]] = _registry()


# --- a rule -------------------------------------------------------------------------


@dataclass(frozen=True)
class Rule:
    """A check, its settings, what it does to a value, and the fields it guards."""

    check: str
    params: Mapping[str, Any] = field(default_factory=dict)
    action: str = "empty"
    fields: tuple[str, ...] = ()

    def as_json(self) -> dict[str, Any]:
        return {
            "check": self.check,
            "params": dict(self.params),
            "action": self.action,
            "fields": list(self.fields),
        }

    @property
    def label(self) -> str:
        """The check's name, with every setting a rule changed from its default."""
        check = CHECKS[self.check]
        changed = [
            f"{p.name}={shown(self.params[p.name])}"
            for p in check.params
            if self.params.get(p.name, p.default) != p.default
        ]
        return f"{self.check} ({', '.join(changed)})" if changed else self.check


def shown(value: Any) -> str:
    """A setting the way a person would type it back: 300,000 and 0.005, yes and no."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:,.0f}" if value.is_integer() else f"{value:g}"
    return str(value)


_RULE_KEYS: Final = frozenset({"check", "params", "action", "fields"})


def parse_rule(spec: Rule | Mapping[str, Any] | str) -> Rule:
    """A complete rule, every setting typed, or `ValueError` saying what is wrong.

    `spec` is a `Rule`, a mapping or its JSON: `{"check": "per_mw", "params": {"hi":
    "50m"}, "action": "flag", "fields": ["investment_usd"]}`. Only `check` is required;
    the action defaults to `empty`, the fields to the check's own.
    """
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except json.JSONDecodeError as exc:
            raise ValueError(f"the rule is not JSON: {exc.msg}") from None
    if isinstance(spec, Rule):
        spec = spec.as_json()
    if not isinstance(spec, Mapping):
        raise ValueError('a rule is a JSON object: {"check": ..., "params": {...}, ...}')
    unknown = sorted(set(spec) - _RULE_KEYS)
    if unknown:
        raise ValueError(
            f"a rule has no {', '.join(unknown)}; it has {', '.join(sorted(_RULE_KEYS))}"
        )
    name = spec.get("check")
    if name not in CHECKS:
        raise ValueError(f"no check {name!r}; choose from {', '.join(CHECKS)}")
    check = CHECKS[name]
    action = spec.get("action") or "empty"
    if action not in ACTIONS:
        raise ValueError(f"no action {action!r}; choose from {', '.join(ACTIONS)}")
    given = spec.get("params") or {}
    if not isinstance(given, Mapping):
        raise ValueError("a rule's params are an object of setting: value")
    raw_fields = spec.get("fields") or ()
    if isinstance(raw_fields, str):
        raw_fields = (raw_fields,)
    fields = tuple(dict.fromkeys(str(f) for f in raw_fields)) or check.default_fields
    allowed = FIELDS if check.any_field else check.fields
    wrong = [f for f in fields if f not in allowed]
    if wrong:
        raise ValueError(
            f"{name} does not apply to {', '.join(wrong)}; it applies to {', '.join(allowed)}"
        )
    return Rule(name, check.settings(given), action, fields)


# --- what a rule would do -------------------------------------------------------------


@dataclass(frozen=True)
class Touched:
    """One stored value whose every statement the rule's check names."""

    project_id: int
    field: str
    value: str
    #: The first statement it rests on, clipped.
    quote: str
    #: Where the value lands if those statements leave: "empty", or "other" when
    #: another statement is left on the row (the merge decides which).
    lands: str
    #: The answer key's verdict on the value as stored, when the key holds one.
    key: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "field": self.field,
            "value": self.value,
            "quote": self.quote,
            "lands": self.lands,
            "key": self.key,
        }


@dataclass(frozen=True)
class Estimate:
    """How many touched values are right: touched x the share right among those on the key.

    An estimate, not a count. `answers` is how many answer-key values the share rests
    on; the bounds are its 95% Wilson interval stretched the same way.
    """

    touched: int
    answers: int
    right_answers: int

    @property
    def share(self) -> float | None:
        return self.right_answers / self.answers if self.answers else None

    @property
    def right(self) -> float | None:
        return None if self.share is None else self.touched * self.share

    @property
    def interval(self) -> tuple[float, float] | None:
        bounds = answer_key.wilson(self.right_answers, self.answers)
        return None if bounds is None else (self.touched * bounds[0], self.touched * bounds[1])


def estimate_of(results: list[FieldResult]) -> dict[str, Any]:
    """How many of the values `results` touch are right, as one estimate.

    Each field's touched values times that field's own share right, added up: the
    fields are right at different rates, so one pooled share would not do. A field
    none of whose touched values is on the key adds nothing and is counted apart.
    """
    rated = [r.estimate for r in results if r.estimate.answers]
    return {
        "right": sum(e.right for e in rated) if rated else None,
        "low": sum(e.interval[0] for e in rated) if rated else None,
        "high": sum(e.interval[1] for e in rated) if rated else None,
        "share": rated[0].share if len(results) == 1 and rated else None,
        "answers": sum(e.answers for e in rated),
        "right_answers": sum(e.right_answers for e in rated),
        "touched": sum(e.touched for e in rated),
        "touched_without_answers": sum(len(r.touched) for r in results if not r.estimate.answers),
        "note": "an estimate, not a count: the values touched times the share right "
        "among the answer-key values touched, field by field",
    }


@dataclass
class FieldResult:
    """What one rule would do to one field."""

    field: str
    action: str
    #: Stored values that rest on at least one statement: the ones a rule can reach.
    held: int = 0
    #: On the answer key: wrong values it would make right, right values it would
    #: make not right, and wrong values it leaves wrong (`flag` changes none).
    fixed: int = 0
    lost: int = 0
    still_wrong: int = 0
    touched: list[Touched] = field(default_factory=list)

    @property
    def changes(self) -> bool:
        return self.action != "flag"

    @property
    def emptied(self) -> list[Touched]:
        return [t for t in self.touched if t.lands == "empty"] if self.changes else []

    @property
    def changed(self) -> list[Touched]:
        return [t for t in self.touched if t.lands == "other"] if self.changes else []

    @property
    def keyed(self) -> Counter:
        """The answer key's verdicts on the values touched."""
        return Counter(t.key for t in self.touched if t.key is not None)

    @property
    def estimate(self) -> Estimate:
        keyed = self.keyed
        return Estimate(len(self.touched), sum(keyed.values()), keyed["right"])

    def as_json(self) -> dict[str, Any]:
        """One field's counts; the values themselves are listed once, at the top."""
        return {
            "field": self.field,
            "held": self.held,
            "touched": len(self.touched),
            "emptied": len(self.emptied),
            "changed": len(self.changed),
            "flagged": 0 if self.changes else len(self.touched),
            "answer_key": _key_counts([self]),
            "estimate": estimate_of([self]),
        }


def _key_counts(results: list[FieldResult]) -> dict[str, Any]:
    """On the answer key: fixed, lost and left wrong, and the verdicts on what it touches."""
    keyed: Counter = Counter()
    for r in results:
        keyed.update(r.keyed)
    return {
        "fixed": sum(r.fixed for r in results),
        "lost": sum(r.lost for r in results),
        "still_wrong": sum(r.still_wrong for r in results),
        "emptied": sum(1 for r in results for t in r.emptied if t.key is not None),
        "changed": sum(1 for r in results for t in r.changed if t.key is not None),
        "touched": {o: keyed[o] for o in ("right", "imprecise", "wrong")},
    }


def _line(t: Touched) -> dict[str, Any]:
    return {"project_id": t.project_id, "field": t.field, "value": t.value, "quote": t.quote}


@dataclass
class Evaluation:
    """What a rule would do, field by field, and a sample of the values it touches."""

    rule: Rule
    fields: dict[str, FieldResult]
    #: Touched values drawn at random (seeded by the rule), for a person to read.
    sample: list[Touched] = field(default_factory=list)

    @property
    def touched(self) -> list[Touched]:
        return [t for r in self.fields.values() for t in r.touched]

    @property
    def estimate(self) -> dict[str, Any]:
        """How many of the values the rule touches are right, every field together."""
        return estimate_of(list(self.fields.values()))

    def as_json(self) -> dict[str, Any]:
        """The result for a script.

        `check`, `field`, `answer_key` (`fixed`, `lost`, `still_wrong`), `held`,
        `emptied` and `changed` are the keys `answers try` always gave, with the same
        meaning; `field` is None when the rule guards more than one.
        """
        results = list(self.fields.values())
        return {
            "check": self.rule.check,
            "field": results[0].field if len(results) == 1 else None,
            "fields": list(self.rule.fields),
            "rule": self.rule.as_json(),
            "action": self.rule.action,
            "answer_key": _key_counts(results),
            "held": sum(r.held for r in results),
            "touched": len(self.touched),
            "emptied": [_line(t) for r in results for t in r.emptied],
            "changed": [_line(t) for r in results for t in r.changed],
            "flagged": [_line(t) for r in results if not r.changes for t in r.touched],
            "estimate": self.estimate,
            "sample": [t.as_json() for t in self.sample],
            "by_field": {r.field: r.as_json() for r in results},
        }


def evaluate(
    session: Session, rule: Rule | Mapping[str, Any] | str, *, sample: int = 10
) -> Evaluation:
    """What `rule` would do, on the answer key and across the database. Reads only.

    A value is touched when every statement it rests on is one the check names. Under
    `empty` or `hold` it would then be emptied, or fall to another statement left on
    the row; on the answer key a value emptied is judged again as empty, and one that
    falls elsewhere is listed, not scored, because the merge decides which statement
    wins. `flag` changes nothing. `sample` touched values are drawn at random, the
    same ones for the same rule every time.
    """
    rule = parse_rule(rule)
    check = CHECKS[rule.check]
    ctx = Context(session)
    results = {name: _field(ctx, check, rule, name) for name in rule.fields}
    out = Evaluation(rule, results)
    touched = out.touched
    if sample > 0 and touched:
        seed = json.dumps(rule.as_json(), sort_keys=True, default=str)
        drawn = random.Random(seed).sample(touched, min(sample, len(touched)))
        order = {name: i for i, name in enumerate(rule.fields)}
        out.sample = sorted(drawn, key=lambda t: (order[t.field], t.project_id))
    return out


def _field(ctx: Context, check: Check, rule: Rule, name: str) -> FieldResult:
    session = ctx.session
    out = FieldResult(name, rule.action)
    keyed = {a.project_id: a for a in answer_key.answers(session, ("verified",)) if a.field == name}
    column = getattr(Project, name)
    for project in session.scalars(select(Project).where(column.is_not(None)).order_by(Project.id)):
        facts = [f for f in ctx.statements(project.id, name) if f.tier in STANDING]
        standing = [f for f in facts if f.held]
        if not standing:
            continue
        out.held += 1
        named = {f.id: check.test(Claim(project, f, ctx), ctx, rule.params) for f in facts}
        if not all(named[f.id] for f in standing):
            lands = None
        elif any(not named[f.id] for f in facts if not f.held):
            lands = "other"
        else:
            lands = "empty"
        verdict = None
        answer = keyed.get(project.id)
        if answer is not None:
            value, precision = answer_key.held_values(project)[name]
            verdict = answer_key.judge(answer, value, precision)
            after = verdict
            if lands == "empty" and rule.action != "flag":
                after = answer_key.judge(answer, None)
            if verdict != "right" and after == "right":
                out.fixed += 1
            elif verdict == "right" and after != "right":
                out.lost += 1
            elif verdict != "right":
                out.still_wrong += 1
        if lands is not None:
            out.touched.append(
                Touched(
                    project.id,
                    name,
                    str(getattr(project, name)),
                    (standing[0].quote or "")[:200],
                    lands,
                    verdict,
                )
            )
    return out


def describe() -> dict[str, Any]:
    """The registry for a script: every check, its settings and fields, and the actions."""
    return {"checks": [c.as_json() for c in CHECKS.values()], "actions": dict(ACTIONS)}


__all__ = [
    "ACTIONS",
    "CHECKS",
    "FIELDS",
    "HEDGE",
    "KEY_FIELDS",
    "SCOPE_WORDS",
    "STANDING",
    "WIDE",
    "Check",
    "Claim",
    "Context",
    "Estimate",
    "Evaluation",
    "FieldResult",
    "Param",
    "Rule",
    "Touched",
    "describe",
    "estimate_of",
    "evaluate",
    "parse_rule",
    "shown",
]
