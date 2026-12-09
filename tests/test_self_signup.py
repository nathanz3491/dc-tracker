"""Signing up without an invite: a confirmed address, then an administrator's yes —
or, with `tracker users approval off`, the confirmed address alone.

The properties, in the order a mistake would cost:

* nobody reads the dataset on a plain sign-up alone — it needs the mailed link
  clicked *and* an administrator's approval, and starts without the model panels;
* the forms never say which addresses have accounts — not in the answer, not in
  whether an email was sent from the form's point of view;
* a mailed link is single use, expires, is stored only hashed, is built from the
  configured console address and never from the request, and a guessed one counts
  toward the lockout;
* nobody can be mailed without limit through the forms;
* an invite code still signs somebody straight in, and every account that existed
  before this keeps full access, model panels included.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
from http.client import HTTPConnection
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select, text

from tracker import accounts
from tracker.db import open_db, session_scope
from tracker.models import Account, AccountToken, utcnow
from tracker.webui.server import Console, Handler

ADMIN = "boss@example.com"
PASSWORD = "correct horse battery"
CONSOLE_URL = "https://console.example"


@pytest.fixture
def db(tmp_path, migrated_copy):
    path = migrated_copy(tmp_path / "t.db")
    with session_scope(open_db(path, readonly=False)) as session:
        row = accounts.create(session, ADMIN, PASSWORD, name="Boss")
        accounts.set_admin(session, row, True)
    return path


def _session(db):
    return session_scope(open_db(db, readonly=False))


# --- the account functions -------------------------------------------------------


def test_a_sign_up_cannot_sign_in_until_confirmed_and_approved(db):
    with _session(db) as session:
        made = accounts.sign_up(session, "New@Example.com", PASSWORD, name="New")
        row = made.pending
        assert row is not None and made.token and made.existing is None
        assert accounts.status(row) == "unconfirmed"
        assert not row.ai_allowed and row.approved_at is None
        with pytest.raises(accounts.AccountError, match="not confirmed"):
            accounts.approve(session, row)

        confirmed, first = accounts.confirm_email(session, made.token)
        assert confirmed is row and first and accounts.status(row) == "pending"
        again, first_again = accounts.confirm_email(session, made.token)
        assert again is row and not first_again, "a second click is a success, not news"

        assert accounts.approve(session, row) is True
        assert accounts.status(row) == "active" and not row.ai_allowed


def test_links_are_stored_only_as_hashes(db):
    with _session(db) as session:
        made = accounts.sign_up(session, "new@example.com", PASSWORD)
        stored = session.scalars(select(AccountToken.token_hash)).all()
    assert made.token not in stored and len(stored) == 1


def test_signing_up_again_replaces_an_unconfirmed_request(db):
    """Somebody who started a sign-up with your address cannot hold it."""
    with _session(db) as session:
        first = accounts.sign_up(session, "new@example.com", "squatter-pass")
        second = accounts.sign_up(session, "new@example.com", PASSWORD)
        assert second.pending is first.pending
        assert accounts.verify(session, "new@example.com", PASSWORD) is second.pending
        with pytest.raises(accounts.AccountError):
            accounts.confirm_email(session, first.token)
        accounts.confirm_email(session, second.token)


def test_signing_up_with_a_taken_address_changes_nothing_and_offers_a_reset(db):
    with _session(db) as session:
        made = accounts.sign_up(session, ADMIN, "some-other-pass")
        assert made.pending is None and made.existing is not None and made.existing_token
        assert accounts.verify(session, ADMIN, PASSWORD) is not None


def test_an_address_is_sent_only_so_many_links_an_hour(db):
    with _session(db) as session:
        row = accounts.sign_up(session, "new@example.com", PASSWORD).pending
        for _ in range(accounts.MAX_LINKS_PER_HOUR - 1):
            accounts.issue_link(session, row, "confirm")
        with pytest.raises(accounts.Throttled):
            accounts.issue_link(session, row, "confirm")


def test_past_the_cap_the_form_takes_no_new_sign_up(db):
    """Made-up addresses never confirm, and their emails bounce; past the cap the
    form stops mailing new ones, so it cannot bounce the account into a suspension."""
    with _session(db) as session:
        for n in range(accounts.MAX_UNCONFIRMED):
            accounts.sign_up(session, f"n{n}@example.com", PASSWORD)
        with pytest.raises(accounts.SignUpsFull, match="paused"):
            accounts.sign_up(session, "late@example.com", PASSWORD)
        with pytest.raises(accounts.SignUpsFull, match="paused"):
            accounts.sign_up(session, ADMIN, PASSWORD)  # the same answer for a taken address
        assert accounts.unconfirmed_count(session) == accounts.MAX_UNCONFIRMED
        assert accounts.by_email(session, "late@example.com") is None


def test_a_confirmed_or_week_old_request_frees_its_place(db):
    with _session(db) as session:
        made = [
            accounts.sign_up(session, f"n{n}@example.com", PASSWORD)
            for n in range(accounts.MAX_UNCONFIRMED)
        ]
        accounts.confirm_email(session, made[0].token)
        assert accounts.sign_up(session, "next@example.com", PASSWORD).pending is not None

        made[1].pending.created_at = utcnow() - dt.timedelta(
            days=accounts.UNCONFIRMED_DAYS, hours=1
        )
        session.flush()
        assert accounts.sign_up(session, "later@example.com", PASSWORD).pending is not None


def test_an_expired_confirmation_link_is_refused(db):
    with _session(db) as session:
        made = accounts.sign_up(session, "new@example.com", PASSWORD)
        for token in session.scalars(select(AccountToken)):
            token.expires_at = utcnow() - dt.timedelta(minutes=1)
        with pytest.raises(accounts.AccountError, match="not usable"):
            accounts.confirm_email(session, made.token)


def test_a_reset_link_sets_the_password_once_and_ends_every_session(db):
    with _session(db) as session:
        row = accounts.require(session, ADMIN)
        before = accounts.stamp_for(row)
        _, token = accounts.request_reset(session, ADMIN)
        with pytest.raises(accounts.AccountError, match="characters"):
            accounts.finish_reset(session, token, "short")
        accounts.finish_reset(session, token, "a brand new one")
        assert accounts.verify(session, ADMIN, "a brand new one") is row
        assert accounts.stamp_for(row) != before, "the old sessions no longer match"
        with pytest.raises(accounts.AccountError, match="not usable"):
            accounts.finish_reset(session, token, "yet another one")


def test_no_reset_for_an_unknown_or_disabled_address(db):
    with _session(db) as session:
        assert accounts.request_reset(session, "nobody@example.com") is None
        accounts.set_disabled(session, accounts.require(session, ADMIN), True)
        assert accounts.request_reset(session, ADMIN) is None


def test_week_old_unconfirmed_sign_ups_are_deleted(db):
    with _session(db) as session:
        stale = accounts.sign_up(session, "stale@example.com", PASSWORD).pending
        waiting = accounts.sign_up(session, "waiting@example.com", PASSWORD)
        accounts.confirm_email(session, waiting.token)
        for row in (stale, waiting.pending):
            row.created_at = utcnow() - dt.timedelta(days=accounts.UNCONFIRMED_DAYS + 1)
        assert accounts.expire_unconfirmed(session) == 1
        assert accounts.by_email(session, "stale@example.com") is None
        assert accounts.by_email(session, "waiting@example.com") is not None


def test_an_invite_or_the_terminal_lets_somebody_straight_in_with_the_panels(db):
    with _session(db) as session:
        accounts.sign_up(session, "squat@example.com", "squatter-pass")
        _, code = accounts.mint_invite(session, note="friend")
        row = accounts.redeem(session, code, "squat@example.com", PASSWORD)
        assert accounts.status(row) == "active" and row.ai_allowed
        made = accounts.create(session, "terminal@example.com", PASSWORD)
        assert accounts.status(made) == "active" and made.ai_allowed


def test_accounts_from_before_the_migration_keep_full_access(tmp_path):
    from tracker.db import discover_migrations, make_engine, run_migrations

    engine = make_engine(tmp_path / "old.db")
    run_migrations(engine, [m for m in discover_migrations() if m.version < 30])
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO account (email, email_key, password_hash, created_at) "
                "VALUES ('old@example.com', 'old@example.com', 'x', '2026-09-01 00:00:00')"
            )
        )
    run_migrations(engine)
    with session_scope(engine, commit=False) as session:
        row = session.scalar(select(Account))
        assert accounts.status(row) == "active" and row.ai_allowed and not row.self_signup
    engine.dispose()


def test_the_morning_email_skips_an_account_nobody_approved(db):
    from tracker import notify

    with _session(db) as session:
        made = accounts.sign_up(session, "new@example.com", PASSWORD)
        accounts.confirm_email(session, made.token)
        assert notify.compose(session, made.pending) == "not approved yet"


# --- the forms, over HTTP -----------------------------------------------------------


@pytest.fixture
def mailed(monkeypatch):
    """Mail sent, captured instead of posted, and a console that can send it."""
    from tracker.config import get_settings

    monkeypatch.setenv("TRACKER_NOTIFY_CONSOLE_URL", CONSOLE_URL)
    monkeypatch.setenv("TRACKER_RESEND_API_KEY", "re_test_not_real")
    monkeypatch.setenv("TRACKER_NOTIFY_FROM", "dc-tracker <console@console.example>")
    get_settings.cache_clear()
    sent: list[tuple[str, object]] = []
    monkeypatch.setattr(
        Console, "send_mail", lambda self, to, notice, key=None: sent.append((to, notice))
    )
    yield sent
    get_settings.cache_clear()


@pytest.fixture
def live(db):
    from http.server import ThreadingHTTPServer

    console = Console(db)
    console.gate.session_confirm_s = 0
    handler = type("Bound", (Handler,), {"console": console})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()
    try:
        yield httpd.server_address, console
    finally:
        httpd.shutdown()
        httpd.server_close()
        console.close()


def call(address, path, method="GET", body=None, cookie=None, headers=None):
    conn = HTTPConnection(*address, timeout=30)
    sent = {"Content-Type": "application/json", **(headers or {})}
    if cookie:
        sent["Cookie"] = cookie
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=sent)
    response = conn.getresponse()
    raw = response.read().decode("utf-8")
    cookie_out = (response.getheader("Set-Cookie") or "").split(";")[0]
    conn.close()
    try:
        return response.status, json.loads(raw), cookie_out
    except ValueError:
        return response.status, raw, cookie_out


def _token(notice) -> str:
    """The `t=` of the one link in a mailed notice's text part."""
    for word in notice.text_body.split():
        if "?t=" in word:
            return parse_qs(urlsplit(word).query)["t"][0]
    raise AssertionError("no link in the message")


