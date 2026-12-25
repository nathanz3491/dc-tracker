"""Re-read stored articles for one thing only: their capacity blocks.

Migration 0009 added the block table but wrote no rows, because turning an article
into blocks needs the article text rather than the schema. The 227 projects that
predate it therefore have no blocks until something re-reads their sources. This
is that something.

**Why this is not just `ingest crawl --force`.** A plain re-crawl re-extracts every
scalar with a model that behaves differently today than it did at ingest time. It
would churn 227 rows, move every `updated_at`, and possibly move `confidence` —
a large, unrelated change smuggled inside a backfill. So this writes exactly one
column, `source.blocks`, and then lets the ordinary rollup do its work. Everything
else on the row is left alone.

**Keyed on URL, not on source row.** 373 source rows come from a crawl but only 229
distinct URLs: 62 articles feed more than one project. Reading per row would pay
for those 62 twice.

**Resumable and safe to re-run.** A URL whose sources already carry blocks is
skipped unless `--force`, and blocks are rebuilt wholesale from `source.blocks`
keyed on `(project_id, block_key)` — so running twice writes the same rows rather
than duplicating them. That is a property of the design, not of care taken here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tracker.models import Project, Source
from tracker.vocab import AGENT_ONLY, READING_REFUSALS

log = logging.getLogger(__name__)


@dataclass
class Candidate:
    """One article to re-read, and what it would inform."""

    url: str
    source_type: str
    project_ids: tuple[int, ...]
    cached: bool
    #: Higher reads first. See `_yield_score`.
    score: float = 0.0


@dataclass
class BackfillReport:
    urls: int = 0
    read: int = 0
    skipped_cached: int = 0
    fetch_error: int = 0
    parse_error: int = 0
    blocks_written: int = 0
    projects_touched: int = 0
    #: Rows where the article was read and named no tranche for this campus. Counted
    #: because it is a *result*, not a failure: most campuses really are one block,
    #: and recording the read is what lets the run converge.
    read_no_blocks: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    notes: list[str] = field(default_factory=list)

    def as_rows(self) -> list[tuple[str, int]]:
        return [
            ("articles selected", self.urls),
            ("read", self.read),
            ("blocks written", self.blocks_written),
            ("projects touched", self.projects_touched),
            ("read, one undivided campus", self.read_no_blocks),
            ("not cached, skipped", self.skipped_cached),
            ("fetch errors", self.fetch_error),
            ("parse errors", self.parse_error),
        ]

    @property
    def rejected(self) -> int:  # for `_print_report`
        return self.fetch_error + self.parse_error


def _yield_score(source_type: str, ids: tuple[int, ...], contested: set[int]) -> float:
    """How much block information this article is likely to carry.

    Ordered so `--limit 25` buys the most, rather than the first 25 alphabetically.

    Filings first: they publish per-phase tables, which is exactly the shape a block
    is, and the AZP-3 row that started this came from one. Then articles feeding a
    project whose sources already disagree about a name or a capacity — that
    disagreement is usually two facilities in one row, which is what blocks resolve.
    """
    score = 0.0
    if source_type == "company_filing":
        score += 3.0
    elif source_type == "trade_press":
        score += 1.0
    if any(pid in contested for pid in ids):
        score += 2.0
    # An article feeding several projects is worth more per call.
    score += 0.5 * (len(ids) - 1)
    return score


def _contested(session: Session) -> set[int]:
    """Projects whose sources disagree about the name or the capacity.

    Measured at 67 and 32 respectively on the live database. A name disagreement is
    rarely a naming dispute — it is usually two buildings sharing one row.
    """
    import json

    out: set[int] = set()
    seen: dict[int, dict[str, set]] = {}
    for pid, claims in session.execute(select(Source.project_id, Source.claims)).all():
        if not claims:
            continue
        try:
            data = json.loads(claims)
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        bucket = seen.setdefault(pid, {"name": set(), "mw_planned": set()})
        for field_name in ("name", "mw_planned"):
            value = data.get(field_name)
            if value is not None:
                bucket[field_name].add(str(value).strip().lower())
    for pid, fields in seen.items():
        if len(fields["name"]) > 1 or len(fields["mw_planned"]) > 1:
            out.add(pid)
    return out


def candidates(
    session: Session,
    *,
    cache_dir: Path,
    project_id: int | None = None,
    force: bool = False,
) -> list[Candidate]:
    """Articles worth re-reading, best first.

    Only sources written by the crawl path. The Census place lookups are typed
    `government_doc` at weight 3 and would otherwise sort near the front, but there
    is no prose behind them to re-read.
    """
    from tracker.ingest.fetch import cache_path

    rows = session.execute(
        select(Source.url, Source.source_type, Source.project_id, Source.blocks, Source.extractor)
    ).all()

    grouped: dict[str, dict[str, Any]] = {}
    for url, source_type, pid, blocks, extractor in rows:
        if not (extractor or "").startswith("crawl:"):
            continue
        if project_id is not None and pid != project_id:
            continue
        entry = grouped.setdefault(url, {"source_type": source_type, "ids": [], "has_blocks": True})
        entry["ids"].append(pid)
        if not blocks:
            entry["has_blocks"] = False

    contested = _contested(session)
    out: list[Candidate] = []
    for url, entry in grouped.items():
        if entry["has_blocks"] and not force:
            continue
        ids = tuple(sorted(entry["ids"]))
        out.append(
            Candidate(
                url=url,
                source_type=entry["source_type"],
                project_ids=ids,
                cached=cache_path(url, cache_dir).exists(),
                score=_yield_score(entry["source_type"], ids, contested),
            )
        )
    # Deterministic, so a resumed run continues rather than reshuffles.
    out.sort(key=lambda c: (-c.score, c.url))
    return out


#: Overlap a candidate must reach before its blocks are written to a row.
MATCH_FLOOR = 0.5


def _match(
    extracted: list[dict[str, Any]], project: Project, *, sole_candidate: bool = False
) -> dict[str, Any] | None:
    """Which extracted project this existing row is. None when it cannot be told.

    One article routinely cites several projects, and one URL is often already cited
    by several rows, so the pairing has to be *decided* — and getting it wrong writes
    one facility's tranches onto another, which is the very failure blocks exist to
    fix.

    Two rules, both learned the hard way on real data:

    **No free pass for a single extracted project.** An earlier version returned it
    unconditionally, and a STACK Infrastructure article that yielded one project
    wrote an 80 MW "Portland Expansion" block onto STACK's San Jose, Chicago,
    Avondale, Fort Worth and New Albany campuses. Eight rows, one of them right.

    **Locality, not company.** The overlap is computed over name and city, never the
    operator — every one of those eight rows shares "STACK Infrastructure", so
    including it made the comparison meaningless exactly where it mattered.

    **A stated locality that disagrees is a veto, not a low score.** Found by the
    test below: "STACK Infrastructure"/Chicago against "STACK Infrastructure"/
    Portland still scores 0.67 on the operator's two words alone and would have
    matched. When both sides name a place and the places are different, they are
    different facilities however similar the rest reads.

    `sole_candidate` is the one exemption: when the URL is cited by a single project
    row and the article describes a single project, the original ingest already
    decided they belong together and there is nothing to confuse it with.
    """
    from tracker.point import tokens

    if sole_candidate and len(extracted) == 1:
        return extracted[0]

    where = project.city or project.county or ""
    wanted = tokens(f"{project.name} {where}")
    if not wanted:
        return None
    mine = tokens(where)

    best, best_score = None, 0.0
    for raw in extracted:
        their_where = raw.get("city") or raw.get("county") or ""
        have = tokens(f"{raw.get('name') or ''} {their_where}")
        if not have:
            continue
        theirs = tokens(their_where)
        if mine and theirs and not (mine & theirs):
            continue
        score = len(wanted & have) / len(wanted)
        if score > best_score:
            best, best_score = raw, score
    return best if best_score >= MATCH_FLOOR else None


def _distinguishing(siblings: list[Project]) -> dict[int, set[str]]:
    """What tells each of these rows apart from the others citing the same article.

    The tokens they all share are removed, because those are what make them
    indistinguishable: every Core Scientific row says "core scientific", so matching
    on it matches everything. What is left — `denton`, `dalton`, `muskogee` — is the
    only part that can route anything.
    """
    from tracker.point import tokens

    per: dict[int, set[str]] = {}
    for p in siblings:
        where = p.city or p.county or ""
        per[p.id] = set(tokens(f"{p.name} {where}"))
    if not per:
        return {}
    shared: set[str] = set.intersection(*per.values()) if len(per) > 1 else set()
    return {pid: toks - shared for pid, toks in per.items()}


def _route(found: list, project: Project, siblings: list[Project]) -> tuple[list, list]:
    """Split a portfolio article's blocks across the rows citing it.

    Returns ``(kept, dropped)`` for this row.

    An article can cover an operator's whole portfolio. A Core Scientific filing
    describes Denton, Dalton, Austin, Marble and Muskogee in one breath; the model
    returns them as one project with six blocks, and every Core Scientific row
    matches it, because `_match` can only see the company and the city and the
    company is the same. Writing all six to both rows recorded 588 MW twice.

    But the obvious fix — demand that each block's label name its row's site — is
    wrong, and measurably so: it emptied Lake Mariner, whose blocks are called
    "Akela", "La Lupa" and "HPC Leasing". A building is usually named after nothing
    in particular. That is the normal case, not a portfolio.

    So portfolio-ness is *detected* rather than assumed. If no block in the article
    names any row's distinguishing token, the article is about one site and every
    block stays. If some blocks do name rows apart, the article is a portfolio and
    then every block must earn its place: one that names no row goes nowhere, since
    it is likely a sixth campus that is not either of these two.

    Skipping is the recoverable direction — a missed block is a gap somebody can
    see, a misrouted one is a number in the wrong campus's total.
    """
    from tracker.point import tokens

    if len(siblings) < 2:
        return found, []

    distinct = _distinguishing(siblings)
    if not any(distinct.values()):
        return found, []

    named = [
        {pid for pid, toks in distinct.items() if toks & tokens(f"{b.label} {b.parent or ''}")}
        for b in found
    ]
    if not any(named):
        # Nothing here tells the rows apart. One site, ordinary blocks.
        return found, []

    kept = [b for b, rows in zip(found, named, strict=True) if project.id in rows]
    dropped = [b for b, rows in zip(found, named, strict=True) if project.id not in rows]
    return kept, dropped


def run(
    session: Session,
    picks: list[Candidate],
    *,
    extractor,
    cache_dir: Path,
    settings=None,
    refetch: bool = False,
    dry_run: bool = False,
) -> BackfillReport:
    """Re-read each article and write only its blocks."""
    import asyncio
    import json

    from tracker import blocks as blocks_mod
    from tracker.config import get_settings
    from tracker.ingest.crawl import extract_one, vague_block_note
    from tracker.ingest.fetch import FetchResult, HttpxFetcher, cache_path
    from tracker.prompts import load_prompt
    from tracker.upsert import restate_phase

    settings = settings or get_settings()
    prompt = load_prompt("extract-v1")
    report = BackfillReport(urls=len(picks))
    touched: set[int] = set()

    for pick in picks:
        path = cache_path(pick.url, cache_dir)
        if path.exists():
            text = path.read_text(encoding="utf-8", errors="replace")
        elif refetch:
            result = asyncio.run(HttpxFetcher(settings=settings).fetch(pick.url))
            if not result.ok or not result.markdown:
                report.fetch_error += 1
                log.warning("could not re-fetch %s: %s", pick.url, result.error)
                continue
            text = result.markdown
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        else:
            report.skipped_cached += 1
            continue

        # `extract_one` rather than a bare `complete`, for its corrective retry.
        # Measured on the first live tranche: 5 of 25 articles failed to parse, every
        # one of them a reply that spent its whole budget inside `<think>` and never
        # reached the JSON. A verbatim retry reproduces that ramble, so the crawl path
        # already learned to send a *different* request, with reasoning off — 20% of
        # the articles were being thrown away for want of reusing it.
        outcome = extract_one(
            FetchResult(url=pick.url, ok=True, markdown=text),
            prompt=prompt,
            extractor=extractor,
            settings=settings,
        )
        report.prompt_tokens += outcome.prompt_tokens
        report.completion_tokens += outcome.completion_tokens
        report.read += 1

        if outcome.status == "llm_error":
            report.fetch_error += 1
            log.warning("%s: %s", pick.url, outcome.error)
            continue
        if outcome.status not in ("ok", "no_project"):
            report.parse_error += 1
            log.warning("%s: %s", pick.url, outcome.error)
            continue
        extracted = list(outcome.records)
        if not extracted:
            continue

        # Matched on the record's *normalized* fields rather than the model's raw
        # reply, so the pairing sees the same "Fort Worth" the row was stored with,
        # and the pairing logic stays a pure function of plain dicts.
        claims = [record.project for record in extracted]
        siblings = [p for p in (session.get(Project, pid) for pid in pick.project_ids) if p]
        for project in siblings:
            pid = project.id
            raw = _match(claims, project, sole_candidate=len(pick.project_ids) == 1)
            if raw is None:
                report.notes.append(
                    f"#{pid}: {pick.url} describes no project matching this row; left alone"
                )
                # Still a recorded read. The article was fetched and understood; it
                # simply is not about this campus, and that is a fact worth storing
                # so the same call is never paid for twice.
                row = next((s for s in project.sources if s.url == pick.url), None)
                if row is not None and not dry_run and not row.blocks:
                    row.blocks = "[]"
                    report.read_no_blocks += 1
                    session.commit()
                continue
            record = extracted[next(i for i, c in enumerate(claims) if c is raw)]
            found = [block for source in record.sources for block in source.blocks]
            found, elsewhere = _route(found, project, siblings)
            if elsewhere:
                report.notes.append(
                    f"#{pid}: {len(elsewhere)} block(s) in this article name another of "
                    f"the operator's sites ({', '.join(b.label for b in elsewhere)}); "
                    "left off this row"
                )
            # The record described every block in the article; this row may have kept
            # only some, so the 待确认 disclosure is built from what it actually kept.
            block_notes = vague_block_note(found)

            row = next((s for s in project.sources if s.url == pick.url), None)
            if row is None:
                continue
            if dry_run:
                report.blocks_written += len(found)
                if found:
                    touched.add(pid)
                continue

            # **An empty read is recorded, not skipped.** Leaving the column NULL made
            # "read it, this campus is one undivided thing" indistinguishable from
            # "never read it" — so `candidates` re-offered the same articles forever
            # and the run could never reach "nothing to do". Measured across four
            # tranches: 391 reads over 229 distinct URLs, about 40% of the spend on
            # articles already read. It also made 88 bare rows look like a lapse when
            # most of those campuses really are one block.
            row.blocks = json.dumps(
                [b.as_json() for b in sorted(found, key=lambda b: b.label.lower())],
                ensure_ascii=False,
            )
            if not found:
                report.read_no_blocks += 1
                session.commit()
                continue
            session.flush()
            report.blocks_written += blocks_mod.rebuild(session, project)
            restate_phase(project)
            blocks_mod.reconcile(project)
            report.notes.extend(f"#{pid}: {note}" for note in block_notes)
            touched.add(pid)
            # Commit per article, so a run that dies partway keeps what it read.
            session.commit()

    report.projects_touched = len(touched)
    return report


__all__ = [
    "BackfillReport",
    "Candidate",
    "ForecastReport",
    "ListingReport",
    "PhaseReport",
    "candidates",
    "demote_forecast_events",
    "file_listing_dates",
    "regate_phases",
    "run",
]


# --- re-gating the claim envelope ------------------------------------------


@dataclass
class ScopeReport:
    """What a re-gate of the stored claim envelopes changed."""

    sources: int = 0
    claims: int = 0
    changed: int = 0
    #: old scope -> new scope -> count, for the only summary that matters.
    moved: dict[str, dict[str, int]] = field(default_factory=dict)
    #: Investment and planned-megawatt claims whose sentence now reads as not this
    #: campus's figure (`crawl.money_kind`, `crawl.wider_kind`), by reason, and ones
    #: that no longer do (a rule changed) restored to quoted.
    money_marked: dict[str, int] = field(default_factory=dict)
    money_restored: int = 0
    #: Planned capacities given as computing load by a sentence that also gives the
    #: site's power, moved to the power (`crawl.facility_figure`).
    power_taken: int = 0
    #: Refused announcement dates the article's own date answers (`ingest.dateline`).
    announced: int = 0

    def note(self, old: str, new: str) -> None:
        bucket = "block:*" if new.startswith("block:") else new
        was = "block:*" if old.startswith("block:") else old
        self.moved.setdefault(was, {}).setdefault(bucket, 0)
        self.moved[was][bucket] += 1


def regate_scope(
    session: Session, *, apply: bool = False, articles: Path | None = None
) -> ScopeReport:
    """Re-run `axis_gate` over every stored claim envelope. No LLM, no network.

    **Why this is free, which is the whole reason it exists.** `axis_gate` is a pure
    function of the entry, the stored quote and the record's own labels — and all
    three are already in the database. So the labels can be recomputed the way
    `backfill derive` recomputes derived values, without re-reading a single
    article. An agent re-scoping the same claims would cost ~77,000 tokens a row.

    Only `this_site`, and the one-building reading, are re-gated. Every other value
    was licensed by wording or by resolving against a block when it was written, and
    the gate has not changed for those; `this_site` is the one that used to be
    unrefusable, so it is the only one whose stored value carries no information
    about whether it was checked. `building` is read out of the sentence rather
    than asked for, so it is re-read here on every capacity and investment claim —
    including ones written before it existed, which carry `unnamed` or no envelope
    at all — and a claim it no longer licenses goes back to what the sentence does
    say.

    Site identity comes from the *project* rather than from the arriving record,
    which is the one way this differs from the ingest path — and it is the right
    source here: the row's name, city and county are what a stored claim is a claim
    about, and 92.9% of sources state at least one of them anyway.

    `articles` is the folder of saved pages. With it, a refused announcement date that is
    the article's own day is looked up once more in its page (`ingest.dateline`): the
    sentence that answers it was not kept with the refusal.
    """
    import json

    from tracker.ingest.crawl import axis_gate, site_names
    from tracker.vocab import CLAIM_AXIS_DEFAULTS, PART_FIELDS

    default = CLAIM_AXIS_DEFAULTS["scope"]
    report = ScopeReport()
    for project in session.scalars(select(Project)).all():
        labels = frozenset(
            (b.label or "").strip().lower()
            for b in (project.blocks or ())
            if (b.label or "").strip()
        )
        names = site_names({"name": project.name, "city": project.city, "county": project.county})
        for source in project.sources:
            try:
                meta = json.loads(source.claim_meta or "{}")
                quotes = json.loads(source.quotes or "{}")
                claims = json.loads(source.claims or "{}")
            except (TypeError, ValueError):
                continue
            if not all(isinstance(x, dict) for x in (meta, quotes, claims)):
                continue
            # The capacity and investment claims with a sentence behind them can be
            # one building's whether or not they carry an envelope yet.
            parts = {f for f in PART_FIELDS if claims.get(f) is not None and quotes.get(f)}
            if not meta and not parts:
                continue
            report.sources += 1
            touched = False
            for name in sorted(set(meta) | parts):
                entry = meta.get(name, {})
                if not isinstance(entry, dict):
                    continue
                was = entry.get("scope") or default
                if was in ("this_site", "building"):
                    asked = "this_site"
                elif was == default and name in parts:
                    asked = default
                else:
                    continue
                report.claims += 1
                got = axis_gate(
                    {"scope": asked},
                    quotes.get(name) or "",
                    block_labels=labels,
                    site_names=names,
                    field=name,
                    value=claims.get(name),
                )["scope"]
                if got == was:
                    continue
                report.changed += 1
                report.note(was, got)
                entry["scope"] = got
                # Only ever created holding `building`: a claim the gate leaves at
                # the default is skipped above, so no neutral envelope is invented.
                meta[name] = entry
                touched = True
            if touched and apply:
                source.claim_meta = (
                    json.dumps(meta, sort_keys=True, ensure_ascii=False) if meta else None
                )
            _regate_power(source, claims, quotes, report, apply=apply)
            _regate_money(source, claims, quotes, meta, report, apply=apply)
        if articles is not None:
            for source in project.sources:
                _regate_announced(project, source, names, articles, report, apply=apply)
    if apply:
        session.flush()
    return report


def _regate_power(
    source: Any, claims: dict, quotes: dict, report: ScopeReport, *, apply: bool
) -> None:
    """Take the site's power from a sentence filed for its computing load.

    What `crawl.build_records` does to a page read today, on the sentence on disk. A
    claim a decision ruled out keeps its value: the ruling was made on it.
    """
    import json

    from tracker.ingest.crawl import facility_figure
    from tracker.upsert import _decided_against

    power = facility_figure(quotes.get("mw_planned"), claims.get("mw_planned"))
    if power is None or "mw_planned" in _decided_against(source):
        return
    report.power_taken += 1
    if apply:
        claims["mw_planned"] = power
        source.claims = json.dumps(claims, sort_keys=True, ensure_ascii=False)
        meta = json.loads(source.claim_meta or "{}")
        if isinstance(meta.get("mw_planned"), dict):
            # Else the console says of the site's power that it is the computing load.
            meta["mw_planned"]["basis"] = "facility"
            source.claim_meta = json.dumps(meta, sort_keys=True, ensure_ascii=False)


def _regate_announced(
    project: Project,
    source: Any,
    names: frozenset[str],
    articles: Path,
    report: ScopeReport,
    *,
    apply: bool,
) -> None:
    """Confirm a refused announcement date that is its article's own day."""
    import json

    from tracker.ingest import dateline
    from tracker.ingest.fetch import cache_path

    if "first_announced" not in (source.unconfirmed_reasons or ""):
        return
    try:
        reasons = json.loads(source.unconfirmed_reasons or "{}")
        value = json.loads(source.claims or "{}").get("first_announced")
        quotes = json.loads(source.quotes or "{}")
        meta = json.loads(source.claim_meta or "{}")
    except (AttributeError, TypeError, ValueError):
        return
    if (
        not all(isinstance(x, dict) for x in (reasons, quotes, meta))
        or reasons.get("first_announced") not in dateline.ANSWERABLE
        or not dateline.own_day(value, source.published_at)
    ):
        return
    page = cache_path(source.url, articles)
    if not page.is_file():
        return
    backing = dateline.evidence(
        value,
        source.published_at,
        source.url,
        page.read_text(encoding="utf-8", errors="replace"),
        names=names,
        company=project.company,
    )
    if backing is None:
        return
    report.announced += 1
    if apply:
        reasons.pop("first_announced")
        quotes["first_announced"] = backing
        meta["first_announced"] = {"dated_by": "article"}
        source.claim_meta = json.dumps(meta, sort_keys=True, ensure_ascii=False)
        flagged = {f.strip() for f in (source.unconfirmed_fields or "").split(",") if f.strip()}
        stated = {f.strip() for f in (source.fields or "").split(",") if f.strip()}
        source.unconfirmed_reasons = (
            json.dumps(reasons, sort_keys=True, ensure_ascii=False) if reasons else None
        )
        source.quotes = json.dumps(quotes, sort_keys=True, ensure_ascii=False)
        source.unconfirmed_fields = _ordered_fields(flagged - {"first_announced"})
        source.fields = _ordered_fields({*stated, "first_announced"})


