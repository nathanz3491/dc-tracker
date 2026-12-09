"""The background rebuild of the console's shared pages (`webui/warm.py`)."""

from __future__ import annotations

from tracker.webui.warm import Warmer


def test_it_rebuilds_once_the_data_has_settled_and_not_again():
    versions = iter([1, 2, 2, 2, 3, 3])
    built: list[str] = []
    warmer = Warmer(lambda: next(versions), [("page", lambda: built.append("page"))])
    assert warmer.tick() is False, "first look: nothing to compare with"
    assert warmer.tick() is False, "still moving"
    assert warmer.tick() is True and built == ["page"]
    assert warmer.tick() is False, "already rebuilt for this version"
    assert warmer.tick() is False, "moved again"
    assert warmer.tick() is True and built == ["page", "page"]


def test_a_page_that_fails_does_not_stop_the_others():
    built: list[str] = []

    def broken() -> None:
        raise RuntimeError("no")

    warmer = Warmer(lambda: 1, [("bad", broken), ("good", lambda: built.append("good"))])
    warmer.tick()
    assert warmer.tick() is True and built == ["good"]


def test_an_unreadable_database_is_left_alone():
    warmer = Warmer(lambda: None, [("page", lambda: (_ for _ in ()).throw(AssertionError))])
    assert warmer.tick() is False and warmer.tick() is False
