"""The morning analyst's three powers, and the bounds that hold them.

The analyst reads what the night did and may change three small things on its own
word. Segments and notes act only on group A's search passes (`tracker.night.groups`),
never group B's, so each is measured against rows it did not touch; upkeep is not
split by group, so an upkeep size acts on the whole night and is bounded instead:

* **segments**: leave out, or move up, rows of one kind in group A's search order (by
  stage, a missing field, company type or state): a segment weighs a row's score in the
  ranking table, so it acts only on passes the table orders (`enrich --rank table
  --segment`);
* **upkeep sizes**: run an upkeep step (duplicates, audit, risks, logic, suspects,
  tranches, re-read, recheck) at a size between its nightly minimum and one and a half
  times its default;
* **notes**: attach to group A's search passes a note for the search agents, chosen by
  number from a library a person keeps. Never new text: web text the analyst read
  could otherwise travel through a note into the agents' prompts.

**None of it applies unless a person has said they review weekly** (`review on`),
because a change nobody looks at is a change nobody can catch. Without that the
analyst still proposes; nothing it proposes runs. Segments and notes also wait for
group A's passes to be ranked by the table, a week after the groups were drawn
(`groups.Draw.ranked`): that first week runs both groups alike to measure how far they
drift apart by chance, and a change on group A would spoil the measure.

Every change expires three nights after it was made unless the person confirms it,
and submitting it again does not extend it. Code reverts a change by itself when
group A falls behind group B on values found per yuan, counted from the change's own
night (not a rolling week, which would punish a change that works by using up A's
easy rows first), or when a verified answer is lost on a row it touched. One command
reverts any change, and each is listed in the morning note.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import secrets
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from tracker.night.outcomes import COMPANY_TYPES

#: Beside the night's logs.
CHANGES_FILE: Final = "analyst-changes.json"
LIBRARY_FILE: Final = "note-library.json"
REVIEW_FILE: Final = "review-slot.json"

KINDS: Final = ("segment", "upkeep", "note")
#: Nights a change lasts unless a person confirms it.
LIFETIME_NIGHTS: Final = 3
#: An upkeep step's size may go up to this many times its default.
UPKEEP_MAX: Final = 1.5
#: Nights both groups must have run since a change before its yield can revert it.
REVERT_AFTER_NIGHTS: Final = 3
SEGMENT_ACTIONS: Final = ("exclude", "boost")
#: What a segment may name a row by, in the order its text spells them.
SEGMENT_KEYS: Final = ("stage", "field", "company_type", "state")
#: A boosted row's score is multiplied by this, once per segment that boosts it.
BOOST: Final = 2.0
NOTE_CHARS: Final = 300


class Refused(ValueError):
    """A change outside the bounds, with the reason in plain words."""


@dataclass
class Change:
    id: str
    kind: str
    params: dict[str, Any]
    reason: str
    #: The night the change was made, YYYY-MM-DD.
    made: str
    #: The record ids the analyst cited for it.
    records: list[str] = field(default_factory=list)
    confirmed: bool = False
    #: Why it was reverted, and by whom; "" while it stands.
    reverted: str = ""

    def live(self, today: dt.date) -> bool:
        if self.reverted:
            return False
        if self.confirmed:
            return True
        made = dt.date.fromisoformat(self.made)
        return today < made + dt.timedelta(days=LIFETIME_NIGHTS)

    def line(self) -> str:
        state = (
            "reverted: " + self.reverted
            if self.reverted
            else ("confirmed" if self.confirmed else f"expires after {LIFETIME_NIGHTS} nights")
        )
        what = ", ".join(f"{k}={v}" for k, v in sorted(self.params.items()))
        return f"{self.id} {self.kind} ({what}) made {self.made}, {state} — {self.reason}"


# --- storage ------------------------------------------------------------------------------


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def load(directory: Path) -> list[Change]:
    out = []
    for raw in _read(directory / CHANGES_FILE, []):
        try:
            known = {f.name for f in dataclasses.fields(Change)}
            out.append(Change(**{k: v for k, v in raw.items() if k in known}))
        except TypeError:
            continue
    return out


def save(directory: Path, changes: Sequence[Change]) -> None:
    _write(directory / CHANGES_FILE, [dataclasses.asdict(c) for c in changes])


def review_weekly(directory: Path) -> bool:
    """Whether a person has said they review the analyst's work weekly."""
    return bool(_read(directory / REVIEW_FILE, {}).get("weekly"))


def set_review(directory: Path, weekly: bool, today: dt.date) -> None:
    _write(directory / REVIEW_FILE, {"weekly": weekly, "since": today.isoformat()})


def library(directory: Path) -> dict[str, str]:
    """The person's notes for the search agents, by number."""
    data = _read(directory / LIBRARY_FILE, {})
    return {str(k): str(v)[:NOTE_CHARS] for k, v in data.items()} if isinstance(data, dict) else {}


