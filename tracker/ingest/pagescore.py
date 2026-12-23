"""A page's own words say whether paying to have it read will give anything.

The night fetches a page, then pays a model to read it, and about half the new pages it
reads hold no campus: 46% of the 3,522 first read from 2026-12-15 to 12-22. Their text was
on disk before the call. This module scores that text first and sets aside the pages that
look least promising, unread, for free.

**The model** is the plainest one that works: which words and word pairs the headline and
the first 500 words of the text hold, and which site they are on, weighed by two logistic
regressions -- "names no campus" and "adds something" -- whose difference is the score.
It is fitted on what past reads gave, in under a minute, with numpy alone. A
150-million-parameter neural reader trained for comparison did no better at naming the
empty pages (0.88 against 0.87) and little better at the useful ones (0.82 against 0.78).
"Adds something" means the page opened a campus or is the only statement behind a
stored figure (:func:`gave`).

**The score is a rank**, 0 to 1: the share of the news pages of the nights held out of
the fit that looked less promising. So the cut is a share of pages, it means the same
after a retrain, and "12 of 100, under the cut of 17" can be read by a person.

**What it may never skip.** The callers that read a page somebody named, or read one
again, never ask it, and it leaves alone a page read before, a government or company
filing, and whatever its caller says must be read (:func:`gate`). Of the rest, two rules
keep a page however low it scores: a page read for one campus that names that campus
(:func:`names_row`), and a page that names a developer the database holds beside a place
where it holds no row of that developer, which may be a new campus
(:meth:`Held.new_campus`).

**It learns what skipping costs, and moves its own cut.** One page in twenty under the
cut is read anyway, chosen by a hash of its address, and every decision is a line of
`data/runs/page-score.jsonl` with the chance the page had of being read. From those reads,
each weighed by one over that chance, :func:`loss` estimates the share of useful pages the
cut costs, with an interval, and each night :func:`tune` moves the cut one step: down when
the interval's upper end passes 2%, up when the next step would still be under it.

**Why the nights before the gate count too.** One in twenty is two or three reads a night,
and one low-scoring page in 200 is useful, so a few weeks of them cannot tell a 1% loss from
a 5% one, and the rule assumes the worst: simulated on them alone, the cut is at its floor
within nine nights and back at 20 only after 74 to 103. So the log opens with a back-test --
the four weeks before the first model, scored by models that had not seen them, when every
page was read -- and each night's evidence counts by how many low-scoring pages it really
read, fading by half every :data:`HALF_LIFE_DAYS` days. The reads since are what notices a
change.

**Off** with `TRACKER_PAGE_SCORE=false`. Without numpy (the `head` extra), without a model
or with a broken one, every page is read as before and a line says so. A page set aside is
`skipped` with :data:`ASIDE` and its score, never recorded as read, and `tracker queue
score --undo` queues all of them again. `docs/page-score.md` has the whole of it.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import logging
import math
import os
import re
import unicodedata
import zlib
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from statistics import NormalDist
from typing import TYPE_CHECKING, Any, Final, NamedTuple
from urllib.parse import urlsplit

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from tracker.models import Fact, IngestUrl, Project, Source, utcnow
from tracker.vocab import PENDING_URL_STATUS

if TYPE_CHECKING:
    from tracker.ingest.fetch import FetchResult

log = logging.getLogger(__name__)

MODEL: Final = "page-score.npz"
CUT: Final = "page-score-cut.json"
LOG: Final = "page-score.jsonl"

#: The `error` of a page set aside; its score follows. A prefix, not prose: the undo, the
#: rule reader and the refusing-publisher check find these pages by it.
ASIDE: Final = "set aside by the page score: "
#: The `error` of a page queued again by hand after that: somebody asked for it, so the
#: gate leaves it alone, and the read overwrites this.
PUT_BACK: Final = "queued again by hand after the page score set it aside"

#: One page in this many under the cut is read anyway.
SAMPLE_ONE_IN: Final = 20
#: The share of useful pages skipping may cost: the interval's upper end is kept under it.
LIMIT: Final = 0.02
#: The cut never leaves these, whatever the estimate says.
LOWEST: Final = 0.05
HIGHEST: Final = 0.35
#: How far one night moves it. Down faster than up: a page lost is news lost.
STEP_UP: Final = 0.01
STEP_DOWN: Final = 0.02
#: A night's evidence counts half after this long. In a year's simulation the cut slid from
#: 26% to 18% at 60 days, as the back-test faded, and to 23% at 120.
HALF_LIFE_DAYS: Final = 120
#: What the interval leaves out at each end: the loss lies inside it four times in five.
TAIL: Final = 0.1

#: Words of a page's text the score reads. 500 did as well as 1,100 on the weeks of 12-06
#: and 12-15 (0.83 and 0.76, 0.81 and 0.82 against 0.82 and 0.76, 0.81 and 0.82).
TEXT_WORDS: Final = 500
TITLE_WORDS: Final = 40
#: Slots the terms are hashed into. A page holds about 700 of them.
DIM: Final = 1 << 18
#: The newest reads a fit learns from; 16,000 did no better.
SAMPLE: Final = 12_000
#: Fewer than this fit nothing worth using.
MIN_READS: Final = 2_000
#: The newest nights a fit is measured on, and the news pages they must hold.
HELD_OUT_DAYS: Final = 7
MIN_HELD_OUT: Final = 200
BACKTEST_WEEKS: Final = 4
RETRAIN_DAYS: Final = 7

#: What a read gave, best first (:func:`gave`).
CAMPUS: Final = "campus"
FIGURE: Final = "figure"
SAME: Final = "nothing new"
NOTHING: Final = "no campus"
USEFUL: Final = frozenset({CAMPUS, FIGURE})
#: The stored figures whose only statement makes a page useful.
_FIGURES: Final = (
    "phase",
    "mw_planned",
    "mw_built",
    "investment_usd",
    "expected_online",
    "first_announced",
    "customer",
    "city",
)

#: What an empty page costs to read against the average one. Matching 1,356 calls to their
#: pages, 14% less: the reply that names no campus is short.
EMPTY_PRICE: Final = 0.86


# --- words ------------------------------------------------------------------------------

_WORD: Final = re.compile(r"[a-z][a-z'&-]+|\$?\d[\d,.]*")


def words(text: str, limit: int) -> list[str]:
    """The first `limit` words, lower case, with each figure folded to its kind.

    "450 MW" and "300 MW" are the same sort of news, and the figure itself would be a
    term seen once: "$1.2" reads as money, "2027" as a year, anything else as a number.
    """
    out = []
    for word in _WORD.findall(html.unescape(text[: limit * 9]).lower())[:limit]:
        if word[0] == "$":
            word = "$n"
        elif word[0].isdigit():
            digits = word.strip(".,").replace(",", "")
            word = "yyyy" if len(digits) == 4 and digits[:2] in ("19", "20") else "n"
        out.append(word)
    return out


def _terms(said: Sequence[str], prefix: str = "", *, pairs: bool = True) -> set[int]:
    """The hashed terms of a run of words: each word and, with `pairs`, each two in a row.

    `crc32`, not `hash`: a term has to land in the same slot in every process.
    """
    terms = {prefix + w for w in said}
    if pairs:
        terms |= {f"{prefix}{a} {b}" for a, b in pairwise(said)}
    return {zlib.crc32(t.encode()) % DIM for t in terms}


def _site(url: str) -> set[int]:
    return _terms([urlsplit(url).netloc.lower().removeprefix("www.")], "host:")


def headline_terms(title: str | None, url: str) -> set[int]:
    """What is known before a page is fetched: its headline, its address, its site."""
    slug = re.sub(r"[-_/.]+", " ", urlsplit(url).path)
    return (
        _terms(words(title or "", TITLE_WORDS), "t:")
        | _terms(words(slug, TITLE_WORDS), "s:", pairs=False)
        | _site(url)
    )


def page_terms(title: str | None, url: str, text: str) -> set[int]:
    """What is known before it is paid for: the headline, the site and the text."""
    return (
        _terms(words(text, TEXT_WORDS)) | _terms(words(title or "", TITLE_WORDS), "t:") | _site(url)
    )


# --- the model --------------------------------------------------------------------------


def _numpy() -> Any:
    """numpy, or None: it comes with the host's `head` extra and nothing else needs it."""
    try:
        import numpy
    except ImportError:
        return None
    return numpy


