"""What a small model, taught by verdicts and run on this machine, thinks of a replaced value.

`tracker/swapcheck.py` weighs what the row says of the old figure and the new: how many
publishers, how recent, how round. It cannot read. This module writes the change out as a
page of text -- the campus, both values, the sentence behind each with what stands around
it in the article, and every other statement on file -- and asks a 2-billion-parameter
model whether the value is right. The model answers with the odds it gives two words,
"right" and "wrong", so nothing is generated and nothing has to be parsed.

**Each change is asked about twice**: whether the new value is right, and, with the two
sides exchanged, whether the old one is. The answer is the difference (:func:`leaning`).
Asked once, the model partly answers how hard the campus is; the difference cancels that.

**Where it runs.** The Ollama server that `tracker.config` already points at, on this
machine: free, and nothing leaves it. When the server or the model is not there the caller
goes on without an opinion (:class:`Unavailable`); a night never waits on it or fails for it.

**The text is a contract.** The model was taught on exactly what :func:`pack` writes
(`scripts/judge_data.py` calls it on the nightly snapshots). Change a word of it and the
model is reading something it has not seen: teach it again, or leave the text alone.
`docs/judge.md` has how it was taught, what it scored, and how to teach the next one.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Sequence
from typing import Any, Final

import httpx

from tracker.config import Settings, cache_dir, get_settings

#: What the model is asked, after the text. Its next word is the answer.
ASK: Final = "\n\nIs the new value right for this campus? The new value is"
YES: Final = " right"
NO: Final = " wrong"

#: What each field holds, as the model is told it.
MEANS: Final = {
    "mw_planned": "planned megawatts of the whole campus",
    "mw_built": "megawatts in service on the campus",
    "investment_usd": "capital investment in this campus's data centers, US dollars",
    "expected_online": "date the campus's first capacity comes (or came) online",
    "first_announced": "date the campus was first announced",
    "phase": "stage of the campus",
    "customer": "tenant or end user of the campus",
}

#: Statements shown of the new value, of the old, and of any other.
SHOWN: Final = 4

#: Tokens the model is given room for. The longest text of 1,900 was 1,450.
CONTEXT: Final = 4096
#: Seconds for one answer. The first one of a night waits for the model to load.
PATIENCE_S: Final = 120.0
#: The chance its two answers must hold between them. The judge gives them 97% or more; a
#: model that was never taught, or came to the server damaged, does not, and is not believed.
SURE: Final = 0.5
#: How long the model stays in memory after an answer.
STAYS: Final = "2m"


class Unavailable(RuntimeError):
    """The model could not be asked. The caller goes on without an opinion."""


def _day(value: Any) -> str:
    return str(value)[:10] if value is not None else "?"


def say(name: str, value: Any) -> str:
    """A value as the text writes it."""
    if value is None:
        return "empty"
    if name == "investment_usd":
        amount = float(value)
        return f"${amount / 1e9:.4g} billion" if amount >= 1e9 else f"${amount / 1e6:.4g} million"
    if name in ("mw_planned", "mw_built"):
        return f"{float(value):g} MW"
    return _day(value) if name in ("expected_online", "first_announced") else str(value)


def _flat(text: str | None) -> str:
    return " ".join((text or "").split())


def _around(text: str | None, quote: str, room: int) -> str:
    """The start of an article, and what stands before and after the quoted sentence."""
    page = _flat((text or "")[:250_000])
    if not page:
        return ""
    at = page.find(quote[:70]) if quote else -1
    if at < 0:
        return page[:140]
    end = at + len(quote)
    return f"{page[:140]} | {page[max(0, at - room) : at].strip()} [...] {page[end : end + room].strip()}"


def _publishers(claims: Sequence[Any]) -> str:
    from tracker.confidence import registrable_domain

    first = len({registrable_domain(c.url) for c in claims if not c.tertiary})
    listed = len({registrable_domain(c.url) for c in claims if c.tertiary})
    out = f"{first} publisher{'' if first == 1 else 's'}"
    return out + (f", {listed} director{'y' if listed == 1 else 'ies'}" if listed else "")


def pack(
    project: Any,
    name: str,
    before: Any,
    after: Any,
    claims: Sequence[Any],
    night: dt.date,
    page: Callable[[str], str | None],
    *,
    room: float = 1.0,
) -> str:
    """The change as the model reads it: is `after` right for this campus?

    `claims` is every claim of the field (`upsert.claims_by_field`), strongest first, and
    `page` gives a citation's stored article, or None. `room` widens the quotes and shows
    more statements, for a reader with a longer attention than the model's.
    """
    from tracker.confidence import registrable_domain
    from tracker.swapcheck import FIELDS, same_value

    def wide(chars: int) -> int:
        return int(chars * room)

    live = [c for c in claims if c.confirmed and not c.decided_against]
    new = [c for c in live if same_value(name, c.value, after)]
    old = [c for c in live if same_value(name, c.value, before)]
    place = ", ".join(str(x) for x in (project.city, project.county, project.state) if x)
    row = ", ".join(
        f"{f}={say(f, value)}"
        for f in FIELDS
        if f != name and (value := getattr(project, f)) is not None
    )
    lines = [
        f"CAMPUS {project.name} | {project.company} | {place}",
        f"ROW {row}",
        f"FIELD {name} ({MEANS[name]})",
        f"OLD VALUE {say(name, before)} ({_publishers(old)})",
        f"NEW VALUE {say(name, after)} ({_publishers(new)}; night of {night.isoformat()})",
    ]
    for side, found, beside in (("NEW", new, 300), ("OLD", old, 180)):
        best = next((c for c in found if c.quote), None)
        if best is None:
            continue
        quote = _flat(best.quote)
        lines.append(f"BEHIND THE {side} VALUE: {quote[: wide(500)]}")
        if around := _around(page(best.url), quote, wide(beside)):
            lines.append(f"PAGE: {around}")

    def newest(claim: Any) -> str:
        return _day(claim.published_at or claim.fetched_at)

    lines.append(f"STATEMENTS ON FILE ({len(claims)} in all):")
    seen: set[tuple[str, str]] = set()
    shown = dict.fromkeys(("NEW", "OLD", "other"), 0)
    for claim in sorted(claims, key=newest, reverse=True):
        side = (
            "NEW"
            if same_value(name, claim.value, after)
            else "OLD"
            if same_value(name, claim.value, before)
            else "other"
        )
        value, quote = say(name, claim.value), _flat(claim.quote)
        if claim.precision:
            value += f" (to the {claim.precision})"
        if shown[side] >= wide(SHOWN) or (value, quote[:60]) in seen:
            continue
        seen.add((value, quote[:60]))
        shown[side] += 1
        aside = "" if claim.confirmed and not claim.decided_against else " [set aside]"
        kind = "directory" if claim.tertiary else claim.source_type
        lines.append(
            f"- {side} {value}{aside} | {registrable_domain(claim.url)} ({kind}) published "
            f"{_day(claim.published_at)} read {_day(claim.fetched_at)}: "
            f"{quote[: wide(260)] or 'no sentence'}"
        )
    return "\n".join(lines)


# --- asking ----------------------------------------------------------------------------------


def stored_page(url: str) -> str | None:
    """The article a citation was read from, as it was stored, or None."""
    from tracker.ingest.fetch import cache_path

    try:
        return cache_path(url, cache_dir("articles")).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def odds(text: str, model: str, *, settings: Settings | None = None) -> float:
    """How much likelier the model's next word is "right" than "wrong", in log odds."""
    from tracker.llm import local_client

    settings = settings or get_settings()
    asked = {
        "model": model,
        "prompt": text + ASK,
        # The text as it stands: the model was taught on it without a chat template.
        "raw": True,
        "stream": False,
        "options": {"num_predict": 1, "temperature": 0, "num_ctx": CONTEXT},
        "logprobs": True,
        "top_logprobs": 20,
        "keep_alive": STAYS,
    }
    try:
        reply = local_client(PATIENCE_S).post(
            f"{settings.ollama_base_url.rstrip('/')}/api/generate", json=asked
        )
        reply.raise_for_status()
        words = reply.json()["logprobs"][0]["top_logprobs"]
        said = {word["token"]: float(word["logprob"]) for word in words}
    except httpx.HTTPStatusError as exc:
        raise Unavailable(f"HTTP {exc.response.status_code}: {exc.response.text[:160]}") from exc
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise Unavailable(f"{type(exc).__name__}: {exc}") from exc
    sure = sum(math.exp(said[word]) for word in (YES, NO) if word in said)
    if sure < SURE:
        likeliest = sorted(said, key=said.get, reverse=True)[:3]
        raise Unavailable(
            f"{model} is not the judge: it gives {sure:.0%} to the two answers, {likeliest}"
        )
    least = min(said.values())
    return said.get(YES, least) - said.get(NO, least)


