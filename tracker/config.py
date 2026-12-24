"""Runtime settings, from environment or a gitignored `.env`.

pydantic-settings gives real-env-wins-over-dotenv precedence for free. The API
key is a `SecretStr` for a specific reason: Typer and Rich print local variables
in tracebacks, so a plain `str` would leak the key into any crash output an
operator might paste into a bug report.
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Final, Literal

from pydantic import AwareDatetime, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

#: **The DeepSeek model every tier runs on. This is the line to change when
#: DeepSeek ships a new one.**
#:
#: It is one constant rather than three defaults because the three tiers were the
#: same string copied three times, and a provider that renames its models faster
#: than this project releases will eventually have two of them updated and one
#: forgotten — which fails as a 404 on whichever path is least exercised.
#:
#: To move every tier without a deploy, set `TRACKER_DEEPSEEK_MODEL_ALL` in the
#: host's `.env`; a tier pinned by its own variable is left where it was pinned.
#:
#: **The id carries no version, and that is DeepSeek's naming, not a shortcut.**
#: `deepseek-flash` is the published id for the current flash model; the versioned
#: `deepseek-v4-flash` is deprecated and still routed to it, which is why the old
#: value here kept working long after the model behind it changed. Inventing a
#: versioned id — `deepseek-v4.1-flash`, matching the model's *name* rather than
#: its id — is not routed anywhere, and fails every call. Check the published id
#: rather than deriving it from a release note:
#: https://api-docs.deepseek.com/zh-cn/quick_start/pricing
DEEPSEEK_MODEL: Final = "deepseek-flash"

#: The subscriptions every model call can go to (`Settings.plan_provider`), by the
#: name a person reads in a log, an error or `tracker provider`.
PLAN_NAMES: Final = {"opencode": "OpenCode Go", "openkodo": "OpenKodo"}

#: Marker used to locate the project root by walking up from the CWD, so
#: `tracker list` works from any subdirectory.
_ROOT_MARKER = "pyproject.toml"


def find_project_root(start: Path | None = None) -> Path:
    """Nearest ancestor of the CWD containing pyproject.toml, else the CWD.

    A component of :func:`home` rather than something to call directly: what
    follows the *user* is `home()`, and what ships with the code is found under
    :func:`package_root`.
    """
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / _ROOT_MARKER).is_file():
            return candidate
    return here


def package_root() -> Path:
    """The `tracker` package directory itself — where the data that SHIPS lives.

    Migrations, the seed files, the prompts, the dashboard template and the console's
    static assets are all inputs the code cannot run without, so they live inside the
    package and are found relative to this file. That is the whole reason they were
    moved under `tracker/`: a wheel contains the package and nothing else, so anything
    anchored a directory above it exists only in a checkout.
    """
    return Path(__file__).resolve().parent


def install_root() -> Path:
    """Deprecated alias for :func:`home`. Kept for one release.

    It used to mean "the directory containing the package", which is the repo root in
    an editable install and `site-packages/` in a wheel — one name for two unrelated
    things, and the reason `tracker init` could not run outside a checkout. The two
    meanings are now :func:`package_root` and :func:`home`.
    """
    return home()


def _user_data_dir() -> Path:
    """Where this platform expects an application to keep its own data."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        return Path(base) / "tracker"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "tracker"
    base = os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
    return Path(base) / "tracker"


@lru_cache(maxsize=1)
def home() -> Path:
    """Where THIS INSTALLATION keeps its data: the database, `.env`, caches, backups.

    Distinct from :func:`package_root`, which is where the code and its shipped inputs
    live. Conflating the two is what made an installed `tracker` unusable — every
    command died looking for `migrations/` beside `site-packages/tracker`, and the
    database landed wherever the operator happened to be standing.

    Four rules, in order, and the second is the one that matters for everybody already
    running this:

    1. **`TRACKER_HOME`**, when set. The only way to say it outright.
    2. **The checkout the installed package sits in**, when there is one — an editable
       install (`pip install -e .`) leaves the package inside the repo, so the parent
       carrying `pyproject.toml` is the project. This is what every existing developer
       and the production host have, and it resolves to exactly the directory
       `install_root()` used to return. Nothing moves for them.
    3. **The nearest checkout above the current directory**, for a non-editable install
       used from inside a project — the old `find_project_root()` behaviour, kept
       because running `tracker` in a checkout should use that checkout's data.
    4. Otherwise **the platform's user-data directory**, which is what makes
       `pipx install` and `cd anywhere` work at all.

    Cached: it cannot change while a process runs, and it is consulted per settings
    read. `home.cache_clear()` in tests.
    """
    told = os.environ.get("TRACKER_HOME")
    if told and told.strip():
        return Path(told).expanduser().resolve()
    beside = Path(__file__).resolve().parent.parent
    if (beside / _ROOT_MARKER).is_file():
        return beside
    here = find_project_root()
    if (here / _ROOT_MARKER).is_file():
        return here
    return _user_data_dir()


def cache_dir(kind: str = "articles") -> Path:
    """A cache directory under :func:`home`, created on demand.

    One function rather than twelve copies of `cache_dir("articles")`,
    and under `home` rather than beside the package: a wheel install would otherwise
    write fetched articles into `site-packages`, where they are shared by every
    database on the machine and destroyed by the next `pipx reinstall`.
    """
    path = home() / ".cache" / kind
    path.mkdir(parents=True, exist_ok=True)
    return path


def seed_path(name: str) -> Path:
    """A seed file: this installation's copy if it has one, else the packaged default.

    The seed files are inputs a person edits — which operators to chase, which feeds to
    poll, which publishers to trust — so they ship with sensible defaults and can be
    overridden per installation without touching the package. `tracker paths` prints
    which of the two is live for each of them.
    """
    override = home() / "seed" / name
    return override if override.is_file() else package_root() / "seed" / name