def _packed(np: Any, terms: Collection[int]) -> Any:
    """A page's terms at four bytes each: a back-test holds twenty thousand pages at once."""
    return np.fromiter(terms, dtype=np.int32, count=len(terms))


class _Flat:
    """Pages as one long run of terms, which is all the arithmetic here needs."""

    def __init__(self, np: Any, pages: Sequence[Any]) -> None:
        self.np, self.n = np, len(pages)
        packed = [p if hasattr(p, "dtype") else _packed(np, p) for p in pages]
        self.term = np.concatenate(packed)
        self.row = np.repeat(np.arange(self.n), [len(p) for p in packed])

    def values(self, idf: Any) -> Any:
        """Each term's rarity over its page's length, so a long page weighs no more."""
        np = self.np
        value = idf[self.term]
        length = np.sqrt(np.bincount(self.row, weights=value * value, minlength=self.n))
        return 10.0 * value / np.maximum(length[self.row], 1e-9)

    def dot(self, value: Any, weight: Any) -> Any:
        return self.np.bincount(self.row, weights=value * weight[self.term], minlength=self.n)


@dataclass(frozen=True)
class Scorer:
    """One fitted score: each term's weight, and the held-out scores a page is ranked in."""

    #: How rare each term is; 0 for one the fit hardly saw, which then counts for nothing.
    idf: Any
    weight: Any
    #: The held-out pages' scores at a thousand even steps, lowest first.
    scale: Any

    def ranks(self, pages: Sequence[Any]) -> list[float]:
        """For each page, the share of the held-out pages that look less promising."""
        if not pages:
            return []
        np = _numpy()
        flat = _Flat(np, pages)
        at = np.searchsorted(self.scale, flat.dot(flat.values(self.idf), self.weight))
        return [float(x) for x in at / len(self.scale)]


def _logistic(flat: _Flat, value: Any, y: Any, weight: Any, *, l2: float, steps: int) -> Any:
    """Term weights of a logistic regression of `y`, by Adam on the whole sample at once."""
    np = flat.np
    share = weight / weight.sum()
    bias = float(np.log((y * share).sum() / ((1 - y) * share).sum()))
    w, m, v, mb, vb = np.zeros(DIM), np.zeros(DIM), np.zeros(DIM), 0.0, 0.0
    for t in range(1, steps + 1):
        guess = 1 / (1 + np.exp(-np.clip(flat.dot(value, w) + bias, -30, 30)))
        error = (guess - y) * share
        grad = np.bincount(flat.term, weights=value * error[flat.row], minlength=DIM) + l2 * w
        m, v = 0.9 * m + 0.1 * grad, 0.999 * v + 0.001 * grad * grad
        slope = float(error.sum())
        mb, vb = 0.9 * mb + 0.1 * slope, 0.999 * vb + 0.001 * slope * slope
        a, b = 1 - 0.9**t, 1 - 0.999**t
        w -= 0.05 * (m / a) / (np.sqrt(v / b) + 1e-8)
        bias -= 0.05 * (mb / a) / (math.sqrt(vb / b) + 1e-8)
    return w


def fit(
    pages: Sequence[Any],
    what: Sequence[str],
    weight: Sequence[float],
    held_out: Sequence[Any],
    *,
    steps: tuple[int, int] = (60, 50),
    l2: tuple[float, float] = (3e-4, 1e-3),
) -> Scorer:
    """A scorer from what past reads gave (`what`), ranked against the `held_out` pages.

    Two regressions, "names no campus" and "adds something", each put on the scale of its
    spread over the held-out pages, then the second less the first. Neither does as well
    alone: cutting the lowest fifth of five weeks' news pages lost 1.3% of the useful ones
    on the difference, 2.1% on the first alone and 3.0% on the second.
    """
    np = _numpy()
    flat, out = _Flat(np, pages), _Flat(np, held_out)
    seen = np.bincount(flat.term, minlength=DIM)
    rare = np.where(seen >= 3, np.maximum(np.log((flat.n + 1) / (seen + 1)), 0), 0.0)
    value, held = flat.values(rare), out.values(rare)
    share = np.asarray(weight, dtype=float)
    combined = np.zeros(DIM)
    for sign, hit, penalty, n in (
        (-1, [w == NOTHING for w in what], l2[0], steps[0]),
        (+1, [w in USEFUL for w in what], l2[1], steps[1]),
    ):
        w = _logistic(flat, value, np.array(hit, dtype=float), share, l2=penalty, steps=n)
        combined += sign * w / max(float(out.dot(held, w).std()), 1e-9)
    scorer = Scorer(rare.astype(np.float32), combined.astype(np.float32), None)
    scores = out.dot(out.values(scorer.idf), scorer.weight)
    return Scorer(scorer.idf, scorer.weight, np.quantile(scores, np.linspace(0, 1, 1001)))


