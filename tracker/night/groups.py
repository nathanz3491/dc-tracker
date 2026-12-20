"""Two groups of rows, so a change to the night's search passes can be measured.

Each search pass (`pipeline`, `enrich`) runs once per group, on half its rows and half
its articles. A change can then run on group A while group B keeps today's rule, and
the two are compared night by night: how much news arrived, how the provider behaved
and how the money went move both groups alike, so the difference between them is the
change's own. Comparing whole nights cannot do that. From 11-05 to 12-19 a model
planned every other night, and night-to-night noise (the fill steps found about 22
values a night, give or take 17) hid any effect it had. The two halves of a night's
rows track each other closely (a correlation of 0.81 over 29 nights), which is what
makes the comparison sharp enough to see a 25% difference within about four weeks.

A row's group is a hash of its id and the draw's salt, so it never changes while the
draw stands. A row created later is assigned the same way, and a merged row keeps the
group of the row that survives, because it keeps that row's id. The draw lives beside
the night's logs (`groups.json`) and is made the first time a night needs one; delete
the file to draw again. Redraw rarely: results are counted from the day of the draw,
and a new draw starts that count again.

**What group A tries: the ranking table.** For the first `RANK_AFTER_DAYS` days after a
draw both groups run today's rule, so their difference is chance alone: the yardstick.
From then on group A's search passes take their rows in the order of the ranking table
(`enrich --rank table`, `tracker.night.ranking`) and group B's keep today's order.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Final

#: Beside the night's logs and its step record.
FILENAME: Final = "groups.json"
GROUPS: Final = ("A", "B")

#: Days after the draw before group A's passes are ranked by the table. The first week
#: runs both groups alike and measures how far two groups drift apart by chance.
RANK_AFTER_DAYS: Final = 7
#: The groups whose search passes are ranked by the table once that week is over.
RANKED_GROUPS: Final = frozenset({"A"})


@dataclass(frozen=True)
class Draw:
    """One assignment of rows to groups: the salt that decides it, and its day."""

    salt: str
    drawn: str

    def group(self, project_id: int) -> str:
        return group_of(project_id, self.salt)

    @property
    def ranked_from(self) -> dt.date | None:
        """The first night group A's passes are ranked by the table, or None for a draw
        whose day cannot be read (then they never are)."""
        try:
            return dt.date.fromisoformat(self.drawn) + dt.timedelta(days=RANK_AFTER_DAYS)
        except ValueError:
            return None

    def ranked(self, today: dt.date) -> frozenset[str]:
        """The groups whose search passes are ranked by the table tonight."""
        start = self.ranked_from
        return RANKED_GROUPS if start is not None and today >= start else frozenset()


def group_of(project_id: int, salt: str) -> str:
    """`A` or `B` for a row, fixed for as long as the draw's salt is."""
    digest = hashlib.sha256(f"{salt}:{int(project_id)}".encode()).digest()
    return GROUPS[digest[0] & 1]


def load(directory: Path, today: dt.date) -> Draw:
    """The standing draw, or a new one made and kept today when there is none.

    A draw that cannot be written is still returned, so the night measures with it;
    the next night then draws again, and the record says so by its date.
    """
    path = directory / FILENAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Draw(salt=str(data["salt"]), drawn=str(data["drawn"]))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    draw = Draw(salt=secrets.token_hex(8), drawn=today.isoformat())
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"salt": draw.salt, "drawn": draw.drawn}) + "\n", encoding="utf-8"
        )
    except OSError:
        pass
    return draw


def order(today: dt.date) -> tuple[str, str]:
    """Which group's pass runs first tonight, alternated by the date.

    The second pass of a pair is the one a money ceiling cuts short when the night
    runs out, so neither group is always second.
    """
    first = GROUPS[today.toordinal() % 2]
    return (first, GROUPS[1 - GROUPS.index(first)])


__all__ = [
    "FILENAME",
    "GROUPS",
    "RANKED_GROUPS",
    "RANK_AFTER_DAYS",
    "Draw",
    "group_of",
    "load",
    "order",
]