def test_the_whole_plain_sign_up_over_http(live, mailed):
    address, _ = live
    status, body, cookie = call(
        address,
        "/api/signup",
        "POST",
        {"email": "new@example.com", "password": PASSWORD, "name": "New"},
    )
    assert status == 200 and not cookie and "Check your inbox" in body["message"]
    ((to, notice),) = mailed
    assert to == "new@example.com" and f"{CONSOLE_URL}/confirm?t=" in notice.text_body

    status, body, _ = call(
        address, "/api/login", "POST", {"email": "new@example.com", "password": PASSWORD}
    )
    assert status == 403 and "Confirm your email" in body["error"]

    status, body, _ = call(address, "/api/confirm", "POST", {"token": _token(notice)})
    assert status == 200 and body["status"] == "pending"
    assert [to for to, _ in mailed[1:]] == [ADMIN], "the administrators are told, once"
    call(address, "/api/confirm", "POST", {"token": _token(notice)})
    assert len(mailed) == 2

    status, body, _ = call(
        address, "/api/login", "POST", {"email": "new@example.com", "password": PASSWORD}
    )
    assert status == 403 and "waiting for an administrator" in body["error"]

    _, _, admin = call(address, "/api/login", "POST", {"email": ADMIN, "password": PASSWORD})
    _, listing, _ = call(address, "/api/admin/users", cookie=admin)
    new_id = next(a["id"] for a in listing["accounts"] if a["email"] == "new@example.com")
    status, body, _ = call(
        address, "/api/admin/users/approve", "POST", {"id": new_id}, cookie=admin
    )
    assert status == 200 and mailed[-1][0] == "new@example.com"

    # The approval links the sign-in page, not the root — which is the public front
    # page for somebody not yet signed in — and says where a forgotten password goes.
    approval = mailed[-1][1].text_body
    assert f"{CONSOLE_URL}/signin" in approval and f"{CONSOLE_URL}/forgot" in approval

    status, _, reader = call(
        address, "/api/login", "POST", {"email": "new@example.com", "password": PASSWORD}
    )
    assert status == 200 and reader