def auc(hit: Sequence[bool], score: Sequence[float], weight: Sequence[float]) -> float | None:
    """The chance a page that is `hit` outscores one that is not; None with only one kind."""
    np = _numpy()
    y, w = np.asarray(hit, dtype=float), np.asarray(weight, dtype=float)
    _, at = np.unique(np.asarray(score, dtype=float), return_inverse=True)
    yes, no = np.bincount(at, weights=w * y), np.bincount(at, weights=w * (1 - y))
    if not yes.sum() or not no.sum():
        return None
    lower = np.concatenate([[0.0], np.cumsum(no)[:-1]])
    return float((yes * (lower + no / 2)).sum() / (yes.sum() * no.sum()))


@dataclass(frozen=True)
class Model:
    """The two scorers in use, and where they came from."""

    page: Scorer
    #: The same from the headline and address alone, which orders the queue.
    headline: Scorer
    #: When it was fitted, on how many reads of which nights, its held-out scores, and the
    #: cut the back-test starts from.
    about: dict[str, Any]


def _models(db_path: Path | str) -> Path:
    return Path(db_path).parent / "models"


def _replace(path: Path, write: Callable[[Any], object]) -> None:
    """Write beside `path`, then move it into place: a reader sees the old file or the new."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    with part.open("wb") as handle:
        write(handle)
    os.replace(part, path)


def save(db_path: Path | str, model: Model) -> None:
    np = _numpy()
    arrays = {
        f"{name}_{part}": getattr(getattr(model, name), part)
        for name in ("page", "headline")
        for part in ("idf", "weight", "scale")
    }
    arrays["about"] = np.array(json.dumps(model.about, sort_keys=True))
    _replace(_models(db_path) / MODEL, lambda handle: np.savez_compressed(handle, **arrays))


#: Reasons already given in this process: enrich asks for a gate every round of every row,
#: and the night's log needs the line once.
_said: set[str] = set()


def _say_once(why: str) -> None:
    if why not in _said:
        _said.add(why)
        log.warning("page score off, every page is read: %s", why)


#: The model last read, by its file and that file's time.
_loaded: dict[tuple[str, int], Model] = {}


def load(db_path: Path | str) -> Model | None:
    """The saved model, or None -- with one line saying why -- and then nothing is skipped."""
    np = _numpy()
    if np is None:
        _say_once("numpy is not installed (the `head` extra)")
        return None
    path = _models(db_path) / MODEL
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        _say_once("no model yet (`tracker queue score --train` fits one from past reads)")
        return None
    if key not in _loaded:
        try:
            with np.load(path, allow_pickle=False) as held:
                scorers = [
                    Scorer(held[f"{name}_idf"], held[f"{name}_weight"], held[f"{name}_scale"])
                    for name in ("page", "headline")
                ]
                about = json.loads(str(held["about"]))
            if any(part.shape != (DIM,) for s in scorers for part in (s.idf, s.weight)):
                raise ValueError("it was fitted on other terms")
        except Exception as exc:  # a broken file costs the saving, never the night
            _say_once(f"the saved model cannot be used ({type(exc).__name__}: {exc})")
            return None
        _loaded.clear()
        _loaded[key] = Model(*scorers, about)
    return _loaded[key]


# --- what may not be skipped ------------------------------------------------------------

_CAPITAL: Final = r"[A-Z][\w.'\u2019-]*"
_COUNTY: Final = re.compile(rf"\b({_CAPITAL}(?: {_CAPITAL}){{0,2}}) (?:County|Parish|Township)\b")
_DATA_CENTER: Final = re.compile(r"\bdata[- ]?cent(?:er|re)s?\b|\bcampus(?:es)?\b", re.I)
#: How much of a page is searched for a place, and how near each other the place, the
#: developer and a word for a data center have to stand, in characters.
_LEAD: Final = 3_000
_NEAR: Final = 250


@lru_cache(maxsize=1)
def _town_and_state() -> re.Pattern[str]:
    """A town written the way news writes one: "Boca Chica, Texas", "Menasha, Wis.",
    "Severn, MD". Without its state it is not taken for a town: half the capital words of a
    headline are somewhere's town."""
    from tracker.conditions import _STATE_ABBREVIATIONS
    from tracker.normalize import _STATE_NAMES, STATE_CODES

    states = [*(name.title() for name in _STATE_NAMES), *_STATE_ABBREVIATIONS, *STATE_CODES]
    said = "|".join(re.escape(s) for s in sorted(states, key=len, reverse=True))
    return re.compile(rf"\b({_CAPITAL}(?: {_CAPITAL}){{0,3}}), (?:{said})(?!\w)")


class Campus(NamedTuple):
    """What a page names a campus by, as plain text: the gate is asked on worker threads,
    where reading a database row is a race."""

    name: str | None
    company: str | None
    city: str | None
    county: str | None


def _spelled(text: str) -> str:
    """A page's words spelled as `dedup` spells its keys, capitals kept: "H&H" as "H and
    H", "J.P. Morgan" as "JP Morgan", "San José" as "San Jose".

    Without it 14 campuses were not named by a page giving their developer and their town
    exactly as the row does.
    """
    from tracker.dedup import _INITIALISM

    text = _INITIALISM.sub(lambda m: m.group().replace(".", ""), text.replace("&", " and "))
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def names_row(campus: Campus, title: str | None, url: str, text: str) -> bool:
    """Does the page name this campus: its company, and its town, county or own name?

    Of the 396 new pages the search passes read for one campus in five weeks that scored
    under 25, the 254 that named it added something six times, and the 142 that did not,
    never.
    """
    from tracker.dedup import city_key, company_aliases, company_key, county_key
    from tracker.ingest.discover import _GENERIC_NAME_TOKENS, _company_words, normalize_haystack

    said = normalize_haystack(_spelled(f"{title or ''} {urlsplit(url).path} {text}"))
    company = company_key(campus.company)
    names = {normalize_haystack(n) for n in (company, *company_aliases(company)) if n}
    if not any(name in said for name in names):
        return False
    own = normalize_haystack(campus.name or "").split()
    theirs = _company_words(campus.company)
    known = {city_key(campus.city), county_key(campus.county)} | {
        w for w in own if len(w) > 4 and w not in _GENERIC_NAME_TOKENS and w not in theirs
    }
    return any(f" {name} " in said for name in known if name)