def without_links(user_agent: str) -> str:
    """`user_agent` with any URL taken out, the name and the contact kept.

    ``dc-tracker/0.1 (+https://…/crawler.md; you@example.com)`` becomes
    ``dc-tracker/0.1 (you@example.com)``. See `Settings.user_agent_for`.
    """
    import re

    text = re.sub(r"\+?https?://[^\s;)]+\s*;?\s*", "", user_agent)
    text = re.sub(r"\(\s*\)", "", re.sub(r"\(\s+", "(", text))
    return " ".join(text.split()) or user_agent


class Settings(BaseSettings):
    # Two .env locations, and the order matters. pydantic-settings resolves a
    # relative env_file against the CURRENT DIRECTORY, so a bare ".env" is
    # invisible the moment `tracker` is run from anywhere but the project root —
    # which is the normal case now that the CLI is on PATH. The project's own
    # .env is therefore given as an absolute path.
    #
    # A .env in the current directory is still read, and listed second so it
    # wins: that makes a per-directory override possible without editing the
    # project's file.
    model_config = SettingsConfigDict(
        env_prefix="TRACKER_",
        env_file=(home() / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- DeepSeek ---------------------------------------------------------
    # One platform, one host, OpenAI-compatible. Replaced MiniMax, whose two
    # platforms had non-interchangeable keys, no structured output, and a
    # separate no-think model to work around.
    deepseek_api_key: SecretStr | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = DEEPSEEK_MODEL

    #: Move every tier at once, from the environment, without a deploy.
    #:
    #: The three model settings below each answer a different question and are
    #: worth keeping separate — but the commonest change by far is "DeepSeek
    #: renamed everything again", and doing that three times in a `.env` is three
    #: chances to miss one. A tier set explicitly by its own variable wins over
    #: this, so pinning one tier and floating the rest is the shape it supports.
    deepseek_model_all: str | None = None

    #: Model used for *judgement* rather than extraction — `tracker infer`,
    #: `tracker logic conflicts`, and the agent loop behind `logic resolve`.
    #:
    #: **Kept as its own setting, no longer a heavier model.** It ran on
    #: `deepseek-v4-pro` on the argument that these are the places the tool asks a
    #: question it cannot look up — which obstacle binds, which of five quote-backed
    #: figures a project holds — and that one call per project or per contested
    #: field made depth affordable where reading every article does not.
    #:
    #: That argument held while the tiers were a generation apart. The current
    #: flash model is a later one than `v4-pro`, so paying the pro rate now buys an
    #: older model,
    #: and the agent loop is the heaviest consumer here at nine to twelve calls a
    #: finding — the place a per-token premium hurts most. **This has not been
    #: measured on this corpus.** If judgement gets visibly worse, the honest test
    #: is one overnight round with this pinned back to a pro model.
    #:
    #: The depth dial is the `thinking` parameter rather than the model name (see
    #: :data:`deepseek_infer_effort` and `tracker.llm`), so the two levers are
    #: still separate and effort is untouched by this change.
    deepseek_reasoning_model: str = DEEPSEEK_MODEL

    #: How hard each reasoning tier thinks. Two settings, because the two tiers
    #: have opposite cost shapes and the same number cannot serve both.
    #:
    #: Extraction is the high-volume path — every article, every run — so effort
    #: here multiplies the token bill by the size of the corpus. `high` buys the
    #: judgement the job needs (which megawatt figure is the site's, which dollar
    #: figure is this campus's) without paying `max` several thousand times over.
    #: If the bill bites, `low` is the first lever, ahead of turning it off.
    deepseek_extraction_effort: Literal["low", "high", "max"] = "high"

    #: `tracker infer` is ONE call per project, against a whole row, asking for the
    #: conclusion the database cannot look up — which obstacle actually binds, and
    #: what would show the project still moving. It is the most reasoning-shaped
    #: question in the tool and the cheapest place to pay for depth, so it runs at
    #: `max` while extraction does not.
    deepseek_infer_effort: Literal["low", "high", "max"] = "max"

    #: The agent loop, which is neither of the two above and was billed as though it
    #: were the second one.
    #:
    #: `deepseek_infer_effort` is `max` because `infer` is **one call per project** —
    #: that is the whole argument for paying for depth there. `logic resolve --agent`
    #: reuses the same reasoning extractor and makes **nine to twelve calls per
    #: finding**, so it inherited `max` and paid it on every turn of every loop.
    #: Measured on the first overnight run: 10,557,219 tokens for 40 findings, about
    #: 264,000 each, against an estimate of 45,000.
    #:
    #: `high` because the depth is still wanted — the judgement is "does this
    #: sentence support this figure", which is the same shape extraction asks at
    #: `high` — but paid once per turn rather than at the `max` tier. `low` is the
    #: next lever if the bill still bites, ahead of shortening what it may read.
    deepseek_agent_effort: Literal["low", "high", "max"] = "high"

    #: The per-item judgements: one call per obstacle, per audit finding, per
    #: contested field, per disagreement an enrich run created — each choosing from a
    #: short closed menu against evidence already in the prompt.
    #:
    #: They inherited `max` the way the agent loop once did, by reusing the factory
    #: built for `infer`, whose case for depth is "one call per project". These are
    #: not one per project: a night's `risks confirm` alone is 40 of them a round, and
    #: `audit resolve` 60. The question each asks — does this sentence state this
    #: obstacle, which printed figure is this campus's — is the shape extraction
    #: answers at `high`, and `max` in the 6,000 tokens a reply was then allowed is also
    #: how `risks confirm` came back truncated and was retried. `max` stays one setting
    #: away for anyone who measures it doing better.
    deepseek_judgement_effort: Literal["low", "high", "max"] = "high"

    #: How long one API call may take in all, seconds.
    #:
    #: It was a fixed 120, and a non-streamed reply arrives only when it is finished,
    #: so any call that reasoned for longer than two minutes was cut off — and every
    #: retry reasoned as long again and was cut off the same way. `logic conflicts`
    #: on the judgement tier writes answers past 30,000 tokens; on one run 52 of 197
    #: fields failed like that, and 24 of the 54 retried failed again, the same
    #: fields each time. Ten minutes matches `ollama_timeout_s`; a call that is
    #: genuinely stuck still ends.
    #:
    #: A streamed call (:data:`deepseek_stream`) is held to this as a deadline, and a
    #: reply still being written then comes back cut off, like one that reached its
    #: length (`llm.assemble_stream`); a non-streamed one, which says nothing until it
    #: is done, has it as its read timeout.
    deepseek_timeout_s: float = Field(default=600.0, gt=0)

    #: Stream API replies, so a dead connection shows itself in
    #: :data:`deepseek_idle_timeout_s` instead of :data:`deepseek_timeout_s`.
    #:
    #: A non-streamed reply sends nothing until it is finished, so a connection that
    #: has died looks exactly like a long answer: the call waited the full ten
    #: minutes, three attempts in a row. It happened 9 to 31 times a night in
    #: November 2026, and because the passes then asked in waves of six, each wait
    #: held five finished answers idle with it — on 2026-11-20 the conditions step sat 25
    #: minutes on one page. A streamed reply sends a token every fraction of a second
    #: while it is alive, so silence is a reliable sign it is not. The reply is put
    #: back together into the non-streamed shape, so nothing downstream knows.
    #: `false` sends every call whole, as before.
    #:
    #: The proxy was blamed for those waits, and it was this tool: after one failed
    #: call it closed the connections its other workers were reading from, which it no
    #: longer does (`tracker.llm.reset_client`). All 258 in the log from 11-07 to 11-23
    #: came after that, and none in the 14,076 calls of commands where it never
    #: happened. A connection does go quiet by itself now and then (26 times from 11-24
    #: to 12-23), and that is what this is for.
    deepseek_stream: bool = True

    #: How long a streamed reply may go without sending anything, seconds.
    #:
    #: Measured on OpenCode Go (2026-11-22): the first chunk arrives in under two
    #: seconds and the rest follow continuously. Three minutes leaves room for a
    #: provider queueing the request at a busy hour, and is still a third of the
    #: ten-minute wait it replaces.
    deepseek_idle_timeout_s: float = Field(default=180.0, gt=0)

    #: What a command that spends does when it starts in DeepSeek's peak hours
    #: (09:00-12:00 and 14:00-18:00 Beijing, Monday to Friday), when every call costs
    #: double. `refuse` treats the hour like a missing key, before anything is fetched
    #: or paid for; `warn` logs once and carries on; `off` says nothing. Only commands
    #: arm it — the console's briefing panels never do. See `tracker.llm.check_peak`.
    peak_guard: Literal["refuse", "warn", "off"] = "refuse"

    # --- The reserve: OpenCode Go -----------------------------------------
    #: A second provider, used **when DeepSeek cannot pay**: a balance below
    #: :data:`deepseek_min_balance` when a command starts, or a 402 part-way through
    #: (see :data:`reserve_when`). An empty balance used to end the night where it
    #: happened: every later call failed the same way, and a loop that had spent half
    #: its budget stopped with half its work undone.
    #:
    #: OpenCode Go serves the same DeepSeek models through the same OpenAI-style
    #: API, so nothing about a request changes but the address, the key and the
    #: model's name. It is a subscription with dollar ceilings per model — a month,
    #: a week at half of that, five hours at a fifth — and a full overnight loop is
    #: about $5 at its off-peak rates. When it is exhausted too, calls fail as they
    #: did before there was a reserve.
    #:
    #: Unset, there is no reserve and an empty balance fails as it always did.
    opencode_go_api_key: SecretStr | None = None
    opencode_go_base_url: str = "https://opencode.ai/zen/go/v1"
    #: Every tier goes to this one model on the reserve. The tiers here differ by
    #: reasoning effort, not by model, so one name covers them. The 4.1 flash model
    #: rather than 4: same price, and twice the monthly ceiling on Go.
    opencode_go_model: str = "deepseek-v4.1-flash"

    #: Which subscription the reserve is: `opencode` (OpenCode Go) or `openkodo`
    #: (OpenKodo's Go plan). `tracker provider` shows and switches it, by rewriting
    #: this one line of `.env`; `TRACKER_PLAN_PROVIDER=openkodo` in the environment
    #: switches a single run. Both serve DeepSeek's flash model over the same
    #: OpenAI-style API at DeepSeek's own prices, so a request differs only in its
    #: address, key, model id and OpenCode's session header -- and the nightly budget
    #: in which usage meter it reads (`tracker.spend.read_plan_usage`).
    #:
    #: OpenKodo came in on 2026-12-15 because it names the DeepSeek build in its model
    #: id (`-1214`), so the build cannot change under the tracker unannounced, as it
    #: did on Go that day.
    plan_provider: Literal["opencode", "openkodo"] = "opencode"
    openkodo_api_key: SecretStr | None = None
    openkodo_base_url: str = "https://api.openkodo.ai/v1"
    #: Versioned, unlike Go's: moving to a newer DeepSeek build is a change here.
    openkodo_model: str = "deepseek-v4.1-flash-1214"

    #: When a run goes to the reserve.
    #:
    #: `always` (the default since 2026-10-19): every model call goes to OpenCode Go,
    #: and DeepSeek's own key pays only for DeepSeek's Fetch tool
    #: (`fetch.DeepSeekFetcher`), whose balance a model call must not spend. Without a
    #: Go key a model call then refuses, rather than spend it.
    #: `low_balance`: each command asks DeepSeek's balance endpoint once and starts on
    #: the reserve when the balance is below :data:`deepseek_min_balance`; a 402
    #: part-way through still moves it. `empty` is the oldest rule, DeepSeek until it
    #: answers 402.
    reserve_when: Literal["low_balance", "empty", "always"] = "always"

    #: The DeepSeek balance, in the account's currency (CNY), below which a command
    #: starts on the reserve. ¥1 is a handful of calls; a night of the overnight loop
    #: is capped at ¥12 (`overnight.sh --cny`), so a balance under that runs out
    #: mid-night and the rest goes to the reserve by the 402 path.
    deepseek_min_balance: float = Field(default=1.0, ge=0.0)

    #: Model for the drawer's written briefing — the one call a person waits for.
    #:
    #: A third setting, because this job's constraint is neither volume nor depth
    #: but *latency*: the panel generates when a row is opened, so the model's
    #: speed is the page's speed.
    #:
    #: **This setting used to carry the workaround; DeepSeek carries it natively.**
    #: On MiniMax the only way to stop a model spending the first ten to forty
    #: seconds inside an invisible `<think>` block was to pick the one model that
    #: could not think at all (`M2-her`, 2.7s to first visible word against 12-47s
    #: for every other model in the roster) — and to accept that a dialogue model
    #: got the data wrong: on Fairwater it wrote "All tracks complete" over a
    #: construction track that had reached nothing, and named a utility and a permit
    #: process that appear nowhere in the data. `thinking`, `reasoning_effort` and
    #: `enable_thinking` were all accepted by MiniMax and all silently ignored, so
    #: there was no other lever.
    #:
    #: DeepSeek honours `thinking: {"type": "disabled"}`, so the fast path is now
    #: the *same* model as everything else with reasoning switched off at request
    #: time, and the accuracy trade is gone. Kept as a setting because the fast
    #: path's model is still a legitimate thing to want to change independently.
    #:
    #: Two things outside this setting still bound the reply, and both still earn
    #: their place: the prompt asks for an `[[END]]` sentinel and `overview.RUNAWAY`
    #: cuts the stream there.
    deepseek_fast_model: str = DEEPSEEK_MODEL

    @model_validator(mode="after")
    def _apply_model_all(self) -> Settings:
        """Let one variable move every tier that is not pinned to its own.

        `model_fields_set` is what makes "not pinned" answerable: it holds the
        names the environment or the caller actually supplied, so a tier left at
        its default follows `deepseek_model_all` while one set explicitly does
        not. Without that distinction the override would silently overwrite a
        deliberate pin, which is the opposite of what an override is for.
        """
        if not self.deepseek_model_all:
            return self
        for name in ("deepseek_model", "deepseek_reasoning_model", "deepseek_fast_model"):
            if name not in self.model_fields_set:
                object.__setattr__(self, name, self.deepseek_model_all)
        return self

    #: Send `response_format={"type": "json_object"}` on the JSON-returning calls.
    #:
    #: Off by default, and the default is the recommendation. DeepSeek's own docs
    #: attach two conditions to JSON mode: the prompt must contain the word `json`,
    #: and the endpoint "has a probability of returning empty content". This
    #: codebase already enforces the JSON contract in `tracker.llm` by parse →
    #: repair → validate → retry, which recovers from prose-wrapped JSON but cannot
    #: recover from an empty reply. Turning this on trades a failure we handle for
    #: one we do not, so it stays a measured experiment rather than a default.
    deepseek_json_mode: bool = False

    # --- Local LLM (Ollama) ------------------------------------------------------
    #: Which provider answers when no `--llm-provider` flag says otherwise.
    #:
    #: `deepseek` stays the default deliberately: stored values carry no record of
    #: which model produced them, so a silent switch to a different model is a
    #: quality change nothing downstream can detect. Going local is per run
    #: (`--llm-provider ollama`) or per machine (this setting in `.env`), never an
    #: accident.
    llm_provider: Literal["deepseek", "ollama"] = "deepseek"

    #: A provider for the judgement tier alone — `risks confirm`, `audit resolve`,
    #: `logic conflicts` and enrich's settle step — when it should differ from
    #: :data:`llm_provider`. None follows `llm_provider`.
    #:
    #: Each of those is a pick from a short closed menu against evidence already in
    #: the prompt, the least demanding question the tool asks, so it is the first
    #: place a local model is worth trying while extraction and the agent stay on the
    #: API. `overnight.sh --local-judgement` sets it for a night. Nobody has measured
    #: a local model's answers here yet; read a night's rulings before leaving it on.
    judgement_provider: Literal["deepseek", "ollama"] | None = None

    #: Where the Ollama server answers. Loopback by default: the tracker runs on
    #: the same machine as the model, and nothing here should assume otherwise.
    ollama_base_url: str = "http://127.0.0.1:11434"

    #: The model tag, as `ollama list` prints it.
    ollama_model: str = "qwen3.8:27b-mlx"

    #: Context window requested per call, as `options.num_ctx`.
    #:
    #: Load-bearing, not a tuning knob: Ollama's own default is a few thousand
    #: tokens and input beyond it is TRUNCATED SILENTLY — against article-sized
    #: extraction prompts that means reading half the article and rejecting quotes
    #: the model never saw. 32k covers every prompt this tool sends with room to
    #: spare; the installed model itself takes 262k, so raising this costs memory,
    #: not correctness.
    ollama_num_ctx: int = Field(default=32768, ge=2048)

    #: Read timeout per call, seconds. Far above the API's 120: a local model
    #: prefills a 20k-token article at hundreds of tokens a second and generates
    #: at tens, and a thinking pass on top of that is minutes, not seconds. A
    #: timeout that fires mid-generation wastes everything it already computed.
    ollama_timeout_s: float = Field(default=600.0, gt=0)

    #: Let the judge, a small model on the Ollama server above, read each replaced value the
    #: nightly check may hold (`tracker.judge`, `tracker.swapcheck`). Which model that is
    #: stands in `seed/swapcheck.json` beside the weights fitted to its answers. Without the
    #: server or the model the check decides by what the row says, as it does on `false`.
    judge: bool = True

    # --- Web search ------------------------------------------------------------
    # Which backend `tracker search` and `tracker enrich` use: "auto" picks the
    # first one that has a key, in the order google, brave, serper.
    #
    # Every option is an official API. Scraping result pages is deliberately not
    # offered: it breaks the search engines' terms, gets blocked in practice, and
    # would contradict this project's decision not to defeat other sites' access
    # controls either.
    #
    # There is no "bing" option. Microsoft **retired** the standalone Bing Search
    # APIs on 2025-08-11 (their own docs page carries `is_retired: true`), so no
    # new subscription key can be created. Its successor, Grounding with Bing
    # Search in Azure AI Foundry, is licensed for grounding a model's reply rather
    # than for building a database of stored facts and citations, which is exactly
    # what this tool does. Brave is the closest drop-in: an independent index, a
    # free tier, one header, no cloud account.
    search_provider: str = "auto"

    # Google Programmable Search — the official Custom Search JSON API. Two values,
    # both free:
    #   key  https://developers.google.com/custom-search/v1/introduction
    #   cx   https://programmablesearchengine.google.com  (set to search the
    #        whole web, not a fixed site list)
    # Free tier is 100 queries/day, roughly 1000 candidate URLs.
    google_api_key: SecretStr | None = None
    google_cse_id: str | None = None

    # Brave Search — independent index, one key, no cloud account.
    #   https://api-dashboard.search.brave.com  (free tier: 2000 queries/month)
    brave_api_key: SecretStr | None = None

    # Serper — Google results over a simple JSON API, 2500 free credits.
    #   https://serper.dev
    serper_api_key: SecretStr | None = None

    # Bocha (博查) — registers from mainland China with no Cloudflare challenge,
    # which is the whole reason it is here. Its index is Chinese-web-heavy and
    # thin on US trade press at article depth; see BochaProvider for the measured
    # detail before relying on it for citations.
    #   https://open.bochaai.com
    bocha_api_key: SecretStr | None = None

    #: Results requested per query. Google caps a single call at 10; Brave allows
    #: 20 but 10 keeps every backend comparable and the quota predictable.
    search_results_per_query: int = Field(default=10, ge=1, le=10)
    #: Queries per run, so a bad query set cannot exhaust the daily quota.
    search_max_queries: int = Field(default=10, ge=1, le=100)
    #: Days a search result is reused by `enrich` and the agents' `search_web`
    #: before the query is sent again. 0 turns the cache off.
    #:
    #: Their queries are built from a row's name and gaps, which change slowly, and
    #: each command is a fresh process, so the in-run memo forgot them between runs:
    #: one night's loop sent 487 queries, most of them the same queries round after
    #: round. Discovery (`tracker search`) never reads this cache — finding what was
    #: published this week is its whole job.
    search_cache_days: int = Field(default=7, ge=0)

    #: Web searches one process may send while a spend ledger is kept, counting those
    #: the ledger already holds. None — the default — sets no cap.
    #:
    #: Searches are prepaid credits, a separate bill from the model calls the money
    #: ceiling reads. `scripts/overnight.sh` sets `TRACKER_SEARCH_CAP` for the night,
    #: and every command then stops searching at it (`search.SerperProvider`): the
    #: nightly news watch alone can ask a thousand questions, and enrich asked
    #: 177-418 a night before the watch existed.
    search_cap: int | None = Field(default=None, ge=0)

    #: Searches the news watch keeps in flight at once (`tracker.ingest.watch`).
    #:
    #: A search is two or three seconds of waiting on Google and no look depends on
    #: another's, so one at a time a night's 650 took 20 to 30 minutes. Six is a start,
    #: not a measurement of Serper's rate limit: a search told to slow down waits and
    #: asks again (`search.SerperProvider._post`), so too many at once makes a slower
    #: night, never a stopped one.
    search_concurrency: int = Field(default=6, ge=1, le=32)

    # --- Database ---------------------------------------------------------
    #: Relative paths resolve against the project root, not the CWD.
    db: Path = Path("data/tracker.db")

    # --- Console -----------------------------------------------------------
    #
    # There is deliberately no console password here any more.
    #
    # `TRACKER_CONSOLE_PASSWORD` was one shared secret for every reader, which is
    # why the console could only ever draw one watchlist: with no way to tell two
    # people apart, "my watchlist" was not a sentence the data could express. It
    # was replaced by the `account` table — `tracker users add` — and the question
    # a publish check asks ("is there anything in front of this?") is now answered
    # by whether any account exists. See `cli._console_accounts`.
    #
    # A password is now per-account and lives hashed in the database, so nothing
    # about it belongs in configuration. The two reasons the old setting gave for
    # being an environment variable rather than a flag still hold and are why
    # `tracker users add` prompts instead: a plain `str` leaks into any traceback
    # Typer or Rich prints, and a `--password` flag lands in shell history and in
    # `ps` for every user on the machine.

    #: A named cloudflared tunnel to publish through, and the hostname routed to
    #: it. Set both or neither.
    #:
    #: Configuration rather than flags retyped every time, because these describe
    #: the machine rather than the run: the tunnel's credentials are already in
    #: the home directory and the DNS record is already in the zone. Once a
    #: hostname is permanent, `tracker cloudflare` should need no arguments.
    #:
    #: Neither is a secret — a hostname is public by definition — but they belong
    #: in `.env` rather than in the repo, because a committed value would have
    #: every checkout trying to publish to one person's domain.
    tunnel_name: str | None = None
    tunnel_hostname: str | None = None
    #: The hostname the reader documentation answers on (`webui/docsite.py`). The
    #: console serves the docs to anybody on it and nothing else; unset, the docs
    #: are still at `/docs/` on the console's own address. In `.env` for the same
    #: reason as `tunnel_hostname`.
    docs_hostname: str | None = None
    #: The hostname the read-only public API answers on (`webui/publicapi.py`), at
    #: `/v1/...`; nothing of the console answers there. Unset, the API is still at
    #: `/api/v1/` on the console's own address.
    api_hostname: str | None = None
    #: The hostname the public status page answers on (`webui/statussite.py`). Set,
    #: the console also checks its public addresses every `status_interval_s` and
    #: keeps the results for the page. Unset, the page is at `/status/` and nothing
    #: is checked.
    status_hostname: str | None = None
    #: Seconds between the status page's checks of each public address.
    status_interval_s: int = Field(default=300, ge=60, le=3600)

    #: Facility power per H200-equivalent accelerator, in kilowatts, used to
    #: restate a site's megawatts as compute. See `tracker/compute.py` for how
    #: 1.3 is arrived at — 700 W board, 1.06 kW per GPU of node-level IT load
    #: from the DGX H200's 8.5 kW, times a 1.2 PUE.
    #:
    #: A setting because every input to it ages: boards get denser, PUE improves,
    #: and a campus energised in 2028 will not be full of H200s. The stored column
    #: is recomputed from this rather than remembered, so changing it re-bases the
    #: whole table without a migration.
    kw_per_h200: float = Field(default=1.3, gt=0)

    # --- Fetching ---------------------------------------------------------
    fetch_concurrency: int = Field(default=4, ge=1, le=32)
    politeness_delay_s: float = Field(default=1.0, ge=0.0)
    fetch_timeout_s: float = Field(default=30.0, gt=0)
    user_agent: str = "dc-tracker/0.1 (+contact: set-me@example.com)"
    #: Ask each site's `robots.txt` before fetching from it (`tracker/robots.py`).
    #: Off only in the test suite, whose fake transports answer every path.
    respect_robots: bool = True
    #: Exponential-backoff base for a retryable fetch failure. Set to 0 to disable
    #: waiting entirely, which is what the test suite does — otherwise a single
    #: simulated timeout costs several seconds of real sleep.
    retry_backoff_base_s: float = Field(default=1.0, ge=0.0)
    retry_backoff_max_s: float = Field(default=30.0, ge=0.0)

    # --- LLM cost bounds --------------------------------------------------
    #: Input truncation, in characters of markdown (~4 chars/token).
    max_input_chars: int = Field(default=24_000, ge=1_000)
    #: The longest one reply may be, in tokens, reasoning included. **The one place a
    #: reply's length is set**: no caller names one of its own.
    #:
    #: It is the provider's own maximum for the model the calls go to (OpenKodo's model
    #: list gives 65,536 for DeepSeek's v4 flash), and a limit, not a reservation: a
    #: reply costs what it writes. A dozen steps used to set their own, from 1,024 to
    #: 24,000, and a reasoning model spends that before the first character of its
    #: answer. In the week to 2026-12-22 about 25 replies a night still ended exactly on
    #: one, ¥1.5 of answers paid for and thrown away. Given room they finish: of the 302
    #: readings since 12-01 that passed 12,000 tokens, under a limit of 32,768, 292 ended
    #: by themselves, at 16,400 on average.
    #:
    #: So this is not what bounds the cost. The night's money ceiling does that, and
    #: `deepseek_timeout_s` ends a single reply that rambles on; one cut off by either
    #: limit is asked again with reasoning off (`llm.complete_json`), because more room
    #: alone never stopped a ramble: a turn cut off at 20,000 was once retried at 50,000
    #: and used all of that too.
    #:
    #: Sent on every call, never left out: a provider's own default may be lower. A
    #: local model is held to its context window instead (`llm.OllamaExtractor`).
    max_completion_tokens: int = Field(default=65_536, ge=256)
    #: Hard cap on LLM calls per URL: one attempt plus one corrective retry.
    llm_max_attempts: int = Field(default=2, ge=1, le=5)

    # --- LLM concurrency --------------------------------------------------
    #: Extraction calls in flight at once against the API provider.
    #:
    #: The model is most of a crawl's elapsed time and the calls are independent —
    #: one article each, no shared conversation state — so this is the one knob that
    #: changes how long a run takes without changing a single thing it stores. It is
    #: emphatically not batching: the prompts are untouched and the token spend is
    #: identical, because these are the same calls overlapped. Putting several
    #: articles in one prompt would be cheaper and would break the evidence gate,
    #: which checks a quote against the article it came from.
    #:
    #: 6 rather than something larger because the ceiling is the provider's rate
    #: limit rather than this process, and every worker that hits a 429 pays the
    #: backoff. Raise it on a measurement, not on a guess.
    llm_concurrency: int = Field(default=6, ge=1, le=32)

    #: The same, for a local model, and deliberately 1.
    #:
    #: Local inference is compute-bound, not latency-bound. A second concurrent
    #: request to one Ollama server does not halve the wall clock; it queues behind
    #: the first and competes for the same VRAM, and a model that no longer fits
    #: starts swapping. Fanning out here would trade a predictable run for an
    #: unpredictable one and buy nothing. Kept as a setting rather than hardcoded
    #: because a machine with headroom is a measurement away from wanting 2.
    ollama_concurrency: int = Field(default=1, ge=1, le=8)

    # --- Email notification -----------------------------------------------
    #: Resend API key. Absent means `tracker notify send` refuses to start, which
    #: is the right failure: a notification run that silently sends nothing is
    #: indistinguishable from a quiet night.
    resend_api_key: SecretStr | None = None

    #: The address notifications are sent from.
    #:
    #: **No default, deliberately, and it is not only about typos.** This repo is
    #: public, and a real sending address is a real domain — the same rule that
    #: keeps the production hostname out of every tracked file (`CLAUDE.md` §6)
    #: applies to it. The value lives in `.env` on the machine that sends.
    #:
    #: Resend also refuses an unverified domain with a 403, so a wrong value here
    #: fails loudly rather than quietly delivering from somewhere unexpected.
    notify_from: str = ""

    #: Where a notification's button points. Same reasoning as `notify_from`: it is
    #: the public console's URL, so it has no default in a public repo.
    notify_console_url: str = ""

    #: More addresses that get every alert besides the administrators, separated by
    #: commas (`notify.alert_recipients`).
    #:
    #: **A mailbox at another provider than the administrators'.** An alert is an
    #: email, so a provider refusing our domain refuses the alert about it too: from
    #: 2026-11-06 to 11-09 Outlook did that to the only administrator, and the alert
    #: went to that same inbox. No default, for the reason `notify_from` has none.
    notify_alert_to: str = ""

    #: When the console checks that the morning email ran, as HH:MM in this
    #: machine's time (`tracker.mailwatch`). A run that never started, died partway
    #: or could not send its own alert says nothing, so the console, which runs all
    #: day, alerts in its place. Set it half an hour after the scheduled run (08:00
    #: on the production host). Empty turns the check off.
    notify_deadline: str = "08:30"

    #: Random fraction added to an LLM retry's backoff. 0 restores the old fixed
    #: delay.
    #:
    #: Irrelevant while one call was in flight at a time, and not once several are:
    #: `llm_concurrency` workers rate-limited by the same response all computed the
    #: same `min(2**attempt, 30)`, slept in lockstep and retried in lockstep, which
    #: is a thundering herd aimed at the endpoint that just asked for less traffic.
    llm_retry_jitter: float = Field(default=0.25, ge=0.0, le=1.0)

    #: A file every paid model call appends one line to. None — the default — keeps
    #: no ledger at all. See `tracker.llm.record_spend` for the format.
    #:
    #: **This is what the overnight loop's token ceiling reads.** It used to add up
    #: the `~N tokens` summaries commands print, and only three commands print one,
    #: so duplicate pairs, audit, risks and enrich's article reads spent without the
    #: ceiling seeing any of it. A ledger written where the request is made counts a
    #: call whatever the command around it chose to report. `scripts/overnight.sh`
    #: sets `TRACKER_SPEND_LEDGER` to a fresh file per night.
    spend_ledger: Path | None = None

    #: The money a ledger may reach before a paid pass stops starting new work, in
    #: yuan, priced the way `python -m tracker.spend total` prices it. None — the
    #: default — is no ceiling.
    #:
    #: **Why a command reads it, not only the loop.** The nightly loop compared the
    #: night's ledger against its ceiling *between* passes, so a pass that began a
    #: yuan under the line spent its whole batch before anything looked again — forty
    #: obstacles, twenty agent pairs. Each paid pass now asks
    #: `tracker.spend.ceiling_reached` before every item (or wave of items), keeps
    #: what it has done, and stops. `scripts/overnight.sh` exports the night's
    #: allowance here.
    spend_ceiling_cny: float | None = Field(default=None, ge=0)

    #: The same ceiling in tokens (prompt plus reply, model calls only). The older
    #: measure — see `tracker.spend` for why money is the better one — kept because
    #: the loop still offers it. None is no ceiling; both may be set, and either stops.
    spend_ceiling_tokens: int | None = Field(default=None, ge=0)

    #: When the night that started this command ends; the loop sets it for every command
    #: it runs. A command waiting for a provider that is down waits no longer than this
    #: (`llm._Outage`): the loop itself looks at the clock only between rounds, so a
    #: round of waits could otherwise run into the morning's email.
    night_ends_at: AwareDatetime | None = None

    #: Let the page score set aside, unread, new pages whose text looks unlikely to give
    #: anything, and order the queue by headline (`tracker.ingest.pagescore`). `false`
    #: reads every page in the old order; pages already set aside come back with `tracker
    #: queue score --undo`.
    page_score: bool = True

    # --- merge policy -----------------------------------------------------
    #: Break a merge tie on when the article was *published* rather than on when
    #: the crawler fetched it (`source.published_at`, migration 0014).
    #:
    #: Off by default because it moves stored values, and it has to be measured
    #: before it is trusted. `scripts/measure_extraction.py` section 3 reports what
    #: it would change.
    #:
    #: **Measured after `tracker backfill dates` filled the column — 11.8% to 67.6%
    #: of citations — and the answer was still no.** 65 observable inversions, 40 of
    #: them numeric, and flipping would raise 18 figures and lower 22. It does not
    #: point one way:
    #:
    #:   right    #10 investment  $10B -> $50B   the reference case, fixed
    #:            #1  mw_planned   450 -> 2,000
    #:            #20 mw_planned   100 -> 545    a 2016 figure against a 2026 one
    #:   wrong    #78 customer   'Meta' -> 'Facebook'   the OLDER name, restored
    #:            #389 investment $86.5M -> $40B  a programme total for a site figure
    #:            #63 mw_planned   120 -> 6      published one day later
    #:            #164 mw_planned  200 -> 50
    #:
    #: The failure a date cannot see is the one `logic conflicts` exists for: a
    #: later article about a different *scope* — one building of a campus, one phase
    #: of a programme — is newer without being a restatement of the whole.
    #: Publication order remains the more *defensible* rule and is still the wrong
    #: lever on its own.
    #:
    #: The dates are not wasted; they are the input `logic conflicts` shows to a
    #: model that reads the sentences rather than ranking them by date. Leave this
    #: off until that has run, then measure again.
    merge_by_publication_date: bool = False

    def resolve_db(self, override: Path | None = None) -> Path:
        """Absolute DB path. Precedence: --db > TRACKER_DB > `home()`/data/tracker.db.

        Resolved against :func:`home` rather than the current directory. It used to
        follow the CWD, so an installed `tracker` created a fresh empty database in
        whatever directory it was run from — or, worse, silently adopted an unrelated
        project's `data/` because that project had a `pyproject.toml` above it.
        """
        chosen = override or self.db
        return chosen if chosen.is_absolute() else (home() / chosen).resolve()

    def user_agent_for(self, url: str | None) -> str:
        """The User-Agent to send to `url`: `user_agent`, except where a site refuses it.

        SEC answers 403 to any User-Agent carrying a link — the `+https://…` that
        points every other publisher at `docs/crawler.md` — for EDGAR, the archive and
        its `robots.txt` alike, and asks instead for a name and an email. The link was
        added on 2026-10-11 and every SEC request failed from that night. SEC gets the
        same identity without the link.
        """
        from urllib.parse import urlsplit

        try:
            host = (urlsplit(url).hostname or "").lower() if url else ""
        except ValueError:
            # A URL nobody can parse is the request's own failure to report, not
            # this lookup's: callers pass it on and let the client refuse it.
            host = ""
        if host == "sec.gov" or host.endswith(".sec.gov"):
            return without_links(self.user_agent)
        return self.user_agent

    #: Whether the fetch ladder may end at DeepSeek's Fetch tool, which reads a page
    #: on DeepSeek's servers when every client of ours was refused it -- and never one
    #: `robots.txt` refuses (`fetch.DeepSeekFetcher`). On by default; it needs the
    #: DeepSeek key and a balance on that account: 5 yuan per 1,000 pages it returns.
    deepseek_fetch: bool = True

    def has_api_key(self) -> bool:
        return bool(self.deepseek_api_key and self.deepseek_api_key.get_secret_value().strip())

    def has_reserve_key(self) -> bool:
        key = self.plan_key()
        return bool(key and key.get_secret_value().strip())

    def plan_key(self) -> SecretStr | None:
        """The key of the subscription :data:`plan_provider` names."""
        return (
            self.openkodo_api_key if self.plan_provider == "openkodo" else self.opencode_go_api_key
        )

    def plan_base_url(self) -> str:
        """The OpenAI-style base URL of the subscription in use, without a trailing slash."""
        url = (
            self.openkodo_base_url
            if self.plan_provider == "openkodo"
            else self.opencode_go_base_url
        )
        return url.rstrip("/")

    def plan_model(self) -> str:
        """The model id every tier asks the subscription in use for."""
        return self.openkodo_model if self.plan_provider == "openkodo" else self.opencode_go_model

    def plan_name(self) -> str:
        """The subscription in use, as a person reads it in a log or an error."""
        return PLAN_NAMES[self.plan_provider]

    def llm_workers(self, provider: str | None = None) -> int:
        """Calls to keep in flight for the provider that will actually answer.

        One resolver rather than each call site reading whichever field it
        remembers, because the two providers want opposite values: a site that read
        `llm_concurrency` unconditionally would fan six requests at a local model
        and make it slower than it was. `provider` is for a caller holding a
        `--llm-provider` override that has not been written back to settings.
        """
        chosen = provider or self.llm_provider
        return self.ollama_concurrency if chosen == "ollama" else self.llm_concurrency

    def has_google_keys(self) -> bool:
        return bool(
            self.google_api_key
            and self.google_api_key.get_secret_value().strip()
            and self.google_cse_id
            and self.google_cse_id.strip()
        )

    def has_brave_key(self) -> bool:
        return bool(self.brave_api_key and self.brave_api_key.get_secret_value().strip())

    def has_serper_key(self) -> bool:
        return bool(self.serper_api_key and self.serper_api_key.get_secret_value().strip())

    def has_bocha_key(self) -> bool:
        return bool(self.bocha_api_key and self.bocha_api_key.get_secret_value().strip())

    def resolve_search_provider(self) -> str | None:
        """Which backend to use, or None when nothing is configured.

        "auto" takes the first backend holding a key. An explicit name is honoured
        even without a key, so the provider itself can raise the error that names
        the missing variable — a silent fallback to a different engine would be
        worse than a clear failure.
        """
        name = (self.search_provider or "auto").strip().lower()
        if name != "auto":
            return name
        if self.has_google_keys():
            return "google"
        if self.has_brave_key():
            return "brave"
        if self.has_serper_key():
            return "serper"
        if self.has_bocha_key():
            return "bocha"
        return None

    def has_search_keys(self) -> bool:
        """True when some search backend is usable."""
        return bool(self.resolve_search_provider())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
