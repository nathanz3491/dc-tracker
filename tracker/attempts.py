"""Fields we have already gone looking for and not found, so we stop paying to re-ask.

`enrich --agent` costs ~77,000 tokens a row. Some of the fields it chases will never
be filled, because nobody published them — `expected_online` on a campus whose
operator has announced nothing beyond a groundbreaking is the ordinary case, not the
exception. Without a memory of the attempt, every run asks again, at full price, and
gets the same silence.

**The record is prose in `project.notes`, with no marker.** Not a new table. That is
this codebase's settled answer to "where does a decision about a row live", stated at
:func:`tracker.audit.settled_codes`: a column "would need a migration, would have to
be kept in step with merges, and would say less than the sentence does".
`upsert._merge_notes` is what makes it durable — operator prose carries no marker and
is the one class of line re-ingesting never regenerates or deletes, where a
`[tracker]` line would be wiped by the next crawl.

**An attempt expires when the evidence changes, and that is the whole design.**
:func:`tracker.audit.settled_codes` records what goes wrong when a decision never
expires: on Hyperion (#10) a settled code muzzled the detector on the row where it
had most recently been right. The same trap is here — "nobody published `mw_built`"
is true until an article does, and a permanent skip would never look again. So every
attempt stores the citation count and the day, and a field reopens when the row gains
a citation **published on or after the day it was last looked for**. Attempts are
capped, not final.

**Published since, not merely attached since.** Until 2026-10-28 any citation the row
gained reopened every field, and the nightly news watch attaches articles every night
— on its first look at a campus, a year of them. On the 10-28 copy of production 85
searched-out fields stood reopened: 46 by articles published before the search that
gave up on them, 13 by citations fetched no later than the day of that search, 17 by
an article published since and 9 by undated pages fetched since. An article that was
already out there when the agent searched, and that the extractor has since read
without finding the figure, is not evidence the figure became answerable. Reopening on
it cost twice over: the row fell out of T2, and the next night's T2 pass picked it
first — a field or two short — to pay for the same search again: 18 of the 50 rows it
would have chosen that night.

An undated citation counts by the day it was fetched, so a page nobody can date still
reopens a field rather than being ignored; so does any line written without a day.

**And not before a wait that grows with every empty look**, since 2026-12-24
(:data:`WAIT_DAYS`). A busy campus gets a new article every few nights, so a new
article alone reopened it every few nights: one was searched 64 times in 47 nights and
gave nothing. Of the 5,431 row passes the night's two search passes made from 11-06 to
12-22, 1,765 went to campuses whose every open field had already been looked for twice
and was inside this wait. They found 0.05 values each against 0.15 for the rest, and
the 382 that only the growing half of the wait holds back found 6 values between them.
The article that reopened the field had been read, and was silent on it. A field with
fewer than two looks never waits, so a row still owed one is always asked: the second
empty look is what settles a field as not stated (`gaps.unpublished`).

**An answer that could not be used is not an attempt, and is not asked for again the
same night.** When every fact the agent reports fails the quote check, nobody has shown
that nothing was published, so it counts toward no cap. It was not written down at all
either, and the night's next pass asked the same row again: 22 times from 2026-12-18 to
12-22, 14 of them to fail the same way and 2 to fill the field. Such a field now carries
a line of its own with the day (:func:`note_unusable`) and rests until the next one
(:func:`resting`).

Placeholder and derived citations are excluded deliberately. A Census row confirming a
county is not new testimony about a campus, and a placeholder seed URL is not
testimony at all — counting either would reopen a field on the strength of nothing,
which is the reverse of what the count is for.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Final

#: Attempts at one field before it is left alone. Two rather than one: the first may
#: have run before the row had the citations that would have answered it, and the
#: second is cheap insurance against a single bad search. Three buys nothing — by
#: then the answer is that nobody has published it.
DEFAULT_MAX_ATTEMPTS: Final[int] = 2

#: Days a field is left alone after its second empty look, whatever is published
#: meanwhile, and as many again for each empty look after that: 30, 60, 90 and on.
WAIT_DAYS: Final[int] = 30
#: The longest wait. Half a year, so a field looked for ten times is still asked about
#: twice a year rather than never: a cap that never lifts is the trap described above.
MAX_WAIT_DAYS: Final[int] = 180

#: The line this module writes and reads. Shaped after the `resolved \`code\`:` line
#: `logic.record_decision` writes, so the notes block reads as one register of
#: decisions rather than two competing formats. The leading day is optional because
#: the line is prose a person may also write; without it the field reopens on any
#: citation gained, the rule before the day was read.
_ATTEMPT: Final[re.Pattern[str]] = re.compile(
    r"(?:(?P<day>\d{4}-\d{2}-\d{2})[ \t]+\S+[ \t]+)?"
    r"found nothing for `(?P<field>[a-z][a-z0-9_]*)`: "
    r"attempt (?P<count>\d+), (?P<citations>\d+) citation"
)

#: The line for an answer that could not be used. Its own shape, so that nothing which
#: counts attempts can read it as one.
_UNUSABLE: Final[re.Pattern[str]] = re.compile(
    r"(?P<day>\d{4}-\d{2}-\d{2})[ \t]+\S+[ \t]+"
    r"gave no usable answer for `(?P<field>[a-z][a-z0-9_]*)`"
)


@dataclass(frozen=True)
class Attempt:
    """What one field cost last time, and what the row knew when it was asked."""

    field: str
    attempts: int
    #: Citations the row held when the attempt was made. Nothing gained, nothing new.
    citations: int
    #: The day of the latest attempt, or None for a line that does not say. A citation
    #: published on or after it is what reopens the field (`exhausted`).
    day: dt.date | None = None

    def waiting(self, today: dt.date, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> bool:
        """Whether it is too soon to look again, however much was published since.

        :data:`WAIT_DAYS` after the look that reached `max_attempts`, longer by as much
        for each empty look since, and at most :data:`MAX_WAIT_DAYS`. A line that does
        not say when it was written never waits.
        """
        if self.day is None:
            return False
        empty_past = self.attempts - max_attempts + 1
        return (today - self.day).days < min(WAIT_DAYS * empty_past, MAX_WAIT_DAYS)


def _evidence(project: Any) -> Iterator[Any]:
    """The citations that could actually answer a question about this project.

    The same exclusions `confidence.compute` applies, and for its reasons: a
    `derived:` row cites a real checkable document but is not testimony about the
    campus, and a `PLACEHOLDER` URL is a seed the operator has not replaced. Neither
    is evidence that a previously unanswerable field has become answerable.
    """
    from tracker.confidence import PLACEHOLDER_MARKER

    for source in getattr(project, "sources", ()):
        if not (source.extractor or "").startswith("derived:") and PLACEHOLDER_MARKER not in (
            source.url or ""
        ):
            yield source


def evidence_count(project: Any) -> int:
    """How many citations could answer a question about this project (`_evidence`)."""
    return sum(1 for _source in _evidence(project))


def _day(value: Any) -> dt.date | None:
    """The calendar day of a stored timestamp, whatever shape it arrived in."""
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def published_since(project: Any, day: dt.date | None) -> bool:
    """Whether the row cites anything that may be news since `day`.

    An article published on or after that day counts — the same day too, since a
    search may not have indexed it yet. An undated page counts when it was fetched
    *after* that day, so a page nobody can date is still treated as possibly new
    rather than ignored; not on the day itself, because the harvest that re-reads a
    row's own pages runs minutes before the agent's search and stamps them with it.
    `None` — a line that never said when it was written — is answered yes, which is
    the rule from before the day was read.
    """
    if day is None:
        return True
    for source in _evidence(project):
        published = _day(getattr(source, "published_at", None))
        if published is not None:
            if published >= day:
                return True
            continue
        fetched = _day(getattr(source, "fetched_at", None))
        if fetched is not None and fetched > day:
            return True
    return False


def attempts(project: Any) -> dict[str, Attempt]:
    """Every field this row has been asked about and the state of that asking."""
    out: dict[str, Attempt] = {}
    for found in _ATTEMPT.finditer(getattr(project, "notes", "") or ""):
        field = found["field"]
        out[field] = Attempt(
            field, int(found["count"]), int(found["citations"]), _day(found["day"])
        )
    return out


def exhausted(
    project: Any, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS, today: dt.date | None = None
) -> set[str]:
    """Fields not worth spending another call on *yet*.

    A field is exhausted once it has been asked about `max_attempts` times, and it
    stays so until its wait is over (`Attempt.waiting`) **and** the row has gained a
    citation published on or after the day of the last attempt. That keeps this a cap on
    waste rather than a permanent blind spot, without letting an old article — attached
    later by the news watch, read by the extractor and found silent on the field — undo a
    search that already looked, or a busy campus's next article buy the same look again.
    """
    if max_attempts <= 0:
        return set()
    seen = attempts(project)
    if not seen:
        return set()
    from tracker.models import utcnow

    today = today or utcnow().date()
    now = evidence_count(project)
    return {
        field
        for field, attempt in seen.items()
        if attempt.attempts >= max_attempts
        and (
            attempt.waiting(today, max_attempts=max_attempts)
            or now <= attempt.citations
            or not published_since(project, attempt.day)
        )
    }


def owed(project: Any, fields: set[str], *, max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> set[str]:
    """Those of `fields` that have not yet had their `max_attempts` looks."""
    seen = attempts(project)
    return {f for f in fields if f not in seen or seen[f].attempts < max_attempts}


def unusable_since(project: Any, day: dt.date) -> set[str]:
    """Fields the agent answered for on or after `day` with nothing that could be used."""
    return {
        found["field"]
        for found in _UNUSABLE.finditer(getattr(project, "notes", "") or "")
        if (_day(found["day"]) or dt.date.min) >= day
    }


def resting(project: Any, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> set[str]:
    """Fields not worth a call now: searched out, or answered today with nothing usable.

    What a pass leaves out of its questions. Whether a field counts as answered is
    :func:`exhausted` alone, which this must never widen: T2 reads that. A cap of 0 asks
    every time.
    """
    from tracker.models import utcnow

    if max_attempts <= 0:
        return set()
    return exhausted(project, max_attempts=max_attempts) | unusable_since(project, utcnow().date())


def asked_since(project: Any, day: dt.date) -> bool:
    """Whether any field of this row was looked for on or after `day`.

    A row asked about earlier the same night has had its search: its pages are the
    same pages, and a second pass would pay to be told the same nothing. So has one
    whose answer could not be used. A line that never said when it was written counts as
    not asked, so it does not hide a row.
    """
    return any(a.day is not None and a.day >= day for a in attempts(project).values()) or bool(
        unusable_since(project, day)
    )


def record(
    project: Any, fields: list[str] | tuple[str, ...] | set[str], *, by: str = "agent"
) -> None:
    """Note that these fields were looked for and not found.

    One line per field, rewritten rather than appended, so a field asked three times
    leaves one line saying "attempt 3" instead of three lines a reader has to count.
    The day and the citation figure are re-stamped each time: they record what was
    known at the *latest* attempt, which is what the expiry test compares against.
    """
    from tracker.models import utcnow

    if not fields:
        return
    seen = attempts(project)
    citations = evidence_count(project)
    stamp = utcnow().date()

    kept = [
        line
        for line in (getattr(project, "notes", "") or "").splitlines()
        if line.strip() and _line_field(line) not in fields
    ]
    for field in sorted(fields):
        count = seen[field].attempts + 1 if field in seen else 1
        kept.append(
            f"{stamp} {by} found nothing for `{field}`: "
            f"attempt {count}, {citations} citation(s) at the time"
        )
    project.notes = "\n".join(kept)


def note_unusable(
    project: Any, fields: list[str] | tuple[str, ...] | set[str], *, by: str = "agent"
) -> None:
    """Note that an answer about these fields could not be used, and on which day.

    One line per field, rewritten, beside the field's attempt line and never instead of
    it: the count of real looks stays what it was.
    """
    from tracker.models import utcnow

    if not fields:
        return
    kept = [
        line
        for line in (getattr(project, "notes", "") or "").splitlines()
        if line.strip() and not ((was := _UNUSABLE.search(line)) and was["field"] in fields)
    ]
    kept += [
        f"{utcnow().date()} {by} gave no usable answer for `{field}`: not counted as a look, "
        "asked again another night"
        for field in sorted(fields)
    ]
    project.notes = "\n".join(kept)


def _line_field(line: str) -> str | None:
    """The field an attempt line is about, or None for any other note. An unusable answer's
    line counts: once the field has really been looked for, it says nothing any more."""
    found = _ATTEMPT.search(line) or _UNUSABLE.search(line)
    return found["field"] if found else None


__all__ = [
    "DEFAULT_MAX_ATTEMPTS",
    "MAX_WAIT_DAYS",
    "WAIT_DAYS",
    "Attempt",
    "asked_since",
    "attempts",
    "evidence_count",
    "exhausted",
    "note_unusable",
    "owed",
    "published_since",
    "record",
    "resting",
    "unusable_since",
]