def _ordered_fields(names: set[str]) -> str | None:
    """A citation's `fields` list in canonical order, as `upsert.derive_fields` writes it."""
    from tracker.vocab import WRITABLE_FIELDS

    return ",".join(f for f in WRITABLE_FIELDS if f in names) or None


def _reading(name: str, quote: str, value: Any) -> str | None:
    """What a stored figure's sentence says it is, when that is not this campus's."""
    from tracker.ingest.crawl import money_kind, online_kind, wider_kind

    if name == "investment_usd":
        return money_kind(quote, value) or wider_kind(quote, value, name)
    if name == "expected_online":
        return online_kind(quote, value)
    return wider_kind(quote, value, name)


def _regate_money(
    source: Any, claims: dict, quotes: dict, meta: dict, report: ScopeReport, *, apply: bool
) -> None:
    """Mark a quoted figure whose sentence says it is not this campus's.

    The ingest gate's `crawl.money_kind` and `crawl.wider_kind`, re-run over stored
    claims the way the scope gate is: free, from the sentence on disk, so citations
    read before a rule existed are held to it the same night. Only a quoted claim is
    marked, and only a mark these rules made (`vocab.READING_REFUSALS`) is ever
    changed or taken back — a figure refused for another reason stays refused.

    **The search agent's finds are quoted claims too**, 待确认 only for who found them, so
    `agent_only` becomes the more exact reason when the sentence gives one: passed over,
    the $63.5 million paid for a building at NTT Hillsboro would be offered as the campus's
    possible cost for good. Taking such a mark back makes it `agent_only` again, never a
    quoted figure, on whoever's citation it was folded into.
    """
    import json

    from tracker.upsert import _agents, _mark_agents, _withheld

    for name, owned in READING_REFUSALS.items():
        value, quote = claims.get(name), quotes.get(name)
        if value is None or not quote:
            continue
        unconfirmed = [f.strip() for f in (source.unconfirmed_fields or "").split(",") if f.strip()]
        try:
            reasons = json.loads(source.unconfirmed_reasons or "{}")
        except (TypeError, ValueError):
            return
        if not isinstance(reasons, dict):
            return
        kind = _reading(name, quote, value)
        held = reasons.get(name)
        fields = [f.strip() for f in (source.fields or "").split(",") if f.strip()]
        if kind and (
            name not in unconfirmed or held == AGENT_ONLY or (held in owned and held != kind)
        ):
            report.money_marked[kind] = report.money_marked.get(kind, 0) + 1
            if apply:
                if held == AGENT_ONLY:
                    _mark_agents(meta, name)
                    source.claim_meta = json.dumps(meta, sort_keys=True, ensure_ascii=False)
                reasons[name] = kind
                source.unconfirmed_fields = ",".join(sorted({*unconfirmed, name}))
                source.unconfirmed_reasons = json.dumps(reasons, sort_keys=True)
                source.fields = ",".join(f for f in fields if f != name) or None
        elif not kind and held in owned:
            report.money_restored += 1
            if apply and (name in _withheld(source) or _agents(meta, name)):
                reasons[name] = AGENT_ONLY
                source.unconfirmed_reasons = json.dumps(reasons, sort_keys=True)
            elif apply:
                reasons.pop(name, None)
                source.unconfirmed_fields = ",".join(f for f in unconfirmed if f != name) or None
                source.unconfirmed_reasons = (
                    json.dumps(reasons, sort_keys=True) if reasons else None
                )
                source.fields = _ordered_fields({*fields, name})