def test_a_taken_address_gets_the_same_answer(live, mailed):
    address, _ = live
    new = call(address, "/api/signup", "POST", {"email": "new@example.com", "password": PASSWORD})
    taken = call(address, "/api/signup", "POST", {"email": ADMIN, "password": PASSWORD})
    assert new[:2] == taken[:2]
    assert mailed[1][0] == ADMIN and "already have" in mailed[1][1].subject


def test_a_disabled_address_is_sent_nothing_and_answered_the_same(live, mailed, db):
    """A reset link a disabled account could not use would be an email that lies."""
    address, _ = live
    with _session(db) as session:
        locked = accounts.create(session, "locked@example.com", PASSWORD)
        accounts.set_disabled(session, locked, True)
    new = call(address, "/api/signup", "POST", {"email": "new@example.com", "password": PASSWORD})
    taken = call(
        address, "/api/signup", "POST", {"email": "locked@example.com", "password": PASSWORD}
    )
    assert new[:2] == taken[:2]
    assert [to for to, _ in mailed] == ["new@example.com"]


def test_a_waiting_account_is_not_told_to_just_sign_in(db):
    from tracker import account_mail

    waiting = account_mail.already_registered(CONSOLE_URL, "t", waiting=True)
    assert "waiting for an administrator" in waiting.text_body
    assert "just sign in" not in waiting.text_body
    assert "just sign in" in account_mail.already_registered(CONSOLE_URL, "t").text_body