class Held:
    """The developers and places of the campuses held, to notice a page about another one."""

    def __init__(self, campuses: Iterable[Campus]) -> None:
        from tracker.dedup import city_key, company_aliases, company_key, county_key

        #: developer -> the towns and counties it has a row in.
        self.places: dict[str, set[str]] = defaultdict(set)
        for campus in campuses:
            if key := company_key(campus.company):
                self.places[key] |= {city_key(campus.city), county_key(campus.county)} - {""}
        #: first word of a developer's name -> (the whole name, developer).
        self.names: dict[str, list[tuple[tuple[str, ...], str]]] = defaultdict(list)
        for key in self.places:
            for name in {key, *company_aliases(key)}:
                if parts := tuple(re.findall(r"[a-z0-9]+", name)):
                    self.names[parts[0]].append((parts, key))

    def developers(self, text: str) -> set[str]:
        """The developers held that `text` names, written as a name is.

        With a capital, so "a compass" is not Compass; and one of three letters or fewer
        with two, or a digit: "The" is a company here, and so are QTS, xAI and T5.
        """
        said = re.findall(r"[A-Za-z0-9]+", _spelled(text))
        low = [w.lower() for w in said]
        out = set()
        for i, word in enumerate(low):
            for parts, key in self.names.get(word, ()):
                capitals = sum(c.isupper() or c.isdigit() for c in said[i])
                enough = 2 if len("".join(parts)) <= 3 else 1
                if capitals >= enough and tuple(low[i : i + len(parts)]) == parts:
                    out.add(key)
        return out

    def new_campus(self, title: str | None, text: str) -> str:
        """Why the page may be about a campus nobody holds ("names microsoft beside Lyon
        County, where it has no row"), or "".

        A developer the database holds, a place where it holds no row of that developer,
        and a word for a data center, all within a few lines of each other near the top.
        Over five weeks it kept 394 of the 2,603 news pages under a cut of 30, and 10 of the
        26 useful ones. A developer nobody here has heard of it cannot see.
        """
        from tracker.dedup import city_key, county_key

        lead = f"{title or ''}\n{text}"[:_LEAD]
        centers = [m.start() for m in _DATA_CENTER.finditer(lead)]
        for pattern, key in ((_town_and_state(), city_key), (_COUNTY, county_key)):
            for match in pattern.finditer(lead):
                at = match.start()
                if not any(abs(at - c) <= _NEAR for c in centers):
                    continue
                said = match.group(1).split()
                # "Downtown Phoenix, Arizona" is Phoenix: any tail of it that is held counts.
                tails = {key(" ".join(said[i:])) for i in range(len(said))} - {""}
                for developer in sorted(self.developers(lead[max(0, at - _NEAR) : at + _NEAR])):
                    if tails and not tails & self.places[developer]:
                        return f"names {developer} beside {match.group(0)}, where it has no row"
        return ""


# --- the decision -----------------------------------------------------------------------


@dataclass(frozen=True)
class Decision:
    """What was decided about one page, and the chance it had of being read."""

    url: str
    score: float
    cut: float
    #: `read` when it scores over the cut or a rule keeps it, `sample` for the one in twenty
    #: under it, `aside` for the rest.
    action: str
    p: float
    #: The rule that keeps the page, or "".
    why: str = ""

    @property
    def aside(self) -> bool:
        return self.action == "aside"

    @property
    def reason(self) -> str:
        return f"{ASIDE}{int(self.score * 100)} of 100, under the cut of {self.cut * 100:.0f}"


def sampled(url: str) -> bool:
    """Whether a page is the one in twenty read whatever it scores: by its address, so the
    same run decides the same twice."""
    digest = hashlib.sha1(f"sample {url}".encode(), usedforsecurity=False).hexdigest()
    return int(digest[:8], 16) % SAMPLE_ONE_IN == 0


@dataclass(frozen=True)
class Gate:
    """The decision for one crawl's pages. Holds plain values, so worker threads may ask."""

    model: Model
    cut: float
    #: Who reads: `ingest queue`, `enrich` or `sync`. The night's prices are looked up by it.
    by: str
    db_path: Path
    titles: dict[str, str | None]
    #: Pages the score has no say in; see :func:`gate`.
    exempt: frozenset[str]
    #: The campus the pages are read for, or the campuses held: one or the other.
    focus: Campus | None = None
    held: Held | None = None
    #: Pages set aside already, by an earlier crawl; see :meth:`note`.
    before: frozenset[str] = frozenset()

    def judge(self, result: FetchResult) -> Decision | None:
        """What to do with a fetched page, or None when it is not the score's to decide."""
        from tracker.ingest.crawl import classify_source_type

        url, text = result.url, result.markdown
        if url in self.exempt or classify_source_type(url) in ("company_filing", "government_doc"):
            return None
        title = self.titles.get(url)
        score = self.model.page.ranks([page_terms(title, url, text)])[0]
        # Asked up to the highest cut there is, not only under tonight's: the tuner weighs a
        # higher one on these same lines, and has to know what the rules would keep.
        why = ""
        if score < HIGHEST and self.focus is not None:
            why = "names its campus" if names_row(self.focus, title, url, text) else ""
        elif score < HIGHEST and self.held is not None:
            why = self.held.new_campus(title, text)
        if score >= self.cut or why:
            return Decision(url, score, self.cut, "read", 1.0, why)
        action = "sample" if sampled(url) else "aside"
        return Decision(url, score, self.cut, action, 1 / SAMPLE_ONE_IN)

    def note(self, decision: Decision) -> None:
        """Write the decision's line. What the read gave joins it when the night closes.

        Not for a page set aside once more. A search brings the same page back on later
        nights -- 40 of the 128 a cut of 22 sets aside in five weeks of search passes were
        tried again on one -- and it is judged each time, because this campus may be one it
        names. But it is one page: with a line a night it would be saved, and possibly
        lost, once for each.
        """
        if decision.aside and decision.url in self.before:
            return
        line = {
            "night": utcnow().date().isoformat(),
            "page": page_id(decision.url),
            "by": self.by,
            "score": round(decision.score, 4),
            "cut": decision.cut,
            "action": decision.action,
            "p": decision.p,
            "why": decision.why,
            "gave": "",
        }
        append(self.db_path, [line])


