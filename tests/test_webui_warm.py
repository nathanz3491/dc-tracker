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


def test_a_page_is_reported_broken_the_second_time_running(caplog):
    """The rebuild met the error behind the Projects page's five days down at every
    change and only logged it. A single failure is not said: the database may be busy."""
    version = [1]
    fails = {"bad": True}
    heard: list[tuple[str, str | None]] = []

    def bad() -> None:
        if fails["bad"]:
            raise RuntimeError("no")

    warmer = Warmer(
        lambda: version[0],
        [("bad", bad), ("good", lambda: None)],
        outcome=lambda name, error: heard.append((name, error and str(error))),
    )
    warmer.tick()
    assert warmer.tick() is True and heard == [("good", None)], "once is not yet a fault"
    assert warmer.tick() is True and heard[1:] == [("bad", "no")], "tried again, alone"
    assert warmer.tick() is False, "and not a third time until the data changes"

    # A change, and the page still fails: said again at once, as a failure that lasts.
    version[0] = 2
    warmer.tick()
    assert warmer.tick() is True and heard[2:] == [("bad", "no"), ("good", None)]

    fails["bad"] = False
    version[0] = 3
    warmer.tick()
    warmer.tick()
    assert heard[4:] == [("bad", None), ("good", None)], "mended"

    # A passing trouble: failed once, built at the next look, and nobody hears of it.
    fails["bad"] = True
    version[0] = 4
    warmer.tick()
    warmer.tick()
    fails["bad"] = False
    warmer.tick()
    assert heard[6:] == [("good", None), ("bad", None)]


def test_an_unreadable_database_is_left_alone():
    warmer = Warmer(lambda: None, [("page", lambda: (_ for _ in ()).throw(AssertionError))])
    assert warmer.tick() is False and warmer.tick() is False