def test_tab_goes_from_email_to_password_not_to_the_reset_link():
    """Someone typing their way through the form must not send a password to a link."""
    from tracker.webui import assets

    page = (assets.PUBLIC_ROOT / "signin.html").read_text(encoding="utf-8")
    assert page.index('id="email"') < page.index('id="password"') < page.index('href="/forgot"')


def test_an_invite_code_still_signs_straight_in(live, mailed, db):
    address, _ = live
    with _session(db) as session:
        _, code = accounts.mint_invite(session)
    status, _, cookie = call(
        address,
        "/api/signup",
        "POST",
        {"email": "friend@example.com", "password": PASSWORD, "code": code},
    )
    assert status == 200 and cookie and not mailed


def test_an_invite_code_brings_you_back_where_you_started(live, mailed, db):
    """/register carries `next` from the link that sent somebody there, as /signin
    does, so a code redeemed from a signed-out deep link lands on that page."""
    address, _ = live
    with _session(db) as session:
        _, code = accounts.mint_invite(session)
    status, body, cookie = call(
        address,
        "/api/signup",
        "POST",
        {"email": "friend@example.com", "password": PASSWORD, "code": code, "next": "/monitor"},
    )
    assert status == 200 and body["next"] == "/monitor" and cookie


def test_a_link_to_monitors_old_name_still_lands_on_monitor():
    """Sign-in links in emails sent before the rename carry `next=/watch-for`."""
    from tracker.webui.server import safe_next

    assert safe_next("/watch-for") == "/monitor"


def test_forgot_password_answers_the_same_and_the_link_signs_in(live, mailed):
    address, _ = live
    _, _, old_session = call(address, "/api/login", "POST", {"email": ADMIN, "password": PASSWORD})
    unknown = call(address, "/api/forgot", "POST", {"email": "nobody@example.com"})
    known = call(address, "/api/forgot", "POST", {"email": ADMIN})
    assert unknown[:2] == known[:2] and len(mailed) == 1
    ((_, notice),) = mailed
    assert f"{CONSOLE_URL}/reset?t=" in notice.text_body

    status, body, cookie = call(
        address, "/api/reset", "POST", {"token": _token(notice), "password": "a new one here"}
    )
    assert status == 200 and body["signed_in"] and cookie
    assert call(address, "/api/dataset", cookie=old_session)[0] == 401, "other sessions end"
    assert (
        call(address, "/api/login", "POST", {"email": ADMIN, "password": "a new one here"})[0]
        == 200
    )


def test_links_come_from_the_setting_never_from_the_request(live, mailed):
    address, _ = live
    call(address, "/api/forgot", "POST", {"email": ADMIN}, headers={"Host": "attacker.example"})
    assert "attacker.example" not in mailed[0][1].text_body


def test_without_mail_set_up_the_forms_say_so(live, monkeypatch, db):
    """And why, as a `reason` the page acts on — it moves to the invite-code field,
    the one way in that still works — rather than a sentence it would have to match."""
    from tracker.config import get_settings

    get_settings.cache_clear()
    address, _ = live
    for route, body in (
        ("/api/signup", {"email": "a@example.com", "password": PASSWORD}),
        ("/api/forgot", {"email": ADMIN}),
    ):
        status, payload, _ = call(address, route, "POST", body)
        assert status == 503 and "can't send email" in payload["error"]
        assert payload["reason"] == "mail_off"

    # Mail works, but nobody could approve a sign-up.
    monkeypatch.setenv("TRACKER_NOTIFY_CONSOLE_URL", CONSOLE_URL)
    monkeypatch.setenv("TRACKER_RESEND_API_KEY", "re_test_not_real")
    monkeypatch.setenv("TRACKER_NOTIFY_FROM", "dc-tracker <console@console.example>")
    monkeypatch.setattr(Console, "send_mail", lambda self, to, notice, key=None: None)
    get_settings.cache_clear()
    try:
        with _session(db) as session:
            accounts.set_admin(session, accounts.require(session, ADMIN), False)
        status, payload, _ = call(
            address, "/api/signup", "POST", {"email": "a@example.com", "password": PASSWORD}
        )
        assert status == 503 and "isn't taking sign-ups" in payload["error"]
        assert payload["reason"] == "no_admin"
    finally:
        get_settings.cache_clear()