def gate(
    session: Session,
    urls: Collection[str],
    *,
    by: str,
    focus: Project | None = None,
    exempt: Collection[str] = (),
) -> Gate | None:
    """The gate for a crawl about to read `urls`, or None when every page is to be read.

    `focus` is the campus a search pass reads for: such a read can open no other, so what
    keeps a page is naming that one. Without it the page may open a campus, and what keeps
    it is a developer beside a place where it holds no row.

    Left alone, besides the caller's own `exempt`: a page read before, by its queue row or a
    citation, because when to read one again is the crawl's own rule; a page queued again by
    hand after the score set it aside; and a page `prospect` found, which is about an
    operator with no row here, the one case the rule for a new campus cannot see.
    """
    from tracker import labels
    from tracker.config import get_settings

    db_path = labels.db_path_of(session)
    if db_path is None or not get_settings().page_score:
        return None
    model = load(db_path)
    if model is None:
        return None
    wanted = list(urls)
    titles: dict[str, str | None] = {}
    spared, before = set(exempt), set()
    for start in range(0, len(wanted), 500):  # SQLite caps bound parameters
        part = wanted[start : start + 500]
        for row in session.scalars(select(IngestUrl).where(IngestUrl.url.in_(part))):
            titles[row.url] = row.title
            read = row.status in ("ok", "no_project") or row.read_by
            if read or row.error == PUT_BACK or (row.feed or "").startswith("prospect:"):
                spared.add(row.url)
            elif is_set_aside(row.status, row.error):
                before.add(row.url)
        spared.update(session.scalars(select(Source.url).where(Source.url.in_(part))))
    columns = (Project.name, Project.company, Project.city, Project.county)
    return Gate(
        model=model,
        cut=cut_of(db_path, model),
        by=by,
        db_path=db_path,
        titles=titles,
        exempt=frozenset(spared),
        focus=Campus(focus.name, focus.company, focus.city, focus.county) if focus else None,
        held=None if focus else Held(Campus(*row) for row in session.execute(select(*columns))),
        before=frozenset(before),
    )


def was_set_aside() -> Any:
    """The queue rows of the pages the score set aside, as a condition for a query."""
    return and_(IngestUrl.status == "skipped", IngestUrl.error.like(f"{ASIDE}%"))


def is_set_aside(status: str | None, error: str | None) -> bool:
    """The same question of a row already in hand."""
    return status == "skipped" and (error or "").startswith(ASIDE)


def nearest_aside(session: Session) -> list[tuple[int, str | None, str]]:
    """(score out of 100, headline, address) of every page set aside, highest score first:
    the likeliest to have been worth the read, for a person to look over."""
    found = []
    for title, url, error in session.execute(
        select(IngestUrl.title, IngestUrl.url, IngestUrl.error).where(was_set_aside())
    ):
        score = re.match(r"\d+", error.removeprefix(ASIDE))
        found.append((int(score.group()) if score else 0, title, url))
    return sorted(found, key=lambda page: (-page[0], page[2]))


def put_back(session: Session) -> int:
    """Queue again every page the score set aside, and keep it from doing so twice."""
    rows = list(session.scalars(select(IngestUrl).where(was_set_aside())))
    for row in rows:
        row.status, row.error = PENDING_URL_STATUS, PUT_BACK
    return len(rows)


def headline_ranks(session: Session, rows: Iterable[IngestUrl]) -> dict[int, float]:
    """Queue row -> how promising its headline and address look; {} when nothing can say.

    It only orders the queue inside its classes, so being wrong costs nothing. Over five
    weeks of news reads the first half of a night, best headline first, held 76% of the
    pages that added something; newest first, which it replaces, held 42%.
    """
    from tracker import labels
    from tracker.config import get_settings

    db_path = labels.db_path_of(session)
    model = load(db_path) if db_path is not None and get_settings().page_score else None
    if model is None:
        return {}
    rows = list(rows)
    ranks = model.headline.ranks([headline_terms(r.title, r.url) for r in rows])
    return {row.id: rank for row, rank in zip(rows, ranks, strict=True)}


# --- the log ----------------------------------------------------------------------------


def page_id(url: str) -> str:
    """A page's name in the log: the hash its text is cached under."""
    return hashlib.sha1(url.encode("utf-8"), usedforsecurity=False).hexdigest()


def log_path(db_path: Path | str) -> Path:
    return Path(db_path).parent / "runs" / LOG


def append(db_path: Path | str, lines: Iterable[dict[str, Any]]) -> None:
    """Add lines to the log. A log that cannot be written costs evidence, not the crawl."""
    try:
        path = log_path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.writelines(json.dumps(line, separators=(",", ":")) + "\n" for line in lines)
    except OSError as exc:
        log.warning("page score: could not write %s: %s", LOG, exc)