def add_note(directory: Path, text: str) -> str:
    notes = library(directory)
    number = str(max((int(k) for k in notes if k.isdigit()), default=0) + 1)
    notes[number] = text.strip()[:NOTE_CHARS]
    _write(directory / LIBRARY_FILE, notes)
    return number


# --- the bounds -------------------------------------------------------------------------


def segment(params: dict[str, Any]) -> dict[str, str]:
    """A segment's parameters as they will apply, or :class:`Refused`."""
    from tracker.night.record import ACT_ON
    from tracker.vocab import PHASES

    action = params.get("action")
    if action not in SEGMENT_ACTIONS:
        raise Refused(f"a segment either {' or '.join(SEGMENT_ACTIONS)}s rows")
    keys = {k: params[k] for k in SEGMENT_KEYS if params.get(k)}
    if not keys:
        raise Refused(f"a segment names at least one of {', '.join(SEGMENT_KEYS)}")
    if "stage" in keys and keys["stage"] not in PHASES:
        raise Refused(f"no stage {keys['stage']!r}; stages are {', '.join(PHASES)}")
    if "field" in keys and keys["field"] not in ACT_ON:
        raise Refused(f"a segment's field is one a reader acts on: {', '.join(ACT_ON)}")
    if "company_type" in keys and keys["company_type"] not in COMPANY_TYPES:
        raise Refused(f"company types are {', '.join(COMPANY_TYPES)}")
    if "state" in keys and not (isinstance(keys["state"], str) and len(keys["state"]) == 2):
        raise Refused("a state is its two-letter code")
    return {"action": str(action), **{k: str(v) for k, v in keys.items()}}


def segment_text(params: dict[str, Any]) -> str:
    """A segment as the search pass is given it: `boost:stage=construction,state=TX`."""
    return f"{params['action']}:" + ",".join(
        f"{k}={params[k]}" for k in SEGMENT_KEYS if params.get(k)
    )


def parse_segment(text: str) -> dict[str, str]:
    """`segment_text` read back, and checked as a proposal is; or :class:`Refused`."""
    action, _, rest = text.partition(":")
    params: dict[str, Any] = {"action": action.strip()}
    for part in filter(None, (p.strip() for p in rest.split(","))):
        key, eq, value = part.partition("=")
        if not eq or key.strip() not in SEGMENT_KEYS:
            raise Refused(
                f"a segment reads ACTION:KEY=VALUE,..., the keys {', '.join(SEGMENT_KEYS)}; "
                f"got {text!r}"
            )
        params[key.strip()] = value.strip()
    return segment(params)


def check(kind: str, params: dict[str, Any], directory: Path) -> dict[str, Any]:
    """The change's parameters as they will apply, or :class:`Refused`."""
    from tracker.night.steps import FILL
    from tracker.night.steps import KINDS as STEP_KINDS

    if kind not in KINDS:
        raise Refused(f"the analyst may change {', '.join(KINDS)}, not {kind!r}")
    if kind == "segment":
        return segment(params)
    if kind == "upkeep":
        step = params.get("kind")
        found = STEP_KINDS.get(str(step))
        if found is None or step in FILL or not found.floor:
            upkeep = sorted(k for k, v in STEP_KINDS.items() if v.floor and k not in FILL)
            raise Refused(f"upkeep steps are {', '.join(upkeep)}")
        try:
            size = int(params.get("size"))
        except (TypeError, ValueError):
            raise Refused("an upkeep change gives a whole-number size") from None
        top = int(found.default * UPKEEP_MAX)
        if not found.floor <= size <= top:
            raise Refused(f"{step} may run between {found.floor} and {top}")
        return {"kind": step, "size": size}
    number = str(params.get("note", ""))
    if number not in library(directory):
        raise Refused("a note is chosen from the person's library, by its number")
    return {"note": number}


def propose(
    directory: Path,
    kind: str,
    params: dict[str, Any],
    *,
    reason: str,
    records: Iterable[str],
    today: dt.date,
) -> Change:
    """Record a change within the bounds. A change the same as one that stands is not
    made again: submitting it does not extend it."""
    applied = check(kind, params, directory)
    changes = load(directory)
    for c in changes:
        if c.kind == kind and c.params == applied and c.live(today):
            return c
    change = Change(
        id=secrets.token_hex(3),
        kind=kind,
        params=applied,
        reason=reason.strip()[:300],
        made=today.isoformat(),
        records=[str(r) for r in records][:20],
    )
    save(directory, [*changes, change])
    return change


def active(directory: Path, today: dt.date) -> list[Change]:
    """The changes that apply tonight: none unless a person reviews weekly."""
    if not review_weekly(directory):
        return []
    return [c for c in load(directory) if c.live(today)]


def _set(directory: Path, change_id: str, **values: Any) -> Change:
    changes = load(directory)
    for c in changes:
        if c.id == change_id:
            for k, v in values.items():
                setattr(c, k, v)
            save(directory, changes)
            return c
    raise KeyError(change_id)


