"""The day a project was announced, when the article's own date is what says it.

"Yondr has announced plans to enter the Northern Virginia market", in an article dated
2021-06-03, was refused as an announcement date: the evidence gate wants the date in the
sentence, and a newspaper prints it above the story. The reader had it right. On the
2026-12-23 database 481 announcement dates stood refused this way, each the article's own
day or the day before, and the rows they belong to showed a later date from somebody
retelling the story, only a year, or nothing.

So such a date stands when all of these hold:

* it is the day the article was published, or the day before ("announced Thursday", in
  Friday's paper);
* the page reports rather than lists (not a directory, a wiki or a digest);
* a sentence of the page announces the project, naming its developer or its place, and does
  not say the announcement was an earlier one ("previously announced", "announced in 2021").

That sentence is what the row cites. The merge takes the earliest announcement anybody
reports, so a later article that calls an expansion "announced today" does not move a date
already known. Of the 97 dates this moved on the 12-23 copy, all read by hand, 15 were wrong,
most of them an expansion's; so the merge lets such a date fill a gap or narrow a year and
never argue (`upsert._only_where_undated`), and 50 still move, 3 of them wrongly.

Pure: text and dates in, a sentence or None out. The reader applies it as it reads a page
(`crawl.build_records`), and the nightly free step to the refusals already on file
(`backfill.regate_scope`), from the saved page.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterator
from typing import Any, Final

#: Why a date was refused, for the refusals this can answer. `listing_date` is not one: a
#: directory's own date is no announcement on any page.
ANSWERABLE: Final = frozenset({"quote_off_target", "no_quote", "quote_unverified"})

#: Words of a project being made public.
_ANNOUNCES: Final = re.compile(
    r"\b(?:announc(?:e[sd]?|ing|ements?)|unveil(?:s|ed|ing)?|reveal(?:s|ed|ing)?"
    r"|propos(?:e[sd]?|ing|als?)|today|plans?\s+(?:to|for|on)|planning\s+to"
    r"|(?:plans?|planned)\s+(?:build|develop|construct|invest)"
    r"|will\s+(?:build|develop|construct|invest|be\s+built|break\s+ground|enter)"
    r"|intends?\s+to|(?:looking|wants?|seek(?:s|ing))\s+to)\b",
    re.I,
)

#: Words that put the announcement before this article.
_EARLIER: Final = re.compile(
    r"\b(?:previously|first|originally|initially|earlier|already|once|had)\s+(?:been\s+)?"
    r"(?:announced|unveiled|revealed|proposed)\b"
    r"|\b(?:announced|unveiled|revealed|proposed)\s+(?:back\s+)?"
    r"(?:last\s+(?:year|month|week|fall|autumn|spring|summer|winter)|earlier"
    r"|in\s+(?:early\s+|late\s+|mid-?\s*)?(?:[a-z]+\s+)?(?:19|20)\d{2}"
    r"|(?:a|one|two|three|several)\s+(?:years?|months?|weeks?)\s+ago)",
    re.I,
)

#: How far into the page the announcement is looked for: past it is another story's text.
_READ: Final = 12_000
#: A headline is short and a run-on list is not a sentence.
_LENGTHS: Final = range(40, 601)
#: Markup and links, which a page's menus and related stories are made of.
_MARKUP: Final = re.compile(r"\]\(|https?://|<[a-z/]", re.I)


def _day(raw: Any) -> dt.date | None:
    if isinstance(raw, dt.datetime):
        return raw.date()
    if isinstance(raw, dt.date):
        return raw
    try:
        return dt.date.fromisoformat(str(raw)[:10]) if raw else None
    except ValueError:
        return None


def own_day(value: Any, published: Any) -> bool:
    """Whether `value` is the day the article was published, or the day before."""
    claimed, printed = _day(value), _day(published)
    return claimed is not None and printed is not None and 0 <= (printed - claimed).days <= 1


def announces(sentence: str) -> bool:
    """Whether a sentence makes a project public, and does not say it was public already."""
    return bool(_ANNOUNCES.search(sentence)) and not _EARLIER.search(sentence)


def _sentences(text: str) -> Iterator[str]:
    """The page's sentences and headlines, each exactly as printed."""
    for line in text[:_READ].splitlines():
        start = 0
        for end in re.finditer(r"[.!?](?=\s|$)", line):
            yield line[start : end.end()].strip()
            start = end.end()
        yield line[start:].strip()


def announcing_sentence(text: str, *, names: frozenset[str], company: str | None) -> str | None:
    """The page's first sentence announcing this project, or None.

    One that names both the developer and the place is preferred wherever it stands;
    failing that, the first that names either. `names` is `crawl.site_names`.
    """
    from tracker.ingest.crawl import _contains_word, _normalize_for_match

    who = (_normalize_for_match(company or "").split() or [""])[0]
    # Half the campuses are named after their developer, which places nothing.
    places = names - {who}
    either = None
    for sentence in _sentences(text):
        if len(sentence) not in _LENGTHS or _MARKUP.search(sentence) or not announces(sentence):
            continue
        plain = _normalize_for_match(sentence)
        by_place = any(_contains_word(plain, place) for place in places)
        by_company = len(who) >= 3 and _contains_word(plain, who)
        if by_place and by_company:
            return sentence
        if (by_place or by_company) and either is None:
            either = sentence
    return either


def evidence(
    value: Any,
    published: Any,
    url: str,
    text: str,
    *,
    names: frozenset[str],
    company: str | None,
    quoted: str | None = None,
) -> str | None:
    """The sentence that lets an article's own date stand as the announcement, or None.

    `quoted` is a sentence of the page the reader already filed under the date, preferred
    when it announces the project itself.
    """
    from tracker.confidence import TERTIARY_DOMAINS, registrable_domain

    if not own_day(value, published) or registrable_domain(url) in TERTIARY_DOMAINS:
        return None
    if quoted and announces(quoted):
        return quoted
    return announcing_sentence(text, names=names, company=company)


__all__ = ["ANSWERABLE", "announces", "announcing_sentence", "evidence", "own_day"]