# --- deriving the basis axis ------------------------------------------------


@dataclass
class BasisReport:
    """What deriving the `basis` axis found in the quotes already on disk."""

    sources: int = 0
    #: Capacity claims examined — only `mw_planned` and `mw_built` carry a basis.
    claims: int = 0
    #: Claims that gained a basis they did not have.
    changed: int = 0
    #: basis -> how many claims ended up there, **including the default**, which
    #: is counted here and deliberately not stored. `unspecified` dominating is
    #: the finding rather than a failure: it is the share of the database whose
    #: article never said which kind of megawatt it meant. Counting it here is how
    #: that share stays visible without an envelope on every capacity claim — see
    #: `derive_basis` for why storing it would break the coverage measurement.
    found: dict[str, int] = field(default_factory=dict)
    #: Projects whose cached `mw_*_basis` moved.
    projects_touched: int = 0

    def note(self, basis: str) -> None:
        self.found[basis] = self.found.get(basis, 0) + 1

    def as_rows(self) -> list[tuple[str, int]]:
        return [
            ("sources with an envelope", self.sources),
            ("capacity claims read", self.claims),
            ("claims given a basis", self.changed),
            ("projects whose cache moved", self.projects_touched),
        ]


@dataclass
class PrecisionReport:
    """What reading date precision out of the stored quotes found."""

    #: Quoted date claims examined.
    claims: int = 0
    #: Claims whose recorded precision moved.
    changed: int = 0
    #: precision -> claims that ended there; `day` includes every date the quote
    #: does not narrow, which is stored as no precision at all.
    found: dict[str, int] = field(default_factory=dict)
    #: Projects whose dates or cached `*_precision` columns moved.
    projects_touched: int = 0
    #: Dates stored as 1 January whose sentence names a month, a quarter or a half
    #: (`normalize.period_named_in_quote`), by that period: the stored claim takes
    #: the period's first day and its precision.
    corrected: dict[str, int] = field(default_factory=dict)

    def as_rows(self) -> list[tuple[str, int]]:
        return [
            ("quoted date claims read", self.claims),
            ("claims given a precision", self.changed),
            ("months stored as January, corrected", self.corrected.get("month", 0)),
            ("quarters stored as January, corrected", self.corrected.get("quarter", 0)),
            ("halves stored as January, corrected", self.corrected.get("half", 0)),
            ("projects whose dates moved", self.projects_touched),
        ]


