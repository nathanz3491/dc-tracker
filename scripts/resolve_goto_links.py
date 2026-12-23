"""Turn the reading queue's Google redirect links back into the pages they lead to.

usage (on the production host, where the database is written):
    python scripts/resolve_goto_links.py                     # dry run: counts, writes nothing
    python scripts/resolve_goto_links.py --days 7 --apply    # links first seen in the last week
    python scripts/resolve_goto_links.py --apply             # the whole backlog

**The nightly loop does this by itself for the last three days' finds** (`tracker ingest
queue`, `tracker/ingest/links.py`). This is for what is older: a backlog from before that,
or from nights when Serper's resolver did not answer.

**The first time.** From about 01:30 UTC on 2026-10-30 Google let only the top three
links of a fresh results page be followed, so Serper returned results 4-10 as
`https://www.google.com/goto?url=...` redirects. Google's robots.txt forbids `/goto`, so
the reader refused every one: 829 of the 1,394 URLs found on 10-30 and 668 of the 1,146
found on 10-31. Serper restored real links at 17:00 UTC on 10-31, and this script turned
the two nights' links into pages on 11-01.

**The second time, nobody noticed for five weeks.** From 2026-11-18 Serper's *news* results
came back as redirects again, some as `google.com/url?...`. By 12-23 the queue had taken in
34,973 of them since then, under 13,278 headlines, 6,246 of those never seen in any other
form. Two things hid it: no report counted the links, and until 12-18 google.com stood on
the list of publishers that refuse every read, which set them aside in silence. Then one
google.com page was read, the list let google.com go, and the links took about 1,100 of each
night's 1,350 reading places. This script would not have cleared them: it knew only `/goto`,
and it sent 40 links a call to a resolver that answers 25, losing the other 15 of each call
without a word.

**What it does now** is what the nightly read does (`links.resolve_queue`), without the
three-day limit: both kinds of link, 25 a call, at no charge, and one link of each headline
unless the page it leads to could not be read. A page the queue does not hold takes the
place of its link and waits to be read; a link to one it does hold is retired. **Every page
brought back is a page to pay for reading**, at about ¥0.005-0.01 each and at most some 1,350
a night, so take a large backlog in parts with `--days`, the newest first: a second, longer
run asks only about what is still a link. Nothing runs this but a person.

A dry run asks Serper too, since that is the only way to know what a link leads to, and
writes nothing. `--apply` holds the database's write lock, so it will not run beside the
nightly loop or another writer.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker.config import cache_dir, get_settings  # noqa: E402
from tracker.db import AlreadyRunning, acquire_write_lock, open_db  # noqa: E402
from tracker.ingest import links  # noqa: E402

#: On 2026-12-23 the whole backlog was 20,589 links under 10,909 headlines: 437 calls for the
#: first link of each, about 600 with the next links of those whose page could not be read
#: (counted on a copy, with a stand-in resolver). At 0.9 seconds a call that is some nine
#: minutes. This stops a run whose resolver has slowed to a crawl.
LIMIT_S = 3600.0


def _progress(settled: int, asked: int) -> None:
    print(f"  {settled:,} of {asked:,} link(s) asked about", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write; without it, a dry run")
    parser.add_argument(
        "--days",
        type=int,
        metavar="N",
        help="only links first seen in the last N days; without it, every one in the queue",
    )
    args = parser.parse_args(argv)
    if args.days is not None and args.days < 1:
        parser.error("--days takes a whole number of days, 1 or more")

    settings = get_settings()
    if not settings.has_serper_key():
        print("no Serper key in this environment", file=sys.stderr)
        return 2
    db = settings.resolve_db()

    release = None
    if args.apply:
        try:
            release = acquire_write_lock(db, command="resolve goto links")
        except AlreadyRunning as exc:
            print(f"another writer holds the database: {exc}", file=sys.stderr)
            return 1
    engine = open_db(db, readonly=not args.apply)
    try:
        found = links.resolve_queue(
            engine,
            settings=settings,
            within=dt.timedelta(days=args.days) if args.days else None,
            cache_dir=cache_dir("articles"),
            dry_run=not args.apply,
            limit_s=LIMIT_S,
            progress=_progress,
        )
    finally:
        engine.dispose()
        if release is not None:
            release()

    would = "" if args.apply else "would be "
    print(
        f"{found.met:,} redirect link(s) in the queue, {found.headlines:,} headline(s)\n"
        f"  {found.became:,} {would}queued again as the page they lead to\n"
        f"  {found.known:,} {would}retired: the queue already holds the page\n"
        f"  {found.copies:,} {would}set aside: the same headline as one of those\n"
        f"  {found.unusable:,} {would}retired: a page search never queues\n"
        f"  {found.left:,} left as they were, not turned into a page"
        + (f" ({found.stopped})" if found.stopped else "")
    )
    if not args.apply:
        print("dry run: nothing written. Re-run with --apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
