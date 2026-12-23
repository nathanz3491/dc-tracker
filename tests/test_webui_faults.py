"""A campus the console cannot build whole, and a page it cannot build at all.

From 2026-12-18 to 12-23 the Projects page failed for every reader: one campus's note
could not be worded, the table was built whole or not at all, and the console's own
background rebuild wrote the error, at every rebuild, to a log nobody reads. So: a part
that fails costs its campus that part and nothing more (`webui/faults.py`), and whatever
could not be built is said once by email, on the Admin and status pages, and in every
morning's report until it is mended.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
import threading
import types
from contextlib import closing

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

from tests.test_mailwatch import Down, Recorder
from tests.test_overnight import go, make
from tests.test_webui import _account, as_reader, request, sign_in
from tests.test_webui_rules import _serve
from tracker import accounts, invariants, mailwatch, notify
from tracker.db import open_db, session_scope
from tracker.ingest.records import IngestRecord, SourceRecord
from tracker.models import NotifyDelivery, Project
from tracker.upsert import upsert_record
from tracker.webui import dataset, faults, statussite
from tracker.webui import server as server_module

NOW = dt.datetime(2026, 12, 23, 10, 0, tzinfo=dt.UTC)
MINUTE = dt.timedelta(minutes=1)


def _campus(session, company: str, name: str, state: str) -> int:
    url = f"https://news.example/{name.lower()}"
    source = SourceRecord(
        url=url,
        source_type="trade_press",
        fetched_at=dt.datetime(2026, 1, 10),
        claims={"name": name, "company": company, "mw_planned": 100.0},
        quotes={"mw_planned": "a 100 MW campus"},
    )
    project = {"company": company, "name": name, "city": name, "state": state}
    return upsert_record(session, IngestRecord(project=project, sources=[source])).project_id


@pytest.fixture
def db(tmp_path, migrated_copy):
    return migrated_copy(tmp_path / "tracker.db")


@pytest.fixture
def two(db):
    """A console over two campuses: one that stays whole, and one each test breaks."""
    with session_scope(open_db(db, readonly=False)) as session:
        good = _campus(session, "Microsoft", "Fairwater", "WI")
        bad = _campus(session, "Acme", "Badwater", "TX")
    httpd, console = _serve(db)
    try:
        yield types.SimpleNamespace(
            address=httpd.server_address, console=console, bad=bad, good=good
        )
    finally:
        httpd.shutdown()
        httpd.server_close()
        console.close()


def _breaks(monkeypatch, name: str, bad: int, on=dataset):
    """Make `on.name` raise for the campus `bad` and work for every other."""
    real = getattr(on, name)

    def campus(given) -> int | None:
        if isinstance(given, dict):
            return given.get("id")
        if isinstance(given, list):  # its citations
            return given[0].project_id if given else None
        return getattr(given, "id", None)

    def one_bad_row(*args, **kwargs):
        if campus(args[0]) == bad:
            raise TypeError("a date where a figure was expected")
        return real(*args, **kwargs)

    monkeypatch.setattr(on, name, one_bad_row)


# --- one part, not the page -----------------------------------------------------------

PARTS = [
    (dataset, "to_json_object", "evidence and history"),
    (dataset, "_iso_of", "the grid operator"),
    (dataset, "_nulls", "the reasons for empty fields"),
    (dataset, "_unconfirmed_because", "the reasons for unconfirmed values"),
    (dataset, "cited_fields", "the origin of the accelerator count"),
    (dataset, "blocker_rationale", "the choice of main obstacle"),
    (dataset, "_former_customer", "the names companies go by"),
    (dataset, "delay_risk", "the delay reading"),
    (dataset, "_name_buyers", "the buyers"),
    (invariants, "campus_breaks", "the check of how figures relate"),
    (dataset, "_split_serving", "power plants set apart from tranches"),
]


@pytest.mark.parametrize(("module", "function", "missing"), PARTS, ids=[p[1] for p in PARTS])
def test_a_part_that_fails_costs_its_campus_that_part_and_not_the_table(
    two, monkeypatch, caplog, module, function, missing
):
    whole = {r["id"]: r for r in request(two.address, "/api/projects")[1]["rows"]}
    _breaks(monkeypatch, function, two.bad, on=module)
    two.console.reads.close()  # rows are kept until the data changes; start afresh

    status, page = request(two.address, "/api/projects")
    assert status == 200 and page["total"] == 2
    rows = {r["id"]: r for r in page["rows"]}
    assert rows[two.good] == whole[two.good], "the other campus is untouched"
    assert rows[two.bad]["short"] == [missing]
    # Every key the page draws is there, with nothing in it.
    assert set(rows[two.bad]) == set(whole[two.bad]) | {"short"}

    status, answer = request(two.address, f"/api/project?id={two.bad}")
    assert status == 200 and answer["project"]["short"] == [missing]
    assert f"#{two.bad} is shown without {missing}" in caplog.text, "the log names the row"

    [fault] = two.console.faults.open()
    assert (fault.part, fault.campuses) == (missing, (two.bad,))
    assert fault.said.startswith("TypeError") and "a date where" in fault.said


def test_the_log_has_the_traceback_once_and_a_line_each_time_after(two, monkeypatch, caplog):
    """The rebuild meets the same error at every change to the data, all night."""
    monkeypatch.setattr(faults, "_logged", set())
    _breaks(monkeypatch, "_nulls", two.bad)
    for _ in range(3):
        two.console.reads.close()
        request(two.address, "/api/projects")
    assert caplog.text.count(f"#{two.bad} is shown without") == 3
    assert caplog.text.count("Traceback (most recent call last)") == 1


def test_a_campus_whose_evidence_cannot_be_read_shows_nothing_as_quoted(two, monkeypatch):
    """Who vouches for a value is what could not be read, so none may look vouched for."""
    _breaks(monkeypatch, "to_json_object", two.bad)
    project = request(two.address, f"/api/project?id={two.bad}")[1]["project"]
    assert project["mw_planned"] == 100.0 and project["name"] == "Badwater"
    assert project["prov"]["mw_planned"]["tier"] == "unconfirmed"
    assert {p["tier"] for p in project["prov"].values()} == {"unconfirmed"}


@pytest.mark.parametrize("claims", [True, False])
def test_the_bare_campus_has_the_exports_shape(two, claims):
    from tracker.export import to_json_object

    with two.console.read_session() as session:
        project = session.get(Project, two.good)
        whole = to_json_object(project, claims=claims)
        bare = dataset._without_evidence(project, claims=claims)
    assert set(bare) == set(whole)
    assert set(bare["standing"]) == set(whole["standing"])
    assert set(bare["prov"]) == {f for f in dataset.TRACKED_FIELDS if bare.get(f) is not None}


@pytest.mark.parametrize("function", ["_name_buyers", "_former_customer", "company_slug"])
def test_the_index_every_view_loads_first_survives_one_bad_campus(two, monkeypatch, function):
    """`/api/dataset` lists every campus: without a guard, one of them closes the console."""
    if function == "company_slug":
        real = dataset.company_slug

        def slug(key):
            if "acme" in key:
                raise TypeError("no slug")
            return real(key)

        monkeypatch.setattr(dataset, function, slug)
    elif function == "_former_customer":
        monkeypatch.setattr(
            dataset.delays_mod, "suspected", lambda _session: {two.bad: types.SimpleNamespace()}
        )
    else:
        _breaks(monkeypatch, function, two.bad)
    status, data = request(two.address, "/api/dataset")
    assert status == 200 and data["totals"]["projects"] == 2
    short = {p["id"]: p.get("short") for p in data["projects"]}
    assert short[two.good] is None and len(short[two.bad]) == 1


@pytest.mark.parametrize(
    ("said", "written"), [("database is locked", 0), ("no such column: project.nope", 1)]
)
def test_a_database_error_is_no_campuss_own_trouble(two, monkeypatch, said, written):
    """It fails every campus alike, so the page fails as it always did. A busy database
    passes by itself and is not written down; a schema the code does not match is."""

    def refuses(*args, **kwargs):
        raise OperationalError("SELECT", {}, sqlite3.OperationalError(said))

    monkeypatch.setattr(dataset, "_nulls", refuses)
    assert request(two.address, "/api/projects")[0] == 500
    found = two.console.faults.open()
    assert len(found) == written and all(not fault.part for fault in found)
    # Its message quotes the query over several lines; the night's report gives it one.
    assert all(said in fault.said and "\n" not in faults.line(fault) for fault in found)


# --- what is written down ---------------------------------------------------------------


def _book(tmp_path, at=NOW):
    clock = [at]
    book = faults.Faults(statussite.Store(tmp_path / "status.db"), clock=lambda: clock[0])
    return book, clock


def _raised(message="boom") -> Exception:
    try:
        faults.package_root().relative_to(message)
    except ValueError as exc:
        return exc
    raise AssertionError


def test_a_fault_is_one_row_however_many_rebuilds_meet_it(tmp_path):
    book, clock = _book(tmp_path)
    for _ in range(5):
        book.page("projects table", _raised())
        clock[0] += MINUTE
    [fault] = book.open()
    assert (fault.started_at, fault.seen_at) == (NOW, NOW + 4 * MINUTE)

    book.page("capex", None)
    assert len(book.open()) == 1, "another page's success mends nothing"
    book.page("projects table", None)
    assert book.open() == []


def test_a_fault_two_threads_meet_at_once_is_one_row(tmp_path):
    """The rebuild and a reader's request, each a connection of its own. The second waits
    for the first to finish writing before it looks, so it finds the row and adds to it."""
    book, _clock = _book(tmp_path)
    book.page("map", _raised())
    with closing(sqlite3.connect(book.store.path, isolation_level=None)) as first:
        first.execute("BEGIN IMMEDIATE")
        second = threading.Thread(
            target=book.store.fault,
            args=(NOW, faults.PROJECTS, "TypeError"),
            kwargs={"part": "the buyers", "campuses": [9]},
        )
        second.start()
        second.join(0.3)  # long enough to have looked, were it to look before it waits
        assert second.is_alive(), "waiting for the first"
        first.execute(
            "INSERT INTO page_fault (page, part, said, campuses, started_at, seen_at)"
            " SELECT ?, 'the buyers', said, '[7]', started_at, seen_at FROM page_fault",
            (faults.PROJECTS,),
        )
        first.execute("COMMIT")
        second.join()
    assert [fault.campuses for fault in book.open() if fault.part] == [(7, 9)]


def test_a_fault_back_within_a_day_is_the_same_one_and_later_is_new(tmp_path):
    """The night moves the data under a page all evening; each new fault is an email."""
    book, clock = _book(tmp_path)
    book.page("capex", _raised())
    book.told(book.open())
    book.page("capex", None)
    clock[0] += dt.timedelta(hours=3)
    book.page("capex", _raised())
    [again] = book.open()
    assert again.started_at == NOW and again.told_at == NOW, "told already"

    book.page("capex", None)
    clock[0] += dt.timedelta(days=2)
    book.page("capex", _raised())
    [new] = book.open()
    assert new.started_at == clock[0] and new.told_at is None


def test_a_readers_failed_request_stands_for_a_day(two, monkeypatch, tmp_path):
    """Updates, Monitor and a company's page are built for a reader who asks and by
    nobody ahead of them, so a failure is known only from the request."""
    from tracker import feed

    def broken(*args, **kwargs):
        raise KeyError("signal")

    monkeypatch.setattr(feed, "digest", broken)
    assert request(two.address, "/api/updates")[0] == 500
    [fault] = two.console.faults.open()
    assert faults.title(fault) == "The Updates page failed for a reader"
    assert not faults.for_everyone(fault)

    book, clock = _book(tmp_path)
    book.request("/api/updates", _raised())
    clock[0] += dt.timedelta(hours=23)
    assert len(book.open()) == 1
    clock[0] += dt.timedelta(hours=2)
    assert book.open() == []


def test_one_bug_met_on_many_campuses_is_one_fault(tmp_path):
    """The public API puts the campus in the path. A reader of it going through all of
    them would otherwise send the administrators an email that names each one."""
    book, _clock = _book(tmp_path)
    for n in (7, 86, 2051):
        book.request(f"/v1/projects/{n}", _raised())
        book.request(f"/api/v1/projects/{n}", _raised())
        book.request(f"/projects/{n}/sources", _raised())
    book.request("/", _raised())
    asked = ["/v1/projects", "/api/v1/projects", "/projects", "/"]
    assert [fault.page for fault in book.open()] == asked


def test_a_mended_campus_leaves_the_list_and_the_last_one_closes_it(two, monkeypatch):
    """The rebuild makes only the table's first page, so campuses last shown short are
    built again by name."""
    offline = server_module._Offline(two.console)
    broken = {two.bad, two.good}
    real = dataset._nulls

    def nulls(project):
        if project.id in broken:
            raise TypeError("no")
        return real(project)

    monkeypatch.setattr(dataset, "_nulls", nulls)
    offline._first_projects_page()
    assert two.console.faults.open()[0].campuses == tuple(sorted(broken))

    broken.discard(two.good)
    two.console.reads.close()
    offline._first_projects_page()
    assert two.console.faults.open()[0].campuses == (two.bad,)

    broken.clear()
    two.console.reads.close()
    # Past the first page now, where nothing but the re-check would build it.
    monkeypatch.setattr("tracker.webui.query.page", lambda *a, **k: (0, []))
    offline._first_projects_page()
    assert two.console.faults.open() == []


@pytest.mark.parametrize("where", ["its own page", "the index"])
def test_a_campus_short_somewhere_the_table_is_not_stays_on_the_list(two, monkeypatch, where):
    """Its own page words every claim and the index reads delays its own way, so either can
    lack a part the table's row has. Built again as a row alone, such a fault was struck
    off at the next rebuild, minutes after it was met and mostly before the email."""
    broken = [True]
    if where == "its own page":
        real = dataset.to_json_object

        def words_claims(project, *, claims):
            if claims and broken and project.id == two.bad:
                raise TypeError("a claim it cannot word")
            return real(project, claims=claims)

        monkeypatch.setattr(dataset, "to_json_object", words_claims)
    else:
        monkeypatch.setattr(
            dataset.delays_mod,
            "suspected",
            lambda _session: {two.bad: types.SimpleNamespace()} if broken else {},
        )

    def shown_short() -> bool:
        if where == "its own page":
            project = request(two.address, f"/api/project?id={two.bad}")[1]["project"]
        else:
            listed = request(two.address, "/api/dataset")[1]["projects"]
            [project] = [p for p in listed if p["id"] == two.bad]
        return bool(project.get("short"))

    offline = server_module._Offline(two.console)
    assert shown_short()
    with two.console.reads.session() as session:
        lacks = dataset.shown_without(session, [two.good, two.bad, 999])
    assert lacks[two.good] == set() and len(lacks[two.bad]) == 1 and 999 not in lacks
    two.console.reads.close()
    offline._first_projects_page()
    assert [fault.campuses for fault in two.console.faults.open()] == [(two.bad,)]

    broken.clear()
    two.console.reads.close()
    offline._first_projects_page()
    assert two.console.faults.open() == [] and not shown_short()


def test_a_record_that_cannot_be_written_never_fails_the_page(two, monkeypatch):
    _breaks(monkeypatch, "_nulls", two.bad)
    monkeypatch.setattr(two.console.status_store, "path", two.console.db_path / "no" / "such")
    assert request(two.address, "/api/projects")[0] == 200
    assert two.console.faults.open() == []


# --- where a person sees it -----------------------------------------------------------------


@pytest.fixture
def admin(engine):
    with session_scope(engine) as session:
        accounts.create(session, "admin@example.com", "correct horse").is_admin = True


def _watch(engine, post, book, clock, due=None):
    return mailwatch.Watchdog(
        read=lambda: session_scope(engine, commit=False),
        write=lambda: session_scope(engine),
        due=due,
        pages=book,
        transport=lambda: post,
        clock=lambda: clock[0].replace(tzinfo=None),
    )


def test_a_page_that_cannot_be_shown_is_emailed_once(engine, admin, tmp_path):
    book, clock = _book(tmp_path)
    post = Recorder()
    watch = _watch(engine, post, book, clock)
    assert watch.look() == [] and post.sent == [], "nothing wrong, nothing said"

    book.page("projects table", _raised())
    watch.look()
    [mail] = post.sent
    assert mail["subject"] == "dc-tracker: The Projects page cannot be shown"
    assert "Every reader who opens it gets an error" in mail["text"]
    assert "ValueError" in mail["text"]

    for _ in range(100):  # a day of rebuilds and looks, still broken
        clock[0] += 15 * MINUTE
        book.page("projects table", _raised())
        watch.look()
    assert post.sent == [mail]


def test_campuses_shown_short_are_emailed_by_number(engine, admin, tmp_path):
    book, clock = _book(tmp_path)
    book.store.fault(NOW, faults.PROJECTS, "TypeError", part="the buyers", campuses=range(1, 21))
    post = Recorder()
    _watch(engine, post, book, clock).look()
    [mail] = post.sent
    assert mail["subject"] == "dc-tracker: 20 projects are shown without the buyers"
    assert "#1, #2," in mail["text"] and "#12 and 8 more" in mail["text"]


def test_an_email_that_could_not_go_is_tried_again_an_hour_later(engine, admin, tmp_path):
    book, clock = _book(tmp_path)
    book.page("capex", _raised())
    down, up = Down(), Recorder()
    watch = _watch(engine, down, book, clock)
    watch.look()
    assert len(down.sent) == 1 and book.open()[0].told_at is None
    watch.transport = lambda: up
    clock[0] += 15 * MINUTE
    watch.look()
    assert up.sent == [], "not before the hour"
    clock[0] += 60 * MINUTE
    watch.look()
    assert len(up.sent) == 1 and book.open()[0].told_at is not None


def test_an_alert_sent_while_the_night_is_writing_goes_once(engine, admin, tmp_path, monkeypatch):
    """This alert goes at any hour, and a re-derive holds the database for longer than
    SQLite waits. The email had gone and its record was then lost, so every look sent the
    same one again: four for one fault, tried on a real lock."""
    book, clock = _book(tmp_path)
    book.page("capex", _raised())
    post = Recorder()
    watch = _watch(engine, post, book, clock)
    engine.dispose()  # what it opens from here waits milliseconds for the lock, not 5 s
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA busy_timeout = 20"))
    with closing(sqlite3.connect(engine.url.database, isolation_level=None)) as night:
        night.execute("BEGIN IMMEDIATE")
        monkeypatch.setitem(
            notify.send_alert.__kwdefaults__, "sleep", lambda _s: night.execute("ROLLBACK")
        )
        [told] = watch.look()
    assert told.sent and book.open()[0].told_at is not None
    clock[0] += 15 * MINUTE
    assert watch.look() == [] and len(post.sent) == 1
    with session_scope(engine, commit=False) as session:
        assert [row.status for row in session.scalars(select(NotifyDelivery))] == ["sent"]


def test_the_admin_page_lists_what_cannot_be_shown(two, db):
    reader = _account(db)
    with session_scope(open_db(db, readonly=False)) as session:
        accounts.by_id(session, reader).is_admin = True
    two.console._auth_checked_at = 0.0
    _status, cookie = sign_in(two.address)
    assert as_reader(two.address, cookie, "/api/admin/users")[1]["faults"] == []
    two.console.faults.page("map", _raised())
    [listed] = as_reader(two.address, cookie, "/api/admin/users")[1]["faults"]
    assert listed["title"] == "The Map page cannot be shown"
    assert listed["said"].startswith("ValueError") and listed["told"] is None


def test_the_status_page_says_a_page_could_not_be_shown(tmp_path):
    """Public, so it says which page and since when, never the error or a campus."""
    book, clock = _book(tmp_path, at=NOW - dt.timedelta(days=5))
    book.store.record(NOW, [statussite.Check("console", True, 200, 90)])
    book.page("projects table", _raised("secret words"))
    book.store.fault(NOW, faults.PROJECTS, "TypeError", part="the buyers", campuses=[7])
    book.request("/api/updates", _raised())

    def payload():
        return statussite.payload(
            book.store, services=["console"], interval_s=300, nights=[], data={}, links={}, now=NOW
        )

    data = payload()
    [incident] = [i for i in data["incidents"] if i["kind"] == "page"]
    assert incident["page"] == "Projects" and incident["end"] is None
    assert incident["start"] == "2026-12-18T10:00:00Z"
    assert data["services"][0]["state"] == data["overall"] == "degraded"
    assert "secret words" not in str(data) and "the buyers" not in str(data)

    clock[0] = NOW
    book.page("projects table", None)
    data = payload()
    [incident] = [i for i in data["incidents"] if i["kind"] == "page"]
    assert incident["end"] == "2026-12-23T10:00:00Z", "it stays in the history"
    assert data["overall"] == "operational"


def test_the_nights_summary_says_it_every_morning(tmp_path, monkeypatch):
    from tracker import overnight

    book, _clock = _book(tmp_path)
    book.page("projects table", _raised())
    book.store.fault(
        NOW, faults.PROJECTS, "TypeError in dataset._nulls: no", part="the buyers", campuses=[7, 9]
    )
    run = make(tmp_path)
    run.night.unshown = lambda: overnight.console_faults(tmp_path / "tracker.db")
    go(run)
    brief = run.text.split("the night in brief", 1)[1]
    assert "THE CONSOLE: The Projects page cannot be shown, since 12-23" in brief
    assert (
        "THE CONSOLE: 2 projects are shown without the buyers (#7, #9), since 12-23" in brief
    ) and "TypeError in dataset._nulls: no" in brief

    run = make(tmp_path)
    run.night.unshown = lambda: 1 / 0
    go(run)
    assert "how the news came in" in run.text, "a line that fails costs the report nothing"


def test_the_console_hands_its_rebuilds_and_its_faults_to_the_right_ears(db, monkeypatch):
    """`serve` is where the parts meet, and it runs until it is stopped: started here
    with a server that returns at once."""
    made = {}

    class Http:
        def __init__(self, *_args):
            self.daemon_threads = False

        def serve_forever(self):
            return None

        server_close = serve_forever

    class Thread:
        def __init__(self, *args, **kwargs):
            made[type(self).__name__] = (args, kwargs)

        def start(self):
            return None

        stop = start

    monkeypatch.setattr(server_module, "ThreadingHTTPServer", Http)
    monkeypatch.setattr(server_module.warm, "Warmer", type("Warmer", (Thread,), {}))
    monkeypatch.setattr(mailwatch, "Watchdog", type("Watchdog", (Thread,), {}))
    monkeypatch.setattr(
        server_module.Console, "mail_ready", lambda _self: "https://console.example"
    )
    server_module.serve(db, open_browser=False, published=True)

    (_version, pages), kwargs = made["Warmer"]
    assert {name for name, _build in pages} <= set(faults._VIEW), "each has a name a reader knows"
    book = kwargs["outcome"].__self__
    assert isinstance(book, faults.Faults) and kwargs["outcome"].__name__ == "page"
    assert made["Watchdog"][1]["pages"] is book
