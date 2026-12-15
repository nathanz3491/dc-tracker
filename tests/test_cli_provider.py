"""`tracker provider`: show and switch the subscription every model call goes to.

The switch is one line of `.env`, so the properties are about that file: the line is
rewritten where it is or appended, nothing else in the file moves, and a subscription
without a key is refused before the file is touched.
"""

from __future__ import annotations

import pytest
from typer.testing import CliRunner


@pytest.fixture
def env(tmp_path, monkeypatch):
    from tracker.config import Settings, get_settings, home

    monkeypatch.setenv("TRACKER_HOME", str(tmp_path))
    # conftest turns `.env` reading off; these tests are about that file.
    monkeypatch.setitem(Settings.model_config, "env_file", (tmp_path / ".env",))
    monkeypatch.delenv("TRACKER_PLAN_PROVIDER", raising=False)
    monkeypatch.chdir(tmp_path)
    home.cache_clear()
    get_settings.cache_clear()
    path = tmp_path / ".env"
    yield path
    home.cache_clear()
    get_settings.cache_clear()


def _run(*args):
    from tracker.cli import app
    from tracker.config import get_settings

    get_settings.cache_clear()
    return CliRunner().invoke(app, ["provider", *args])


def test_switching_rewrites_the_one_line_and_keeps_the_rest(env):
    from tracker.config import get_settings

    env.write_bytes(
        b"# keys\r\nTRACKER_OPENKODO_API_KEY=ok_test\r\nTRACKER_PLAN_PROVIDER=opencode\r\nX=1\r\n"
    )
    result = _run("openkodo")
    assert result.exit_code == 0, result.output
    assert env.read_bytes() == (
        b"# keys\r\nTRACKER_OPENKODO_API_KEY=ok_test\r\nTRACKER_PLAN_PROVIDER=openkodo\r\nX=1\r\n"
    )
    get_settings.cache_clear()
    assert get_settings().plan_provider == "openkodo"

    again = _run("kodo")
    assert again.exit_code == 0 and "already on" in again.output


def test_a_missing_line_is_appended(env):
    env.write_text("TRACKER_OPENCODE_GO_API_KEY=g", encoding="utf-8")
    assert _run("go").exit_code == 0
    assert env.read_text(encoding="utf-8") == (
        "TRACKER_OPENCODE_GO_API_KEY=g\nTRACKER_PLAN_PROVIDER=opencode\n"
    )


def test_a_subscription_without_a_key_is_refused_and_the_file_is_untouched(env):
    env.write_text("TRACKER_OPENCODE_GO_API_KEY=g\n", encoding="utf-8")
    result = _run("openkodo")
    assert result.exit_code != 0
    assert "TRACKER_OPENKODO_API_KEY" in result.output
    assert env.read_text(encoding="utf-8") == "TRACKER_OPENCODE_GO_API_KEY=g\n"


def test_an_unknown_name_is_refused(env):
    result = _run("openrouter")
    assert result.exit_code != 0 and "opencode or openkodo" in result.output


def test_bare_shows_the_one_in_use_without_asking_anything(env, monkeypatch):
    from tracker import spend

    monkeypatch.setattr(spend, "read_plan_usage", lambda settings=None: None)
    env.write_text("TRACKER_OPENKODO_API_KEY=ok_test\nTRACKER_PLAN_PROVIDER=openkodo\n", "utf-8")
    result = _run()
    assert result.exit_code == 0, result.output
    assert "OpenKodo" in result.output and "deepseek-v4.1-flash-1214" in result.output
    assert "ok_test" not in result.output, "a key is never printed"
