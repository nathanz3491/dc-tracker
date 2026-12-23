"""Which readings an edit to the extraction prompt puts out of date (`ingest.vintage`).

Eight lines added on 2026-12-05 put some 12,200 pages back in line to be read, at about
¥6 a night, though the edit could change the answer only for a page that says a permit was
refused. In the order a mistake would cost:

* a page the edit does concern is still read again, and so is one read by a version
  nobody declared a path from;
* a page it does not concern leaves the line for free, for the nightly re-read, for
  `enrich`'s skip and for the clean tiers alike;
* the words a declared edit goes by are the evidence gate's own, so they cannot drift.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from tracker.ingest import crawl, vintage
from tracker.ingest.fetch import cache_path
from tracker.models import IngestUrl, Project, Source

OLD, NEW = "extract-v1@2c4fc373", "extract-v1@f49e83e1"
PLAIN = "The 300 MW campus broke ground in May and is due online in 2028."
REFUSED = "County supervisors rejected the plans on Wednesday, 4-1."


def _project(session, name="Alpha"):
    project = Project(
        name=name, company="Acme", city="Plano", county="Collin County", state="TX",
        dedup_key=f"acme|{name}|TX", phase="announced",
    )  # fmt: skip
    session.add(project)
    session.flush()
    return project


def _cited(session, project, url, text, cache, *, by=OLD, read_by=OLD, status="ok"):
    if by:
        session.add(
            Source(
                project_id=project.id, url=url, source_type="general_media", claims="{}",
                extractor=f"crawl:{by}:deepseek-flash:httpx",
                fetched_at=dt.datetime(2026, 11, 1),
            )
        )  # fmt: skip
    if session.scalar(select(IngestUrl).where(IngestUrl.url == url)) is None:
        result = crawl.FetchResult(url, True, markdown=text)
        session.add(
            IngestUrl(
                url=url, run_id="t", status=status, attempts=1, failures=0, read_by=read_by,
                content_sha1=result.sha1, first_seen_at=dt.datetime(2026, 11, 1),
                last_tried_at=dt.datetime(2026, 11, 1),
            )
        )  # fmt: skip
        if text is not None:
            cache_path(url, cache).write_text(text, encoding="utf-8")
    session.flush()


def test_a_reading_stands_until_an_edit_concerns_what_the_page_says():
    assert vintage.stands(NEW, NEW, REFUSED), "read by the current prompt"
    assert vintage.stands(OLD, NEW, PLAIN)
    assert not vintage.stands(OLD, NEW, REFUSED)
    assert not vintage.stands("extract-v1@deadbeef", NEW, PLAIN), "nobody declared a path"
    assert not vintage.stands(None, NEW, PLAIN)


def test_a_chain_of_declared_edits_is_followed_and_a_gap_in_it_is_not(monkeypatch):
    monkeypatch.setitem(vintage.EDITS, NEW, vintage.Edit("v3", lambda text: "tariff" in text))
    assert vintage.stands(OLD, "v3", PLAIN)
    assert not vintage.stands(OLD, "v3", PLAIN + " A new tariff applies.")
    assert not vintage.stands(OLD, "v3", REFUSED), "the first edit still counts"
    assert vintage.edits_between(OLD, "v4") is None
    # A slip that makes the chain a ring is a version with no path, not a hang.
    monkeypatch.setitem(vintage.EDITS, "v3", vintage.Edit(OLD, lambda text: False))
    assert vintage.edits_between(OLD, "v4") is None


def test_the_declared_edit_goes_by_the_gates_own_words():
    """A word the gate accepts for "denied" and this did not know would leave a page whose
    answer the edit changes marked as read."""
    for word in crawl._PHASE_EVIDENCE["denied"]:
        assert not vintage.stands(OLD, NEW, f"The board {word.upper()} the application.")


def test_the_current_prompt_is_the_one_the_declared_edits_lead_to():
    """An edit to the prompt that forgets this module is safe (every page goes back in
    line, as before) but dear, so it has to be a decision."""
    from tracker.prompts import load_prompt

    stamp = load_prompt("extract-v1").stamp
    assert any(vintage.edits_between(old, stamp) for old in vintage.EDITS), (
        f"the extraction prompt is now {stamp} and no declared edit leads to it: either say in "
        "tracker/ingest/vintage.py which pages the edit concerns, or accept that every page "
        "is read again (about ¥6 a night until the line is empty) and drop this assertion"
    )


def test_settling_takes_only_the_pages_no_edit_concerns_out_of_the_line(session, tmp_path):
    project = _project(session)
    _cited(session, project, "https://a.test/plain", PLAIN, tmp_path)
    _cited(session, project, "https://a.test/refused", REFUSED, tmp_path)
    _cited(session, project, "https://a.test/older", PLAIN, tmp_path, by="extract-v1@deadbeef")
    _cited(session, project, "https://a.test/uncached", None or PLAIN, tmp_path)
    cache_path("https://a.test/uncached", tmp_path).unlink()
    assert len(crawl.stale_by_prompt(session, stamp=NEW)) == 4

    done = vintage.settle(session, stamp=NEW, cache_dir=tmp_path)
    assert (done.settled, done.concerned) == (1, 1)
    assert sorted(crawl.stale_by_prompt(session, stamp=NEW)) == [
        "https://a.test/older",
        "https://a.test/refused",
        "https://a.test/uncached",
    ]
    assert vintage.settle(session, stamp=NEW, cache_dir=tmp_path).settled == 0
    assert vintage.settle(session, stamp=NEW, cache_dir=None) == vintage.Settled()


def test_a_page_two_versions_read_is_settled_only_when_both_readings_stand(session, tmp_path):
    one, two = _project(session), _project(session, "Beta")
    _cited(session, one, "https://a.test/both", PLAIN, tmp_path)
    _cited(session, two, "https://a.test/both", PLAIN, tmp_path, by="extract-v1@deadbeef")
    assert vintage.settle(session, stamp=NEW, cache_dir=tmp_path).settled == 0


def test_a_settled_page_no_longer_holds_its_row_short_of_settled(session, tmp_path):
    from tracker import clean

    project = _project(session)
    _cited(session, project, "https://a.test/plain", PLAIN, tmp_path)
    shared = clean._shared(session)
    assert shared.stamp == NEW and "https://a.test/plain" not in shared.read_now
    vintage.settle(session, stamp=NEW, cache_dir=tmp_path)
    assert "https://a.test/plain" in clean._shared(session).read_now


def _skipped(session, pages, **kwargs):
    return sorted(crawl.unchanged_reads(session, pages, stamp=NEW, **kwargs))


def test_enrich_skips_a_cited_page_whose_reading_stands(session, tmp_path):
    one, two = _project(session), _project(session, "Beta")
    _cited(session, one, "https://a.test/plain", PLAIN, tmp_path)
    # Read since for one campus; the other's citation keeps the version that made it.
    _cited(session, two, "https://a.test/plain", PLAIN, tmp_path, by=NEW)
    _cited(session, one, "https://a.test/refused", REFUSED, tmp_path)
    pages = {"https://a.test/plain": PLAIN, "https://a.test/refused": REFUSED}
    assert _skipped(session, pages) == ["https://a.test/plain"]


def test_a_page_that_held_no_campus_is_asked_again_only_for_one_it_names(session, tmp_path):
    from tracker.ingest.enrich import names_it

    url = "https://a.test/none"
    _cited(session, _project(session), url, PLAIN, tmp_path, by=None, status="no_project")
    pages = {url: PLAIN}
    assert _skipped(session, pages) == [url], "a crawl reads for every campus: nothing to add"
    plano = names_it(_project(session, "Gamma"))
    assert _skipped(session, pages, about=plano) == [url], "it never mentions Plano"
    here = {url: "Plano's council met. " + PLAIN}
    assert _skipped(session, here, about=plano) == []


def test_a_page_only_another_campus_cites_is_asked_about_this_one(session, tmp_path):
    """A read for one campus is told to ignore every other, so it never said."""
    from tracker.ingest.enrich import names_it

    url = "https://a.test/two-campuses"
    text = "Plano's council met. " + PLAIN
    reader, other = _project(session), _project(session, "Gamma")
    _cited(session, reader, url, text, tmp_path, by=NEW)
    pages, about = {url: text}, names_it(other)
    assert _skipped(session, pages, about=about, row=other.id) == []
    assert _skipped(session, pages, about=about, row=reader.id) == [url], "its own reading"
    assert _skipped(session, pages) == [url], "a crawl reads for every campus at once"
    assert _skipped(session, {url: PLAIN}, about=about, row=other.id) == [url], "not named"

    _cited(session, other, url, text, tmp_path, by=NEW)
    assert _skipped(session, pages, about=about, row=other.id) == [url], "asked and cited"


def test_a_page_with_nothing_on_the_campus_asked_about_is_still_the_others(session, tmp_path):
    """Marked as holding no campus, it was read again for the row that cites it; and named as
    read by this prompt, it left the line of pages an older one read."""
    url = "https://a.test/two-campuses"
    reader = _project(session)
    _cited(session, reader, url, PLAIN, tmp_path, by=OLD)
    found = crawl.ExtractionOutcome(url=url, status="no_project", prompt=NEW)
    row = session.scalar(select(IngestUrl).where(IngestUrl.url == url))

    crawl.record_url(session, "r", found, focused=True)
    assert (row.status, row.read_by, row.content_sha1 is None) == ("ok", OLD, False)
    assert crawl.stale_by_prompt(session, stamp=NEW) == [url]

    crawl.record_url(session, "r", found)
    assert (row.status, row.read_by) == ("no_project", NEW), "asked about every campus on it"
    assert crawl.stale_by_prompt(session, stamp=NEW) == []


def test_a_skipped_page_keeps_the_status_its_read_left(session, tmp_path):
    """Recording it as `ok` would say a campus was found on a page that held none."""
    url = "https://a.test/none"
    _cited(session, _project(session), url, PLAIN, tmp_path, by=None, status="no_project")

    class Never:
        def complete(self, **_kwargs):
            raise AssertionError("paid to read a page that held nothing")

    report = crawl.run(
        session, [url], extractor=Never(), cache_dir=tmp_path, force=True, skip_unchanged=True
    )
    assert report.skipped_unchanged == 1
    row = session.scalar(select(IngestUrl).where(IngestUrl.url == url))
    assert row.status == "no_project" and row.read_by == NEW


def test_a_row_with_no_place_or_name_to_go_by_never_leaves_a_page_unread():
    from types import SimpleNamespace

    from tracker.ingest.enrich import names_it

    assert names_it(SimpleNamespace(city=None, county=None, name="DC1"))("anything")
    county = names_it(SimpleNamespace(city=None, county="Collin County", name="DC1"))
    assert county("Collin officials met") and not county("Dallas officials met")