def derive_date_precision(session: Session, *, apply: bool = False) -> PrecisionReport:
    """Read how precisely each dated claim's own sentence states it. No LLM, no network.

    The extraction prompt asks for ISO dates and has the model write a bare year as
    `YYYY-01-01`, so the parser recorded a day for "online in 2027" and the row
    showed 1 January. Four of 1,455 date claims carried a precision on the snapshot
    this was written for. The quote beside each date is already on disk, so this is
    the same free re-read `derive_basis` performs: `normalize.precision_in_quote`
    looks only at the words before the year, and a date the sentence does not narrow
    keeps no precision rather than a guessed one.

    A precision the *parser* recorded is never overwritten — it saw the model's own
    date string, and "Q3 2025" parsed as a quarter is already the right answer. The
    one exception is a date stored as 1 January whose sentence names a narrower
    period (`normalize.period_named_in_quote`): "the second quarter of 2027" kept as
    2027-01-01 at `year` is the extraction's mistake, not the article's, so the
    claim takes the period's first day and precision, and the row is re-derived.
    """
    import json

    from tracker.normalize import period_named_in_quote, precision_in_quote
    from tracker.upsert import apply_date_precision, claims_by_field

    report = PrecisionReport()
    for project in session.scalars(select(Project)).all():
        touched_project = False
        corrected_project = False
        for source in project.sources:
            if not source.quotes:
                continue
            try:
                quotes = json.loads(source.quotes or "{}")
                claims = json.loads(source.claims or "{}")
                meta = json.loads(source.claim_meta or "{}")
            except (TypeError, ValueError):
                continue
            if not all(isinstance(x, dict) for x in (quotes, claims, meta)):
                continue
            touched = False
            for name in ("first_announced", "expected_online"):
                quote, value = quotes.get(name), claims.get(name)
                if not quote or not value:
                    continue
                report.claims += 1
                entry = meta.get(name) if isinstance(meta.get(name), dict) else {}
                # Before the precision: a period written as 1 January was recorded
                # `year`-precise, which the check below would keep. Q1, H1 and January
                # keep the day and change only a precision recorded otherwise; with
                # none recorded, the check below reads the same one.
                named = period_named_in_quote(value, quote)
                recorded = entry.get("date_precision")
                if named is not None and (
                    named.value.isoformat() != str(value).strip()[:10]
                    or (recorded and recorded != named.precision)
                ):
                    claims[name] = named.value.isoformat()
                    meta[name] = {**entry, "date_precision": named.precision}
                    report.corrected[named.precision] = report.corrected.get(named.precision, 0) + 1
                    report.changed += 1
                    report.found[named.precision] = report.found.get(named.precision, 0) + 1
                    touched = corrected_project = True
                    continue
                if recorded:
                    report.found[recorded] = report.found.get(recorded, 0) + 1
                    continue
                stated = precision_in_quote(value, quote)
                report.found[stated or "day"] = report.found.get(stated or "day", 0) + 1
                if not stated:
                    continue
                report.changed += 1
                meta[name] = {**entry, "date_precision": stated}
                touched = True
            if touched and apply:
                source.claim_meta = json.dumps(meta, sort_keys=True, ensure_ascii=False)
                source.claims = json.dumps(claims, sort_keys=True, ensure_ascii=False)
                touched_project = True
        if touched_project and apply:
            before = _dates_of(project)
            if corrected_project:
                # A claim's period moved, not only a precision filled in: re-derive the
                # row. A narrower precision alone can move its value too — a coarse
                # winner is refined to a finer date inside it (`upsert._refine_date`),
                # and the first quarter no longer contains a June date the year did.
                from tracker.upsert import recompute_from_sources

                recompute_from_sources(session, project)
            else:
                apply_date_precision(project, claims_by_field(list(project.sources)))
            if _dates_of(project) != before:
                report.projects_touched += 1
    if apply:
        session.flush()
    return report