def read_log(db_path: Path | str) -> list[dict[str, Any]]:
    """The log, one line a page and night: a later line adds to an earlier one, which is how
    what a read gave, filed when the night closes, joins its decision."""
    path = log_path(db_path)
    if not path.is_file():
        return []
    out: dict[tuple[str, str], dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for raw in handle:
            try:
                line = json.loads(raw)
                out.setdefault((line["night"], line["page"]), {}).update(line)
            except (ValueError, KeyError, TypeError):  # a line a crash cut short
                continue
    return [line for line in out.values() if "score" in line]


# --- what a read gave -------------------------------------------------------------------


def gave(session: Session) -> dict[str, str]:
    """url -> what its read gave, as the database stands now, for every page read.

    :data:`CAMPUS` when it is the first citation of a campus, :data:`FIGURE` when it is the
    only one behind a stored figure, :data:`SAME` when it named a campus and did neither,
    :data:`NOTHING` when it named none. From the database rather than noted as the page was
    read, because the duplicate passes later the same night fold some of the campuses a
    crawl opens into ones already held, and those were never new.
    """
    behind: dict[tuple[Any, ...], set[int]] = defaultdict(set)
    for project_id, entity, key, name, source_id in session.execute(
        select(Fact.project_id, Fact.entity, Fact.entity_key, Fact.field, Fact.source_id).where(
            Fact.held == 1, Fact.source_id.is_not(None), Fact.field.in_(_FIGURES)
        )
    ):
        behind[(project_id, entity, key, name)].add(source_id)
    alone = {next(iter(ids)) for ids in behind.values() if len(ids) == 1}
    first = set(
        session.scalars(
            select(func.min(Source.id))
            .where(or_(Source.extractor.is_(None), Source.extractor.not_like("derived%")))
            .group_by(Source.project_id)
        )
    )
    best: dict[str, str] = {}
    for source_id, url in session.execute(select(Source.id, Source.url)):
        if source_id in first:
            best[url] = CAMPUS
        elif source_id in alone:
            best.setdefault(url, FIGURE)
    reads = select(IngestUrl.url, IngestUrl.status).where(
        IngestUrl.status.in_(("ok", "no_project"))
    )
    return {
        url: NOTHING if status == "no_project" else best.get(url, SAME)
        for url, status in session.execute(reads)
    }


# --- what skipping costs, and the cut ---------------------------------------------------


@dataclass(frozen=True)
class Loss:
    """The share of useful pages a cut costs: the estimate and both ends of its interval."""

    share: float
    low: float
    high: float
    #: Low-scoring pages really read that it rests on, faded.
    reads: float


def _gamma(shape: float, rate: float, p: float) -> float:
    """The `p` quantile of a gamma distribution, by Wilson and Hilferty's approximation."""
    z = NormalDist().inv_cdf(p)
    root = max(0.0, 1 - 1 / (9 * shape) + z / (3 * math.sqrt(shape)))
    return shape * root**3 / rate


def loss(lines: Iterable[dict[str, Any]], cut: float, *, today: dt.date) -> Loss | None:
    """What setting aside the pages under `cut` costs, from the pages under it that were read.

    Night by night, the share of the low-scoring pages that proved useful, each read weighed
    by one over its chance of being read (`p`), so one page in twenty stands for twenty.
    The nights are averaged by how many low-scoring pages each really read -- about fifty
    before the gate, three after -- fading by half every :data:`HALF_LIFE_DAYS` days. That
    share, times the pages set aside, over all the useful pages, is the loss; the interval is
    that of a count, because useful pages this rare come one at a time.

    None when nothing under the cut was read, or nothing useful was read at all.
    """
    nights: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for line in lines:
        nights[line["night"]].append(line)
    reads = hits = under = useful = 0.0
    for night, pages in nights.items():
        fade = 0.5 ** (max(0, (today - dt.date.fromisoformat(night)).days) / HALF_LIFE_DAYS)
        low = [p for p in pages if p["score"] < cut and not p["why"]]
        under += fade * len(low)
        useful += fade * sum(1 / p["p"] for p in pages if p["gave"] in USEFUL)
        weights = [1 / p["p"] for p in low if p["gave"]]
        if weights:
            count = sum(weights) ** 2 / sum(w * w for w in weights)
            found = sum(1 / p["p"] for p in low if p["gave"] in USEFUL) / sum(weights)
            reads += fade * count
            hits += fade * count * found
    if not reads or not useful:
        return None
    skipped = under * (1 - 1 / SAMPLE_ONE_IN) / useful
    low_end, high_end = (skipped * _gamma(hits + 0.5, reads, p) for p in (TAIL, 1 - TAIL))
    return Loss(skipped * hits / reads, low_end, high_end, reads)


@dataclass(frozen=True)
class Move:
    """One night's step of the cut, and why."""

    before: float
    after: float
    why: str
    loss: Loss | None = None


def tune(lines: Sequence[dict[str, Any]], cut: float, *, today: dt.date) -> Move:
    """One step of the cut: down when the loss may be over the limit, up when there is room."""
    here = loss(lines, cut, today=today)
    if here is None:
        return Move(cut, cut, "no page under it has been read yet")
    if here.high > LIMIT:
        lower = max(LOWEST, round(cut - STEP_DOWN, 2))
        why = f"the loss may be over {LIMIT:.0%}"
        return Move(cut, lower, why if lower < cut else f"{why}, and it goes no lower", here)
    higher = min(HIGHEST, round(cut + STEP_UP, 2))
    if higher <= cut:
        return Move(cut, cut, "it goes no higher", here)
    there = loss(lines, higher, today=today)
    if there is not None and there.high <= LIMIT:
        return Move(cut, higher, f"{higher:.0%} should still lose under {LIMIT:.0%}", here)
    return Move(cut, cut, f"{higher:.0%} might lose over {LIMIT:.0%}", here)


def start_cut(lines: Sequence[dict[str, Any]], *, today: dt.date) -> float:
    """Where the back-test starts the cut: up from the lowest while there is room."""
    cut = LOWEST
    while (move := tune(lines, cut, today=today)).after > cut:
        cut = move.after
    return cut


def _cut_file(db_path: Path | str) -> dict[str, Any]:
    try:
        held = json.loads((_models(db_path) / CUT).read_text(encoding="utf-8"))
        return {"cut": float(held["cut"]), "night": str(held["night"]), "why": str(held["why"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def cut_of(db_path: Path | str, model: Model) -> float:
    """The share of pages set aside tonight: where the last night left it, else the start."""
    cut = _cut_file(db_path).get("cut", model.about.get("start", LOWEST))
    return min(HIGHEST, max(LOWEST, cut))


# --- training ---------------------------------------------------------------------------


@dataclass
class Read:
    """One past page: when it was first read, what it gave, and how much it counts for."""

    url: str
    title: str | None
    night: dt.date
    #: Read by the news step, not by a search pass for one campus.
    news: bool
    #: "" for a page the score set aside, which nobody read.
    gave: str
    weight: float = 1.0
    page: Any = None
    headline: Any = None


def past_reads(session: Session, cache_dir: Path, *, db_path: Path | str) -> list[Read]:
    """Every page read, or set aside by the score, whose text is saved, oldest first.

    A page tried once is dated by the try, any other by when it was first seen, because a
    re-read moves the date of the last try. A page read only because the sample drew it
    counts for twenty, so what is skipped does not teach the next model that every
    low-scoring page is dull.
    """
    from tracker.ingest.fetch import cache_path

    drawn = {line["page"]: line["p"] for line in read_log(db_path) if line["action"] == "sample"}
    outcome = gave(session)
    out = []
    for row in session.execute(
        select(
            IngestUrl.url,
            IngestUrl.title,
            IngestUrl.feed,
            IngestUrl.attempts,
            IngestUrl.first_seen_at,
            IngestUrl.last_tried_at,
        ).where(or_(IngestUrl.status.in_(("ok", "no_project")), was_set_aside()))
    ):
        if not cache_path(row.url, cache_dir).is_file():
            continue
        out.append(
            Read(
                row.url,
                row.title,
                (row.last_tried_at if (row.attempts or 0) <= 1 else row.first_seen_at).date(),
                not (row.feed or "").startswith("enrich"),
                outcome.get(row.url, ""),
                1 / drawn.get(page_id(row.url), 1.0),
            )
        )
    out.sort(key=lambda r: (r.night, r.url))
    return out


def _with_terms(reads: Iterable[Read], cache_dir: Path) -> None:
    """Fill in each page's terms, once: a back-test fits the same pages five times."""
    from tracker.ingest.fetch import cache_path

    np = _numpy()
    for read in reads:
        if read.page is None:
            text = cache_path(read.url, cache_dir).read_text(encoding="utf-8", errors="replace")
            read.page = _packed(np, page_terms(read.title, read.url, text))
            read.headline = _packed(np, headline_terms(read.title, read.url))


def _news(reads: Sequence[Read], first: dt.date, last: dt.date) -> list[Read]:
    return [r for r in reads if r.news and first <= r.night <= last]


def _fit_to(
    reads: Sequence[Read], last: dt.date, cache_dir: Path
) -> tuple[Model, list[Read]] | None:
    """A model of the reads before the week that ends on `last`, ranked against that week's
    news pages, and those pages; None when there is too little to fit or to rank against."""
    since = last - dt.timedelta(days=HELD_OUT_DAYS - 1)
    learn = [r for r in reads if r.night < since and r.gave][-SAMPLE:]
    held = _news(reads, since, last)
    if len(learn) < MIN_READS or len(held) < MIN_HELD_OUT:
        return None
    if not all(0 < sum(hit) < len(learn) for hit in _kinds(learn)):
        return None
    _with_terms(learn, cache_dir)
    _with_terms(held, cache_dir)
    page = fit(
        [r.page for r in learn],
        [r.gave for r in learn],
        [r.weight for r in learn],
        [r.page for r in held],
    )
    # The headline is asked about where every page has one, so it learns from pages that
    # did: a search pass's finds carry none.
    titled = [r for r in learn if r.title and r.news]
    if not all(0 < sum(hit) < len(titled) for hit in _kinds(titled)):
        titled = learn
    headline = fit(
        [r.headline for r in titled],
        [r.gave for r in titled],
        [r.weight for r in titled],
        [r.headline for r in held],
        steps=(80, 60),
        l2=(5e-4, 2e-3),
    )
    about = {
        "fitted": utcnow().date().isoformat(),
        "reads": len(learn),
        "from": learn[0].night.isoformat(),
        "to": learn[-1].night.isoformat(),
        "held_out": f"{since.isoformat()} to {last.isoformat()}",
        "held_out_pages": len(held),
    }
    return Model(page, headline, about), held


def _kinds(reads: Sequence[Read]) -> tuple[list[bool], list[bool]]:
    return [r.gave == NOTHING for r in reads], [r.gave in USEFUL for r in reads]


def scores(model: Model, held: Sequence[Read]) -> dict[str, float]:
    """How well a model ranks held-out pages: the chance it puts an empty one below one that
    named a campus, and a useful one above one that added nothing."""
    read = [r for r in held if r.gave]
    ranks = model.page.ranks([r.page for r in read])
    empty, adds = _kinds(read)
    weight = [r.weight for r in read]
    return {
        "nothing": round(auc(empty, [-s for s in ranks], weight) or 0.0, 3),
        "adds": round(auc(adds, ranks, weight) or 0.0, 3),
    }


def _rows_as_of(session: Session, cache_dir: Path) -> Callable[[Read], str]:
    """The new-campus rule as it would have answered on the night a page was read, with only
    the campuses held that evening. Without it the back-test charges the cut for pages the
    rule would have kept, and starts it at 17 where 21 is right (launched 2026-12-15)."""
    from tracker.ingest.fetch import cache_path

    columns = (Project.created_at, Project.name, Project.company, Project.city, Project.county)
    rows = session.execute(select(*columns)).all()

    @lru_cache(maxsize=1)
    def held(night: dt.date) -> Held:
        return Held(Campus(*row[1:]) for row in rows if row[0].date() < night)

    def why(read: Read) -> str:
        text = cache_path(read.url, cache_dir).read_text(encoding="utf-8", errors="replace")
        return held(read.night).new_campus(read.title, text)

    return why


def backtest(
    reads: Sequence[Read], cache_dir: Path, why: Callable[[Read], str]
) -> list[dict[str, Any]]:
    """The last weeks as the gate would have judged them, as log lines: each week's news
    pages under a model fitted before that week, and `why`, the rule that keeps one."""
    lines: list[dict[str, Any]] = []
    for back in range(BACKTEST_WEEKS, 0, -1):
        last = reads[-1].night - dt.timedelta(days=HELD_OUT_DAYS * (back - 1))
        first = last - dt.timedelta(days=HELD_OUT_DAYS - 1)
        fitted = _fit_to(reads, first - dt.timedelta(days=1), cache_dir)
        week = [r for r in _news(reads, first, last) if r.gave]
        if fitted is None or not week:
            continue
        _with_terms(week, cache_dir)
        ranks = fitted[0].page.ranks([r.page for r in week])
        lines += [
            {
                "night": r.night.isoformat(),
                "page": page_id(r.url),
                "by": "back-test",
                "score": round(rank, 4),
                "cut": 0.0,
                "action": "read",
                "p": 1 / r.weight,
                "why": why(r) if rank < HIGHEST else "",
                "gave": r.gave,
            }
            for r, rank in zip(week, ranks, strict=True)
        ]
    return lines


def train(session: Session, db_path: Path | str, cache_dir: Path) -> dict[str, Any]:
    """Fit a model on the newest reads, and put it in use if it is at least as good.

    Measured on the newest week, which neither model has seen: the one in use was fitted
    before it. Their two scores added decide, and the one in use stays when it is better,
    marked as tried so that the next fit is a week away and not tomorrow. The first model
    has nothing to beat; it opens the log with the back-test, which also sets the cut it
    starts from.
    """
    if _numpy() is None:
        return {"kept": "none: numpy is not installed (the `head` extra)"}
    reads = past_reads(session, cache_dir, db_path=db_path)
    fitted = _fit_to(reads, reads[-1].night, cache_dir) if reads else None
    if fitted is None:
        return {
            "kept": f"none: {len(reads)} page(s) read and saved, and a fit needs {MIN_READS} "
            f"and a week of {MIN_HELD_OUT} news pages after them"
        }
    model, held = fitted
    model.about.update(scores(model, held))
    in_use = load(db_path)
    if in_use is None:
        lines = backtest(reads, cache_dir, _rows_as_of(session, cache_dir))
        model.about["start"] = start_cut(lines, today=reads[-1].night)
        append(db_path, lines)
        save(db_path, model)
        return {**model.about, "backtest": len(lines), "kept": "the new one"}
    before = scores(in_use, held)
    model.about["start"] = in_use.about.get("start", LOWEST)
    better = model.about["nothing"] + model.about["adds"] >= before["nothing"] + before["adds"]
    tried = {**in_use.about, "tried": model.about["fitted"]}
    save(db_path, model if better else replace(in_use, about=tried))
    return {
        **model.about,
        "before": before,
        "kept": "the new one" if better else "the one in use, which is better",
    }


def due(db_path: Path | str, *, today: dt.date | None = None) -> bool:
    """Whether a model is to be fitted: none is in use, or the last fit is a week old,
    whichever model it left in use."""
    if _numpy() is None:
        return False
    model = load(db_path)
    if model is None:
        return True
    last = model.about.get("tried", model.about["fitted"])
    return ((today or utcnow().date()) - dt.date.fromisoformat(last)).days >= RETRAIN_DAYS


# --- the night's end --------------------------------------------------------------------


def by_night(lines: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each night the gate judged pages: how many it judged, set aside, read as the sample
    and kept by a rule, and the cut. Oldest first; the back-test's nights had no gate."""
    nights: dict[str, dict[str, Any]] = {}
    for line in sorted((x for x in lines if x["cut"]), key=lambda x: x["night"]):
        night = nights.setdefault(
            line["night"],
            {"night": line["night"], "judged": 0, "aside": 0, "sampled": 0, "kept": 0},
        )
        night["judged"] += 1
        night["aside"] += line["action"] == "aside"
        night["sampled"] += line["action"] == "sample"
        night["kept"] += bool(line["why"]) and line["score"] < line["cut"]
        night["cut"] = line["cut"]
    return list(nights.values())


@dataclass
class Night:
    """What the score did tonight, for the morning's lines."""

    judged: int = 0
    aside: int = 0
    sampled: int = 0
    kept: int = 0
    #: Yuan not spent, or None when no ledger says what a read cost.
    saved: float | None = None
    move: Move | None = None


def _read_price(ledger: Path | None) -> dict[str, float]:
    """Who read -> what one page cost there tonight, from the spend ledger."""
    from tracker import spend

    paid: dict[str, list[float]] = defaultdict(list)
    for call in spend.read(ledger) if ledger else []:
        if call.model in (spend.SEARCH_MODEL, spend.FETCH_MODEL):
            continue
        by = next((b for b in ("ingest queue", "enrich", "sync") if call.command.startswith(b)), "")
        if by and call.stage in ("", "extract"):
            paid[by].append(spend.total([call]))
    return {by: sum(costs) / len(costs) for by, costs in paid.items()}


def close_night(
    session: Session,
    db_path: Path | str,
    *,
    ledger: Path | None = None,
    today: dt.date | None = None,
) -> Night | None:
    """File what the last nights' reads gave, then move the cut one step.

    The outcomes wait for the night's end because the passes after the crawl settle them: a
    campus opened at seven can be folded into another by nine. Reads of the last three
    nights still without one are tried again, for a night that died before this ran. None
    when there is no model, so nothing was decided.
    """
    model = load(db_path)
    if model is None:
        return None
    today = today or utcnow().date()
    lines = read_log(db_path)
    since = (today - dt.timedelta(days=2)).isoformat()
    waiting = [
        line
        for line in lines
        if line["night"] >= since and not line["gave"] and line["action"] != "aside"
    ]
    if waiting:
        outcome = {page_id(url): what for url, what in gave(session).items()}
        for line in waiting:
            line["gave"] = outcome.get(line["page"], "")
        kept = ("night", "page", "gave")
        append(db_path, [{k: line[k] for k in kept} for line in waiting if line["gave"]])

    tonight = [line for line in lines if line["night"] == today.isoformat()]
    counted = by_night(tonight)
    if not counted:
        return Night()
    price = _read_price(ledger)
    spared = [price.get(line["by"], 0.0) for line in tonight if line["action"] == "aside"]
    night = Night(
        **{k: counted[0][k] for k in ("judged", "aside", "sampled", "kept")},
        saved=EMPTY_PRICE * sum(spared) if price else None,
    )
    # One step a night, however often this runs, and none on a night that judged nothing.
    if _cut_file(db_path).get("night") != today.isoformat():
        night.move = tune(lines, cut_of(db_path, model), today=today)
        said = {"cut": night.move.after, "night": today.isoformat(), "why": night.move.why}
        _replace(_models(db_path) / CUT, lambda handle: handle.write(json.dumps(said).encode()))
    return night


__all__ = [
    "ASIDE",
    "HIGHEST",
    "LIMIT",
    "LOWEST",
    "PUT_BACK",
    "SAMPLE_ONE_IN",
    "Campus",
    "Decision",
    "Gate",
    "Held",
    "Loss",
    "Model",
    "Move",
    "Night",
    "Scorer",
    "by_night",
    "close_night",
    "cut_of",
    "due",
    "gate",
    "gave",
    "headline_ranks",
    "is_set_aside",
    "load",
    "loss",
    "names_row",
    "nearest_aside",
    "put_back",
    "read_log",
    "sampled",
    "train",
    "tune",
    "was_set_aside",
]
