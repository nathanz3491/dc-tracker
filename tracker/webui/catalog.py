"""What the console is allowed to run, and with which flags.

This is the security boundary. A request names a command and a flag dict; nothing
reaches a subprocess that is not in this catalog, and no value is interpolated into
a string. `argv` is assembled as a list and handed to `subprocess.Popen` with no
shell, so quoting, `;`, backticks and `&&` have no meaning at any point.

The catalog is read out of Typer rather than hand-written, so it cannot fall behind
the CLI: a flag added to a command appears here on the next start, with its real
type, default and help text. Only the cost tag is authored by hand, because Typer
has no way to know that `sync` spends money and `gaps` does not.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

#: Commands that spend real LLM tokens. The console refuses to start one of these
#: without a matching confirmation string, so a stray click cannot cost money.
#:
#: Listed explicitly rather than inferred. A command silently gaining a cost is a
#: worse failure than one that has to be added here by hand when it does.
#: `logic` is here even though its default run is free, and that is the rule
#: working rather than an over-reaction. The gate is on the command name and never
#: on its flags — `--read 50` spends fifty calls, so the command can spend, so it
#: confirms. A gate that reads arguments is a gate with a bypass in it.
LLM_COMMANDS: frozenset[str] = frozenset(
    {
        "sync",
        "enrich",
        "infer",
        "search",
        "point",
        # One call per operator for the campus names it searches for, then one per
        # article it reads. `coverage`, which decides who it chases, is a read and
        # is deliberately not here.
        "prospect",
        "logic check",
        "ingest crawl",
        "ingest queue",
        "ingest reread",
        "ingest recheck",
        "ingest edgar",
        "backfill",
        # Both spend one call per item by default, and `audit resolve` can also
        # spend a web search and four page fetches per finding when the model says
        # the row does not hold the answer.
        "audit resolve",
        "risks confirm",
        # One to two calls per contested field, on the reasoning tier.
        "logic conflicts",
        # One call per suspected pair.
        "duplicates resolve",
    }
)

#: Commands that destroy data, and the sentence shown before one is started.
#:
#: A separate axis from :data:`LLM_COMMANDS` rather than another entry in it,
#: because the two guard different losses and a reader should not have to be told
#: `merge` "spends LLM tokens" when it spends none. The *mechanism* is shared —
#: both need the command name typed back — and that is the point: the console has
#: one confirmation ritual, used for both kinds of irreversibility.
#:
#: `merge` folds rows together and deletes the ones folded in. Every field on the
#: survivor is then recomputed from the combined citations, so nothing a source
#: said is lost — but the row numbers are gone and there is no undo.
DESTRUCTIVE: dict[str, str] = {
    "merge": "deletes the rows it folds in. There is no undo.",
    # Unlike `merge`, nothing moves to a survivor: the row's citations, milestones and
    # obstacles go with it. `--lift` only lets a later reading create it afresh.
    "exclude": "deletes rows that are not data centers, with their citations. There is no undo.",
    # Named, not flag-read: it only deletes with `--merge`, and a gate that reads
    # arguments is a gate with a bypass in it. What it deletes is what `merge`
    # deletes, decided by a model against the rails in `dupresolve.merge_blocked`.
    "duplicates resolve": "folds the pairs a model rules are one campus, with --merge.",
    # Not destruction — it writes values derived from citations that stay exactly
    # where they are, and running it twice changes nothing the second time. It is
    # here because it is the only command that rewrites fields across the whole
    # database at once, and a bulk write deserves the same deliberate pause as a
    # deletion. Over-warning is the safe direction; the sentence says what it
    # really does rather than implying loss.
    "logic resolve": "rewrites every row whose stored values its own sources no longer support.",
    # Named, not flag-read, per the rule above: both default to reporting and both
    # delete queued candidates with `--drop`, and a gate that reads arguments is a
    # gate with a bypass in it. What is lost is recoverable — `tracker discover`
    # re-finds anything the filter still wants — but it is a delete.
    "queue prune": "deletes queued candidates the current filter would not queue, with --drop.",
    "queue check": "deletes queued candidates whose URL is gone, with --drop.",
    "queue duplicates": "sets aside queued articles that are another copy of a story, with --drop.",
    "queue aside": "sets aside queued pages no campus story can be in, with --drop.",
    "queue screen": "sets aside queued pages whose headline a model rules out, with --drop.",
    "queue unreadable": (
        "takes queued pages on publishers that are closed or refuse every read out of the "
        "queue, with --drop."
    ),
}

#: Commands the console will not run at any cost, with the reason shown in the UI.
#: They remain visible in the palette with their argv, so an operator can copy the
#: line into a terminal — hiding them would just be confusing.
BLOCKED: dict[str, str] = {
    "serve": "already running",
    # A full-screen terminal app cannot render into a browser, and starting one
    # here would hold the single run slot until the 45-minute timeout while
    # nothing appeared on the page. It stays listed so its argv can be copied.
    "tui": "it is a terminal interface — run it in a terminal",
    # A console that can publish itself is a console that can be told to publish
    # itself. The command blocks forever running a tunnel, so it would also hold
    # the single run slot until the timeout — but the reason it is here is the
    # first one: putting this page on the public internet is a decision for
    # somebody at a terminal, not a button on the page.
    "cloudflare": "run it from a terminal — publishing this page is not a click",
    "version": "shown in the header",
    # It rewrites a line of the host's `.env` that decides where every model call
    # of the nightly loop goes, and which account pays.
    "provider": "switching the model subscription is for somebody at a terminal on the host",
    # Breaking a writer's lock is a decision about a process on the host, made by
    # somebody who can see it: from a page it would be a button that makes two writers.
    # It rewrites stored values across the database: a decision for somebody at a
    # terminal on the host, after reading its dry run.
    "answers apply": "it rewrites stored values — run it on the host after its dry run",
    "lock": "run it on the host, where the processes are",
    "lock check": "run it on the host, where the processes are",
    "lock break": "breaking a write lock is for somebody at a terminal on the host",
    # It reads the loop's log and ledger, which only the host has; the status page
    # shows the nights to anybody.
    "loop": "run it on the host, where the loop runs — the status page shows its nights",
    # The director's files — its note, the step record, the plan files — live beside
    # the loop's log on the host. The note steers a night that spends money: a
    # decision for somebody at a terminal, like the loop itself.
    "director note": "it steers the nightly loop — set it on the host, at a terminal",
    "director steps": "it reads the loop's record on the host — run it there",
    "director prices": "it reads the loop's record on the host — run it there",
    "director ranking": "it reads the loop's record on the host — run it there",
    "director plan": "it reads the director's files on the host — run it there",
    "director guard": "it compares snapshots on the host — run it there",
    "director backfill": "it rewrites the loop's record on the host — run it there",
    # The morning analyst's files live beside the loop's log on the host, `run` and
    # `backtest` spend money, and switching on its changes, confirming or reverting
    # one, or adding to its note library steers what the night does: decisions for
    # somebody at a terminal on the host, like the director's note.
    "analyst run": "it spends on the host's plan — the night runs it after the report",
    "analyst backtest": "it spends on the host's plan — run it there",
    "analyst show": "it reads the analyst's files on the host — run it there",
    "analyst changes": "it reads the analyst's files on the host — run it there",
    "analyst review": "it switches the analyst's changes on — a decision at a terminal",
    "analyst confirm": "it keeps a change to the night — a decision at a terminal",
    "analyst revert": "it stops a change to the night — run it on the host",
    "analyst notes": "the note library steers the search agents — edit it at a terminal",
    # The status page shows the same thing to anybody, and a note on it is public
    # text: written at a terminal, by whoever runs the tracker.
    "status": "it is the public status page",
    "status note": "a status note is public — write it from a terminal",
    "status notes": "they are on the public status page",
    "status unnote": "a status note is public — remove it from a terminal",
    # The same argument `cloudflare` makes, one step further out. That command puts
    # the page on the internet; this one puts a message in somebody's inbox, which
    # is the only thing in the palette whose effect leaves the machine and cannot
    # be taken back. A misfire is not a wasted run slot, it is mail everybody
    # received. `notify preview` is beside it, unblocked, because it sends nothing.
    "notify send": "it emails people — run it from a terminal",
    # Credentials are made at a terminal, and there are two independent reasons.
    #
    # The mechanical one: `users add` and `users passwd` read their password with
    # `getpass`, and a run started through `webui/runner.py` has no stdin — the
    # prompt would hold the single run slot until the 45-minute timeout with
    # nothing on screen.
    #
    # The other one is the same argument `cloudflare` makes. These commands decide
    # who may reach the console, so running them *from* the console is a page that
    # can widen its own audience. `users` and `users rm` need no stdin at all and
    # are blocked anyway, because "which of these five can I run from here?" is a
    # worse rule to hold than "none of them".
    "users": "accounts are managed at a terminal",
    "users add": "it prompts for a password — run it in a terminal",
    "users passwd": "it prompts for a password — run it in a terminal",
    "users rm": "accounts are managed at a terminal",
    "users invite": "accounts are managed at a terminal",
    "users show": "accounts are managed at a terminal or on the admin page",
    "users edit": "accounts are managed at a terminal or on the admin page",
    "users disable": "accounts are managed at a terminal or on the admin page",
    "users enable": "accounts are managed at a terminal or on the admin page",
    "users signout": "accounts are managed at a terminal or on the admin page",
    "users admin": "only a terminal on the host can grant admin",
    "users notify": "it sends email to an address you type — run it in a terminal",
    "users approve": "accounts are managed at a terminal or on the admin page",
    "users approval": "only a terminal on the host decides who may sign up",
}

#: Flags that make no sense from a browser, or that would hand the request control
#: over where output goes. `--out` writes a file at a path the caller chooses; that
#: is a filesystem write with an attacker-supplied path, so the console exports
#: through its own download route instead.
BLOCKED_FLAGS: frozenset[str] = frozenset({"--out", "--rejects-out", "--db", "--data-dir"})


@lru_cache(maxsize=1)
def _enum_hints() -> dict[Any, tuple[str, ...]]:
    """Closed vocabularies for flags Typer only knows as free text.

    Several commands take a `str` and validate it themselves against a tuple in
    `vocab.py` — `--phase`, `--risk`, `--severity` — so the allowed values live in
    the help string and nowhere a form can read. Without this the console renders a
    text box, the operator types "constructing", and the run dies at argument
    parsing having taught them nothing.

    Sourced from the same tuples the CLI checks against, so the dropdown cannot
    offer a value the command would reject.

    **Keys are either a flag name or a `(command, flag)` pair**, and the pair wins.
    One flag name can mean two different vocabularies: `--kind` on `coverage` is an
    operator class from the roster and `--kind` on `ingest edgar` is a filer class
    from the EDGAR list, which also contains `utility` and `contractor`. A single
    name-keyed entry would have offered a value one of the two commands refuses,
    which is worse than offering nothing.

    Cached: `_flags_for` asks once per command, so ~60 times per catalog load, and
    the EDGAR vocabulary is read from a file. Restarting is how a changed roster
    reaches this, which is already true of the catalog itself.
    """
    from tracker.export import FORMATS
    from tracker.ingest.iso_maps import ISO_MAPS
    from tracker.roster import KINDS as OPERATOR_KINDS
    from tracker.vocab import PHASES, RISK_CATEGORIES, RISK_SEVERITIES

    hints: dict[Any, tuple[str, ...]] = {
        "--phase": tuple(PHASES),
        "--risk": tuple(RISK_CATEGORIES),
        "--severity": tuple(RISK_SEVERITIES),
        "--category": tuple(RISK_CATEGORIES),
        "--iso": tuple(sorted(ISO_MAPS)),
        "--sort": ("mw", "investment", "date", "confidence", "name"),
        # One name everywhere on purpose; `--llm` was taken by the resolve
        # commands' use-a-model-at-all switch before providers were plural.
        "--llm-provider": ("deepseek", "ollama"),
        "--by": ("category", "company", "state", "severity"),
        "fmt": tuple(FORMATS),
        ("coverage", "--kind"): tuple(OPERATOR_KINDS),
        ("coverage", "--status"): ("absent", "thin", "covered"),
    }
    # Data-driven, like the command it serves: `ingest edgar` validates against the
    # kinds actually present in the file rather than a list in code. A missing or
    # malformed file leaves the flag free text, which is what it was before.
    try:
        from tracker.ingest.edgar import load_companies

        companies, _, _ = load_companies()
        kinds = tuple(sorted({c.kind for c in companies if c.kind}))
        if kinds:
            hints[("ingest edgar", "--kind")] = kinds
    except Exception:  # a broken seed file must not stop the catalog loading
        pass
    return hints


#: Rendered as a section heading, in the order an operator meets them.
#:
#: Hand-written, unlike everything else here, because there is nothing in Typer
#: that knows `exposure` is an inspection and `merge` is a repair. The cost of
#: that is real and worth naming: a command left out of this table still appears,
#: but in an "Other" bucket at the bottom, which is where the four commands added
#: with `capex` and `duplicates` sat until they were listed.
GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("The loop", ("sync", "discover", "news", "prospect", "enrich", "search", "point")),
    (
        "Load data",
        (
            "ingest manual",
            "ingest pjm",
            "ingest crawl",
            "ingest queue",
            "ingest reread",
            "ingest recheck",
            "ingest edgar",
            "ingest geo",
        ),
    ),
    (
        "Inspect",
        (
            "list",
            "show",
            "risks",
            "exposure",
            "capex",
            "stats",
            "gaps",
            # Beside `gaps` deliberately: one measures the fields missing from the
            # rows we have, the other the operators missing from the database.
            "coverage",
            "clean",
            # Beside `clean`: that counts how sound the values are, this lists the
            # ones a run changed with the sentence behind each, which a count cannot.
            "changes",
            # Beside `changes`: the values a run emptied with no ruling behind them.
            "losses",
            # Beside both: how many stored values a verified answer key says are
            # right, which neither a count of quotes nor a diff can say.
            "answers",
            "answers show",
            # Why each wrong one is wrong and which step wrote it; what a proposed
            # check on a value's sentence would fix, lose and empty.
            "answers why",
            "answers try",
            # Beside `answers`: the share of a random sample of each night's changes a
            # person judged right — the measure of what the loop writes, which a fixed
            # answer key cannot be.
            "checks",
            "checks show",
            # Beside `answers`: which stored values are likeliest wrong, ranked for
            # the night's re-check, and one row's view from both models.
            "suspect",
            "suspect row",
            "suspect score",
            "suspect train",
            # How the news came in last night, per source.
            "news report",
            "queue",
            "queue stats",
            # What the page score set aside unread, what that may cost, and its cut.
            "queue score",
            "blocks",
            # Beside `blocks`: that groups one tranche's several names, this lists
            # the campuses whose tranches still do not add up, and draws one.
            "tranches",
            "tranches show",
            # The company registry: every company, its spellings, kind and parent.
            "company",
            "company show",
            "party list",
            "sources",
            "feeds",
            # Where this installation keeps its code and its data. A read, and the
            # first thing to look at when the console and a terminal disagree about
            # which database they are talking to.
            "paths",
            # The two reads behind the landing page: what is being watched, and
            # what changed on it.
            "watch",
            "digest",
            # Renders the email `notify send` would post, and sends nothing. A
            # read, so it belongs here rather than beside the command that mails.
            "notify preview",
            # What the mailer sent, failed to send, and when. A read of its ledger.
            "notify status",
            # Rules that apply to a place rather than a campus, and one with the
            # articles behind it and the projects it reaches.
            "conditions",
            "conditions show",
        ),
    ),
    (
        "Judge",
        ("review", "verify", "infer", "logic check", "audit", "audit check", "invariants", "facts"),
    ),
    (
        "Repair",
        (
            "duplicates",
            "duplicates park",
            "duplicates unpark",
            "duplicates parked",
            # The opposite question — one row holding several campuses. A read, beside
            # the reads it mirrors; the repair it points to is `logic rule-out`.
            "duplicates mixed",
            "merge",
            "exclude",
            "rename",
            "unalias",
            "logic resolve",
            # The same ruling `logic resolve` offers from its menu, by hand, for one
            # claim a person has already read and found wrong.
            "logic rule-out",
            # The decisions a later report says no longer hold, reopened. Free.
            "logic expire",
            "audit resolve",
            "logic conflicts",
            "risks confirm",
            # The model rules how a campus's tranches nest; a person rules or takes
            # one back by hand.
            "tranches review",
            "tranches rule",
            "tranches undo",
            # A person folds a spelling into a company, names it, or records its parent.
            "company alias",
            "company unalias",
            "company rename",
            "company parent",
            # A role that has ended: a former tenant, and taking that back.
            "party end",
            "party resume",
            "duplicates resolve",
            "queue check",
            "queue prune",
            "queue duplicates",
            "queue aside",
            "queue screen",
            "queue unreadable",
            # The model reads saved pages for rules that apply to a place; matching
            # them to projects is code; a rule read wrongly is dropped by hand.
            "conditions read",
            "conditions match",
            "conditions fold",
            "conditions drop",
            # Under Repair rather than Inspect: it is the only command in the
            # palette that writes a file the pipeline then obeys.
            "sources policy",
        ),
    ),
    # `watch add`/`watch rm` write, but what they write is a preference rather than
    # a fact about a project, which is why they sit here and not under Repair.
    #
    # `notify send` writes only its own ledger — who was sent what — never a fact
    # about a project. It is here because it is the one command whose effect leaves
    # the machine, which makes it maintenance of the channel rather than of the data.
    (
        "Maintain",
        (
            "init",
            "backfill",
            # Stores verified answers; a batch is checked whole before any is written.
            "answers load",
            # The nightly loop draws a sample; a person's answer to one is recorded.
            "checks draw",
            "checks mark",
            "export",
            "watch add",
            "watch rm",
            # Beside the two that edit the list, because it is the same statement
            # about which rows one person's page reads — see migration 0022.
            "watch all",
            "notify send",
        ),
    ),
    # Every one of these is in BLOCKED as well. They are listed so their argv can
    # be copied into a terminal, which is the only place they can run.
    (
        "Accounts",
        (
            "users",
            "users add",
            "users invite",
            "users approve",
            "users approval",
            "users show",
            "users edit",
            "users passwd",
            "users disable",
            "users enable",
            "users signout",
            "users admin",
            "users rm",
            "users notify",
        ),
    ),
)


@dataclass(frozen=True)
class Flag:
    name: str  # "--limit" or a positional's name
    kind: str  # bool | int | text | float | choice | path
    positional: bool = False
    required: bool = False
    default: Any = None
    help: str = ""
    choices: tuple[str, ...] = ()
    #: Typer's `list[str]` options, which the CLI accepts more than once
    #: (`--url A --url B`), and variadic positionals, which take any number of
    #: values in a row (`merge 4 7 9`). A request may send a list for these and
    #: only these.
    repeatable: bool = False

    def as_json(self) -> dict[str, Any]:
        return {
            "f": self.name,
            "t": self.kind,
            "positional": self.positional,
            "req": self.required,
            "d": self.default,
            "h": self.help,
            "o": list(self.choices),
            "many": self.repeatable,
        }


@dataclass(frozen=True)
class Command:
    name: str  # "sync" or "ingest crawl"
    help: str
    cost: str  # free | llm
    flags: tuple[Flag, ...]
    blocked: str | None = None
    #: What this command destroys, or None. Orthogonal to `cost`.
    destroys: str | None = None

    @property
    def needs_confirmation(self) -> bool:
        """Whether the runner requires the command name typed back."""
        return self.cost == "llm" or self.destroys is not None

    def as_json(self) -> dict[str, Any]:
        return {
            "cmd": self.name,
            "desc": self.help,
            "cost": self.cost,
            "blocked": self.blocked,
            "destroys": self.destroys,
            "flags": [f.as_json() for f in self.flags],
        }


def _kind_of(param) -> tuple[str, tuple[str, ...]]:
    """Map a click parameter type onto something a form can render.

    Duck-typed on purpose. Typer 0.27 vendors click privately as `typer._click`, so
    there is no importable `click` to isinstance against and reaching into the
    private module would break on the next typer release.
    """
    ptype = getattr(param, "type", None)
    name = (getattr(ptype, "name", "") or "").lower()
    choices = tuple(str(c) for c in (getattr(ptype, "choices", None) or ()))
    if choices:
        return "choice", choices
    if getattr(param, "is_flag", False) or name == "boolean":
        return "bool", ()
    if name in {"integer", "int"}:
        return "int", ()
    if name in {"float", "number"}:
        return "float", ()
    if name in {"path", "file", "directory"}:
        return "path", ()
    return "text", ()


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


def _flags_for(command, name: str = "") -> tuple[Flag, ...]:
    hints = _enum_hints()
    out: list[Flag] = []
    for param in command.params:
        if getattr(param, "hidden", False):
            continue
        opts = list(getattr(param, "opts", ()) or ())
        positional = not any(o.startswith("-") for o in opts)
        # The long form is the stable one; `-v` can be re-lettered without notice.
        flag_name = (
            param.name
            if positional
            else next((o for o in opts if o.startswith("--")), opts[0] if opts else param.name)
        )
        if flag_name in {"--help", "help"} or flag_name in BLOCKED_FLAGS:
            continue
        kind, choices = _kind_of(param)
        # The command-specific vocabulary first: see `_enum_hints`.
        if not choices:
            found = hints.get((name, flag_name)) or hints.get(flag_name)
            if found:
                kind, choices = "choice", found
        out.append(
            Flag(
                name=flag_name,
                kind=kind,
                positional=positional,
                required=bool(getattr(param, "required", False)),
                default=_jsonable(getattr(param, "default", None)),
                help=getattr(param, "help", "") or "",
                choices=choices,
                # Click marks a `list[str]` option `multiple` and a variadic
                # positional `nargs=-1`. Read both rather than keeping a
                # hand-written list, so a new repeatable parameter works without
                # anyone remembering this file exists.
                repeatable=(
                    bool(getattr(param, "multiple", False)) or getattr(param, "nargs", 1) == -1
                ),
            )
        )
    return tuple(out)


def _walk(group, prefix: str = "") -> list[Command]:
    out: list[Command] = []
    for name, command in sorted(getattr(group, "commands", {}).items()):
        # `_print_standing` was registered by a stray decorator once; anything whose
        # name is not a real word is a bug in the CLI, not a command to offer.
        if name.startswith(("_", "-")):
            continue
        full = f"{prefix}{name}"
        if hasattr(command, "commands"):
            out.extend(_walk(command, prefix=f"{full} "))
            # A group that runs on its own — `duplicates`, `audit`, `risks` — is
            # also a command, and skipping it removed three listings from the
            # console the day each grew a subcommand. The group's own parameters
            # live on its callback, which is where `_flags_for` reads them from.
            if not getattr(command, "invoke_without_command", False):
                continue
        out.append(
            Command(
                name=full,
                help=(command.help or "").strip().split("\n\n")[0].replace("\n", " "),
                cost="llm" if full in LLM_COMMANDS else "free",
                flags=_flags_for(command, full),
                blocked=BLOCKED.get(full),
                destroys=DESTRUCTIVE.get(full),
            )
        )
    return out


def load() -> list[Command]:
    """Every runnable command, read out of the live Typer app."""
    import typer.main

    from tracker.cli import app

    return _walk(typer.main.get_command(app))


def by_name() -> dict[str, Command]:
    return {c.name: c for c in load()}


def grouped_json() -> list[dict[str, Any]]:
    """The catalog as the console renders it: named sections, then the rest."""
    commands = by_name()
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for label, names in GROUPS:
        items = [commands[n].as_json() for n in names if n in commands]
        seen.update(n for n in names if n in commands)
        if items:
            out.append({"group": label, "items": items})
    rest = [c.as_json() for name, c in sorted(commands.items()) if name not in seen]
    if rest:
        out.append({"group": "Other", "items": rest})
    return out


class InvalidRequest(ValueError):
    """The posted command or flags are not something the catalog permits."""


def parse_command_line(text: str) -> tuple[str, dict[str, Any]]:
    """Turn a typed line into ``(command, flags)`` this catalog recognises.

    For the console's command box. It looks like a terminal and is deliberately
    not one: **there is no shell here at any point**. This produces the same
    `(cmd, flags)` pair the form produces, `build_argv` turns that into the same
    validated argument list, and everything outside the catalog — `cd`, `rm`, a
    pipe, a semicolon, a backtick — is a word the catalog has never heard of and
    is refused by name. A leading `tracker` is accepted and ignored, because
    people will type it.

    Quoting is handled with `shlex` in POSIX mode purely as a *tokeniser*: it is
    what splits `--name "Stargate Abilene"` into two words. None of the shell
    behaviour `shlex` knows about is applied to the result.

    Boolean flags take no value. Everything else consumes the next token, and a
    flag given twice becomes a list — which `build_argv` accepts only where the
    CLI itself is repeatable, so `--url a --url b` works and `--limit 1 --limit 2`
    is refused there rather than silently taking one.
    """
    import shlex

    try:
        tokens = shlex.split(text.strip(), comments=False, posix=True)
    except ValueError as exc:  # an unbalanced quote
        raise InvalidRequest(f"unbalanced quotes: {exc}") from None
    if not tokens:
        raise InvalidRequest("nothing to run")
    if tokens[0] == "tracker":
        tokens = tokens[1:]
    if not tokens:
        raise InvalidRequest("nothing to run after `tracker`")

    commands = by_name()
    # Longest match first, so `ingest crawl` is not read as `ingest` with a stray
    # positional and `logic check` is not read as `logic`.
    name = None
    for size in (3, 2, 1):
        candidate = " ".join(tokens[:size])
        if candidate in commands:
            name, tokens = candidate, tokens[size:]
            break
    if name is None:
        guess = _closest(tokens[0], commands)
        hint = f" Did you mean `{guess}`?" if guess else ""
        raise InvalidRequest(f"there is no `{tokens[0]}` command.{hint}")

    command = commands[name]
    known = {f.name: f for f in command.flags}
    positionals = [f for f in command.flags if f.positional]
    flags: dict[str, Any] = {}

    def remember(key: str, value: Any) -> None:
        if key in flags:
            existing = flags[key] if isinstance(flags[key], list) else [flags[key]]
            flags[key] = [*existing, value]
        else:
            flags[key] = value

    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.startswith("-"):
            key, _, inline = token.partition("=")
            flag = known.get(key)
            if flag is None:
                guess = _closest(key, known)
                hint = f" Did you mean `{guess}`?" if guess else ""
                raise InvalidRequest(f"`{name}` has no `{key}` option.{hint}")
            if flag.kind == "bool":
                if inline:
                    raise InvalidRequest(f"`{key}` is a switch and takes no value")
                flags[key] = True
                index += 1
                continue
            if inline:
                remember(key, inline)
                index += 1
                continue
            if index + 1 >= len(tokens):
                raise InvalidRequest(f"`{key}` needs a value")
            remember(key, tokens[index + 1])
            index += 2
            continue

        if not positionals:
            raise InvalidRequest(f"`{name}` takes no arguments, so `{token}` is unexpected")
        # A variadic positional swallows the rest; otherwise fill them in order.
        target = positionals[0] if positionals[0].repeatable else positionals.pop(0)
        remember(target.name, token)
        index += 1

    return name, flags


def _closest(word: str, options) -> str | None:
    """The nearest known name, for a typo. None when nothing is close enough."""
    import difflib

    matches = difflib.get_close_matches(word, list(options), n=1, cutoff=0.7)
    return matches[0] if matches else None


def build_argv(cmd: str, flags: dict[str, Any], *, db_path: Any = None) -> list[str]:
    """Validate a request and return the argv to execute.

    Every element is produced here from the catalog, never from concatenating the
    caller's text into a command line. An unknown command or an unknown flag is an
    error rather than something to pass through — passing through is how a
    ``--db`` or an ``--out`` would arrive.

    ``db_path`` is injected by the runner, not accepted from the request: `--db`
    is in :data:`BLOCKED_FLAGS` precisely so a caller cannot point a run at
    another database, and the console must still tell the child which one it is
    serving. Without it a run resolves the default path from its own working
    directory and quietly operates on a different file than the page displays.
    """
    import sys

    commands = by_name()
    command = commands.get(cmd)
    if command is None:
        raise InvalidRequest(f"unknown command {cmd!r}")
    if command.blocked:
        raise InvalidRequest(f"{cmd} cannot be run from the console: {command.blocked}")

    known = {f.name: f for f in command.flags}
    # `--db` is a callback option, so it belongs before the subcommand.
    prefix = ["--db", str(db_path)] if db_path is not None else []
    argv: list[str] = [sys.executable, "-m", "tracker", *prefix, *cmd.split()]
    positionals: list[str] = []

    for raw_name, raw_value in (flags or {}).items():
        flag = known.get(raw_name)
        if flag is None:
            raise InvalidRequest(f"{cmd} has no flag {raw_name!r}")
        if raw_value is None or raw_value == "":
            continue
        if flag.kind == "bool":
            if bool(raw_value):
                argv.append(flag.name)
            continue

        # A list is only ever allowed where the CLI itself takes the option more
        # than once. Anywhere else it would silently stringify to "['a', 'b']"
        # and be passed as one nonsense argument.
        if isinstance(raw_value, list | tuple):
            if not flag.repeatable:
                raise InvalidRequest(f"{raw_name} takes a single value, not a list")
            values = [str(v) for v in raw_value if str(v).strip()]
        else:
            values = [str(raw_value)]

        for value in values:
            if flag.choices and value not in flag.choices:
                raise InvalidRequest(
                    f"{raw_name} must be one of: {', '.join(flag.choices)} (got {value!r})"
                )
            if flag.kind in {"int", "float"}:
                try:
                    float(value)
                except ValueError:
                    raise InvalidRequest(f"{raw_name} must be a number (got {value!r})") from None
            if flag.positional:
                positionals.append(value)
            else:
                argv += [flag.name, value]

    missing = [
        f.name for f in command.flags if f.required and f.name not in (flags or {}) and f.positional
    ]
    if missing:
        raise InvalidRequest(f"{cmd} needs {', '.join(missing)}")

    return argv + positionals


__all__ = [
    "BLOCKED",
    "BLOCKED_FLAGS",
    "DESTRUCTIVE",
    "GROUPS",
    "LLM_COMMANDS",
    "Command",
    "Flag",
    "InvalidRequest",
    "build_argv",
    "by_name",
    "grouped_json",
    "load",
]