def _dates_of(project: Project) -> tuple[Any, ...]:
    """A row's two dates and their precisions, to tell whether a backfill moved them."""
    return (
        project.first_announced,
        project.first_announced_precision,
        project.expected_online,
        project.expected_online_precision,
    )


def derive_basis(session: Session, *, apply: bool = False) -> BasisReport:
    """Fill the `basis` axis from the quotes already stored. No LLM, no network.

    **Why this one is backfillable when 0015's axes were not.** That migration
    said its axes "cannot" be backfilled and was right about `bound`, `modality`
    and `as_of`: each is a fact about how an article was worded that only a
    re-read can recover. This axis is different in exactly one way that matters —
    it is derived from the *stored quote*, and the stored quote is on disk. So
    reading it is the same free operation `regate_scope` performs, not an
    inference about an article nobody re-opened.

    Nothing is guessed from the number. A figure whose sentence says nothing about
    IT load, gross power or nameplate stays `unspecified`, and the share of the
    database in that position is the measurement this axis was added to make.
    Inferring a basis from a plausible-looking `$/MW` ratio would manufacture a
    qualifier no publisher wrote, which is the line `0015` drew and this keeps.
    """
    import json

    from tracker.ingest.crawl import axis_gate
    from tracker.upsert import apply_mw_basis, claims_by_field
    from tracker.vocab import BASIS_FIELDS, CLAIM_AXIS_DEFAULTS

    report = BasisReport()
    for project in session.scalars(select(Project)).all():
        touched_project = False
        for source in project.sources:
            if not source.claim_meta and not source.quotes:
                continue
            try:
                meta = json.loads(source.claim_meta or "{}")
                quotes = json.loads(source.quotes or "{}")
            except (TypeError, ValueError):
                continue
            if not isinstance(meta, dict) or not isinstance(quotes, dict):
                continue
            try:
                claims = json.loads(source.claims or "{}")
            except (TypeError, ValueError):
                claims = {}
            if not isinstance(claims, dict):
                claims = {}
            report.sources += 1
            touched = False
            for name in sorted(BASIS_FIELDS):
                quote = quotes.get(name)
                if not quote:
                    continue
                report.claims += 1
                # This source's own figure, not the project's. The axis is
                # positional now, so it has to be anchored on the number *this*
                # sentence states — and a source that lost the merge states a
                # different one, which would put the anchor on a figure its quote
                # does not contain and read `unspecified` off every disagreement.
                got = axis_gate({}, quote, field=name, value=claims.get(name))["basis"]
                report.note(got)
                entry = meta.get(name)
                if not isinstance(entry, dict):
                    entry = {}
                # A default basis is counted and not stored, matching what the
                # ingest path does and for the same reason: `unspecified` is the
                # answer for most capacity figures, so writing it would attach an
                # envelope to nearly every one and make the measured coverage of
                # every *other* axis look near-total. See `crawl._claim_axes`.
                #
                # `pop` rather than skip, so a run after this rule changed clears
                # the defaults an earlier one wrote instead of leaving the two
                # paths permanently disagreeing about the same claim.
                wanted = None if got == CLAIM_AXIS_DEFAULTS["basis"] else got
                if entry.get("basis") == wanted:
                    continue
                report.changed += 1
                if wanted is None:
                    entry.pop("basis", None)
                    # An entry emptied of every axis is an envelope with nothing
                    # in it, which is what the neutrality rule refuses.
                    if entry:
                        meta[name] = entry
                    else:
                        meta.pop(name, None)
                else:
                    entry["basis"] = wanted
                    meta[name] = entry
                touched = True
            if touched and apply:
                source.claim_meta = json.dumps(meta, sort_keys=True, ensure_ascii=False)
                touched_project = True
        if touched_project and apply:
            # The cached column is a function of the winning claim, so it has to
            # be recomputed after the envelope moves rather than guessed from the
            # last claim read — `apply_mw_basis` asks the write path's own merge
            # order, which is the discipline `gaps.provenance` exists to keep.
            before = (project.mw_planned_basis, project.mw_built_basis)
            apply_mw_basis(project, claims_by_field(list(project.sources)))
            if (project.mw_planned_basis, project.mw_built_basis) != before:
                report.projects_touched += 1
    if apply:
        session.flush()
    return report


