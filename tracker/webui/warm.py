"""Rebuild the console's shared pages in the background, so no reader waits for one.

The expensive pages are cached until the database changes (`webui/reads.py`), and
that was all it took to make them fast — for everybody but the first reader after
each change, who paid the whole rebuild: 3.8s for Capex, 2.3s for the publisher
survey on Sources, about a second each for the citations list and Rules, measured
on a copy of production. A change happens every night and whenever somebody runs a
command on the host, so "the first reader" was most mornings' first reader.

This thread does that first visit instead. It looks at the database every
`interval_s` seconds, and once the data has stopped changing — the same version on
two looks in a row — it asks for each shared page, which fills the cache exactly as
a request would. While the nightly loop is committing, the version moves between
looks and nothing is rebuilt; a cache filled mid-run would be thrown away by the
next commit anyway, and the loop needs the machine more than an empty console does.

Only reader-independent pages are warmed — the ones `Console.cached` holds — so
nothing here knows or needs who is signed in.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

#: How often to look for a change. Two looks without one count as settled, so a
#: rebuild starts one to two minutes after the last commit.
INTERVAL_S = 60.0


class Warmer(threading.Thread):
    """Fills the shared caches after the database settles. `stop()` ends it."""

    def __init__(
        self,
        version: Callable[[], Any],
        pages: list[tuple[str, Callable[[], Any]]],
        *,
        interval_s: float = INTERVAL_S,
    ) -> None:
        super().__init__(name="console-warm", daemon=True)
        self.version = version
        self.pages = pages
        self.interval_s = interval_s
        self.halt = threading.Event()
        self._seen: Any = None
        self._warmed: Any = None

    def tick(self) -> bool:
        """One look. Returns whether it rebuilt anything.

        The day is part of what counts as a change, because the capex and dataset
        caches are keyed on it: after midnight they are cold with no commit at all.
        """
        now = (self.version(), dt.date.today())
        if now[0] is None:
            return False
        settled = now == self._seen
        self._seen = now
        if not settled or now == self._warmed:
            return False
        started = time.monotonic()
        for name, build in self.pages:
            if self.halt.is_set():
                return False
            try:
                build()
            except Exception:  # one page failing must not stop the others, or the thread
                log.exception("warm: %s could not be built", name)
        self._warmed = now
        log.info("warm: rebuilt %d page(s) in %.1fs", len(self.pages), time.monotonic() - started)
        return True

    def run(self) -> None:
        while not self.halt.wait(self.interval_s):
            self.tick()

    def stop(self) -> None:
        self.halt.set()


__all__ = ["INTERVAL_S", "Warmer"]
