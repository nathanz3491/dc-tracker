"""SQLAlchemy 2.0 models mirroring `migrations/*.sql`.

The SQL files are authoritative at runtime — `init_db` applies them, not
`create_all`. These models exist so queries are typed and readable, and
`tests/test_db.py::test_models_match_migrations` fails the build if they drift
from the SQL. That test is why maintaining two definitions is safe rather than
merely duplicated.

Column types are chosen to render the same DDL keywords the SQL uses: `REAL`
(not SQLAlchemy's default `Float`, which renders `FLOAT`), `DATE`, `DATETIME`.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    REAL,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from tracker.vocab import (
    BLOCK_STATUSES,
    CONDITION_APPLIES,
    CONDITION_EFFECTS,
    CONDITION_SCOPES,
    CONDITION_STATUSES,
    EVENT_TYPES,
    EXPOSURE_FITS,
    NEST_RELATIONS,
    PARTY_ROLES,
    PHASES,
    RISK_CATEGORIES,
    RISK_SEVERITIES,
    RISK_STATUSES,
    SOURCE_TYPES,
    URL_STATUSES,
    sql_in,
)

#: Server-side default matching the SQL, so the drift test sees identical
#: `dflt_value`. Application code sets timestamps explicitly (upsert.py needs
#: precise control so a no-op re-ingest leaves `updated_at` untouched); this is
#: the safety net for rows written by hand or by a migration.
_NOW = text("CURRENT_TIMESTAMP")


def utcnow() -> dt.datetime:
    """Naive UTC, matching SQLite's CURRENT_TIMESTAMP.

    Every timestamp in this schema is naive UTC. Mixing aware and naive values
    in SQLite produces silently unorderable columns, so there is exactly one
    place that produces "now".
    """
    return dt.datetime.now(dt.UTC).replace(tzinfo=None, microsecond=0)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "project"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    name: Mapped[str] = mapped_column(Text, nullable=False)
    company: Mapped[str] = mapped_column(Text, nullable=False)
    customer: Mapped[str | None] = mapped_column(Text)

    # city XOR-ish county: ISO queues report County, news reports a
    # municipality. See ck_project_locality.
    city: Mapped[str | None] = mapped_column(Text)
    county: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    country: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'US'"))
    lat: Mapped[float | None] = mapped_column(REAL)
    lon: Mapped[float | None] = mapped_column(REAL)

    dedup_key: Mapped[str] = mapped_column(Text, nullable=False)

    mw_planned: Mapped[float | None] = mapped_column(REAL)
    mw_built: Mapped[float | None] = mapped_column(REAL)
    #: Capacity restated as accelerators. Derived from MW unless a source
    #: stated a chip count outright. See `tracker/compute.py`.
    h200_equivalent: Mapped[int | None] = mapped_column(Integer)
    investment_usd: Mapped[int | None] = mapped_column(Integer)
    phase: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'announced'"))
    first_announced: Mapped[dt.date | None] = mapped_column(Date)
    expected_online: Mapped[dt.date | None] = mapped_column(Date)
    #: How precisely the source stated each date — `day|month|quarter|half|year`,
    #: from `normalize.parse_date`, which has always computed it and which nothing
    #: outside that module has ever read. "Q3 2025" and "2025-07-01" are stored
    #: identically and mean very different things, and the row was rendering the
    #: second when the article said the first. Caches, recomputed on every upsert
    #: exactly like `confidence` and `h200_equivalent`.
    first_announced_precision: Mapped[str | None] = mapped_column(Text)
    expected_online_precision: Mapped[str | None] = mapped_column(Text)
    #: Which KIND of megawatt each capacity figure is — `vocab.CLAIM_BASES`. The
    #: computing load, the whole facility's draw, or a generator's nameplate:
    #: three quantities 30% or more apart that all arrived in one column. Read
    #: from the sentence stored beside the figure, never asked of the model — the
    #: correction migration 0015's `scope` axis earned. Caches, recomputed on
    #: every upsert like `first_announced_precision` above.
    mw_planned_basis: Mapped[str | None] = mapped_column(Text)
    mw_built_basis: Mapped[str | None] = mapped_column(Text)
    blocker: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    confidence: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    last_verified_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    #: When the news watch last searched for word of this campus going live, from
    #: before its stated online date to the day of the search (migration 0047). A
    #: campus is a suspected delay only once such a search, made after the date
    #: passed, found nothing that put it running (`delays.assess`).
    golive_checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    #: The company `company` is filed under (`companies.attach`): derived from the
    #: string by `dedup.company_key`, recomputed whenever the row is written, so an
    #: alias a person adds moves it. NULL only before `tracker init` has run.
    company_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("company.id", ondelete="SET NULL")
    )

    sources: Mapped[list[Source]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    events: Mapped[list[Event]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    risks: Mapped[list[Risk]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    #: Capacity blocks. A cache rebuilt wholesale from `source.blocks` on every
    #: upsert, so `delete-orphan` is correct here in a way it would not be for
    #: `risks`: a block's absence from the sources means the description changed,
    #: whereas a risk's absence from one article is not evidence it cleared.
    blocks: Mapped[list[CapacityBlock]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    #: Who plays which role on this site. A cache rebuilt wholesale from
    #: `source.parties`, so `delete-orphan` is correct for the same reason it is on
    #: `blocks` and would be wrong on `risks`: a party's absence from the sources
    #: means the description changed, whereas a risk's absence from one article is
    #: not evidence it cleared.
    parties: Mapped[list[ProjectParty]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    #: How its tranches nest, where a model or a person ruled. **Not a cache**:
    #: unlike `blocks` nothing rebuilds these, so they outlive the tranche rows they
    #: name and are kept when a re-read drops one (see `BlockNesting`).
    nesting: Mapped[list[BlockNesting]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(sql_in("phase", PHASES), name="ck_project_phase"),
        CheckConstraint("confidence BETWEEN 0 AND 3", name="ck_project_confidence"),
        CheckConstraint("length(state) = 2 AND state = upper(state)", name="ck_project_state"),
        CheckConstraint(
            "length(country) = 2 AND country = upper(country)", name="ck_project_country"
        ),
        CheckConstraint("city IS NOT NULL OR county IS NOT NULL", name="ck_project_locality"),
        CheckConstraint("mw_planned IS NULL OR mw_planned >= 0", name="ck_project_mw_planned"),
        CheckConstraint("mw_built IS NULL OR mw_built >= 0", name="ck_project_mw_built"),
        CheckConstraint(
            "investment_usd IS NULL OR investment_usd >= 0", name="ck_project_investment"
        ),
        CheckConstraint("lat IS NULL OR lat BETWEEN -90 AND 90", name="ck_project_lat"),
        CheckConstraint("lon IS NULL OR lon BETWEEN -180 AND 180", name="ck_project_lon"),
        Index("uq_project_dedup_key", "dedup_key", unique=True),
        Index("ix_project_company", "company"),
        Index("ix_project_state", "state"),
        Index("ix_project_phase", "phase"),
        Index("ix_project_confidence", "confidence"),
        Index("ix_project_company_id", "company_id"),
        # A merged-away row's number is never issued again (migration 0032).
        {"sqlite_autoincrement": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Project {self.id} {self.company}/{self.name} {self.state} c={self.confidence}>"


def preload_options() -> tuple:
    """Loader options that fetch every collection of `Project` with the rows.

    For the whole-table sweeps (`clean.scan`, `logic.review`): one query per
    collection instead of one per row and collection. Each collection is the same
    rows a lazy load would return, in the same order — both read it through the
    collection's `project_id` index — so a sweep's answers do not change, only the
    number of round trips behind them.
    """
    from sqlalchemy.orm import selectinload

    return (
        selectinload(Project.sources),
        selectinload(Project.events),
        selectinload(Project.risks),
        selectinload(Project.blocks),
        selectinload(Project.parties),
        selectinload(Project.nesting),
    )


class Source(Base):
    __tablename__ = "source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    excerpt: Mapped[str | None] = mapped_column(Text)
    fields: Mapped[str | None] = mapped_column(Text)
    claims: Mapped[str | None] = mapped_column(Text)
    #: Values this source asserted with no quote the gate could verify. Kept
    #: separate from `fields` so `confidence`, the traceability test and the
    #: "9 of 12" definition of done keep counting only quote-backed facts, while
    #: the value itself survives to be shown as 待确认 rather than deleted.
    unconfirmed_fields: Mapped[str | None] = mapped_column(Text)
    #: JSON object, field -> why the gate refused it, from
    #: `vocab.UNCONFIRMED_REASONS`. Same keys as `unconfirmed_fields`; that column
    #: answers "is this confirmed" and is what the merge path reads, this one
    #: answers "why not" for the readers that need to tell a figure nobody quoted
    #: from one the `$/MW` ceiling demoted. NULL before migration 0013 and on any
    #: path with no gate behind it.
    unconfirmed_reasons: Mapped[str | None] = mapped_column(Text)
    #: JSON object, field -> the verbatim sentence the evidence gate verified for
    #: that value. Parallel to `claims`, which holds the values themselves. NULL on
    #: every row written before migration 0007 and on any source whose path has no
    #: per-field quotes to give (ISO queues, the Census lookup, manual seeds);
    #: `gaps.provenance` falls back to `excerpt` and says so.
    quotes: Mapped[str | None] = mapped_column(Text)
    #: JSON array of the capacity blocks this source described. Its own column and
    #: deliberately not a key inside `claims`: that map is flat field->scalar and
    #: six places iterate it assuming so, including a migration matching it with
    #: `claims LIKE '%"blocker"%'`.
    blocks: Mapped[str | None] = mapped_column(Text)
    extractor: Mapped[str | None] = mapped_column(Text)
    #: When the publisher published it, as against `fetched_at`, which is when the
    #: crawler visited. The merge tiebreak wants this one: two trade-press articles
    #: tie on credibility constantly, and breaking that tie on crawl order decided
    #: six stored values against publication order — Hyperion keeping Meta's
    #: superseded $10B among them. NULL for a URL nobody found in a feed, so the
    #: sort falls back to `fetched_at` rather than treating it as infinitely old.
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    #: JSON object, field -> {scope, bound, modality, as_of} — what the value is a
    #: value *of*, how exactly the article stated it, whether it has happened, and
    #: when it was true. Parallel to `quotes`, which holds the sentence; each axis
    #: is verified against that sentence by `crawl.axis_gate` and degrades to a
    #: neutral value rather than rejecting the figure. NULL on every source written
    #: before migration 0015, and not backfillable: the axes are facts about how an
    #: article was worded, recoverable only by re-reading it. `agent_only: true` beside
    #: them says only the search agent vouches for the claim (`vocab.AGENT_ONLY`).
    claim_meta: Mapped[str | None] = mapped_column(Text)
    #: JSON array of the parties this source named: `[{name, role, quote}, ...]`.
    #: A sibling column for the same reason `blocks` is one — see its comment
    #: above. NULL on every source written before migration 0023, which is what
    #: `tracker backfill parties` exists to make harmless.
    parties: Mapped[str | None] = mapped_column(Text)
    #: JSON object, field -> {on, by}: when a ruling in `unconfirmed_reasons` was made
    #: and who made it (migration 0056). Beside the reason rather than inside it,
    #: because a dozen readers compare the reason to a string. It describes a ruling
    #: only while the reason beside it is still a decision (`conflicts.ruling_of`):
    #: a re-read that drops the ruling leaves this entry behind, harmlessly. NULL on
    #: every ruling made before 2026-11-14 (`conflicts.DATED_FROM`).
    rulings: Mapped[str | None] = mapped_column(Text)

    project: Mapped[Project] = relationship(back_populates="sources")

    __table_args__ = (
        UniqueConstraint("project_id", "url", name="uq_source_project_url"),
        CheckConstraint(sql_in("source_type", SOURCE_TYPES), name="ck_source_type"),
        CheckConstraint("excerpt IS NULL OR length(excerpt) <= 500", name="ck_source_excerpt_len"),
        Index("ix_source_project_id", "project_id"),
        Index("ix_source_type", "source_type"),
        Index("ix_source_published_at", "published_at"),
        # Migration 0026. The UNIQUE constraint above also indexes `url`, but
        # behind `project_id`, so a lookup by URL alone cannot use it.
        Index("ix_source_url", "url"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Source {self.id} p={self.project_id} {self.source_type} {self.url[:48]}>"


class IngestUrl(Base):
    __tablename__ = "ingest_url"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    run_id: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer)
    via: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)
    content_sha1: Mapped[str | None] = mapped_column(Text)
    #: Tries in a row that failed the same way (migration 0027). Reset by a success
    #: or by a different failure; `discover.MAX_SAME_FAILURES` is where a streak
    #: stops being retried automatically. On a URL that was read successfully it
    #: counts consecutive failed re-reads instead, which the refresh backs off on. On a
    #: queued one it says that an earlier night lost the page (`discover.requeue_lost`).
    failures: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))

    # Discovery metadata: NULL for a URL supplied by hand via --urls. The title is
    # what makes `tracker queue` triageable — a bare URL is not enough to judge
    # whether an article is worth an LLM call.
    title: Mapped[str | None] = mapped_column(Text)
    feed: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    first_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=_NOW
    )
    last_tried_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=_NOW
    )

    #: The prompt stamp of the last read that reached the model or was refused by
    #: the reader (0038). `crawl.stale_by_prompt` skips a URL the current prompt has
    #: read, whether or not that read wrote a citation.
    read_by: Mapped[str | None] = mapped_column(Text)
    #: The headline-screen prompt that last kept this page (0049), so it is not asked
    #: again under the same one (`tracker.ingest.headlines.STAMP`).
    screened_by: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("url", name="uq_ingest_url_url"),
        CheckConstraint(sql_in("status", URL_STATUSES), name="ck_ingest_url_status"),
        CheckConstraint("attempts >= 0", name="ck_ingest_url_attempts"),
        Index("ix_ingest_url_status", "status"),
        Index("ix_ingest_url_published_at", "published_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<IngestUrl {self.status} {self.url[:60]}>"


class Event(Base):
    __tablename__ = "event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    event_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    #: The verbatim sentence the milestone stands on, verified against the fetched
    #: article exactly like `Risk.quote`. NULL plus a NULL `unconfirmed` would mean
    #: "confirmed with no sentence", which is why the 0017 backfill marks every
    #: pre-gate row `no_quote` instead of leaving it ambiguous.
    quote: Mapped[str | None] = mapped_column(Text)
    #: Why the gate did not confirm this milestone, from
    #: `vocab.UNCONFIRMED_REASONS`. NULL means it did — a claim that is only true
    #: for rows written after migration 0017, which is what the backfill encodes.
    unconfirmed: Mapped[str | None] = mapped_column(Text)
    #: When the article this milestone was read from was fetched (migration 0018).
    #: Not when the row was written: enrichment re-reads cached pages, so a fact
    #: can be written weeks after its page was fetched. See `recorded_at`.
    #:
    #: Nullable with no server default because SQLite's ALTER TABLE refuses a
    #: CURRENT_TIMESTAMP default, so `upsert` sets it.
    created_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    source_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("source.id", ondelete="SET NULL")
    )

    #: When this row entered OUR database, as against `event_date` (when the
    #: milestone happened) and `created_at` (when its page was fetched). The
    #: briefing's "new since I last looked" and the mailer read this, because it is
    #: the only date that cannot land behind a window that already ran (0029).
    #: NULL reads as undated rather than as new.
    recorded_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    project: Mapped[Project] = relationship(back_populates="events")

    __table_args__ = (
        UniqueConstraint(
            "project_id", "event_type", "event_date", name="uq_event_project_type_date"
        ),
        CheckConstraint(sql_in("event_type", EVENT_TYPES), name="ck_event_type"),
        CheckConstraint("quote IS NULL OR length(quote) <= 500", name="ck_event_quote_len"),
        Index("ix_event_project_id", "project_id"),
        Index("ix_event_date", "event_date"),
        Index("ix_event_created_at", "created_at"),
        Index("ix_event_recorded_at", "recorded_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Event {self.event_type}@{self.event_date} p={self.project_id}>"


class Risk(Base):
    """One obstacle to one project, typed and cited.

    Replaces the single free-text `project.blocker`, which could hold only one
    obstacle, could never be cleared once set, and could not be aggregated. That
    column survives as a value derived from these rows — see
    `upsert._derive_blocker`.
    """

    __tablename__ = "risk"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'open'"))

    #: Allowed to be a paraphrase; `quote` beside it is the evidence.
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    quote: Mapped[str | None] = mapped_column(Text)

    #: Why the evidence gate did not confirm this obstacle, from
    #: `vocab.UNCONFIRMED_REASONS`. NULL means it did — which is every row that
    #: predates migration 0012, since the old gate deleted whatever it refused.
    unconfirmed: Mapped[str | None] = mapped_column(Text)

    first_seen: Mapped[dt.date | None] = mapped_column(Date)
    resolved_at: Mapped[dt.date | None] = mapped_column(Date)
    delay_days: Mapped[int | None] = mapped_column(Integer)

    #: When the article this obstacle was read from was fetched, as against
    #: `first_seen`, which is the date the *source* puts on it. See
    #: `Event.created_at`; same column, same caveat, same migration.
    created_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    source_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("source.id", ondelete="SET NULL")
    )

    #: When this row entered our database. See `Event.recorded_at`.
    recorded_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    #: When we recorded this obstacle leaving `open` — the clock, not the source's
    #: date, which is `resolved_at`. "Cleared since your last email" reads this.
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    project: Mapped[Project] = relationship(back_populates="risks")

    __table_args__ = (
        UniqueConstraint(
            "project_id", "category", "first_seen", name="uq_risk_project_category_seen"
        ),
        CheckConstraint(sql_in("category", RISK_CATEGORIES), name="ck_risk_category"),
        CheckConstraint(sql_in("severity", RISK_SEVERITIES), name="ck_risk_severity"),
        CheckConstraint(sql_in("status", RISK_STATUSES), name="ck_risk_status"),
        CheckConstraint("quote IS NULL OR length(quote) <= 500", name="ck_risk_quote_len"),
        CheckConstraint("delay_days IS NULL OR delay_days >= 0", name="ck_risk_delay_days"),
        CheckConstraint("resolved_at IS NULL OR status <> 'open'", name="ck_risk_resolved_at"),
        Index("ix_risk_project_id", "project_id"),
        # One campus's open obstacles: with the two single-column indexes alone SQLite
        # read nearly every open obstacle there is to find them (migration 0062).
        Index("ix_risk_project_status", "project_id", "status"),
        Index("ix_risk_category", "category"),
        Index("ix_risk_status", "status"),
        Index("ix_risk_created_at", "created_at"),
        Index("ix_risk_recorded_at", "recorded_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Risk {self.category}/{self.severity} {self.status} p={self.project_id}>"


class CapacityBlock(Base):
    """One tranche of a campus, with its own state, customer and dates.

    The row `project` could not be. A modern AI campus is several states at once —
    150 MW energised and serving one buyer, 150 MW under construction pre-leased to
    another, 300 MW planned with nobody named — and a single `phase` enum, a single
    `mw_planned` and a single `customer` cannot express that.

    **A cache, not a fact of record.** Rebuilt wholesale from `source.blocks` on
    every upsert, exactly like `confidence` and `h200_equivalent`, which is what
    makes re-ingest idempotent and gives `merge` and `recompute_from_sources` the
    right behaviour without a second implementation.

    See `tracker/blocks.py` for how `block_key` is derived and why `parent` and
    `generic` exist.
    """

    __tablename__ = "capacity_block"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )

    #: Derived by `blocks.block_key`. Identity rests here, never on `label`, so a
    #: source rewording its phase name cannot re-key the block.
    block_key: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    #: The facility a generic label belongs to. What lets an article's "Phase 3"
    #: meet a filing's "AZP-3 Phase 3".
    parent: Mapped[str | None] = mapped_column(Text)
    #: True when the label names a kind of thing rather than which campus.
    generic: Mapped[bool] = mapped_column(Integer, nullable=False, server_default=text("0"))

    mw: Mapped[float | None] = mapped_column(REAL)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'planned'"))
    customer: Mapped[str | None] = mapped_column(Text)
    expected_online: Mapped[dt.date | None] = mapped_column(Date)
    energized_on: Mapped[dt.date | None] = mapped_column(Date)
    investment_usd: Mapped[int | None] = mapped_column(Integer)

    #: JSON object, block field -> the verbatim sentence the gate verified. Per
    #: field, because project 39's failure was money from one facility sitting
    #: beside capacity from another.
    quotes: Mapped[str | None] = mapped_column(Text)
    unconfirmed_fields: Mapped[str | None] = mapped_column(Text)

    source_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("source.id", ondelete="SET NULL")
    )

    project: Mapped[Project] = relationship(back_populates="blocks")

    __table_args__ = (
        UniqueConstraint("project_id", "block_key", name="uq_capacity_block_project_key"),
        CheckConstraint(sql_in("status", BLOCK_STATUSES), name="ck_capacity_block_status"),
        CheckConstraint("mw IS NULL OR mw >= 0", name="ck_capacity_block_mw"),
        CheckConstraint(
            "investment_usd IS NULL OR investment_usd >= 0", name="ck_capacity_block_investment"
        ),
        CheckConstraint("generic IN (0, 1)", name="ck_capacity_block_generic"),
        CheckConstraint("length(label) > 0", name="ck_capacity_block_label"),
        Index("ix_capacity_block_project_id", "project_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<CapacityBlock {self.block_key} {self.mw}MW {self.status} p={self.project_id}>"


class ProjectParty(Base):
    """One company, and what it does on this site.

    `project.company` was "who builds and operates the site" and `project.customer`
    was whoever occupies it, which is four roles in two strings and no room for the
    utility or the landowner. The measured cost is in `docs/duplicate-shapes.md`:
    48 of 90 hand-folded duplicates had no key-level signal, because one campus
    arrives under a different company name in every article about it.

    **A cache, not a fact of record.** Rebuilt wholesale from `source.parties` on
    every upsert, exactly like `CapacityBlock`, `confidence` and
    `h200_equivalent` — and it carries their obligation that a second pass changes
    nothing.

    `project.company` and `project.customer` are *derived* from these rows by
    `tracker/parties.py`, which is what keeps `dedup_key` and its UNIQUE index
    unchanged by this table's existence.
    """

    __tablename__ = "project_party"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )

    #: The words the winning source used. Cosmetic: identity rests on `party_key`.
    name: Mapped[str] = mapped_column(Text, nullable=False)
    #: `dedup.company_key(name)`, so "Amazon Web Services" and "AWS" converge.
    party_key: Mapped[str] = mapped_column(Text, nullable=False)
    #: From `vocab.PARTY_ROLES`.
    role: Mapped[str] = mapped_column(Text, nullable=False)

    #: The verbatim sentence the gate verified for this party, per party — the
    #: sentence naming the tenant is not the sentence naming the builder.
    quote: Mapped[str | None] = mapped_column(Text)
    #: Why the gate could not confirm it, from `vocab.UNCONFIRMED_REASONS`. NULL
    #: means confirmed. Kept rather than deleted, as `0012` decided for risks.
    unconfirmed: Mapped[str | None] = mapped_column(Text)

    source_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("source.id", ondelete="SET NULL")
    )
    #: The company `party_key` names, set as the party rows are rebuilt.
    company_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("company.id", ondelete="SET NULL")
    )
    #: When this party's role here ended, and why — copied from `PartyTenure` on
    #: every rebuild. A row with a reason is a former party: shown, still evidence of
    #: which campus this is, never a current buyer (`parties.of_role`).
    ended_on: Mapped[dt.date | None] = mapped_column(Date)
    ended_reason: Mapped[str | None] = mapped_column(Text)

    project: Mapped[Project] = relationship(back_populates="parties")

    @property
    def ended(self) -> bool:
        return self.ended_reason is not None

    __table_args__ = (
        UniqueConstraint(
            "project_id", "party_key", "role", name="uq_project_party_project_key_role"
        ),
        CheckConstraint(sql_in("role", PARTY_ROLES), name="ck_project_party_role"),
        CheckConstraint("length(name) > 0", name="ck_project_party_name"),
        CheckConstraint("length(party_key) > 0", name="ck_project_party_key"),
        Index("ix_project_party_project_id", "project_id"),
        Index("ix_project_party_party_key", "party_key"),
        Index("ix_project_party_company_id", "company_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ProjectParty {self.party_key} {self.role} p={self.project_id}>"


class BlockAlias(Base):
    """An operator's statement that two block keys are one block.

    Has to be a table rather than a note. No string function can know that one
    source's "Phase 1" and another's "AZP-2" are the same tranche, and blocks are
    rebuilt wholesale on every upsert — so a hand-merge with nowhere durable to
    live would evaporate on the next crawl.
    """

    __tablename__ = "block_alias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    from_key: Mapped[str] = mapped_column(Text, nullable=False)
    to_key: Mapped[str] = mapped_column(Text, nullable=False)
    decided_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'operator'"))
    decided_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    __table_args__ = (
        UniqueConstraint("project_id", "from_key", name="uq_block_alias_project_from"),
        CheckConstraint("from_key <> to_key", name="ck_block_alias_not_self"),
        Index("ix_block_alias_project_id", "project_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<BlockAlias {self.from_key}->{self.to_key} p={self.project_id}>"


#: What a statement in `fact` is about. A campus field, a tranche's, a party's role,
#: a milestone, an obstacle.
FACT_ENTITIES: tuple[str, ...] = ("campus", "tranche", "party", "milestone", "obstacle")
#: How far a statement can be trusted, most first. See `tracker/facts.py`.
FACT_TIERS: tuple[str, ...] = (
    "confirmed",
    "directory",
    "derived",
    "inferred",
    "unconfirmed",
    "ruled_out",
)


class Fact(Base):
    """One statement one source makes about a campus or a part of it (migration 0045).

    A cache rebuilt from the sources (`facts.rebuild`), like `CapacityBlock`, and what
    the export, the API and the project page read a figure's evidence from
    (`facts.Statements`). Every session keeps it current (`facts.follow`).
    """

    __tablename__ = "fact"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    entity: Mapped[str] = mapped_column(Text, nullable=False)
    entity_key: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    field: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str | None] = mapped_column(Text)
    number: Mapped[float | None] = mapped_column(REAL)
    unit: Mapped[str | None] = mapped_column(Text)
    source_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("source.id", ondelete="SET NULL")
    )
    as_of: Mapped[dt.date | None] = mapped_column(Date)
    tier: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    quote: Mapped[str | None] = mapped_column(Text)
    axes: Mapped[str | None] = mapped_column(Text)
    held: Mapped[bool] = mapped_column(Integer, nullable=False, server_default=text("0"))
    #: Campus statements only (migration 0048): the value as the citation's JSON
    #: holds it, type and all; whether the citation lists the field as quoted
    #: (`source.fields`) and as 待确认 (`source.unconfirmed_fields`). NULL elsewhere.
    value_json: Mapped[str | None] = mapped_column(Text)
    quoted: Mapped[bool | None] = mapped_column(Integer)
    doubted: Mapped[bool | None] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint(sql_in("entity", FACT_ENTITIES), name="ck_fact_entity"),
        CheckConstraint(sql_in("tier", FACT_TIERS), name="ck_fact_tier"),
        CheckConstraint("held IN (0, 1)", name="ck_fact_held"),
        CheckConstraint("quoted IS NULL OR quoted IN (0, 1)", name="ck_fact_quoted"),
        CheckConstraint("doubted IS NULL OR doubted IN (0, 1)", name="ck_fact_doubted"),
        # Campus first: a field-first index alone made SQLite scan every campus
        # statement to read one campus's (migration 0060).
        Index("ix_fact_project_entity", "project_id", "entity", "field"),
        Index("ix_fact_field", "entity", "field"),
        Index("ix_fact_source_id", "source_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Fact {self.entity}:{self.entity_key} {self.field}={self.value!r} {self.tier}>"


class InvariantTally(Base):
    """One relationship's count of breaks, at one run (migration 0046)."""

    __tablename__ = "invariant_tally"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    taken_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    violations: Mapped[int] = mapped_column(Integer, nullable=False)
    mw: Mapped[float] = mapped_column(REAL, nullable=False, server_default=text("0"))

    __table_args__ = (
        CheckConstraint("violations >= 0 AND mw >= 0", name="ck_invariant_tally_counts"),
        Index("ix_invariant_tally_key", "key", "taken_at"),
    )