# --- one article, one citation, one queue state ---------------------------


@dataclass
class UrlReport:
    """What `backfill urls` found, and with `--apply` repaired."""

    #: (project id, the citation kept, the other spellings folded into it)
    folded: list[tuple[int, str, list[str]]] = field(default_factory=list)
    #: Claims a kept citation took from a copy folded into it.
    claims_carried: int = 0
    #: (url, the failed status it held) for queue rows of articles already read.
    restored: list[tuple[str, str]] = field(default_factory=list)

    def as_rows(self) -> list[tuple[str, int]]:
        return [
            ("rows citing one article more than once", len(self.folded)),
            ("extra citations folded away", sum(len(f) for _, _, f in self.folded)),
            ("claims carried from a folded copy", self.claims_carried),
            ("read articles taken out of the retry pool", len(self.restored)),
        ]


def repair_urls(session: Session, *, apply: bool = False) -> UrlReport:
    """Fold a row's second citation of one article, and unqueue articles already read.

    Both are what the ingest path did before it compared URLs by identity, and it
    now prevents both — but neither prevention reaches rows already stored:

    * **One article cited twice by one row**, under two spellings that
      `normalize.url_identity` says are the same page — a trailing slash, `www.`,
      the scheme, or Google's `srsltid`, which gives every search result its own
      URL. On the snapshot this was written for, 17 rows held 23 extra citations
      that way, one of them the same market report five times. Each extra copy is
      a second vote from one article, and where its reading differs it makes a
      field look contested. The earliest copy is kept and absorbs the others the
      way `tracker merge` folds a shared citation (`upsert.fold_source`): its own
      values stand, the rival figure is named in the notes, and milestones and
      obstacles move to it. The URLs themselves are not rewritten.
    * **An article that was read, queued for a retry.** A failed re-read used to
      overwrite the URL's `ok` with the failure, which put a cited article in the
      pool `--retry-failed` and enrich's retry harvester spend a try on every run
      (36 on the snapshot). A citation made by reading the article is proof it was
      read, so the queue row goes back to `ok`; the failure stays recorded beside
      it, as a failed re-read is now recorded.

    Free: no model, no network. Safe to re-run — a second pass finds nothing.
    """
    from tracker.confidence import PLACEHOLDER_MARKER
    from tracker.ingest.discover import RETRYABLE_STATUSES
    from tracker.merge import _repoint
    from tracker.models import IngestUrl
    from tracker.normalize import url_identity
    from tracker.upsert import (
        SOURCE_NOTE_PREFIX,
        fold_source,
        recompute_from_sources,
        record_tag,
    )

    report = UrlReport()
    read: set[str] = set()
    for project in session.scalars(select(Project).order_by(Project.id)).all():
        copies: dict[str, list[Source]] = {}
        for source in project.sources:
            copies.setdefault(url_identity(source.url), []).append(source)
            if _was_read(source, placeholder=PLACEHOLDER_MARKER):
                read.add(url_identity(source.url))
        twice = [group for group in copies.values() if len(group) > 1]
        if not twice:
            continue
        rivals: list[str] = []
        for group in twice:
            keep, *others = sorted(group, key=lambda s: (s.fetched_at, s.id))
            report.folded.append((project.id, keep.url, [s.url for s in others]))
            if not apply:
                continue
            marker = f"{SOURCE_NOTE_PREFIX}[{record_tag([keep.url])}]"
            for other in others:
                lines, taken = fold_source(
                    keep, other, given_by=f"the copy of this citation stored as {other.url}"
                )
                rivals += [f"{marker} {line}" for line in lines]
                report.claims_carried += taken
                _repoint(session, other.id, keep.id)
                project.sources.remove(other)
                session.delete(other)
        if not apply:
            continue
        session.flush()
        if rivals:
            # Before the recompute, which keeps every contributed line it did not
            # write; tagged with the kept citation, so its next reading replaces them.
            lines = [line for line in (project.notes or "").splitlines() if line.strip()]
            project.notes = "\n".join(
                [*lines, *(r for r in dict.fromkeys(rivals) if r not in lines)]
            )
        recompute_from_sources(session, project)

    for row in session.scalars(
        select(IngestUrl).where(IngestUrl.status.in_(RETRYABLE_STATUSES)).order_by(IngestUrl.id)
    ).all():
        if url_identity(row.url) not in read:
            continue
        report.restored.append((row.url, row.status))
        if apply:
            row.status = "ok"
    if apply:
        session.flush()
    return report