def test_one_visitor_cannot_mail_without_limit(live, mailed, monkeypatch):
    address, console = live
    # The visitor's budget alone, not the cap on sign-ups waiting for their link.
    monkeypatch.setattr(accounts, "MAX_UNCONFIRMED", 100)
    for i in range(console.gate.mail_max + 3):
        status, _, _ = call(
            address, "/api/signup", "POST", {"email": f"n{i}@example.com", "password": PASSWORD}
        )
        assert status == 200, "the answer never changes"
    assert len(mailed) == console.gate.mail_max


def test_a_full_form_says_so_plainly_and_mails_nobody(live, mailed, monkeypatch):
    """Nothing is sent, so "check your inbox" would leave somebody waiting for nothing.
    The refusal is the same whether or not the address has an account."""
    address, _ = live
    monkeypatch.setattr(accounts, "MAX_UNCONFIRMED", 1)
    status, _, _ = call(
        address, "/api/signup", "POST", {"email": "first@example.com", "password": PASSWORD}
    )
    assert status == 200 and len(mailed) == 1

    for email in ("second@example.com", ADMIN):
        status, body, _ = call(
            address, "/api/signup", "POST", {"email": email, "password": PASSWORD}
        )
        assert (status, body["reason"]) == (503, "full")
        assert body["error"] == accounts.SIGN_UPS_FULL
    assert len(mailed) == 1


def test_past_the_mail_budget_a_sign_up_writes_nothing(live, mailed, db):
    address, console = live
    console.gate.mail_max = 0
    status, body, _ = call(
        address, "/api/signup", "POST", {"email": "n@example.com", "password": PASSWORD}
    )
    assert status == 200 and "Check your inbox" in body["message"]
    with _session(db) as session:
        assert accounts.by_email(session, "n@example.com") is None


def test_a_sign_up_confirmed_by_a_reset_link_still_reaches_the_admins(live, mailed, db):
    """Never clicked the confirmation, used "Forgot password?" instead."""
    address, _ = live
    with _session(db) as session:
        accounts.sign_up(session, "new@example.com", PASSWORD)
        _, token = accounts.request_reset(session, "new@example.com")
    status, body, _ = call(
        address, "/api/reset", "POST", {"token": token, "password": "a new one here"}
    )
    assert (
        status == 200
        and not body["signed_in"]
        and "waiting for an administrator" in body["message"]
    )
    assert [to for to, _ in mailed] == [ADMIN]


def test_a_disabled_admin_is_not_told_about_sign_ups(live, mailed, db):
    address, _ = live
    with _session(db) as session:
        other = accounts.create(session, "second@example.com", PASSWORD)
        accounts.set_admin(session, other, True)
        accounts.set_disabled(session, other, True)
        made = accounts.sign_up(session, "new@example.com", PASSWORD)
    call(address, "/api/confirm", "POST", {"token": made.token})
    assert [to for to, _ in mailed] == [ADMIN]


def test_a_guessed_link_counts_toward_the_lockout(live, mailed):
    address, console = live
    for _ in range(console.gate.max_failures):
        call(address, "/api/confirm", "POST", {"token": "guess"})
    status, _, _ = call(address, "/api/confirm", "POST", {"token": "guess"})
    assert status == 429


def _get(address, path, cookie=None):
    """`(status, headers, text)` of a GET, for the header assertions `call` drops."""
    conn = HTTPConnection(*address, timeout=30)
    conn.request("GET", path, headers={"Cookie": cookie} if cookie else {})
    response = conn.getresponse()
    text = response.read().decode("utf-8")
    conn.close()
    return response.status, dict(response.getheaders()), text


def test_a_mailed_link_opens_its_own_page(live):
    """Each link opens the page for what it does, and neither spends its token on
    load. The token is in the address, so the page is never cached and never sent
    on as a referrer."""
    address, _ = live
    _, _, signed_in = call(address, "/api/login", "POST", {"email": ADMIN, "password": PASSWORD})
    for path, page, words in (
        ("/reset?t=abc", "reset", "Choose a new password"),
        ("/confirm?t=abc", "confirm", "Confirm my email"),
    ):
        status, headers, body = _get(address, path)
        assert status == 200 and f'data-page="{page}"' in body and words in body, path
        assert "no-store" in headers["Cache-Control"], path
        assert headers["Referrer-Policy"] == "no-referrer", path
        # The link is somebody's whether or not this browser is signed in.
        assert _get(address, path, cookie=signed_in)[0] == 200, path

    # No token, nothing to do here: each goes to the page that mails one.
    for path, where in (("/reset", "/forgot"), ("/confirm", "/signin")):
        status, headers, _ = _get(address, path)
        assert status == 303 and headers["Location"] == where, path