class PartyTenure(Base):
    """That a party's role on a campus has ended: Cyxtera's lease at Comstock, 2023.

    Party rows are rebuilt from the sources, which keep naming a tenant after it has
    gone, so this is where the statement lives (migration 0044); `parties.rebuild`
    copies it onto the row.
    """

    __tablename__ = "party_tenure"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    party_key: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    ended_on: Mapped[dt.date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("source.id", ondelete="SET NULL")
    )
    decided_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'operator'"))
    decided_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    __table_args__ = (
        UniqueConstraint(
            "project_id", "party_key", "role", name="uq_party_tenure_project_key_role"
        ),
        CheckConstraint(sql_in("role", PARTY_ROLES), name="ck_party_tenure_role"),
        CheckConstraint("length(party_key) > 0", name="ck_party_tenure_key"),
        CheckConstraint("length(reason) > 0", name="ck_party_tenure_reason"),
        Index("ix_party_tenure_project_id", "project_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<PartyTenure {self.party_key} {self.role} ended {self.ended_on} p={self.project_id}>"
        )


class AnswerKey(Base):
    """A verified answer for one campus and field, to score the database against.

    Migration 0050. Nothing else says whether a stored value is true; `tracker.answer_key`
    scores the rows against these. `value` is text — a stage, a number, an ISO date read
    at `precision` — and NULL on a `verified` answer means the field should be empty.
    """

    __tablename__ = "answer_key"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    field: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str | None] = mapped_column(Text)
    low: Mapped[float | None] = mapped_column(REAL)
    high: Mapped[float | None] = mapped_column(REAL)
    precision: Mapped[str | None] = mapped_column(Text)
    basis: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    quote: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    method: Mapped[str] = mapped_column(Text, nullable=False)
    recorded_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    #: Set when a report published after `recorded_at` says the field changed
    #: (`expiry`, migration 0056): the key no longer knows the answer, so it is not
    #: scored, not applied, and its citation stops outranking newer articles until
    #: somebody checks it again (`answers load --replace` clears both).
    reopened_on: Mapped[dt.date | None] = mapped_column(Date)
    #: The citation whose sentence reported the change.
    reopened_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("source.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("project_id", "field", name="uq_answer_key_project_field"),
        CheckConstraint(
            sql_in(
                "field",
                ("phase", "mw_planned", "investment_usd", "expected_online", "first_announced"),
            ),
            name="ck_answer_key_field",
        ),
        CheckConstraint(
            sql_in("status", ("verified", "unsettled", "draft")), name="ck_answer_key_status"
        ),
        CheckConstraint(
            "precision IS NULL OR "
            + sql_in("precision", ("day", "month", "quarter", "half", "year")),
            name="ck_answer_key_precision",
        ),
        CheckConstraint("low IS NULL OR high IS NULL OR low <= high", name="ck_answer_key_range"),
        CheckConstraint("length(method) > 0", name="ck_answer_key_method"),
        Index("ix_answer_key_project_id", "project_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<AnswerKey p={self.project_id} {self.field}={self.value!r} {self.status}>"


class SpotCheck(Base):
    """One of a night's changed values, drawn at random for a person to judge.

    Migration 0057. The answer key says whether a night broke a known value; this is
    the only measure of whether the values the night wrote are right (`tracker.spotcheck`).
    `before`/`after` are JSON text as drawn, so editing the row later cannot change what
    was judged; `verdict` is NULL until somebody answers.
    """

    __tablename__ = "spot_check"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    night: Mapped[dt.date] = mapped_column(Date, nullable=False)
    project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="SET NULL")
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    field: Mapped[str] = mapped_column(Text, nullable=False)
    before: Mapped[str | None] = mapped_column(Text)
    after: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    quote: Mapped[str | None] = mapped_column(Text)
    via: Mapped[str | None] = mapped_column(Text)
    why: Mapped[str | None] = mapped_column(Text)
    drawn_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    verdict: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    checked_by: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    __table_args__ = (
        UniqueConstraint("night", "project_id", "field", name="uq_spot_check_night_project_field"),
        CheckConstraint(
            "verdict IS NULL OR " + sql_in("verdict", ("right", "wrong", "unsure")),
            name="ck_spot_check_verdict",
        ),
        Index("ix_spot_check_night", "night"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<SpotCheck {self.night} p={self.project_id} {self.field} {self.verdict}>"


class Company(Base):
    """One company, under the key every row is already filed by.

    `key` is `dedup.company_key` of any of its spellings, so the table changes nothing
    that stores or compares a key; it holds what a key cannot — the one name printed,
    the kind of company, its parent — and the spellings that fold to it. See
    migration 0043 and `tracker/companies.py`.
    """

    __tablename__ = "company"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    #: The name printed everywhere: the roster's, else the spelling most rows use,
    #: else what a person set.
    name: Mapped[str] = mapped_column(Text, nullable=False)
    #: Who chose `name`: 'roster', 'rows', or a person's name. A person's stands.
    name_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'rows'"))
    #: hyperscaler, ai_lab, neocloud, landlord (the roster); utility, contractor (EDGAR).
    kind: Mapped[str | None] = mapped_column(Text)
    parent_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("company.id", ondelete="SET NULL")
    )
    parent_by: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    updated_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    aliases: Mapped[list[CompanyAlias]] = relationship(
        back_populates="company", cascade="all, delete-orphan", passive_deletes=True
    )
    parent: Mapped[Company | None] = relationship(remote_side=[id])

    __table_args__ = (
        UniqueConstraint("key", name="uq_company_key"),
        CheckConstraint("length(key) > 0", name="ck_company_key"),
        CheckConstraint("length(name) > 0", name="ck_company_name"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_company_not_own_parent"),
        Index("ix_company_parent_id", "parent_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Company {self.id} {self.key!r} {self.name!r}>"


class CompanyAlias(Base):
    """A spelling that is this company, as `company_key` folds it before reducing.

    'code' and 'roster' aliases are copies of the lists in the code, re-seeded by
    `tracker init`; a person's is the only one this table is the source of, and
    `company_key` reads it (`companies.load_aliases`).
    """

    __tablename__ = "company_alias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("company.id", ondelete="CASCADE"), nullable=False
    )
    spelling: Mapped[str] = mapped_column(Text, nullable=False)
    decided_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'code'"))
    decided_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    company: Mapped[Company] = relationship(back_populates="aliases")

    __table_args__ = (
        UniqueConstraint("spelling", name="uq_company_alias_spelling"),
        CheckConstraint("length(spelling) > 0", name="ck_company_alias_spelling"),
        Index("ix_company_alias_company_id", "company_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<CompanyAlias {self.spelling!r} -> {self.company_id} by {self.decided_by}>"


class BlockNesting(Base):
    """A ruling on how one tranche relates to the rest of its campus.

    Sources describe a campus as a whole, again phase by phase and again building by
    building; summed as siblings those count the same megawatts several times. What
    arithmetic can settle is derived on every read (`blocks.structure`); this holds
    what needed judgement — a model's or a person's — keyed by `block_key` like
    `BlockAlias`, because the tranche rows themselves are rebuilt on every upsert.
    """

    __tablename__ = "block_nesting"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    block_key: Mapped[str] = mapped_column(Text, nullable=False)
    #: From `vocab.NEST_RELATIONS`.
    relation: Mapped[str] = mapped_column(Text, nullable=False)
    #: The tranche this one is part of or the same as; for `superseded`, optionally
    #: what replaced it. NULL for `separate` and `elsewhere`.
    target_key: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    #: The model's own confidence; NULL for a person.
    confidence: Mapped[float | None] = mapped_column(REAL)
    #: 'model', or the account name of the person who ruled.
    decided_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'operator'"))
    decided_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    project: Mapped[Project] = relationship(back_populates="nesting")

    __table_args__ = (
        UniqueConstraint("project_id", "block_key", name="uq_block_nesting_project_key"),
        CheckConstraint(sql_in("relation", NEST_RELATIONS), name="ck_block_nesting_relation"),
        CheckConstraint(
            "(relation IN ('part_of', 'same_as')) = (target_key IS NOT NULL) "
            "OR relation = 'superseded'",
            name="ck_block_nesting_target",
        ),
        CheckConstraint(
            "target_key IS NULL OR target_key <> block_key", name="ck_block_nesting_not_self"
        ),
        CheckConstraint(
            "confidence IS NULL OR confidence BETWEEN 0 AND 1", name="ck_block_nesting_confidence"
        ),
        Index("ix_block_nesting_project_id", "project_id"),
    )

    @property
    def by_model(self) -> bool:
        return self.decided_by == "model"

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        target = f" {self.target_key}" if self.target_key else ""
        return f"<BlockNesting {self.block_key} {self.relation}{target} p={self.project_id}>"


class ProjectAlias(Base):
    """A merged-away identity, and the row it now belongs to.

    `upsert_record` matches on exact `dedup_key` only, so without this a merge
    lasts exactly until the next crawl: an article written from the folded
    company's angle re-creates the folded key as a fresh row. `merge` writes one
    of these per folded identity; the upsert consults it after an exact-key miss.

    Global, unlike `block_alias` — a dedup key is already unique table-wide. The
    target is an id, not another key, and `merge` repoints aliases when their
    target is itself folded, so chains stay flat and resolution is one lookup.
    """

    __tablename__ = "project_alias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    from_dedup_key: Mapped[str] = mapped_column(Text, nullable=False)
    to_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    decided_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'operator'"))
    decided_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    __table_args__ = (
        UniqueConstraint("from_dedup_key", name="uq_project_alias_from"),
        CheckConstraint("length(from_dedup_key) > 0", name="ck_project_alias_from"),
        Index("ix_project_alias_to_project_id", "to_project_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ProjectAlias {self.from_dedup_key}->#{self.to_project_id}>"


class NotDuplicate(Base):
    """Two rows somebody has looked at and ruled are different sites.

    The counterpart to `ProjectAlias`, which records a yes. `tracker duplicates`
    proposes pairs and never merges, so without somewhere to put a *no* a false
    pair returns on every run — and, because `capex.rollup` reads the same pairs
    and sets one row of each group aside, quietly keeps a real campus out of the
    buyer table.

    Pairwise on purpose: a group is a transitive closure computed at read time,
    and "1, 2 and 3 are distinct" says nothing about a fourth row that pairs with
    2 next week. `a_id < b_id` is a CHECK, so a pair has one spelling and UNIQUE
    means what it says; `pairs.park` orders the ids for its callers.
    """

    __tablename__ = "not_duplicate"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    a_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    b_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False
    )
    #: "operator" or "model (0.82)". A model may park a pair; a reader must be
    #: able to tell that one did.
    decided_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'operator'"))
    reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    __table_args__ = (
        UniqueConstraint("a_id", "b_id", name="uq_not_duplicate_pair"),
        CheckConstraint("a_id < b_id", name="ck_not_duplicate_order"),
        Index("ix_not_duplicate_a_id", "a_id"),
        Index("ix_not_duplicate_b_id", "b_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<NotDuplicate #{self.a_id} != #{self.b_id}>"


class ExcludedKey(Base):
    """An identity a row was taken out under, so no later reading creates it again.

    The counterpart to `ProjectAlias` for a row that should not exist at all: a chip
    fab, a battery plant, a factory a round-up named beside the campuses it was
    about. `tracker exclude` deletes the row and writes one of these per key it could
    come back under; `upsert_record` refuses an insert under any of them and never
    touches a row that exists. See `tracker.exclude`.

    No foreign key, on purpose: the row is deleted in the same transaction and this
    has to outlive it. `project_id` still names it, because `project` ids are
    AUTOINCREMENT and never reused.
    """

    __tablename__ = "excluded_key"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dedup_key: Mapped[str] = mapped_column(Text, nullable=False)
    project_id: Mapped[int] = mapped_column(Integer, nullable=False)
    company: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    decided_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'operator'"))
    decided_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    __table_args__ = (
        UniqueConstraint("dedup_key", name="uq_excluded_key"),
        CheckConstraint("length(dedup_key) > 0", name="ck_excluded_key"),
        Index("ix_excluded_key_project_id", "project_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ExcludedKey {self.dedup_key} (was #{self.project_id})>"


class ModelDecline(Base):
    """A question a model was paid to answer and could not, and what it was shown.

    Read by the paid phases before they select work, so an item is not put to a
    model again until the evidence it was judged on changes or the cooldown lapses.
    `tracker.declines` is the only writer and migration 0025 has the argument — in
    short, a decline changes nothing on the row, so it is bookkeeping about spend and
    lives beside the rows rather than in their notes.
    """

    __tablename__ = "model_decline"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Which phase asked: pair, logic, audit, risk or settle.
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    #: What was asked about, in the kind's own spelling — `12-34`, `56:code`, `78`,
    #: `90:mw_planned`.
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    #: Hash of the evidence the question was put with. A different hash is a
    #: different question.
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    #: How the run ended — "left alone", "unclear", "unusable", "declined".
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'agent'"))
    decided_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    __table_args__ = (
        UniqueConstraint("kind", "subject", name="uq_model_decline_subject"),
        CheckConstraint(
            "kind IN ('pair', 'logic', 'audit', 'risk', 'settle', 'nest')",
            name="ck_model_decline_kind",
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ModelDecline {self.kind} {self.subject}: {self.outcome}>"


class Account(Base):
    """One person who may sign in to the console.

    The identity is an email, stored twice: `email` as typed for display,
    `email_key` trimmed and lowercased for every lookup and for UNIQUE. Same
    reasoning as `watch.entry`/`company_key` — a normalized key cannot be shown
    and text as typed cannot be matched.

    **One role, and it is about accounts only.** Every account reads the same
    dataset, because what the console may do with it is a property of the server
    (`--ai`, `--watch-edits`) rather than of whoever signed in — migration 0020 has
    the argument. `is_admin` adds exactly one thing, the admin page that manages
    accounts, and only `tracker users admin` on the host can grant it (0028).
    """

    __tablename__ = "account"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    #: As typed. Display only.
    email: Mapped[str] = mapped_column(Text, nullable=False)

    #: Trimmed, lowercased. The identity, and the only thing looked up.
    email_key: Mapped[str] = mapped_column(Text, nullable=False)

    #: Optional display name; absent is normal.
    name: Mapped[str | None] = mapped_column(Text)

    #: `scrypt$<n>$<r>$<p>$<salt_b64>$<hash_b64>`, from `accounts.hash_password`.
    #: Self-describing so the cost parameters can be raised without a migration.
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    #: When they last signed in. Distinct from `created_at` for the reason
    #: `project.last_verified_at` is distinct from `updated_at`.
    last_seen_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    #: Read the whole database rather than only what `watches` names.
    #:
    #: **Off by default, and that is the whole point of migration 0022.** An empty
    #: watchlist used to mean "everything", so two people who had asked for nothing
    #: saw identical pages and neither had chosen it. Wanting all 456 projects is a
    #: legitimate thing to want; it is now a thing somebody turns on.
    watch_all: Mapped[bool] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )

    #: May manage accounts from the console's admin page. The only role there is
    #: (migration 0028), granted and revoked only by `tracker users admin`.
    is_admin: Mapped[bool] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )

    #: When the account was switched off; NULL is enabled. A disabled account keeps
    #: its watchlist and cannot sign in.
    disabled_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    #: Folded into every session's stamp, so raising it signs the account out
    #: everywhere without changing its password. See `accounts.session_stamp`.
    session_epoch: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )

    #: When an operator last changed the account. NULL for a row nobody has edited.
    updated_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    #: When a mailed link proved the address belongs to this person (0030). NULL on
    #: accounts made at the terminal or by invite, which never needed one.
    email_verified_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    #: When the account was let in; NULL means it may not sign in yet (0030). A
    #: plain sign-up waits here for an administrator.
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    #: May use the console's model panels, which spend tokens per click (0030).
    ai_allowed: Mapped[bool] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )

    #: May use the public API with its keys (0037). Off stops the keys working
    #: without revoking them; on again and they work.
    api_allowed: Mapped[bool] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )

    #: Came from the sign-up form rather than the terminal or an invite (0030).
    self_signup: Mapped[bool] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )

    watches: Mapped[list[Watch]] = relationship(
        back_populates="account", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        UniqueConstraint("email_key", name="uq_account_email_key"),
        CheckConstraint(
            "email_key = lower(email_key) AND email_key LIKE '_%@_%'",
            name="ck_account_email_key",
        ),
        CheckConstraint("length(email) > 0", name="ck_account_email"),
        CheckConstraint("length(password_hash) > 0", name="ck_account_password_hash"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Account {self.email!r}>"


class AccountToken(Base):
    """One link mailed to an account: a confirmation or a password reset (0030).

    Only the token's sha256 is stored, like an invite's code. Single use, with its
    own expiry, and the rows double as the per-address throttle on mail sent.
    """

    __tablename__ = "account_token"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("account.id", ondelete="CASCADE"), nullable=False
    )
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_account_token_hash"),
        CheckConstraint("purpose IN ('confirm', 'reset')", name="ck_account_token_purpose"),
        Index("ix_account_token_account", "account_id", "purpose", "created_at"),
    )


class Invite(Base):
    """One single-use code that lets somebody create their own account.

    The code itself is never stored — only its sha256 — because this database
    travels between machines through `scripts/sync_db.py` and sits in backups,
    where a plaintext code would be a live credential in every copy.

    `redeemed_at` alone says whether it is spent. `redeemed_by` is an audit link
    and goes NULL if that account is deleted, so the two are deliberately not
    constrained to agree.
    """

    __tablename__ = "invite"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    #: sha256 of the code, hex. Not scrypt: a 160-bit random code has no
    #: guessable keyspace for a work factor to slow anyone down in.
    code_hash: Mapped[str] = mapped_column(Text, nullable=False)

    #: Who it was minted for, free text, so an outstanding invite is still
    #: recognisable a fortnight later.
    note: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    #: Not nullable: an invite that never expires is a permanent hole.
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)

    redeemed_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    redeemed_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("account.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("code_hash", name="uq_invite_code_hash"),
        CheckConstraint("length(code_hash) > 0", name="ck_invite_code_hash"),
        Index("ix_invite_redeemed_at", "redeemed_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Invite {self.note!r} redeemed={self.redeemed_at is not None}>"


class Watch(Base):
    """One entity whose news the briefing page is about, for one account.

    A company ("xAI"), or one project of one company ("xAI | Colossus"). Read by
    `tracker.watchlist`, which resolves each row to the projects it covers with
    the same normalization `dedup` and `required.match` use.

    **Data rather than a seed file**, unlike `seed/required-projects.txt`. That
    file encodes the PRD's definition of done, so it belongs in a diff; a
    watchlist is one reader's current interest, turns over monthly, and is edited
    from the console by the person reading it. Migration 0019 has the argument.

    **It has an owner**, added by 0021, which is that argument taken one step
    further: with several accounts on one console, a shared list shows everybody
    everybody else's interests and lets any of them delete yours.
    """

    __tablename__ = "watch"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    #: Whose list this is. Deleting the account deletes the list with it — it is
    #: a statement of that person's interest and means nothing without them.
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("account.id", ondelete="CASCADE"), nullable=False
    )

    #: As typed, separator included: "xAI" or "xAI | Colossus". What gets shown
    #: back to whoever wrote it — a normalized key cannot be displayed.
    entry: Mapped[str] = mapped_column(Text, nullable=False)

    #: `dedup.company_key()` of the company part, so "Microsoft Corporation" and
    #: "Microsoft" are one watch. Never empty; the CHECK enforces it.
    company_key: Mapped[str] = mapped_column(Text, nullable=False)

    #: Lowercased project name, or '' for every project of the company. Empty
    #: string rather than NULL so UNIQUE actually refuses a duplicate — SQLite
    #: treats NULLs as distinct.
    project_key: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))

    note: Mapped[str | None] = mapped_column(Text)
    added_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)

    #: Set when this watches exactly one project — the button on a Projects row —
    #: rather than whatever the text matches. `project_key` is then "#<id>" so the
    #: row cannot collide with a typed watch of the same name. Migration 0033.
    project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE")
    )

    account: Mapped[Account] = relationship(back_populates="watches")

    __table_args__ = (
        UniqueConstraint("account_id", "company_key", "project_key", name="uq_watch_entity"),
        CheckConstraint("length(company_key) > 0", name="ck_watch_company_key"),
        Index("ix_watch_company_key", "company_key"),
        Index("ix_watch_account_id", "account_id"),
        Index(
            "uq_watch_project",
            "account_id",
            "project_id",
            unique=True,
            sqlite_where=text("project_id IS NOT NULL"),
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Watch {self.entry!r} of account {self.account_id}>"


class FeedProbe(Base):
    """One weekly check of a feed or archive marked closed in `seed/feeds.toml`.

    Newest row per `name` wins: open means `tracker discover` polls it again. See
    migration 0034 and `discover.probe_closed`.
    """

    __tablename__ = "feed_probe"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    checked_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    open: Mapped[bool] = mapped_column(Integer, nullable=False)
    status: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("open IN (0, 1)", name="ck_feed_probe_open"),
        Index("ix_feed_probe_name", "name", "checked_at"),
    )


#: What discovery decided about an entry it saw. See migration 0039.
SEEN_VERDICTS: tuple[str, ...] = ("queued", "known", "dropped", "listed")


class SeenUrl(Base):
    """One entry a feed, sitemap or news search showed discovery, and its verdict.

    Kept apart from `ingest_url`, the queue: a URL there blocks every later route to
    it. A dropped entry keeps its reason so `tracker discover --rejudge` can put it
    through a changed filter. See migration 0039 and `discover.record_seen`.
    """

    __tablename__ = "seen_url"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    first_seen_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    last_seen_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        UniqueConstraint("url", name="uq_seen_url_url"),
        CheckConstraint(
            "verdict IN ('queued', 'known', 'dropped', 'listed')", name="ck_seen_url_verdict"
        ),
        Index("ix_seen_url_source", "source", "first_seen_at"),
        Index("ix_seen_url_verdict", "verdict", "first_seen_at"),
    )


class NewsWatch(Base):
    """When the news watch last searched for one campus. See migration 0039 and
    `tracker.ingest.watch`."""

    __tablename__ = "news_watch"

    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), primary_key=True
    )
    baseline_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    checked_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    queries: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    results: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    queued: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_queued_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    __table_args__ = (
        CheckConstraint(
            "queries >= 0 AND results >= 0 AND queued >= 0", name="ck_news_watch_counts"
        ),
        Index("ix_news_watch_checked", "checked_at"),
    )


class CompanyWatch(Base):
    """When the news watch last searched for one company as a company. See migration
    0040 and `tracker.ingest.watch.run_companies`."""

    __tablename__ = "company_watch"

    company_key: Mapped[str] = mapped_column(Text, primary_key=True)
    baseline_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    checked_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    queries: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    results: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    queued: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_queued_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    __table_args__ = (
        CheckConstraint(
            "queries >= 0 AND results >= 0 AND queued >= 0", name="ck_company_watch_counts"
        ),
    )


class ApiKey(Base):
    """One key for the read-only public API. See migration 0036 and `tracker.apikeys`.

    Only `key_hash` (sha256) identifies it; the key itself is shown to its owner
    once, when it is made, and never stored.
    """

    __tablename__ = "api_key"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("account.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    prefix: Mapped[str] = mapped_column(Text, nullable=False)
    key_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    last_used_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    __table_args__ = (
        UniqueConstraint("key_hash", name="uq_api_key_hash"),
        CheckConstraint("length(trim(name)) BETWEEN 1 AND 60", name="ck_api_key_name"),
        Index("ix_api_key_account", "account_id", "revoked_at"),
        {"sqlite_autoincrement": True},
    )


class DateProbe(Base):
    """One request for an article's publish date. See migration 0035 and `dates.run`."""

    __tablename__ = "date_probe"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    asked_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("outcome IN ('dated', 'none', 'failed')", name="ck_date_probe_outcome"),
        Index("ix_date_probe_url", "url", "asked_at"),
    )


class NotifyRun(Base):
    """One `tracker notify send`. `finished_at` NULL after the fact means it died."""

    __tablename__ = "notify_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    sent: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"), default=0)
    failed: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    skipped: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<NotifyRun {self.id} sent={self.sent} failed={self.failed}>"


