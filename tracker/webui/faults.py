"""A console page that cannot be built, or campuses shown with a part missing: noticed,
and told once.

From 2026-12-18 to 12-23 the Projects page failed for every reader. A campus among its
first thirty held a date where a note expected money, the row could not be built, and a
page of the table was built whole or not at all. The console's own background rebuild met
the same error after every change to the data and wrote it to a log nobody reads
(`webui/warm.py`).

Two rules since. **A part that fails costs its campus that part**, never the row or the
page: `dataset` builds each part under :func:`part`, the row says what it lacks
(`short`), and the log says which campus and why. **And whatever could not be built is
written down where a person looks.** It is kept in `status.db`, with the status page's
checks and for the same reason: the console never waits on the nightly loop to write
there, and the night's own process can read it. From there it reaches

* the administrators, by email, once per fault and not once per rebuild
  (`mailwatch.Watchdog`);
* the Admin page, for as long as it lasts, and the public status page when a whole page
  cannot be shown;
* the night's report, every morning until it is mended (`overnight.Night.brief`).

A fault is one page, or one part, that fails. It is open from the first failure to the
first rebuild that works. The pages nobody rebuilds ahead of a reader — Updates, Monitor,
a company's — are known to be broken only when a reader's request fails, so such a fault
stands for a day after it was last met.

A database busy for a moment is not a fault. The rebuild says nothing until a page has
failed twice running, and a reader's request that met one is not written down. Nor is a
database error ever one campus's trouble, so :func:`part` lets it through and the page
fails as it always did.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import sqlite3
import traceback
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, object_session

from tracker.config import package_root

if TYPE_CHECKING:  # a row is built without the mailer or the nightly loop's module
    from tracker.notify import Problem
    from tracker.webui.statussite import Fault, Store

log = logging.getLogger(__name__)

#: `Session.info` key: what `part` could not build in this session, for `Faults.short`.
_SHORT: Final = "tracker.webui.short"

#: The page a campus's row belongs to, whichever route was building it.
PROJECTS: Final = "projects table"

#: What the background rebuild calls each page (`server.serve`), and the view a reader
#: knows it by. "" is the index every view loads before it can draw anything.
_VIEW: Final[dict[str, str]] = {
    "dataset": "",
    "capex": "Capex",
    "map": "Map",
    "publishers": "Sources",
    "articles": "Sources",
    "rules": "Rules",
    "watchlist index": "Monitor",
    PROJECTS: "Projects",
    # What a reader's request asked for, where the address does not say it.
    "/api/dataset": "",
    "/api/project": "project",
    "/api/monitor": "Monitor",
    "/api/updates": "Updates",
    "/api/company": "company",
}

#: How long a reader's failed request stands as a fault after the last one.
REQUEST_STANDS: Final = dt.timedelta(days=1)

#: As much of a request's address as says what was asked for, without which one. The
#: public API puts a campus's number in the path, and one bug met on a thousand
#: campuses is one fault, and one email.
_ASKED: Final = re.compile(r"(?:/api/v1|/api|/v1)?/[^/]*")

#: Campuses named in an email or a report line before "and N more".
NAMED: Final[int] = 12


# --- building a row a part at a time ----------------------------------------------


@dataclass(frozen=True)
class _Short:
    project_id: int
    part: str
    said: str


def describe(exc: BaseException) -> str:
    """The error, and the function of ours it was raised in: enough to find it by.

    On one line, as the night's report prints it. A database error quotes its query.
    """
    root = package_root()
    where = ""
    for frame in traceback.extract_tb(exc.__traceback__):
        path = Path(frame.filename)
        # A comprehension's or lambda's frame has no name to look for.
        if path.is_relative_to(root) and not frame.name.startswith("<"):
            where = f" in {path.stem}.{frame.name}"
    return f"{type(exc).__name__}{where}: {' '.join(str(exc).split())}"[:400]


#: The errors `lost` has given the log a traceback of. The background rebuild meets the
#: same one at every change to the data, all night, and after the first a line will do.
_logged: set[tuple[str, str]] = set()


def lost(project: Any, payload: dict[str, Any], name: str, exc: Exception) -> None:
    """Say, on the row and in the log, that `payload` is this campus without `name`."""
    said = describe(exc)
    first = (name, said) not in _logged
    _logged.add((name, said))
    log.error(
        "console: #%s is shown without %s: %s", project.id, name, said,
        exc_info=exc if first else None,
    )  # fmt: skip
    payload.setdefault("short", []).append(name)
    session = object_session(project)
    if session is not None:
        session.info.setdefault(_SHORT, []).append(_Short(project.id, name, said))


@contextmanager
def part(project: Any, payload: dict[str, Any], name: str) -> Iterator[None]:
    """Build one part of a campus's payload. If it fails, the campus goes without it.

    `name` completes "shown without …", for the reader, the log and the email. The
    caller sets what the part reads as when it is missing before it starts, since the
    page draws every key.
    """
    try:
        yield
    except SQLAlchemyError:
        raise
    except Exception as exc:
        lost(project, payload, name, exc)


# --- writing it down --------------------------------------------------------------


class Faults:
    """What this console could not build, kept in `status.db`.

    Nothing here may fail a page: a record that cannot be written is logged and lost.
    """

    def __init__(
        self, store: Store, *, clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC)
    ) -> None:
        self.store = store
        self.clock = clock

    def _write(self, write: Callable[[], None]) -> None:
        try:
            write()
        except (sqlite3.Error, OSError):
            log.exception("console: could not write down what could not be built")

    def page(self, name: str, error: BaseException | None) -> None:
        """How the background rebuild's try at a page ended; None when it was built."""
        if error is None:
            self._write(lambda: self.store.mended(self.clock(), name))
        else:
            self._write(lambda: self.store.fault(self.clock(), name, describe(error)))

    def request(self, route: str, error: Exception) -> None:
        """A reader's request that the console answered with an error."""
        now = self.clock()
        asked = _ASKED.match(route)
        page = asked[0] if asked else route
        self._write(
            lambda: self.store.fault(now, page, describe(error), until=now + REQUEST_STANDS)
        )

    def short(self, session: Session) -> None:
        """The campuses this session built without a part, if any."""
        found: list[_Short] = session.info.pop(_SHORT, [])
        by_part: dict[str, list[_Short]] = {}
        for one in found:
            by_part.setdefault(one.part, []).append(one)
        for name, those in by_part.items():
            ids = [one.project_id for one in those]
            said = those[-1].said
            self._write(
                lambda name=name, ids=ids, said=said: self.store.fault(
                    self.clock(), PROJECTS, said, part=name, campuses=ids
                )
            )

    def open(self) -> list[Fault]:
        try:
            return self.store.faults(self.clock())
        except (sqlite3.Error, OSError):
            log.exception("console: could not read what could not be built")
            return []

    def told(self, faults: Iterable[Fault]) -> None:
        """The administrators were emailed about these."""
        ids = [fault.id for fault in faults]
        self._write(lambda: self.store.told(ids, self.clock()))

    def check(self, without: Callable[[list[int]], Mapping[int, Collection[str]]]) -> None:
        """Build the campuses last shown with a part missing again; forget the mended.

        `without` builds those ids everywhere they are shown and says what each still
        lacks (`dataset.shown_without`). The background rebuild makes only the table's
        first page, so a repaired campus further down would stay on the list until a
        reader happened to scroll to it.
        """
        known = [fault for fault in self.open() if fault.part]
        if not known:
            return
        still = without(sorted({n for fault in known for n in fault.campuses}))
        for fault in known:
            left = [n for n in fault.campuses if fault.part in still.get(n, ())]
            if left != list(fault.campuses):
                self._write(
                    lambda fault=fault, left=left: self.store.mended(
                        self.clock(), fault.page, part=fault.part, left=left
                    )
                )