def test_every_account_email_links_the_page_it_is_about():
    """Never the console's root, which is the public front page for anybody signed out."""
    from tracker import account_mail

    approved = account_mail.approved(CONSOLE_URL, "New")
    for part in (approved.text_body, approved.html_body):
        assert f"{CONSOLE_URL}/signin" in part
        assert f"{CONSOLE_URL}/forgot" in part, "the footer says where a lost password goes"
    assert f'href="{CONSOLE_URL}"' not in approved.html_body
    assert f'href="{CONSOLE_URL}/"' not in approved.html_body

    waiting = account_mail.pending_for_admin(CONSOLE_URL, "new@example.com", "New")
    assert f'href="{CONSOLE_URL}/admin"' in waiting.html_body
    assert f"{CONSOLE_URL}/confirm?t=tok" in account_mail.confirm(CONSOLE_URL, "tok").text_body
    for notice in (
        account_mail.reset(CONSOLE_URL, "tok"),
        account_mail.already_registered(CONSOLE_URL, "tok"),
    ):
        assert f"{CONSOLE_URL}/reset?t=tok" in notice.text_body, notice.subject


def test_the_panels_follow_the_account_switch(live, mailed, db):
    from tracker.models import Project

    address, _ = live
    with _session(db) as session:
        made = accounts.sign_up(session, "new@example.com", PASSWORD)
        accounts.confirm_email(session, made.token)
        accounts.approve(session, made.pending)
        new_id = made.pending.id
        project = Project(
            name="Hillsboro Campus", company="STACK", city="Hillsboro", state="OR", dedup_key="k"
        )
        session.add(project)
        session.flush()
        project_id = project.id
    _, _, cookie = call(
        address, "/api/login", "POST", {"email": "new@example.com", "password": PASSWORD}
    )
    assert call(address, "/api/dataset", cookie=cookie)[1]["allow_ai"] is False
    # No `confirm` field: a reader who may use the panels is told to re-send with
    # one (400); a reader who may not is refused before that (403).
    status, body, _ = call(address, "/api/infer", "POST", {"project_id": project_id}, cookie=cookie)
    assert status == 403 and "not switched on" in body["error"]

    _, _, admin = call(address, "/api/login", "POST", {"email": ADMIN, "password": PASSWORD})
    call(address, "/api/admin/users/update", "POST", {"id": new_id, "ai": True}, cookie=admin)
    assert call(address, "/api/dataset", cookie=cookie)[1]["allow_ai"] is True
    status, _, _ = call(address, "/api/infer", "POST", {"project_id": project_id}, cookie=cookie)
    assert status == 400


# --- with approval switched off -----------------------------------------------------


def _approval(db, required: bool) -> None:
    with _session(db) as session:
        accounts.set_approval_required(session, required, by="test")


def test_approval_is_on_until_somebody_switches_it_off(db):
    with _session(db) as session:
        assert accounts.approval_required(session)
        assert accounts.set_approval_required(session, True) is False, "already the default"
        assert accounts.set_approval_required(session, False, by="ops") is True
        assert not accounts.approval_required(session)
        assert accounts.set_approval_required(session, False) is False


def test_with_approval_off_confirming_is_what_lets_somebody_in(db):
    _approval(db, False)
    with _session(db) as session:
        made = accounts.sign_up(session, "new@example.com", PASSWORD)
        assert accounts.status(made.pending) == "unconfirmed", "the address is still proved"
        accounts.confirm_email(session, made.token)
        assert accounts.status(made.pending) == "active" and not made.pending.ai_allowed


def test_a_reset_link_confirms_and_lets_in_too_with_approval_off(db):
    _approval(db, False)
    with _session(db) as session:
        row = accounts.sign_up(session, "new@example.com", PASSWORD).pending
        _, token = accounts.request_reset(session, "new@example.com")
        accounts.finish_reset(session, token, "a new one here")
        assert accounts.status(row) == "active"