class NotifyDelivery(Base):
    """One message the mailer attempted, to one address, and how it ended.

    `prepared_at` is the clock the message's contents were chosen against, and it
    is where that person's next "new since your last email" begins — migration
    0029 has the argument for it over `sent_at`.
    """

    __tablename__ = "notify_delivery"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("notify_run.id", ondelete="SET NULL")
    )
    account_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("account.id", ondelete="CASCADE")
    )
    #: The address it went to, as it was then.
    email: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    prepared_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    updates: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    blockers: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    subject: Mapped[str | None] = mapped_column(Text)
    message_id: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("kind IN ('updates', 'quiet', 'alert')", name="ck_notify_delivery_kind"),
        CheckConstraint("status IN ('sent', 'failed')", name="ck_notify_delivery_status"),
        Index("ix_notify_delivery_account", "account_id", "prepared_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<NotifyDelivery {self.kind} {self.status} to {self.email!r}>"


class NotifySent(Base):
    """One update one person has been sent. Never sent to them again."""

    __tablename__ = "notify_sent"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("account.id", ondelete="CASCADE"), nullable=False
    )
    #: `feed.Signal.key`.
    signal_key: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("notify_delivery.id", ondelete="CASCADE"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("account_id", "signal_key", name="uq_notify_sent_account_signal"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<NotifySent {self.signal_key} to account {self.account_id}>"


class AccountMail(Base):
    """One email the console sent about an account, and how it ended (0058).

    Written by `account_mail.send` once the email was tried; read by the morning
    run, which asks Resend whether the sent ones bounced and reports each failure
    once (`notify.check_account_mail`, which stamps `reported_at`). `purpose` is
    `Notice.purpose`: `confirm`, `registered`, `reset`, `approved`, `signup-waiting`,
    `signup-joined`.
    """

    __tablename__ = "account_mail"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("account.id", ondelete="CASCADE")
    )
    #: The address it went to, as it was then.
    email: Mapped[str] = mapped_column(Text, nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    subject: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    message_id: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    error: Mapped[str | None] = mapped_column(Text)
    reported_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    __table_args__ = (
        CheckConstraint("status IN ('sent', 'failed')", name="ck_account_mail_status"),
        Index("ix_account_mail_created", "created_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<AccountMail {self.purpose} {self.status} to {self.email!r}>"


class ProjectLead(Base):
    """A campus an article named and no row was started for (0061).

    Written by `upsert_record(require_figure=True)` when the article quotes no size,
    money figure or online date. Read back when a row with the same `dedup_key` is
    created, so the earlier article is read onto it (`crawl.run`).
    """

    __tablename__ = "project_lead"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dedup_key: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    seen_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    attached_to: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="SET NULL")
    )
    attached_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    __table_args__ = (
        UniqueConstraint("dedup_key", "url"),
        Index("ix_project_lead_waiting", "dedup_key", sqlite_where=text("attached_at IS NULL")),
    )


class ConsoleSetting(Base):
    """A switch set at the terminal and read by the console per request (0059).

    A missing row is the default. See `accounts.approval_required` for the one
    switch there is.
    """

    __tablename__ = "console_setting"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    changed_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    changed_by: Mapped[str | None] = mapped_column(Text)


class ConsoleSession(Base):
    """A console sign-in, kept so a restart does not sign the reader out (0054).

    The token's SHA-256, never the token. See `tracker.webui.auth.Gate` and the
    migration for why each column is there.
    """

    __tablename__ = "console_session"

    token_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("account.id", ondelete="CASCADE"), nullable=False
    )
    stamp: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (Index("ix_console_session_expires", "expires_at"),)


class Condition(Base):
    """A rule that applies to a place or an input rather than one campus (0051).

    Its status and summary are derived from its `ConditionSource` rows, newest
    article first (`tracker.conditions.settle`); which projects it reaches is
    `Exposure`, rebuilt by code. See `tracker.conditions`.
    """

    __tablename__ = "condition"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    #: moratorium, ban, permit_pause, zoning, law, executive_order, ballot_measure,
    #: tax, tariff, grid_rule, pledge, other (`conditions.KINDS`).
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    #: The need it hits, one of `vocab.RISK_CATEGORIES`.
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str | None] = mapped_column(Text)
    county: Mapped[str | None] = mapped_column(Text)
    place: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    input: Mapped[str | None] = mapped_column(Text)
    applies_to: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'unbuilt'"), default="unbuilt"
    )
    min_mw: Mapped[float | None] = mapped_column(REAL)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    effective_on: Mapped[dt.date | None] = mapped_column(Date)
    ends_on: Mapped[dt.date | None] = mapped_column(Date)
    first_reported: Mapped[dt.date | None] = mapped_column(Date)
    last_reported: Mapped[dt.date | None] = mapped_column(Date)
    #: Scope, place and need folded together (`tracker.conditions.match_key`). Two
    #: readings of one rule share the place part (`conditions.place_of`); the need
    #: is a label articles disagree on.
    match_key: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=_NOW)
    #: `restricts` (a ban, a pause, a new cost) or `eases` (an exemption, by-right
    #: zoning), migration 0052: a rule that helps must not read as a threat.
    effect: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'restricts'"), default="restricts"
    )
    #: When the news watch last searched for word of where this rule stands
    #: (migration 0053). Only a rule not yet settled is searched; NULL until the
    #: first search (`tracker.ingest.watch.conditions_due`).
    checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    sources: Mapped[list[ConditionSource]] = relationship(
        back_populates="condition", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(sql_in("scope", CONDITION_SCOPES), name="ck_condition_scope"),
        CheckConstraint(sql_in("status", CONDITION_STATUSES), name="ck_condition_status"),
        CheckConstraint(sql_in("applies_to", CONDITION_APPLIES), name="ck_condition_applies"),
        CheckConstraint(sql_in("effect", CONDITION_EFFECTS), name="ck_condition_effect"),
        CheckConstraint(
            "state IS NULL OR (length(state) = 2 AND state = upper(state))",
            name="ck_condition_state",
        ),
        Index("ix_condition_state", "state"),
        Index("ix_condition_match_key", "match_key"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Condition {self.id} {self.scope} {self.status} {self.title!r}>"


class ConditionSource(Base):
    """One article's statement of a condition, with its verified sentences."""

    __tablename__ = "condition_source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    condition_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("condition.id", ondelete="CASCADE"), nullable=False
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    read_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    #: The status this article states.
    status: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    #: JSON object, what each sentence is cited for (`rule`, `place`, `status`,
    #: `threshold`) -> the article's own sentence.
    quotes: Mapped[str] = mapped_column(Text, nullable=False)

    condition: Mapped[Condition] = relationship(back_populates="sources")

    __table_args__ = (
        UniqueConstraint("condition_id", "url", name="uq_condition_source"),
        Index("ix_condition_source_condition", "condition_id"),
    )


class Exposure(Base):
    """A project a condition reaches, and why. A cache rebuilt by code, never edited."""

    __tablename__ = "exposure"

    condition_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("condition.id", ondelete="CASCADE"), primary_key=True
    )
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project.id", ondelete="CASCADE"), primary_key=True
    )
    fit: Mapped[str] = mapped_column(Text, nullable=False)
    #: "TX · announced · no permit on record", in the reader's words.
    why: Mapped[str] = mapped_column(Text, nullable=False)
    #: When this project first fell under it; kept across rebuilds.
    first_seen: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        CheckConstraint(sql_in("fit", EXPOSURE_FITS), name="ck_exposure_fit"),
        Index("ix_exposure_project", "project_id"),
    )


class ConditionRead(Base):
    """A page the condition reader has read, under which prompt."""

    __tablename__ = "condition_read"

    url: Mapped[str] = mapped_column(Text, primary_key=True)
    stamp: Mapped[str] = mapped_column(Text, nullable=False)
    read_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    found: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"), default=0)
    refused: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    error: Mapped[str | None] = mapped_column(Text)
