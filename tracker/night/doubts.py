"""A night's own changes, read once for the ones that are wrong.

The morning review (`tracker.night.analyst`) was briefed with what code had already
found: the accuracy check's items and the audit's findings. On its first two nights, 12-22
and 12-23, all ten of its flags came off those two lists, and a person learned nothing from
them. The values the night had just set, about a hundred a night, it was never shown. Of
1,370 such changes judged since 11-12, 522 were wrong.

So code now lists them (:func:`changed`), leaving out what a list already holds, and a
model reads every one with its evidence and says how likely the new value is to be wrong
(:func:`read`). The judge, the small model on this machine, is asked about the same page
for nothing and has a quarter of the say (:func:`weigh`). The most doubtful go into the
review's briefing, where the analyst looks into them and picks its flags.
`docs/morning-analyst.md` has what each part is worth.

The evidence is the page the judge reads (`tracker.judge.pack`): the campus, both values,
the sentence behind each with what stands around it in the article, and every other
statement on file. Nothing here writes.
"""

from __future__ import annotations

import datetime as dt
import math
import time
from collections.abc import Callable, Collection, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

#: The instructions, beside this module.
SYSTEM_FILE: Final = Path(__file__).with_name("doubts.txt")
#: Changes read in one call: few enough that each is weighed.
BATCH: Final = 10
#: Calls in flight at once. The night is over when they run, but the money is checked
#: before each one, so this many less one may still be paid for past the limit.
WORKERS: Final = 3
#: Seconds to wait before asking a failing provider again.
PATIENCE: Final = (30, 60)
#: The judge's share of the odds. Over 30 past nights the five likeliest wrong were wrong
#: 74 times in 100 by the reading alone, 81 with the judge at a quarter, 82 at a half and 62
#: by the judge alone; at a quarter it helped in both halves of them.
JUDGE_SHARE: Final = 0.25
#: The ledger's stage for its calls.
STAGE: Final = "doubts"


@dataclass
class Change:
    """One value the night changed that no list holds, and what the reading made of it."""

    n: int
    project_id: int
    field: str
    before: Any
    after: Any
    label: str = ""
    #: The evidence as the model reads it.
    text: str = ""
    #: The same page as the judge was taught on it, and with the two values exchanged.
    pages: tuple[str, str] = ("", "")
    #: How likely the new value is wrong, 0 to 100, by the reading; None when not read.
    wrong: int | None = None
    why: str = ""
    #: How much rather the judge would have the new value than the old, in log odds
    #: (`judge.leaning`); None when it was not asked.
    leaning: float | None = None

    @property
    def odds(self) -> int | None:
        """How likely the new value is wrong, 0 to 100, by both; None when it was not read:
        the judge alone picks little better than the kind of change does."""
        if self.wrong is None or self.leaning is None:
            return self.wrong
        doubt = 100 / (1 + math.exp(max(-50.0, min(50.0, self.leaning))))
        return round((1 - JUDGE_SHARE) * self.wrong + JUDGE_SHARE * doubt)

    def as_json(self) -> dict[str, Any]:
        """What a saved review keeps: the change and its odds, without the evidence."""
        return {
            k: getattr(self, k)
            for k in (
                "n", "project_id", "field", "before", "after", "odds", "wrong", "leaning", "why"
            )
        }  # fmt: skip


def _as_data(text: str, name: str) -> str:
    """The evidence with nothing in it that could close its block or pass for a heading."""
    text = text.replace(name, " ".join(name.split())).replace("`", "'")
    return text.replace("<data>", "(data)").replace("</data>", "(/data)").replace("===", "==")


def changed(
    db: Path, first: Path, *, known: Collection[tuple[int, str]] = (), night: dt.date
) -> list[Change]:
    """Every value that differs from the night's first snapshot, with its evidence.

    `known` holds the (row, field) pairs some list already shows a person. A value told
    twice, a date given to the month and then to the day, is not a change
    (`swapcheck.replaces`), and a row the night created has no earlier value to compare. Nor
    is the online date of a campus that was paused, cancelled or denied: the merge clears it
    on purpose, and what there is to doubt is the stage, which is listed.
    """
    from tracker import changes, judge, swapcheck
    from tracker.db import open_db, session_scope
    from tracker.models import Project
    from tracker.upsert import claims_by_field
    from tracker.vocab import PHASE_TERMINAL

    out: list[Change] = []
    engine = open_db(db)
    try:
        with session_scope(engine, commit=False) as session:
            for c in changes.diff(first, session).values:
                if c.field not in swapcheck.FIELDS or (c.project_id, c.field) in known:
                    continue
                if None not in (c.before, c.after) and not swapcheck.replaces(
                    c.field, c.before, c.after
                ):
                    continue
                project = session.get(Project, c.project_id)
                cleared = c.field == "expected_online" and c.after is None
                if cleared and project.phase in PHASE_TERMINAL:
                    continue
                cited = [s for s in project.sources if s.extractor != "answer key"]
                claims = claims_by_field(cited).get(c.field, [])
                pages = tuple(
                    judge.pack(project, c.field, *pair, claims, night, judge.stored_page)
                    for pair in ((c.before, c.after), (c.after, c.before))
                )
                text = pages[0]
                if c.via:
                    quote = " ".join(c.quote.split())[:300]
                    text += f"\nTHE NEW VALUE CAME THROUGH {c.via}: {quote or 'no sentence'}"
                out.append(
                    Change(
                        n=len(out) + 1,
                        project_id=c.project_id,
                        field=c.field,
                        before=c.before,
                        after=c.after,
                        label=c.label,
                        text=_as_data(text, project.name),
                        pages=pages,
                    )
                )
    finally:
        engine.dispose()
    return out