def _was_read(source: Source, *, placeholder: str) -> bool:
    """A citation made by reading the article, as `crawl.stale_sources` counts one.

    Not a placeholder, not an ISO queue row, and not `derived:` or `inferred:`,
    which were computed from reference data rather than read.
    """
    extractor = source.extractor or ""
    return (
        placeholder not in (source.url or "")
        and source.source_type != "iso_queue"
        and not extractor.startswith(("derived:", "inferred:"))
    )


# --- forecasts filed as milestones ---------------------------------------------


@dataclass
class ForecastReport:
    """What re-checking stored milestones for forecast wording found."""

    #: Completion milestones examined.
    events: int = 0
    #: (event_type, what it was before) -> milestones now filed as forecasts.
    demoted: dict[tuple[str, str], int] = field(default_factory=dict)
    #: A few of them, for the report: (project id, type, date, description).
    examples: list[tuple[int, str, str, str]] = field(default_factory=list)
    #: Projects whose progress tracks can move.
    projects: set[int] = field(default_factory=set)

    @property
    def total(self) -> int:
        return sum(self.demoted.values())

    def as_rows(self) -> list[tuple[str, int]]:
        return [
            ("completion milestones read", self.events),
            ("filed as forecasts", self.total),
            ("projects whose tracks can move", len(self.projects)),
        ]


def demote_forecast_events(session: Session, *, apply: bool = False) -> ForecastReport:
    """File as `forecast` every stored milestone that only says it is expected.

    The same rule a fresh ingest applies (`crawl.description_is_forecast`, and the
    tense check already recorded as `quote_off_target` on an event, which only that
    check ever set) — so a row read before the rule existed is judged as one read
    today would be. `tracks.standing` stops counting them; nothing is deleted, and
    the description and date stay as the article's forecast. No LLM, no network.
    """
    from tracker.ingest.crawl import COMPLETION_EVENTS, description_is_forecast
    from tracker.models import Event

    report = ForecastReport()
    rows = session.scalars(
        select(Event).where(Event.event_type.in_(sorted(COMPLETION_EVENTS))).order_by(Event.id)
    ).all()
    for event in rows:
        report.events += 1
        if event.unconfirmed == "forecast":
            continue
        # `quote_off_target` on an event means the tense check refused its quote:
        # no other gate sets it on this table.
        forecast = event.unconfirmed == "quote_off_target" or description_is_forecast(
            event.event_type, event.description
        )
        if not forecast:
            continue
        before = event.unconfirmed or "confirmed"
        key = (event.event_type, before)
        report.demoted[key] = report.demoted.get(key, 0) + 1
        report.projects.add(event.project_id)
        if len(report.examples) < 12:
            report.examples.append(
                (
                    event.project_id,
                    event.event_type,
                    str(event.event_date or ""),
                    (event.description or "")[:80],
                )
            )
        if apply:
            event.unconfirmed = "forecast"
    if apply:
        session.flush()
    return report


@dataclass
class ListingReport:
    """What re-checking stored announcements for a directory's own date found."""

    #: Announcement milestones with a stored sentence, examined.
    events: int = 0
    #: A few of those filed, for the report: (project id, date, sentence).
    examples: list[tuple[int, str, str]] = field(default_factory=list)
    #: Projects holding one.
    projects: set[int] = field(default_factory=set)
    #: How many were filed as `listing_date`.
    total: int = 0

    def as_rows(self) -> list[tuple[str, int]]:
        return [
            ("announcements read", self.events),
            ("dated only by a directory", self.total),
        ]


def file_listing_dates(session: Session, *, apply: bool = False) -> ListingReport:
    """File as `listing_date` every stored announcement a directory's own date dated.

    The rule a fresh ingest applies (`crawl._only_listing_dates`): a sentence whose
    only dates are a tracker's — "Proposed · first reported Sep 17, 2026" — dates the
    listing, not the announcement. On the 2026-10-19 copy that was 15 milestones,
    9 written that night.

    A re-read cannot do this, which is why it is a backfill: `upsert` never lets a
    later reading demote a milestone an earlier one confirmed. Nothing is deleted —
    the date, description and sentence stay, so a reader can see what dated it. No
    LLM, no network.
    """
    from tracker.ingest.crawl import _only_listing_dates
    from tracker.models import Event

    report = ListingReport()
    rows = session.scalars(
        select(Event)
        .where(Event.event_type == "announced", Event.quote.is_not(None))
        .order_by(Event.id)
    ).all()
    for event in rows:
        report.events += 1
        if event.unconfirmed == "listing_date" or not _only_listing_dates(event.quote or ""):
            continue
        report.total += 1
        report.projects.add(event.project_id)
        if len(report.examples) < 12:
            report.examples.append(
                (event.project_id, str(event.event_date or ""), (event.quote or "")[:80])
            )
        if apply:
            event.unconfirmed = "listing_date"
    if apply:
        session.flush()
    return report


