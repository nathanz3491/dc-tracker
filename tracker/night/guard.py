"""The accuracy check: did tonight make anything worse? Read-only, free.

Every count the loop moves — rows below T2, findings, duplicate groups — can be bought
with wrong values: a figure with a real quote from the wrong campus fills a field as
well as the right one does. So a night is also judged on three things counts cannot see:

* **the answer key** — of the verified answers, how many the night turned right and
  how many it turned from right to something else (`tracker.answer_key.compare`
  against the snapshot taken before round 1);
* **flip-backs** — values the night set back to what they were a week ago, undoing a
  change some night in between made. One of the two changes was wrong, and nothing here
  says which: a field filled again is as often a correction as a damage;
* **nothing behind it** — values the night set that no citation, obstacle or tranche
  states (`tracker.changes`, the morning report's "NOTHING" lines).

A directed night that loses two or more answers net is handed back to the fixed
schedule (`tracker.overnight`); every night's report prints the check. Only the answer
key counts toward that: the other two are for a reader to look into.

**Each item says when the value now held was read** (`Item.read_at`): when the page behind
it was last read, if that was tonight and what it says about the field is new since the
night began. The night matches it to the step that was running then, so the director is
told which step moved an answer. On 2026-11-06 it was told only "1 stopped being right",
blamed the rulings, and ran six logic findings all night; the answer had been moved by
the news read, which no director chooses. A value with no such page was moved by a
ruling, a merge or a re-derive.

**Last read, not first downloaded**, since 2026-12-24. A page on file that is read again
keeps the date it was first fetched, so the step that read it was never named. Of the ten
answers that stopped being right between 12-16 and 12-23, two could be put to a step by
the first date and all ten by the last; the pause of a search pass that loses an answer
goes by the same time (`overnight.Night.watch_accuracy`) and was as blind. **And only when
the statement is new**: a visit that finds a page unchanged moves the same clock and
writes nothing, and a search pass visits every citation of the rows it works, so it would
be blamed for what a ruling did to them. Of the 531 values that changed that week with a
page behind them, 31 were like that. **A page first fetched tonight goes by that time**:
its first reading wrote what it says, and a later step that only visits it moves the last
read alone. Of the 20 new citations two steps touched from 12-20 to 12-22, the step that
fetched the page had written 18, six of them the news with a search pass coming by after.

**A field the key says to leave empty that is filled is not a lost answer** (`Item.kind`
`filled`). Such an answer holds only until some source states the field, and this check
cannot tell whether one just has: the fill may be wrong, or the key out of date. It is
counted and listed like any other, but it does not pause a search pass: six of the ten
were of this kind, and one of them, a 2029 online date for #1427, is probably real.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

#: Answers lost net (stopped being right, less became right) that end a directed night.
NET_LOSS_STOPS: Final = 2
#: How old the snapshot a flip-back is measured against should be.
WEEK: Final = dt.timedelta(days=7)


@dataclass(frozen=True)
class Item:
    """One thing the check found, and when the value now held was read."""

    project_id: int
    field: str
    #: lost (an answer stopped being right), filled (a field the key says to leave empty
    #: was given a value), gained, flip (back to a week ago), unbacked.
    kind: str
    text: str
    #: When the page now behind the value was read (naive UTC), if tonight.
    read_at: dt.datetime | None = None


@dataclass
class GuardResult:
    became_right: int = 0
    stopped_right: int = 0
    answers: int = 0
    flipped_back: int = 0
    unbacked: int = 0
    #: One short line per item, for the report and the director.
    detail: list[str] = field(default_factory=list)
    #: The snapshot flip-backs were measured against, or "" when there was none.
    week: str = ""
    items: list[Item] = field(default_factory=list)

    def add(self, item: Item) -> None:
        self.items.append(item)
        self.detail.append(item.text)

    @property
    def net_loss(self) -> int:
        return self.stopped_right - self.became_right

    @property
    def worse(self) -> bool:
        return self.net_loss >= NET_LOSS_STOPS

    def summary(self) -> str:
        week = (
            f"{self.flipped_back} value(s) set back to a week ago"
            if self.week
            else "no week-old snapshot"
        )
        return (
            f"answer key: {self.became_right} became right, {self.stopped_right} stopped being "
            f"right (of {self.answers}); {week}; {self.unbacked} value(s) with nothing behind them"
        )

    def as_json(self) -> dict:
        return {
            "became_right": self.became_right,
            "stopped_right": self.stopped_right,
            "answers": self.answers,
            "flipped_back": self.flipped_back,
            "unbacked": self.unbacked,
            "net_loss": self.net_loss,
            "week": self.week,
            "detail": self.detail[:40],
            "items": [
                {**vars(i), "read_at": i.read_at.isoformat() if i.read_at else None}
                for i in self.items[:40]
            ],
        }


def week_old(backups: Path, now: dt.datetime) -> Path | None:
    """The nightly snapshot nearest seven days before `now`, at least six days old."""
    from tracker import snapshots

    best: tuple[float, Path] | None = None
    for path in snapshots.nightly(backups):
        age = now.replace(tzinfo=None) - snapshots.taken(path)
        if age < dt.timedelta(days=6):
            continue
        distance = abs((age - WEEK).total_seconds())
        if best is None or distance < best[0]:
            best = (distance, path)
    return best[1] if best else None


def _statement(source: Any, field_name: str) -> tuple[Any, Any, Any]:
    """What one reading of a page wrote about a field: the value, its sentence, and why it
    is unconfirmed. Not a ruling made on it since, which no reading writes."""
    from tracker.upsert import DECIDED_REASONS

    def said(raw: str | None) -> Any:
        try:
            found = json.loads(raw or "{}")
        except ValueError:
            return None
        return found.get(field_name) if isinstance(found, dict) else None

    why = said(source.unconfirmed_reasons)
    return said(source.claims), said(source.quotes), None if why in DECIDED_REASONS else why


def _read_at(
    session: Any, then: Any, project_id: int, field_name: str, since: dt.datetime | None
) -> dt.datetime | None:
    """When the page now behind a value was read, if that was at or after `since` and it did
    not already say the same in `then`, the database as the night began: its first download
    when that was tonight too, else its last read."""
    from sqlalchemy import select

    from tracker import changes, expiry
    from tracker.models import Project, Source

    project = session.get(Project, project_id)
    if project is None or getattr(project, field_name, None) is None:
        return None
    url = changes.backing(project, field_name).url
    source = next((s for s in project.sources if s.url == url), None) if url else None
    if source is None:
        return None
    read = expiry.last_reads(session, [source]).get(source.id)
    if read is None or (since is not None and read < since):
        return None
    before = then.execute(
        select(Source.claims, Source.quotes, Source.unconfirmed_reasons).where(
            Source.project_id == project_id, Source.url == url
        )
    ).first()
    if before is not None and _statement(before, field_name) == _statement(source, field_name):
        return None
    if since is not None and source.fetched_at >= since:
        return source.fetched_at
    return read


def _flip_text(project_id: int, name: str, now: Any, middle: Any) -> str:
    """A flip-back, said by which way it went.

    "back to 1000000000 after None" read as damage to the director on 2026-11-08: it
    counted two of these as answers lost and stopped the night with 361 searches left.
    That one was a figure found again. Neither direction is a loss by itself.
    """
    if middle is None:
        return f"#{project_id} {name}: filled again with {now!r}, its value a week ago"
    if now is None:
        return f"#{project_id} {name}: emptied again, as a week ago ({middle!r} in between)"
    return f"#{project_id} {name}: back to {now!r} after {middle!r}"


def check(
    db: Path, before: Path, week: Path | None = None, *, since: dt.datetime | None = None
) -> GuardResult:
    """Score the database against `before` (tonight's first snapshot) and `week`.

    `since` is when the night began (naive UTC): a page read after it is tonight's.
    Without it, every page behind a moved value counts as tonight's.
    """
    from tracker import snapshots

    with snapshots.opened(before) as start:
        return _check(db, start, week, since)


def _check(db: Path, before: Path, week: Path | None, since: dt.datetime | None) -> GuardResult:
    """:func:`check`, on a snapshot SQLite can open."""
    from sqlalchemy import select

    from tracker import answer_key, changes
    from tracker.db import make_engine, open_db, session_scope
    from tracker.models import Project

    out = GuardResult(week=week.name if week else "")
    # The snapshot as a file: one from before the newest migration is read all the same.
    engine, first = open_db(db), make_engine(before, readonly=True)
    try:
        with (
            session_scope(engine, commit=False) as session,
            session_scope(first, commit=False) as then,
        ):
            rows = answer_key.snapshot_rows(before)
            moved = answer_key.compare(session, rows)
            out.answers = answer_key.score(session).total.judged
            for m in moved:
                if m.now == "right":
                    out.became_right += 1
                    kind, text = "gained", f"#{m.project_id} {m.field}: now right ({m.now_value!r})"
                elif m.was == "right":
                    out.stopped_right += 1
                    kind = "lost" if m.was_value is not None else "filled"
                    text = (
                        f"#{m.project_id} {m.field}: was right ({m.was_value!r}), "
                        f"now {m.now} ({m.now_value!r})"
                    )
                else:
                    continue
                read = _read_at(session, then, m.project_id, m.field, since)
                out.add(Item(m.project_id, m.field, kind, text, read))

            diff = changes.diff(before, session)
            for c in diff.values:
                if c.after is not None and not (c.quote or c.url or c.via or c.derived):
                    out.unbacked += 1
                    text = f"#{c.project_id} {c.field}: {c.before!r} -> {c.after!r} with nothing behind it"
                    out.add(Item(c.project_id, c.field, "unbacked", text))

            if week is not None:
                week_ago = changes._snapshot_rows(week)
                start = changes._snapshot_rows(before)
                for project in session.scalars(select(Project)):
                    old, mid = week_ago.get(project.id), start.get(project.id)
                    if old is None or mid is None:
                        continue
                    if old.dedup_key != project.dedup_key or mid.dedup_key != project.dedup_key:
                        continue
                    for name in changes.FIELDS:
                        was = changes._norm(getattr(old, name))
                        middle = changes._norm(getattr(mid, name))
                        now = changes._norm(getattr(project, name))
                        if middle != now and now == was and was != middle:
                            out.flipped_back += 1
                            text = _flip_text(project.id, name, now, middle)
                            read = _read_at(session, then, project.id, name, since)
                            out.add(Item(project.id, name, "flip", text, read))
    finally:
        engine.dispose()
        first.dispose()
    return out


__all__ = ["NET_LOSS_STOPS", "WEEK", "GuardResult", "Item", "check", "week_old"]