def test_switching_off_lets_in_who_was_waiting_and_back_on_locks_out_nobody(db):
    with _session(db) as session:
        made = accounts.sign_up(session, "waiting@example.com", PASSWORD)
        accounts.confirm_email(session, made.token)
        assert accounts.status(made.pending) == "pending"
        accounts.set_approval_required(session, False)
        assert [a.email for a in accounts.admit_waiting(session)] == ["waiting@example.com"]
        assert accounts.status(made.pending) == "active"

        accounts.set_approval_required(session, True)
        assert accounts.status(made.pending) == "active", "joined while off, stays in"
        later = accounts.sign_up(session, "later@example.com", PASSWORD)
        accounts.confirm_email(session, later.token)
        assert accounts.status(later.pending) == "pending"


def test_with_approval_off_the_link_signs_you_straight_in_over_http(live, mailed, db):
    _approval(db, False)
    address, _ = live
    status, body, cookie = call(
        address, "/api/signup", "POST", {"email": "new@example.com", "password": PASSWORD}
    )
    assert status == 200 and not cookie and "signs you straight in" in body["message"]
    ((to, notice),) = mailed
    assert to == "new@example.com" and "administrator" not in notice.text_body

    status, body, cookie = call(address, "/api/confirm", "POST", {"token": _token(notice)})
    assert status == 200 and body["signed_in"] is True and cookie
    assert call(address, "/api/dataset", cookie=cookie)[0] == 200
    [(admin, told)] = mailed[1:]
    assert admin == ADMIN and told.purpose == "signup-joined" and "New account" in told.subject

    # A used link answers as a success and grants nothing: otherwise the email would
    # be a sign-in link that never expires.
    status, body, again = call(address, "/api/confirm", "POST", {"token": _token(notice)})
    assert status == 200 and body["signed_in"] is False and not again
    assert len(mailed) == 2

    status, _, _ = call(
        address, "/api/login", "POST", {"email": "new@example.com", "password": PASSWORD}
    )
    assert status == 200


def test_the_answer_turns_on_the_switch_never_on_the_address(live, mailed, db):
    _approval(db, False)
    address, _ = live
    new = call(address, "/api/signup", "POST", {"email": "new@example.com", "password": PASSWORD})
    taken = call(address, "/api/signup", "POST", {"email": ADMIN, "password": PASSWORD})
    assert new[:2] == taken[:2]


def test_with_approval_off_a_console_without_an_admin_still_takes_sign_ups(live, mailed, db):
    _approval(db, False)
    address, _ = live
    with _session(db) as session:
        accounts.set_admin(session, accounts.require(session, ADMIN), False)
    status, _, _ = call(
        address, "/api/signup", "POST", {"email": "new@example.com", "password": PASSWORD}
    )
    assert status == 200 and [to for to, _ in mailed] == ["new@example.com"]


def test_the_cli_switches_approval_and_lets_in_who_was_waiting(db, monkeypatch):
    from typer.testing import CliRunner

    from tracker import account_mail
    from tracker.cli import app

    sent: list[str] = []
    monkeypatch.setattr(account_mail, "send", lambda to, notice, **kw: sent.append(to) or True)
    with _session(db) as session:
        made = accounts.sign_up(session, "waiting@example.com", PASSWORD)
        accounts.confirm_email(session, made.token)

    def run(*args):
        result = CliRunner().invoke(app, ["--db", str(db), "--json", "users", "approval", *args])
        assert result.exit_code == 0, result.output
        return json.loads(result.output)

    assert run() == {"approval": "on", "waiting": 1}
    switched = run("off")
    assert switched["changed"] and switched["admitted"] == ["waiting@example.com"]
    assert sent == ["waiting@example.com"], "told they are in"
    assert run() == {"approval": "off", "waiting": 0}
    assert run("off")["changed"] is False
    assert run("on")["changed"] is True
    bad = CliRunner().invoke(app, ["--db", str(db), "users", "approval", "maybe"])
    assert bad.exit_code != 0


def test_the_admin_page_switches_approval_and_lets_in_who_was_waiting(live, mailed, db):
    address, _ = live
    with _session(db) as session:
        made = accounts.sign_up(session, "waiting@example.com", PASSWORD)
        accounts.confirm_email(session, made.token)
    _, _, admin = call(address, "/api/login", "POST", {"email": ADMIN, "password": PASSWORD})
    assert call(address, "/api/admin/users", cookie=admin)[1]["approval"] == "on"

    status, body, _ = call(
        address, "/api/admin/signups/approval", "POST", {"required": False}, cookie=admin
    )
    assert status == 200 and body["approval"] == "off" and body["changed"]
    assert body["admitted"] == ["waiting@example.com"] and body["mailed"] == 1
    assert [to for to, _ in mailed] == ["waiting@example.com"], "told they are in"
    assert call(address, "/api/admin/users", cookie=admin)[1]["approval"] == "off"
    with _session(db) as session:
        assert not accounts.approval_required(session)
        assert accounts.status(accounts.require(session, "waiting@example.com")) == "active"

    status, body, _ = call(
        address, "/api/admin/signups/approval", "POST", {"required": True}, cookie=admin
    )
    assert status == 200 and body["approval"] == "on" and body["admitted"] == []
    assert (
        call(address, "/api/admin/signups/approval", "POST", {"required": "no"}, cookie=admin)[0]
        == 400
    )