@dataclass
class PhaseReport:
    """What refiling early-phase claims about an existing site's growth found."""

    #: Confirmed `announced`/`permitting` claims with a stored sentence, read.
    claims: int = 0
    #: Of those, sentences about growing a site that already exists, refiled.
    refiled: int = 0
    #: Projects holding one.
    projects: set[int] = field(default_factory=set)
    #: (project id, the phase claimed, the sentence), a few for the report.
    examples: list[tuple[int, str, str]] = field(default_factory=list)
    #: (project id, phase before, phase after), once re-derived.
    moved: list[tuple[int, str, str]] = field(default_factory=list)

    #: Confirmed `construction` claims with a stored sentence, read.
    construction: int = 0
    #: Of those, sentences whose construction is a power plant's or has not started.
    not_the_campus: int = 0
    #: `cancelled` or `paused` claims whose sentence is an authority's refusal,
    #: rewritten as `denied` (migration 0055).
    refused: int = 0

    def as_rows(self) -> list[tuple[str, int]]:
        return [
            ("announced or permitting claims read", self.claims),
            ("about growing a site that exists", self.refiled),
            ("construction claims read", self.construction),
            ("a plant's construction, or not started", self.not_the_campus),
            ("stops that were a refusal, now denied", self.refused),
            ("rows whose phase moved", len(self.moved)),
        ]


def _rewrite_phase(
    source: Any, phase: str, fields: set[str], unconfirmed: set[str], canonical: Any
) -> None:
    """Set one citation's `phase` claim to `phase`, quoted, keeping any ruling on it."""
    import json

    from tracker.upsert import DECIDED_REASONS

    claims = json.loads(source.claims or "{}")
    claims["phase"] = phase
    source.claims = json.dumps(claims, sort_keys=True, ensure_ascii=False)
    try:
        reasons = json.loads(source.unconfirmed_reasons or "{}")
    except (TypeError, ValueError):
        reasons = {}
    if not isinstance(reasons, dict):
        reasons = {}
    if reasons.get("phase") in DECIDED_REASONS:
        return
    reasons.pop("phase", None)
    source.unconfirmed_reasons = (
        json.dumps(reasons, sort_keys=True, ensure_ascii=False) if reasons else None
    )
    source.fields = canonical(fields | {"phase"})
    source.unconfirmed_fields = canonical(unconfirmed - {"phase"})


def regate_phases(session: Session, *, apply: bool = False) -> PhaseReport:
    """Refile the stored early-phase claims whose sentence grows a site that exists.

    Since 2026-10-21 a sentence about expanding a site that already exists —
    "announced capacity expansions in its existing Silicon Valley facilities" — no
    longer puts that site at `announced` or `permitting` (`crawl._grows_an_existing_site`).
    Claims read before keep the shape they were given until their article is read
    again, and some never are; this applies that one rule to what is stored.

    Since 2026-11-11 the same holds for a `construction` claim whose sentence builds a
    power plant and names no data center, or whose construction has not started
    ("construction of the first phase to commence in late 2026")
    (`crawl.construction_not_of_the_campus`).

    **Those rules only, never the whole wording table.** Re-gating every stored phase
    claim against `_PHASE_EVIDENCE` was tried on the 2026-10-21 copy and would have
    demoted correct ones the table has never held the words for — "Our 750MW
    Childress site has been operating since April 2023" — moving rows backwards,
    which is the fault this exists to prevent.

    A claim that fails is filed exactly as the ingest gate files one —
    `quote_off_target`, out of `fields` and into `unconfirmed_fields` — so it stops
    deciding the merge and stays on the row as 待确认; nothing is deleted. Each
    project touched is re-derived. No LLM, no network.
    """
    import json

    from tracker.ingest.crawl import (
        _EARLY_PHASES,
        _grows_an_existing_site,
        construction_not_of_the_campus,
        stop_is_a_refusal,
    )
    from tracker.upsert import WRITABLE_FIELDS, recompute_from_sources

    def _names(text: str | None) -> set[str]:
        return {name.strip() for name in (text or "").split(",") if name.strip()}

    def _canonical(names: set[str]) -> str | None:
        return ",".join(name for name in WRITABLE_FIELDS if name in names) or None

    report = PhaseReport()
    for source in session.scalars(select(Source).order_by(Source.id)).all():
        try:
            value = json.loads(source.claims or "{}").get("phase")
            quotes = json.loads(source.quotes or "{}") if source.quotes else {}
        except (TypeError, ValueError, AttributeError):
            continue
        fields, unconfirmed = _names(source.fields), _names(source.unconfirmed_fields)
        quote = quotes.get("phase") if isinstance(quotes, dict) else None
        if value in ("cancelled", "paused") and quote and stop_is_a_refusal(quote.lower()):
            # Rewritten, not refiled: the sentence states a stop, just not this one.
            # One the gate refused only because "rejected" is no word for
            # `cancelled` is quoted again; a ruling on it stays.
            report.refused += 1
            report.projects.add(source.project_id)
            if len(report.examples) < 12:
                report.examples.append((source.project_id, "denied", quote[:100]))
            if apply:
                _rewrite_phase(source, "denied", fields, unconfirmed, _canonical)
            continue
        if not value or not quote or "phase" not in fields or "phase" in unconfirmed:
            continue
        if value in _EARLY_PHASES:
            report.claims += 1
            if not _grows_an_existing_site(quote.lower()):
                continue
            report.refiled += 1
        elif value == "construction":
            report.construction += 1
            if not construction_not_of_the_campus(quote.lower()):
                continue
            report.not_the_campus += 1
        else:
            continue
        report.projects.add(source.project_id)
        if len(report.examples) < 12:
            report.examples.append((source.project_id, str(value), quote[:100]))
        if apply:
            source.fields = _canonical(fields - {"phase"})
            source.unconfirmed_fields = _canonical(unconfirmed | {"phase"})
            try:
                reasons = json.loads(source.unconfirmed_reasons or "{}")
            except (TypeError, ValueError):
                reasons = {}
            if not isinstance(reasons, dict):
                reasons = {}
            reasons["phase"] = "quote_off_target"
            source.unconfirmed_reasons = json.dumps(reasons, sort_keys=True, ensure_ascii=False)
    if apply and report.projects:
        session.flush()
        for project_id in sorted(report.projects):
            project = session.get(Project, project_id)
            if project is None:
                continue
            before = project.phase
            recompute_from_sources(session, project)
            if project.phase != before:
                report.moved.append((project_id, str(before), str(project.phase)))
        session.flush()
    return report
