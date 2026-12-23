"""When a decision stops holding: a later report that the figure changed.

Two kinds of decision used to hold forever. A ruling (`superseded`, `misread`) took a
citation's claim out of the merge with no end, and a verified answer in the answer key
was cited as a source with no date, so the rule that retires a source a year older
than its rivals (`upsert.STALE_AFTER`) never reached it and it outranked every later
news article for good.

**What ends one, measured on 2026-11-13.** Not a timer and not a repeat: of the 627
rulings whose figure was printed again after the ruling, the forty read by hand were
echoes — Hyperion's 2024 "$10 billion" in a November 2026 article, "announced plans in
spring 2024 to build a $3.3 billion data center", a neighbouring building, a stale
directory. Lapsing on either would have put them back. What does mean the world moved
is a sentence saying the figure *changed* — "increasing its investment from $12
billion to $18 billion", "raised the investment to more than $50 billion", "delayed to
2028" (`crawl.reports_change`), or for a stage, a later stage. So:

* **An answer reopens** when a live, first-hand, whole-campus claim dated after the
  answer was recorded reports a change to a different value (for `phase`, a later
  stage on the build path, or a stop that two publishers report). The answer is then not
  scored or applied
  (`AnswerKey.reopened_on`), and its own citation is set aside as `superseded` — true
  when it was verified, restated since — so the ordinary merge decides between what
  is left. `answers load --replace` records it again. An answer that nobody had
  published a figure reopens on the first such claim that states one of this campus by
  name, if the row did not know that figure already (`_first_published`): 49 of the 220
  answers say so, and until 2026-12-24 none of them could ever stop holding.
* **A reopening closes again** when the claim behind it falls (`close_reopenings`): it
  was a misreading, its page no longer says it, or its site turned out to be a directory.
  Not when it was restated since, unless what stands now is the answer: $12 billion does
  not come back because $18 billion became $25 billion. True of 3 of the 9 answers
  standing reopened on 2026-12-23.
* **A `superseded` ruling lifts** when such a claim, dated after the ruling, reports a
  change *to the ruled figure*: the campus went back to it, so "restated since" is no
  longer true of it. The field is decided again by the merge and the nightly checks.
* **A `misread` never lifts.** It is a fact about a sentence, which cannot change; it
  ends only when a re-read of that sentence claims something else
  (`upsert._carried_reasons`).

**And the other way: a repeat inherits a misreading.** A ruling binds the sentence it
was made on, so a new article printing the same figure used to put it straight back:
on 2026-11-28 Amazon's Louisa County campus took "$11 billion" from one more article
after twelve citations of it had been ruled out — the figure is for two campuses. On
that day's database, where a later citation repeated a capacity or investment figure
already ruled `misread` on its row and the repeat was the stored value, the answer key
called it wrong nine times in nine. So such a claim is ruled `misread` too
(`carry_misreads`), unless its sentence reports a change to the figure or a verified
answer says the figure is right. Not a `superseded` figure: there the repeat was right
seven times in nine — a campus goes back to an earlier plan, and the merge already
weighs the dates. Not a date either: dates are compared by their year here, too loose
to say two sentences name the same thing.

A repeat is a claim *read* after the ruling, not a page first fetched after it. A page
already on the row, read again by a newer prompt, writes a new claim and keeps its old
fetch date, so until 2026-12-23 a re-read put a misread figure straight back and this
rule looked past it. On that night's database the answer key can judge 30 such claims, and
calls all of them wrong.

**A repeat is the same figure, and the ruling must reach it.** Any figure within 5% used
to count, and a misreading of $9.7 billion of economic output would have struck a $10
billion investment: a figure stated outright must be the same number (`_repeats`), and
only one its sentence rounds ("roughly 700 megawatts" for 672) may be 5% off. And an
agent's ruling on a directory's line, or on one no sentence backs, says that line is not
to be believed, not that the figure is false: it reaches other listings, never a report
with a sentence of its own (`_reaches`). Until 2026-12-24 it did, and struck first-hand
figures on four campuses one article after another; those are let back in
(`unreached_repeats`).

A ruling made before rulings were dated counts as made on `conflicts.DATED_FROM`, the
latest it can have been made — except for a repeat, where nothing says the page came
first, and the figure is taken to be the misread one. First-announced dates never reopen:
they are history.

**Last, the answers that still stand are put back** (`answer_apply.hold`): what was
already published when an answer was recorded does not argue with it again.

Free (no model, no network). `tracker logic expire` previews; the night runs it with
`--apply` in its free step, before re-deriving.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tracker.conflicts import _object
from tracker.models import AnswerKey, IngestUrl, Project, Source

if TYPE_CHECKING:
    from tracker.answer_apply import Outcome
    from tracker.conflicts import Ruling

#: Fields whose change a sentence can report (`crawl.reports_change`).
FIGURES: tuple[str, ...] = ("investment_usd", "mw_planned", "expected_online")
#: Fields an answer can be reopened on: the figures, and the stage by a later stage.
ANSWER_FIELDS: tuple[str, ...] = (*FIGURES, "phase")

#: Fields a misreading is carried over on (`carry_misreads`): the figures, not the date.
ECHO_FIELDS: tuple[str, ...] = ("investment_usd", "mw_planned")

#: `ingest_url.status` of a page whose last visit read it, so `last_tried_at` is the day
#: its claims were last written. A page that failed to load kept the claims it had.
READ_STATUSES: tuple[str, ...] = ("ok", "no_project")

#: Who a reopening is recorded as: a rule of the code, from a sentence it read.
BY = "change report"
#: Who a carried misreading is recorded as.
BY_ECHO = "repeat of a misreading"


@dataclass(frozen=True)
class Report:
    """One sentence, dated, saying a field of this campus now has `value`."""

    source_id: int
    url: str
    field: str
    value: Any
    day: dt.date
    precision: str | None
    quote: str


@dataclass
class Reopened:
    """A decision a later report has reopened — or, for an echo, carried onto it."""

    #: "answer", "ruling", or "echo" (a repeat of a misread figure, `report` the repeat).
    kind: str
    project_id: int
    name: str
    field: str
    #: The answer, or the ruled claim's value.
    was: Any
    #: The day the answer was recorded, or the ruling made.
    since: dt.date
    report: Report
    #: The ruled citation (a ruling), or the answer's id (an answer).
    source_id: int | None = None
    answer_id: int | None = None
    #: Citations set aside with the answer (its own sentence).
    set_aside: list[int] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "project_id": self.project_id,
            "name": self.name,
            "field": self.field,
            "was": self.was,
            "since": self.since.isoformat(),
            "source_id": self.source_id,
            "answer_id": self.answer_id,
            "set_aside": self.set_aside,
            "report": {
                "source_id": self.report.source_id,
                "url": self.report.url,
                "value": self.report.value,
                "day": self.report.day.isoformat(),
                "quote": self.report.quote,
            },
        }


@dataclass
class ExpiryReport:
    answers: list[Reopened] = field(default_factory=list)
    #: Reopened answers back in force, the claim that reopened them having fallen.
    closed: list[Reopened] = field(default_factory=list)
    #: Verified values put back on their rows (`answer_apply.hold`).
    held: list[Outcome] = field(default_factory=list)
    rulings: list[Reopened] = field(default_factory=list)
    #: Repeats of a misread figure, ruled out with it (`carry_misreads`).
    echoes: list[Reopened] = field(default_factory=list)
    #: Repeats struck by a ruling that does not reach them, let back in (`unreached_repeats`).
    released: list[Reopened] = field(default_factory=list)
    #: Answer-key claims given the day their answer was recorded (`date_answer_claims`).
    dated: int = 0
    #: Rows whose values moved once applied: (id, field, before, after).
    moved: list[tuple[int, str, Any, Any]] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return {
            "answers_reopened": [r.as_json() for r in self.answers],
            "answers_closed": [r.as_json() for r in self.closed],
            "answers_held": [
                {
                    "project_id": o.fix.project_id,
                    "field": o.fix.field,
                    "answer": o.fix.answer,
                    "ruled_out": len(o.fix.refuted),
                    "lifted": len(o.fix.lifted),
                    "cited": o.fix.cite,
                    "outcome": o.verdict,
                }
                for o in self.held
            ],
            "rulings_lifted": [r.as_json() for r in self.rulings],
            "misreads_carried": [r.as_json() for r in self.echoes],
            "misreads_released": [r.as_json() for r in self.released],
            "answer_claims_dated": self.dated,
            "moved": [
                {"project_id": p, "field": f, "before": b, "after": a} for p, f, b, a in self.moved
            ],
        }


def _claims(source: Source) -> dict:
    return _object(source.claims)


def change_reports(project: Project) -> dict[str, list[Report]]:
    """Per field, the live claims on this row that could reopen a decision, oldest first.

    Live means what could decide the field: quoted, not ruled out or refused, about the
    whole campus, first-hand (not a directory). Dated, by the sentence's own date or
    the article's — an undated claim says only when the crawler called. For the
    figures, the sentence must report a change (`crawl.reports_change`); for `phase`
    every live stage is offered and `reopen_answers` asks for a later one.
    """
    from tracker.ingest.crawl import reports_change
    from tracker.upsert import _published_day, claims_by_field

    sources = list(project.sources)
    by_url = {s.url: s for s in sources}
    out: dict[str, list[Report]] = {}
    for name, claims in claims_by_field(sources).items():
        if name not in ANSWER_FIELDS:
            continue
        for claim in claims:
            if claim.decided_against or not claim.confirmed or claim.part or claim.tertiary:
                continue
            day = _published_day(claim)
            source = by_url.get(claim.url)
            if day is None or source is None or not claim.quote:
                continue
            if name != "phase" and not reports_change(claim.quote, claim.value, name, day.year):
                continue
            out.setdefault(name, []).append(
                Report(source.id, claim.url, name, claim.value, day, claim.precision, claim.quote)
            )
    for reports in out.values():
        reports.sort(key=lambda r: (r.day, r.source_id))
    return out


def _later_stage(new: Any, old: Any) -> bool:
    """Whether `new` is further along the build path than every stage `old` names.

    Only along the path (announced → permitting → construction → operational). A stop —
    paused, cancelled, denied — is :func:`_stopped`'s.
    """
    from tracker.vocab import PHASE_PROGRESSION

    rank = {name: i for i, name in enumerate(PHASE_PROGRESSION)}
    olds = [o.strip() for o in str(old).split("|")]
    if new not in rank or not all(o in rank for o in olds):
        return False
    return all(rank[new] > rank[o] for o in olds)


def _stopped(answer: AnswerKey, stages: list[Report]) -> Report | None:
    """The first report since the answer that the campus has stopped, if two publishers say so.

    One is read wrong often enough: a rezoning "denied" for another site, one phase
    "cancelled". But with none ever counting, a real stop could be settled by nobody but a
    person: Monarch (#1301), verified under construction on 10-31, was paused on 12-09 and ten
    publishers say so, while the nightly step put "construction" back and refused the
    judges who struck it. Of the 59 verified stages it is the one this reopens.
    """
    from tracker.confidence import registrable_domain
    from tracker.vocab import PHASE_TERMINAL

    since = [
        r
        for r in stages
        if r.day > answer.recorded_at.date()
        and r.value in PHASE_TERMINAL
        and r.value not in str(answer.value).split("|")
    ]
    return since[0] if len({registrable_domain(r.url) for r in since}) > 1 else None


def _answer_citations(project: Project, answer: AnswerKey) -> list[Source]:
    """The citations that carry this answer: its page, claiming what it says."""
    from tracker import answer_key
    from tracker.normalize import canonical_url

    if not answer.source_url:
        return []
    url = canonical_url(answer.source_url)
    out = []
    for source in project.sources:
        if source.url != url:
            continue
        claim = _claims(source).get(answer.field)
        if claim is None:
            continue
        try:
            verdict = answer_key.judge(answer, claim, None)
        except (TypeError, ValueError):
            continue
        if verdict in ("right", "imprecise"):
            out.append(source)
    return out


def _first_published(project: Project, answer: AnswerKey) -> Report | None:
    """The first report of a figure the answer says nobody had published, or None.

    A live, first-hand, whole-campus claim published after the answer was recorded, of a
    figure no page known by then had given: an old programme total printed again is what
    the answer was weighed against, and is no news. Nor is a figure ruled a misreading on
    this row since. And its sentence names the campus, its town or its county: "TVA
    connects the 1.2GW Colossus 2 data center" is about Memphis, and had reopened the
    answer for Southaven.
    """
    from tracker.ingest.enrich import names_it
    from tracker.upsert import _published_day, claims_by_field

    recorded = answer.recorded_at.date()
    known = []
    for source in project.sources:
        value = _claims(source).get(answer.field)
        when = source.published_at or source.fetched_at
        if value is not None and when is not None and when.date() <= recorded:
            known.append(value)
    by_url = {s.url: s for s in project.sources}
    struck = _ruled_misread(list(project.sources), carried=False).get(answer.field, [])
    named = names_it(project)
    found = []
    for claim in claims_by_field(list(project.sources)).get(answer.field, []):
        if claim.decided_against or not claim.confirmed or claim.part or claim.tertiary:
            continue
        day, source = _published_day(claim), by_url.get(claim.url)
        if day is None or day <= recorded or source is None or not named(claim.quote or ""):
            continue
        if any(_same_value(answer.field, claim.value, v, claim.precision) for v in known):
            continue
        if any(_repeats(answer.field, claim.value, claim.quote, v) for v, _ruling, _at in struck):
            continue
        found.append(
            Report(source.id, claim.url, answer.field, claim.value, day, claim.precision,
                   claim.quote)
        )  # fmt: skip
    return min(found, key=lambda r: (r.day, r.source_id), default=None)


def _fallen(project: Project, answer: AnswerKey, source: Source | None) -> bool:
    """Whether the claim that reopened an answer has stopped arguing with it.

    Gone from the row, a directory's, a misreading, or read again as what the answer says.
    One restated since did argue: then the answer is back only where what stands on the
    field now is what it says.
    """
    from tracker import answer_key, confidence
    from tracker.conflicts import MISREAD, ruling_of
    from tracker.upsert import claims_by_field, contenders

    if source is None or source.project_id != project.id or confidence.is_tertiary(source):
        return True
    value = _claims(source).get(answer.field)
    ruling = ruling_of(source, answer.field)
    if value is None or (ruling is not None and ruling.reason == MISREAD):
        return True
    precision = None
    if ruling is not None:
        live = contenders(claims_by_field(list(project.sources)).get(answer.field, []))
        if not live:
            return False
        value, precision = live[0].value, live[0].precision
    try:
        return answer.value is not None and answer_key.judge(answer, value, precision) == "right"
    except (TypeError, ValueError):
        return False


def close_reopenings(session: Session, project_ids: list[int] | None = None) -> list[Reopened]:
    """Every reopened answer whose reopening report no longer stands on its row (`_fallen`).

    The answer is then as true as the day it was recorded. Any other report of a change
    reopens it in the same run (`reopen_answers` comes next).
    """
    from tracker import answer_key
    from tracker.conflicts import ruling_of

    out = []
    for answer in answer_key.answers(session, reopened=True):
        if answer.reopened_on is None:
            continue
        if project_ids and answer.project_id not in project_ids:
            continue
        project = session.get(Project, answer.project_id)
        # A deleted citation leaves `reopened_by` empty. Folded into another, its claim
        # reopens the answer from there, in this same run.
        source = session.get(Source, answer.reopened_by) if answer.reopened_by else None
        if project is None or not _fallen(project, answer, source):
            continue
        out.append(
            Reopened(
                "answer",
                project.id,
                project.name,
                answer.field,
                answer.value,
                answer.reopened_on,
                Report(
                    answer.reopened_by or 0,
                    source.url if source is not None else "",
                    answer.field,
                    _claims(source).get(answer.field) if source is not None else None,
                    answer.reopened_on,
                    None,
                    "",
                ),
                answer_id=answer.id,
                set_aside=[
                    s.id
                    for s in _answer_citations(project, answer)
                    if (ruling := ruling_of(s, answer.field)) is not None and ruling.by == BY
                ],
            )
        )
    return out


def reopen_answers(session: Session, project_ids: list[int] | None = None) -> list[Reopened]:
    """Every verified answer a report published after it says has changed."""
    from tracker import answer_key
    from tracker.conflicts import ruling_of

    out = []
    reports_of: dict[int, dict[str, list[Report]]] = {}
    for answer in answer_key.answers(session):
        if answer.field not in ANSWER_FIELDS:
            continue
        if project_ids and answer.project_id not in project_ids:
            continue
        project = session.get(Project, answer.project_id)
        if project is None:
            continue
        if answer.value is None:
            # "Nobody has published one" ends when somebody does. A range has no value to
            # compare a change with, and stays until it is recorded again.
            first = None
            if answer.low is None and answer.high is None:
                first = _first_published(project, answer)
            if first is not None:
                recorded = answer.recorded_at.date()
                out.append(
                    Reopened("answer", project.id, project.name, answer.field, None, recorded,
                             first, answer_id=answer.id)
                )  # fmt: skip
            continue
        if project.id not in reports_of:
            reports_of[project.id] = change_reports(project)
        recorded = answer.recorded_at.date()
        reports = reports_of[project.id].get(answer.field, [])
        stop = _stopped(answer, reports) if answer.field == "phase" else None
        for report in reports:
            if report.day <= recorded:
                continue
            if answer.field == "phase":
                if report != stop and not _later_stage(report.value, answer.value):
                    continue
            else:
                try:
                    verdict = answer_key.judge(answer, report.value, report.precision)
                except (TypeError, ValueError):
                    continue
                if verdict != "wrong":
                    continue
            out.append(
                Reopened(
                    "answer",
                    project.id,
                    project.name,
                    answer.field,
                    answer.value,
                    recorded,
                    report,
                    answer_id=answer.id,
                    set_aside=[
                        s.id
                        for s in _answer_citations(project, answer)
                        if ruling_of(s, answer.field) is None
                    ],
                )
            )
            break
    return out


def _same_value(field_name: str, a: Any, b: Any, precision: str | None) -> bool:
    if field_name == "expected_online":
        width = 4 if precision in ("year", "half") else 7
        return str(a)[:width] == str(b)[:width]
    from tracker.upsert import _same_figure

    return _same_figure(a, b)


def reopen_rulings(session: Session, project_ids: list[int] | None = None) -> list[Reopened]:
    """Every `superseded` ruling a later report has gone back to."""
    from tracker.conflicts import SUPERSEDED, ruling_of

    query = select(Source.project_id).where(Source.unconfirmed_reasons.like("%superseded%"))
    if project_ids:
        query = query.where(Source.project_id.in_(project_ids))
    out = []
    for project_id in sorted(set(session.scalars(query))):
        project = session.get(Project, project_id)
        if project is None:
            continue
        reports = None
        for source in project.sources:
            for name in FIGURES:
                ruling = ruling_of(source, name)
                if ruling is None or ruling.reason != SUPERSEDED:
                    continue
                value = _claims(source).get(name)
                if value is None:
                    continue
                if reports is None:
                    reports = change_reports(project)
                for report in reports.get(name, []):
                    if report.source_id == source.id or report.day <= ruling.made:
                        continue
                    if not _same_value(name, report.value, value, report.precision):
                        continue
                    out.append(
                        Reopened(
                            "ruling",
                            project.id,
                            project.name,
                            name,
                            value,
                            ruling.made,
                            report,
                            source_id=source.id,
                        )
                    )
                    break
    return out


def last_reads(session: Session, sources: list[Source]) -> dict[int, dt.datetime]:
    """When each citation's page was last read (naive UTC), by source id.

    `Source.fetched_at` stays at the first read: a re-read of a page on file rewrites the
    claims and moves only `ingest_url.last_tried_at`, so the later of the two is when the
    claims standing now were written.
    """
    # The status is tested here and not in the query: asked for both, SQLite goes by the
    # status index, a third of the queue, 64 ms a campus against 1.
    query = select(IngestUrl.url, IngestUrl.last_tried_at, IngestUrl.status).where(
        IngestUrl.url.in_([s.url for s in sources])
    )
    tried = {url: when for url, when, status in session.execute(query) if status in READ_STATUSES}
    out = {}
    for source in sources:
        times = [t for t in (source.fetched_at, tried.get(source.url)) if t is not None]
        if times:
            out[source.id] = max(times)
    return out


def _reaches(ruling: Ruling, ruled: Source, name: str, *, listing: bool) -> bool:
    """Whether a misreading ruled on one citation can be carried to a repeat of its figure.

    `listing` says the repeat is itself a directory's. An agent that struck a directory's
    line, or one no sentence backs, judged the line: the same figure in a report with its
    own sentence is evidence the agent never saw.
    """
    from tracker import confidence

    if ruling.by != "agent" or listing:
        return True
    quoted = name in {f.strip() for f in (ruled.fields or "").split(",")}
    return quoted and not confidence.is_tertiary(ruled)


def _ruled_misread(sources: list[Source], *, carried: bool) -> dict[str, list]:
    """Per figure, `(value, ruling, citation)` for each claim ruled `misread` on a row.

    `carried` includes the repeats this rule ruled out itself.
    """
    from tracker.conflicts import MISREAD, ruling_of

    out: dict[str, list[tuple[Any, Ruling, Source]]] = {}
    for source in sources:
        for name in ECHO_FIELDS:
            ruling = ruling_of(source, name)
            value = _claims(source).get(name)
            if ruling is None or ruling.reason != MISREAD or value is None:
                continue
            if carried or ruling.by != BY_ECHO:
                out.setdefault(name, []).append((value, ruling, source))
    return out


def _repeats(name: str, value: Any, quote: str | None, ruled: Any) -> bool:
    """Whether a claim says again the figure ruled a misreading.

    The same number, or one within 5% of it that its own sentence says is rounded.
    """
    from tracker.ingest.crawl import stated_roughly
    from tracker.upsert import _same_claim

    if _same_claim(value, ruled):
        return True
    return _same_value(name, value, ruled, None) and stated_roughly(quote, value, name)


def unreached_repeats(session: Session, project_ids: list[int] | None = None) -> list[Reopened]:
    """Repeats ruled out with a ruling that does not reach them (`_reaches`).

    Only where that ruling still stands on the row and no other does. Where it is gone —
    its page was read again and says something else — nothing here says the repeat was
    wrongly struck, and it stays out.
    """
    from tracker import confidence

    query = select(Source.project_id).where(Source.rulings.like(f"%{BY_ECHO}%"))
    if project_ids:
        query = query.where(Source.project_id.in_(project_ids))
    out = []
    for project_id in sorted(set(session.scalars(query))):
        project = session.get(Project, project_id)
        if project is None:
            continue
        sources = list(project.sources)
        origins = _ruled_misread(sources, carried=False)
        for name, struck in _ruled_misread(sources, carried=True).items():
            for value, ruling, source in struck:
                if ruling.by != BY_ECHO:
                    continue
                near = [
                    (o_ruling, other)
                    for o_value, o_ruling, other in origins.get(name, [])
                    if other.id != source.id and _same_value(name, value, o_value, None)
                ]
                listing = confidence.is_tertiary(source)
                if not near or any(_reaches(r, o, name, listing=listing) for r, o in near):
                    continue
                quotes = _object(source.quotes)
                out.append(
                    Reopened(
                        "echo",
                        project.id,
                        project.name,
                        name,
                        value,
                        ruling.made,
                        Report(source.id, source.url, name, value, ruling.made, None,
                               str(quotes.get(name) or "")),
                        source_id=near[0][1].id,
                    )
                )  # fmt: skip
    return out


def carry_misreads(session: Session, project_ids: list[int] | None = None) -> list[Reopened]:
    """Every live claim repeating a figure already ruled `misread` on its row.

    The repeat must have been read after the ruling (one already there was in front of
    whoever ruled, and left standing), state the figure without reporting a change to it
    (`crawl.reports_change`), be within the ruling's reach (`_reaches`), and not be a figure
    a verified answer calls right. A ruling with no date cannot say which came first and
    counts as the earlier. One item per repeat, naming the earliest such ruling.
    """
    from tracker import answer_key
    from tracker.conflicts import MISREAD
    from tracker.ingest.crawl import reports_change
    from tracker.upsert import _published_day, claims_by_field

    query = select(Source.project_id).where(Source.unconfirmed_reasons.like(f"%{MISREAD}%"))
    if project_ids:
        query = query.where(Source.project_id.in_(project_ids))
    out = []
    for project_id in sorted(set(session.scalars(query))):
        project = session.get(Project, project_id)
        if project is None:
            continue
        sources = list(project.sources)
        ruled = _ruled_misread(sources, carried=False)
        if not ruled:
            continue
        by_url = {s.url: s for s in sources}
        read_on = last_reads(session, sources)
        for name, claims in claims_by_field(sources).items():
            if name not in ruled:
                continue
            for claim in claims:
                if claim.decided_against or not claim.confirmed or not claim.quote:
                    continue
                source = by_url.get(claim.url)
                if source is None or source.id not in read_on:
                    continue
                read = read_on[source.id].date()
                earlier = sorted(
                    (
                        (ruling.made, other)
                        for value, ruling, other in ruled[name]
                        if other.url != source.url
                        and (ruling.on is None or ruling.on < read)
                        and _repeats(name, claim.value, claim.quote, value)
                        and _reaches(ruling, other, name, listing=claim.tertiary)
                    ),
                    key=lambda m: (m[0], m[1].id),
                )
                if not earlier:
                    continue
                day = _published_day(claim) or read
                if reports_change(claim.quote, claim.value, name, day.year):
                    continue
                if answer_key.calls_right(session, project.id, name, claim.value):
                    continue
                made, other = earlier[0]
                out.append(
                    Reopened(
                        "echo",
                        project.id,
                        project.name,
                        name,
                        claim.value,
                        made,
                        Report(source.id, claim.url, name, claim.value, day, claim.precision,
                               claim.quote),
                        source_id=other.id,
                    )
                )  # fmt: skip
    return out


def date_answer_claims(
    session: Session, *, apply: bool, project_ids: list[int] | None = None
) -> int:
    """Give every claim an answer wrote the day the answer was recorded (`as_of`).

    An answer is true as of the day it was verified. Its citation used to carry no
    date when the answer's page was new to the row, and an undated claim is never
    stale (`upsert.stale_claims`), so it outranked lighter sources forever. Dated,
    it ages like any other claim. Idempotent; returns the claims it dated.
    """
    from tracker import answer_key

    dated = 0
    for answer in answer_key.answers(session, reopened=True):
        if answer.value is None or (project_ids and answer.project_id not in project_ids):
            continue
        project = session.get(Project, answer.project_id)
        if project is None:
            continue
        day = answer.recorded_at.date().isoformat()
        for source in _answer_citations(project, answer):
            meta = _object(source.claim_meta)
            entry = meta.get(answer.field)
            entry = dict(entry) if isinstance(entry, dict) else {}
            if entry.get("as_of"):
                continue
            dated += 1
            if apply:
                entry["as_of"] = day
                meta[answer.field] = entry
                source.claim_meta = json.dumps(meta, sort_keys=True, ensure_ascii=False)
    return dated


def expire(session: Session, *, apply: bool, project_ids: list[int] | None = None) -> ExpiryReport:
    """Find, and with `apply` write, every decision a later report has reopened.

    Answers first, so a ruling the answer's own citation now carries is not lifted in
    the same pass; the answers that still stand are put back on their rows last, once
    nothing published since argues with them (`answer_apply.hold`). Each reopening goes
    into the row's notes as the rule's decision, naming the report. The caller commits.
    """
    from tracker import answer_apply
    from tracker import logic as logic_mod
    from tracker.audit import fmt_value
    from tracker.conflicts import MISREAD, lift_ruling, supersede
    from tracker.models import utcnow
    from tracker.upsert import recompute_from_sources

    report = ExpiryReport()
    report.dated = date_answer_claims(session, apply=apply, project_ids=project_ids)
    report.closed = close_reopenings(session, project_ids)
    if apply:
        for item in report.closed:
            answer = session.get(AnswerKey, item.answer_id)
            answer.reopened_on = answer.reopened_by = None
            for source_id in item.set_aside:
                source = session.get(Source, source_id)
                if source is not None:
                    lift_ruling(source, item.field)
            logic_mod.record_decision(
                session.get(Project, item.project_id),
                "answer_closed",
                f"{item.field} answer {fmt_value(item.was)} back in force: the report that "
                f"reopened it on {item.since} (s{item.report.source_id}) no longer stands",
                by="rule",
                detail=item.report.url,
            )
        session.flush()
    report.answers = reopen_answers(session, project_ids)
    if apply:
        today = utcnow().date()
        for item in report.answers:
            answer = session.get(AnswerKey, item.answer_id)
            answer.reopened_on = today
            answer.reopened_by = item.report.source_id
            for source_id in item.set_aside:
                source = session.get(Source, source_id)
                if source is not None:
                    supersede(source, item.field, by=BY)
            logic_mod.record_decision(
                session.get(Project, item.project_id),
                "answer_reopened",
                f"{item.field} answer {item.was} (recorded {item.since}) reopened: "
                f"s{item.report.source_id} ({item.report.day}) reports "
                f"{fmt_value(item.report.value)}; {len(item.set_aside)} citation(s) set aside",
                by="rule",
                detail=item.report.url,
            )
        session.flush()
    report.rulings = reopen_rulings(session, project_ids)
    if apply:
        for item in report.rulings:
            source = session.get(Source, item.source_id)
            if source is None or not lift_ruling(source, item.field):
                continue
            logic_mod.record_decision(
                session.get(Project, item.project_id),
                "ruling_reopened",
                f"{item.field} {fmt_value(item.was)} on s{item.source_id} "
                f"(superseded {item.since}) back in: s{item.report.source_id} "
                f"({item.report.day}) reports a change to it",
                by="rule",
                detail=item.report.url,
            )
        session.flush()
    # What a ruling should not have reached goes back before tonight's repeats are judged.
    report.released = unreached_repeats(session, project_ids)
    if apply:
        for item in report.released:
            source = session.get(Source, item.report.source_id)
            if source is None or not lift_ruling(source, item.field):
                continue
            logic_mod.record_decision(
                session.get(Project, item.project_id),
                "misread_released",
                f"{item.field} {fmt_value(item.was)} on s{item.report.source_id} back in: the "
                f"ruling on s{item.source_id} it was carried from does not reach it",
                by="rule",
                detail=item.report.url,
            )
        session.flush()
    # After the lifts: a misread never lifts, and a repeat is judged against what stands.
    report.echoes = carry_misreads(session, project_ids)
    if apply:
        for item in report.echoes:
            source = session.get(Source, item.report.source_id)
            if source is None or not supersede(source, item.field, by=BY_ECHO, reason=MISREAD):
                continue
            logic_mod.record_decision(
                session.get(Project, item.project_id),
                "misread_carried",
                f"{item.field} {fmt_value(item.was)} on s{item.report.source_id} ruled out: "
                f"it repeats the figure ruled a misreading on s{item.source_id} "
                f"({item.since}) and reports no change to it",
                by="rule",
                detail=item.report.url,
            )
        session.flush()
        touched = report.closed + report.answers + report.rulings + report.released + report.echoes
        for project_id in sorted({i.project_id for i in touched}):
            project = session.get(Project, project_id)
            before = {f: getattr(project, f) for f in ANSWER_FIELDS}
            recompute_from_sources(session, project)
            for name, was in before.items():
                if getattr(project, name) != was:
                    report.moved.append((project_id, name, was, getattr(project, name)))
        session.flush()
    report.held = answer_apply.hold(session, project_ids, apply_=apply)
    if apply:
        report.moved += [
            (o.fix.project_id, o.fix.field, o.before, o.after)
            for o in report.held
            if o.before != o.after
        ]
        session.flush()
    return report


__all__ = [
    "ANSWER_FIELDS",
    "BY",
    "BY_ECHO",
    "ECHO_FIELDS",
    "FIGURES",
    "READ_STATUSES",
    "ExpiryReport",
    "Reopened",
    "Report",
    "carry_misreads",
    "change_reports",
    "close_reopenings",
    "date_answer_claims",
    "expire",
    "last_reads",
    "reopen_answers",
    "reopen_rulings",
    "unreached_repeats",
]