# --- the words --------------------------------------------------------------------


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _named(ids: Iterable[int]) -> str:
    listed = [f"#{n}" for n in ids]
    more = len(listed) - NAMED
    return ", ".join(listed[:NAMED]) + (f" and {more} more" if more > 0 else "")


def view(fault: Fault) -> str:
    """The view a reader knows the page by, or "" for the console as a whole."""
    return _VIEW.get(fault.page, fault.page)


def for_everyone(fault: Fault) -> bool:
    """Whether the page fails for every reader, as against one reader's request."""
    return not fault.part and not fault.page.startswith("/")


def title(fault: Fault) -> str:
    if fault.part:
        shown = "is" if len(fault.campuses) == 1 else "are"
        return f"{_count(len(fault.campuses), 'project')} {shown} shown without {fault.part}"
    page = f"The {view(fault)} page" if view(fault) else "The console"
    return f"{page} cannot be shown" if for_everyone(fault) else f"{page} failed for a reader"


def why(fault: Fault) -> str:
    if fault.part:
        return f"Building it failed for {_named(fault.campuses)}. The rest of each is as usual."
    if for_everyone(fault):
        return (
            "Every reader who opens it gets an error. The console tries to build it after "
            "each change to the data, and each try has failed."
        )
    return (
        f"A request for {fault.page} got an error, last at "
        f"{fault.seen_at.astimezone():%m-%d %H:%M}. It may fail for some readers or "
        "campuses and not for others."
    )


def problem(fault: Fault) -> Problem:
    """One fault as the administrators' alert says it."""
    from tracker.notify import Problem

    return Problem(
        title=title(fault),
        why=why(fault),
        fix="The error is below, and the server's log has where it was raised.",
        said=fault.said,
    )


def line(fault: Fault) -> str:
    """One line for the night's report."""
    since = f"since {fault.started_at.astimezone():%m-%d %H:%M}"
    named = f" ({_named(fault.campuses)})" if fault.part else ""
    return f"{title(fault)}{named}, {since} — {fault.said}"


def as_json(fault: Fault) -> dict[str, Any]:
    """One fault for the Admin page."""
    return {
        "id": fault.id,
        "title": title(fault),
        "why": why(fault),
        "said": fault.said,
        "since": fault.started_at.isoformat(),
        "told": fault.told_at.isoformat() if fault.told_at else None,
    }


__all__ = [
    "PROJECTS",
    "Faults",
    "as_json",
    "describe",
    "for_everyone",
    "line",
    "lost",
    "part",
    "problem",
    "title",
    "view",
    "why",
]