def missing(*, settings: Settings | None = None) -> str:
    """Why the nightly check must do without its judge, or "" when the server has it or it
    is switched off. Loads nothing: for the morning's summary."""
    from tracker.llm import local_client
    from tracker.swapcheck import model as weights

    settings = settings or get_settings()
    named = ((weights() or {}).get("judge") or {}).get("model")
    if not settings.judge or not named:
        return ""
    try:
        reply = local_client(5.0).post(
            f"{settings.ollama_base_url.rstrip('/')}/api/show", json={"model": named}
        )
    except httpx.HTTPError as exc:
        return f"its server does not answer ({type(exc).__name__})"
    if reply.is_success:
        return ""
    return f"its server has no {named}" if reply.status_code == 404 else f"HTTP {reply.status_code}"


def leaning(
    project: Any,
    name: str,
    before: Any,
    after: Any,
    claims: Sequence[Any],
    night: dt.date,
    model: str,
    *,
    page: Callable[[str], str | None] = stored_page,
    settings: Settings | None = None,
) -> float:
    """How much rather the model would have the new value than the old, in log odds.

    Raises :class:`Unavailable` when it cannot be asked.
    """
    new = odds(pack(project, name, before, after, claims, night, page), model, settings=settings)
    old = odds(pack(project, name, after, before, claims, night, page), model, settings=settings)
    return new - old


__all__ = ["ASK", "Unavailable", "leaning", "missing", "odds", "pack", "say", "stored_page"]
