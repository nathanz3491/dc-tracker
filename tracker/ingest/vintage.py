"""Which readings an edit to the extraction prompt puts out of date, and which it does not.

A reading is known by the prompt that made it, and a prompt's version is a hash of its
whole file (`tracker.prompts`). So any edit marks every page ever read as out of date.
On 2026-12-05 eight lines gave the reader one more stage to answer, "denied", and about
12,200 pages went back in line: the nightly re-read took 180 of them a night, `enrich`
re-read each chosen row's old ones as well, and eighteen nights later 11,350 were still
waiting. That was about ¥6 a night, for readings that answered "denied" on some 12 of
3,000 pages and left the verified answers where they were (199 right before, 199 after).

**An edit is usually about something a page either says or does not.** One declared in
:data:`EDITS` names that something, and a page whose text never says it would be
answered the same way, so its reading still stands. The page's own text decides, never
a sample or a guess: for "denied" the words are the ones the evidence gate accepts for
that stage, so a page without any of them could not have stored it under any prompt.

**The default is unchanged.** A version with no declared path to the current one is out
of date whole, which is right for an edit that changes how everything is read, and safe
for one nobody described. Declaring an edit is a claim about it: write what it changes,
and let the test that checks the words against the gate keep it true.

Nothing here calls a model or fetches a page.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tracker.models import IngestUrl

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Edit:
    """One edit to a prompt, and the pages it can matter to."""

    #: The version the edit produced (`Prompt.stamp`).
    after: str
    #: Whether a page's text says what the edit is about.
    concerns: Callable[[str], bool]


def _says_denied(text: str) -> bool:
    """Whether a page uses a word the evidence gate accepts for the stage "denied"."""
    from tracker.ingest.crawl import _PHASE_EVIDENCE

    low = text.lower()
    return any(word in low for word in _PHASE_EVIDENCE["denied"])


#: The version an edit replaced -> the edit. A chain is followed: a page read two
#: declared edits ago still stands when neither concerns it.
EDITS: Final[dict[str, Edit]] = {
    # 2026-12-05 (7eb2be2): the stage "denied" was added to the schema and its field
    # note. Nothing else in the prompt or the industry block changed.
    "extract-v1@2c4fc373": Edit(after="extract-v1@f49e83e1", concerns=_says_denied),
}


def edits_between(read_by: str, current: str) -> list[Edit] | None:
    """The declared edits from one version to the current one, or None when some edit
    between them is not declared and the whole reading is out of date. Empty for the
    current version itself."""
    out: list[Edit] = []
    at = read_by
    while at != current:
        edit = EDITS.get(at)
        if edit is None or edit in out:
            return None
        out.append(edit)
        at = edit.after
    return out


def stands(read_by: str | None, current: str, text: str) -> bool:
    """Whether a reading made by `read_by` is what the current prompt would answer for a
    page saying `text`: made by it, or by a version whose every edit since is about
    something the page does not say."""
    if not read_by:
        return False
    edits = edits_between(read_by, current)
    return edits is not None and not any(edit.concerns(text) for edit in edits)


@dataclass(frozen=True)
class Settled:
    """What :func:`settle` did."""

    #: Pages whose old reading still stands, now marked as read by the current prompt.
    settled: int = 0
    #: Pages an edit does concern, left in line to be read again.
    concerned: int = 0


def settle(session: Session, *, stamp: str, cache_dir: Path | None) -> Settled:
    """Mark as read by the current prompt every cited page no edit since concerns.

    Free: the stored copy of each page is read from disk, once, and the pages it settles
    leave the line for good (`ingest_url.read_by`, which `crawl.stale_by_prompt` and the
    clean tiers' "read by a superseded prompt" both go by). A page with no stored copy
    is left in line, since nothing here can say what it says; so is one any of whose
    citations was made by a version with no declared path to the current one.

    Writes through `session` and does not commit.
    """
    from tracker.ingest.fetch import cache_path
    from tracker.models import Source
    from tracker.quality import vintage

    if cache_dir is None or not any(edits_between(old, stamp) is not None for old in EDITS):
        return Settled()
    cited: dict[str, set[str]] = {}
    for url, extractor in session.execute(
        select(Source.url, Source.extractor)
        .join(IngestUrl, IngestUrl.url == Source.url)
        .where(
            Source.extractor.like("crawl:%"),
            Source.extractor.not_like(f"crawl:{stamp}:%"),
            IngestUrl.read_by.is_(None) | (IngestUrl.read_by != stamp),
        )
    ):
        cited.setdefault(url, set()).add(vintage(extractor))
    done: list[str] = []
    concerned = 0
    for url, versions in cited.items():
        if any(edits_between(version, stamp) is None for version in versions):
            continue
        try:
            text = cache_path(url, cache_dir).read_text(encoding="utf-8")
        except OSError:
            continue
        if all(stands(version, stamp, text) for version in versions):
            done.append(url)
        else:
            concerned += 1
    for i in range(0, len(done), 500):
        session.execute(
            update(IngestUrl).where(IngestUrl.url.in_(done[i : i + 500])).values(read_by=stamp)
        )
    if done:
        log.info(
            "%d page(s) read by an earlier version of the prompt still stand: no edit since "
            "is about anything they say; %d concerned page(s) stay in line",
            len(done),
            concerned,
        )
    return Settled(len(done), concerned)


__all__ = ["EDITS", "Edit", "Settled", "edits_between", "settle", "stands"]
