"""Which subscription the model calls go to: `tracker provider [opencode|openkodo]`.

Every model call goes to one subscription (`Settings.plan_provider`): OpenCode Go,
or OpenKodo's Go plan. Both serve DeepSeek's flash model at DeepSeek's prices; they
differ in address, key, model id and usage meter, all of which `tracker.llm` and
`tracker.spend` read from the one setting. This command shows it and switches it.

**The switch is one line of `.env`, not a flag on each command**, because the
nightly loop runs a dozen commands as separate processes, and a choice that had to
be repeated on each would be forgotten on one. A command already running keeps the
subscription it started with; the next one started reads the new line.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table

from tracker.cli._shared import TABLE_BOX, _fail, app, console, emit, json_mode
from tracker.config import PLAN_NAMES, get_settings, home

#: The words a person may type for each subscription.
_ALIASES = {
    "opencode": "opencode",
    "opencode-go": "opencode",
    "go": "opencode",
    "openkodo": "openkodo",
    "openkodo-go": "openkodo",
    "kodo": "openkodo",
}

_VAR = "TRACKER_PLAN_PROVIDER"
_LINE = re.compile(rf"^[ \t]*(?:export[ \t]+)?{_VAR}[ \t]*=[^\r\n]*", re.MULTILINE)


def write_plan(env: Path, provider: str) -> bool:
    """Set `TRACKER_PLAN_PROVIDER=<provider>` in `env`, keeping every other line as it was.

    Rewrites the line where it already is, or appends one. Bytes in and out, so the
    file's own line endings and encoding survive. True when the file changed.
    """
    text = env.read_bytes().decode("utf-8") if env.is_file() else ""
    line = f"{_VAR}={provider}"
    if _LINE.search(text):
        new = _LINE.sub(line, text)
    else:
        new = text + ("" if not text or text.endswith("\n") else "\n") + line + "\n"
    if new == text:
        return False
    env.write_bytes(new.encode("utf-8"))
    return True


def _has(key) -> bool:
    return bool(key and key.get_secret_value().strip())


@app.command()
def provider(
    to: Annotated[
        str | None,
        typer.Argument(
            help="opencode (OpenCode Go) or openkodo. Leave out to show the one in use.",
            show_default=False,
        ),
    ] = None,
) -> None:
    """Show or switch the subscription every model call goes to.

    `tracker provider` shows which one is in use, its model, whether each has a key,
    and how full its month, week and five hours are. `tracker provider openkodo`
    (or `opencode`) switches by rewriting one line of this installation's `.env`;
    the next command started uses it. `TRACKER_PLAN_PROVIDER=openkodo tracker …`
    switches a single run instead.

    It refuses a subscription that has no key in `.env`, so a switch can never
    leave the nightly loop with nothing to call.
    """
    from tracker import spend

    settings = get_settings()
    env = home() / ".env"
    keys = {"opencode": settings.opencode_go_api_key, "openkodo": settings.openkodo_api_key}

    if to is None:
        usage = spend.read_plan_usage(settings)
        if json_mode():
            emit(
                {
                    "provider": settings.plan_provider,
                    "name": settings.plan_name(),
                    "model": settings.plan_model(),
                    "base_url": settings.plan_base_url(),
                    "keys": {name: _has(key) for name, key in keys.items()},
                    "usage": None
                    if usage is None
                    else {
                        "month_pct": usage.monthly.percent,
                        "week_pct": usage.weekly.percent if usage.weekly else None,
                        "five_hours_pct": usage.rolling.percent if usage.rolling else None,
                        "month_resets": usage.monthly.resets_at,
                    },
                }
            )
            return
        table = Table(box=TABLE_BOX, show_header=False)
        table.add_column("", style="bold")
        table.add_column("")
        table.add_row("in use", f"{settings.plan_name()}  [dim]({settings.plan_provider})[/dim]")
        table.add_row("model", settings.plan_model())
        table.add_row("address", settings.plan_base_url())
        for name, key in keys.items():
            table.add_row(f"{PLAN_NAMES[name]} key", "set" if _has(key) else "[dim]not set[/dim]")
        if usage is None:
            table.add_row("used", "[dim]the usage meter could not be read[/dim]")
        else:
            parts = [f"month {usage.monthly.percent:g}%"]
            if usage.weekly:
                parts.append(f"week {usage.weekly.percent:g}%")
            if usage.rolling:
                parts.append(f"5 hours {usage.rolling.percent:g}%")
            table.add_row("used", ", ".join(parts))
            table.add_row("month resets", f"{usage.monthly.resets_at:%Y-%m-%d %H:%M} UTC")
        console.print(table)
        return

    chosen = _ALIASES.get(to.strip().lower())
    if chosen is None:
        _fail(f"no subscription called {to!r}: say opencode or openkodo.")
        return
    if not _has(keys[chosen]):
        from tracker.llm import PLAN_KEY_VARS

        _fail(f"{PLAN_NAMES[chosen]} has no key: add {PLAN_KEY_VARS[chosen]}=… to {env} first.")
        return
    changed = write_plan(env, chosen)
    overridden = (os.environ.get(_VAR) or "").strip()
    if json_mode():
        emit({"provider": chosen, "changed": changed, "env_file": str(env)})
        return
    if changed:
        console.print(
            f"model calls now go to [bold]{PLAN_NAMES[chosen]}[/bold]  [dim]({env})[/dim]"
        )
        console.print("[dim]Commands already running keep the one they started with.[/dim]")
    else:
        console.print(f"already on [bold]{PLAN_NAMES[chosen]}[/bold] — nothing changed")
    if overridden and overridden != chosen:
        console.print(
            f"[yellow]{_VAR}={overridden} is set in this shell's environment and wins "
            "over .env until it is unset.[/yellow]"
        )