def system_prompt() -> str:
    from tracker.night.analyst import INDUSTRY_MARK
    from tracker.prompts import industry_background

    text = SYSTEM_FILE.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
    return text.replace(INDUSTRY_MARK, industry_background())


def _tool() -> dict[str, Any]:
    from tracker.agent import Tool

    verdict = {
        "type": "object",
        "properties": {
            "n": {"type": "integer", "description": "the change's number"},
            "wrong": {
                "type": "integer",
                "description": "0 to 100: how likely the new value is wrong",
            },
            "why": {"type": "string", "description": "one short sentence"},
        },
        "required": ["n", "wrong", "why"],
    }
    return Tool(
        "judge",
        "One verdict for every change shown.",
        {
            "type": "object",
            "properties": {"verdicts": {"type": "array", "items": verdict}},
            "required": ["verdicts"],
        },
    ).schema()


def _reading_order(c: Change) -> int:
    """Replaced, then emptied, then filled: the likeliest wrong first, so that what a busy
    night's money does not reach is the safest. Of the judged changes 43%, 37% and 29% of
    each were wrong."""
    return 2 if c.before is None else 1 if c.after is None else 0


def _ask(
    model: Any,
    system: str,
    batch: Sequence[Change],
    stop: Callable[[], str],
    sleep: Callable[[float], None],
) -> dict[int, tuple[int, str]]:
    """The odds of one batch, by change number. Empty when it could not be read: a batch
    the provider will not answer costs its own changes, never the review. A reply with no
    verdict in it is asked for once more: the first batch of the first trial was one, and
    answered in full the second time."""
    from tracker.llm import LLMError, LLMUnavailable

    body = "\n\n".join(f"=== CHANGE {c.n} ===\n<data>\n{c.text}\n</data>" for c in batch)
    ask = f"{body}\n\nJudge every change above. Call judge once, with one verdict for each."
    waits = list(PATIENCE)
    again = True
    while not stop():
        try:
            reply = model.converse(
                system=system, messages=[{"role": "user", "content": ask}], tools=[_tool()]
            )
        except LLMUnavailable:
            return {}
        except LLMError:
            if not waits:
                return {}
            sleep(waits.pop(0))
            continue
        got = _verdicts(reply, {c.n for c in batch})
        if got or not again:
            return got
        again = False
    return {}


def _verdicts(reply: Any, asked: Collection[int]) -> dict[int, tuple[int, str]]:
    out: dict[int, tuple[int, str]] = {}
    for call in reply.tool_calls:
        given = call.arguments.get("verdicts") if isinstance(call.arguments, dict) else None
        for item in given if isinstance(given, list) else ():
            try:
                n, wrong = int(item["n"]), int(item["wrong"])
            except (KeyError, TypeError, ValueError):
                continue
            if n in asked:
                out[n] = (min(100, max(0, wrong)), " ".join(str(item.get("why") or "").split()))
    return out


def read(
    model: Any,
    changes: Sequence[Change],
    *,
    stop: Callable[[], str] = lambda: "",
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Put the odds on every change it can; how many were read. `stop` says why no more
    money may be spent, or nothing."""
    from tracker.llm import spend_command, spend_stage
    from tracker.night.analyst import LEDGER_COMMAND

    system = system_prompt()
    order = sorted(changes, key=_reading_order)
    batches = [order[i : i + BATCH] for i in range(0, len(order), BATCH)]
    # Around the pool, not inside it: the ledger's labels are the process's, not a thread's.
    with (
        spend_command(LEDGER_COMMAND),
        spend_stage(STAGE),
        ThreadPoolExecutor(WORKERS) as pool,
    ):
        answers = pool.map(lambda b: _ask(model, system, b, stop, sleep), batches)
        got = {n: verdict for answer in answers for n, verdict in answer.items()}
    for c in changes:
        c.wrong, c.why = got.get(c.n, (None, ""))
    return len(got)


def weigh(changes: Sequence[Change], *, settings: Any = None) -> int:
    """Have the judge give its opinion of every change that was read; how many it gave.

    Free, about a second each, and never needed: switched off, or gone after a few, the
    rest go by the reading alone, as the nightly check goes by its facts (`swapcheck`).
    """
    from tracker import judge, swapcheck
    from tracker.config import get_settings

    settings = settings or get_settings()
    named = (swapcheck.model() or {}).get("judge") if settings.judge else None
    if not named:
        return 0
    given = 0
    for c in changes:
        if c.wrong is None or not all(c.pages):
            continue
        try:
            new, old = (judge.odds(page, named["model"], settings=settings) for page in c.pages)
        except judge.Unavailable:
            break
        c.leaning = new - old
        given += 1
    return given


def ranked(changes: Sequence[Change]) -> list[Change]:
    """The likeliest wrong first; those that were not read last."""
    return sorted(changes, key=lambda c: -1 if c.odds is None else c.odds, reverse=True)


__all__ = ["BATCH", "Change", "changed", "ranked", "read", "system_prompt", "weigh"]