def confirm(directory: Path, change_id: str) -> Change:
    return _set(directory, change_id, confirmed=True)


def revert(directory: Path, change_id: str, why: str) -> Change:
    return _set(directory, change_id, reverted=why)


# --- reverting by itself ------------------------------------------------------------------


def auto_revert(
    directory: Path,
    records: Sequence[Any],
    today: dt.date,
    lost: Iterable[tuple[str, str, int]] = (),
) -> list[str]:
    """Revert the changes the record says are not working; one line each.

    A segment or a note works on group A's search passes, so it is judged by A against
    B on values found per yuan, summed over the nights since it was made, once both
    groups have run that many nights; behind is reverted. A change also stands down
    when a verified answer was lost tonight on a row a step it shapes read: `lost` holds
    (step kind, group, row id) for each, from the accuracy check's attribution. A
    person's confirmation does not exempt a change from either.
    """
    from tracker.night.record import group_nights
    from tracker.night.steps import SELECTING

    out = []
    lost = list(lost)
    for change in load(directory):
        if not change.live(today):
            continue
        why = ""
        if change.kind in ("segment", "note"):
            hit = [row for kind, group, row in lost if kind in SELECTING and group == "A"]
        else:
            hit = [row for kind, _group, row in lost if kind == change.params.get("kind")]
        if hit:
            why = f"an answer was lost on #{min(hit)}, read by a step this change shapes"
        elif change.kind in ("segment", "note"):
            since = change.made.replace("-", "")
            nights = group_nights(records, since)
            totals: dict[str, list[float]] = {}
            for g in nights:
                t = totals.setdefault(g.group, [0.0, 0.0])
                t[0] += g.cny
                t[1] += g.found
            both = {g.night for g in nights if g.group == "A"} & {
                g.night for g in nights if g.group == "B"
            }
            if len(both) >= REVERT_AFTER_NIGHTS and all(totals.get(k, [0])[0] > 0 for k in "AB"):
                a = totals["A"][1] / totals["A"][0]
                b = totals["B"][1] / totals["B"][0]
                if a < b:
                    why = (
                        f"group A found {a:.1f} values per yuan since {change.made}, "
                        f"group B {b:.1f}"
                    )
        if why:
            revert(directory, change.id, f"by itself: {why}")
            out.append(f"reverted {change.id} {change.kind}: {why}")
    return out


# --- applying them ----------------------------------------------------------------------


def upkeep_sizes(changes: Iterable[Change]) -> dict[str, int]:
    return {c.params["kind"]: int(c.params["size"]) for c in changes if c.kind == "upkeep"}


def note_for_group_a(changes: Iterable[Change], directory: Path) -> str:
    notes = library(directory)
    chosen = [
        notes[c.params["note"]] for c in changes if c.kind == "note" and c.params["note"] in notes
    ]
    return " ".join(chosen)[:NOTE_CHARS]


def segments_for_group_a(changes: Iterable[Change]) -> tuple[str, ...]:
    """The segments in force, as group A's ranked passes are given them."""
    return tuple(segment_text(c.params) for c in changes if c.kind == "segment")


def segment_score(
    row: Mapping[str, Any], segments: Iterable[Change | Mapping[str, Any]]
) -> float | None:
    """How a row moves in group A's search order: None to leave it out, else a
    multiplier (each segment that boosts it multiplies its score by :data:`BOOST`).
    `row` carries its stage, missing act-on fields, company type and state; `segments`
    are changes, or a segment's parameters as `parse_segment` reads them."""
    score = 1.0
    for c in segments:
        if isinstance(c, Change):
            if c.kind != "segment":
                continue
            p = c.params
        else:
            p = c
        matches = all(
            (
                p.get("stage") in (None, row.get("stage")),
                p.get("field") is None or p["field"] in (row.get("missing") or ()),
                p.get("company_type") in (None, row.get("company_type")),
                p.get("state") in (None, row.get("state")),
            )
        )
        if not matches:
            continue
        if p["action"] == "exclude":
            return None
        score *= BOOST
    return score


__all__ = [
    "BOOST",
    "CHANGES_FILE",
    "COMPANY_TYPES",
    "KINDS",
    "LIBRARY_FILE",
    "LIFETIME_NIGHTS",
    "REVIEW_FILE",
    "SEGMENT_ACTIONS",
    "SEGMENT_KEYS",
    "UPKEEP_MAX",
    "Change",
    "Refused",
    "active",
    "add_note",
    "auto_revert",
    "check",
    "confirm",
    "library",
    "load",
    "note_for_group_a",
    "parse_segment",
    "propose",
    "revert",
    "review_weekly",
    "save",
    "segment",
    "segment_score",
    "segment_text",
    "segments_for_group_a",
    "set_review",
    "upkeep_sizes",
]