def test_only_an_admin_may_switch_approval(live, mailed, db):
    address, _ = live
    with _session(db) as session:
        accounts.create(session, "reader@example.com", PASSWORD)
    _, _, reader = call(
        address, "/api/login", "POST", {"email": "reader@example.com", "password": PASSWORD}
    )
    status, _, _ = call(
        address, "/api/admin/signups/approval", "POST", {"required": False}, cookie=reader
    )
    assert status == 403
    with _session(db) as session:
        assert accounts.approval_required(session)


# --- every account email is tried again and recorded ------------------------------


def _no_wait(_seconds: float) -> None:
    """Stands in for `time.sleep`: the waits are policy, not test time."""


class _Resend:
    """Stands in for Resend: `script` is what each post does, in order."""

    def __init__(self, *script) -> None:
        self.script = list(script)
        self.keys: list[str | None] = []

    def __call__(self, settings=None):
        return self

    def send(self, *, to, subject, html_body, text_body, idempotency_key=None):
        self.keys.append(idempotency_key)
        step = self.script.pop(0) if self.script else "re_ok"
        if isinstance(step, Exception):
            raise step
        return step


def _mails(db):
    from tracker.models import AccountMail

    with _session(db) as session:
        return [
            (m.email, m.purpose, m.status, m.message_id, m.attempts, m.error, m.account_id)
            for m in session.scalars(select(AccountMail).order_by(AccountMail.id))
        ]


def test_an_account_email_is_retried_under_one_key_and_recorded(db, monkeypatch):
    from tracker import account_mail, notify

    resend = _Resend(notify.TransientEmailError("Resend returned HTTP 503"), "re_1")
    monkeypatch.setattr(notify, "ResendTransport", resend)

    notice = account_mail.approved(CONSOLE_URL, "Boss")
    assert account_mail.send(ADMIN, notice, record=lambda: _session(db), sleep=_no_wait)

    assert len(resend.keys) == 2 and resend.keys[0] == resend.keys[1] is not None
    [(email, purpose, status, message_id, attempts, error, account_id)] = _mails(db)
    assert (email, purpose, status, message_id, attempts, error) == (
        ADMIN,
        "approved",
        "sent",
        "re_1",
        2,
        None,
    )
    assert account_id is not None


def test_a_failed_account_email_is_recorded_and_never_raises(db, monkeypatch):
    from tracker import account_mail, notify

    monkeypatch.setattr(
        notify, "ResendTransport", _Resend(notify.EmailError("Resend returned HTTP 422"))
    )
    notice = account_mail.confirm(CONSOLE_URL, "tok")
    assert not account_mail.send("nobody@example.com", notice, record=lambda: _session(db))

    [(email, purpose, status, _, attempts, error, account_id)] = _mails(db)
    assert (email, purpose, status, attempts) == ("nobody@example.com", "confirm", "failed", 1)
    assert "422" in error and account_id is None


def test_a_record_that_cannot_be_written_does_not_undo_the_email(db, monkeypatch, caplog):
    from tracker import account_mail, notify

    monkeypatch.setattr(notify, "ResendTransport", _Resend("re_1"))

    def broken():
        raise RuntimeError("disk full")

    with caplog.at_level("WARNING"):
        assert account_mail.send(ADMIN, account_mail.reset(CONSOLE_URL, "tok"), record=broken)
    assert "could not record" in caplog.text


def test_the_console_records_each_email_it_sends(db, monkeypatch):
    """Through the console's own write session, on the thread it mails from."""
    from tracker import account_mail, notify

    monkeypatch.setattr(notify, "ResendTransport", _Resend("re_1"))
    console = Console(db)
    went = threading.Event()
    real = account_mail.send

    def send(to, notice, **kw):
        try:
            return real(to, notice, **kw)
        finally:
            went.set()

    monkeypatch.setattr(account_mail, "send", send)
    try:
        console.send_mail(ADMIN, account_mail.pending_for_admin(CONSOLE_URL, "a@example.com", None))
        assert went.wait(10)
    finally:
        console.close()
    assert [row[1:4] for row in _mails(db)] == [("signup-waiting", "sent", "re_1")]
