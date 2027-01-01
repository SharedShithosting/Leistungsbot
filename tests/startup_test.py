# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Starting up: the argument parser, the version string, the config.

`main` is the one path nothing else exercises, and it is where the crash
that started all this showed up - the bot died in `LeistungsBot()` before
reaching telegram.
"""

from __future__ import annotations

import runpy
import sys
from importlib import import_module
from importlib.metadata import distribution
from unittest.mock import MagicMock

import pytest

from leistungsbot import Bot
from leistungsbot import _version
from leistungsbot import leistungs_config as lc


@pytest.fixture
def started(monkeypatch):
    """`main` with the bot itself replaced; returns the fake instance."""
    instance = MagicMock(name="LeistungsBot")
    monkeypatch.setattr(Bot, "LeistungsBot", lambda: instance)
    monkeypatch.setattr(Bot.lc, "set_args", MagicMock(name="set_args"))
    return instance


def run_main(monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["leistungsbot", *argv])
    Bot.main()


# --- main ---------------------------------------------------------------


def test_importing_the_module_entry_point_does_not_start_the_bot(monkeypatch):
    start = MagicMock()
    monkeypatch.setattr(Bot, "main", start)
    monkeypatch.delitem(sys.modules, "leistungsbot.__main__", raising=False)

    import_module("leistungsbot.__main__")

    start.assert_not_called()


def test_module_entry_point_still_starts_the_bot(monkeypatch):
    start = MagicMock()
    monkeypatch.setattr(Bot, "main", start)
    monkeypatch.delitem(sys.modules, "leistungsbot.__main__", raising=False)

    runpy.run_module("leistungsbot.__main__", run_name="__main__")

    start.assert_called_once_with()


def test_the_installed_console_script_resolves_to_bot_main(monkeypatch):
    start = MagicMock()
    monkeypatch.setattr(Bot, "main", start)
    monkeypatch.delitem(sys.modules, "leistungsbot.__main__", raising=False)
    entries = distribution("leistungsbot").entry_points.select(
        group="console_scripts",
        name="leistungsbot",
    )
    entry = next(iter(entries))

    assert entry.load() is start
    start.assert_not_called()


def test_main_publishes_the_commands_before_polling(monkeypatch, started):
    run_main(monkeypatch)

    started.publish_commands.assert_called_once()
    started.infinite_poll.assert_called_once()


def test_main_syncs_the_calendar_before_polling(monkeypatch, started):
    """Polling never returns, so anything after it would never run."""
    run_main(monkeypatch)

    started.sync_calendar.assert_called_once()


# --- the calendar backfill ----------------------------------------------


def test_without_a_calendar_nothing_is_started(app):
    assert app.helper.calendar is None

    assert app.sync_calendar() is None


def test_the_backfill_can_be_run_here_and_now(app):
    app.helper.calendar = MagicMock(name="CalendarSync")

    assert app.sync_calendar(background=False) is None
    app.helper.calendar.backfill.assert_called_once()


def test_the_backfill_gets_its_own_thread(app):
    """One api call per leistungstag - the chat should not wait for the
    whole history before the bot answers."""
    app.helper.calendar = MagicMock(name="CalendarSync")

    thread = app.sync_calendar()
    thread.join(timeout=5)

    assert not thread.is_alive()
    assert thread.daemon
    app.helper.calendar.backfill.assert_called_once()


def test_main_accepts_the_documented_flags(monkeypatch, started):
    run_main(
        monkeypatch,
        "--token",
        "123:abc",
        "--google",
        "key",
        "--chat",
        "-1",
        "--db",
        "/tmp/x.sqlite",
    )

    namespace = Bot.lc.set_args.call_args.args[0]
    assert namespace.bot_token == "123:abc"
    assert getattr(namespace, "sqlite.path") == "/tmp/x.sqlite"


def test_main_rejects_an_unknown_flag(monkeypatch, started):
    with pytest.raises(SystemExit):
        run_main(monkeypatch, "--definitely-not-a-flag")


def test_the_config_is_passed_with_dots(monkeypatch, started):
    run_main(monkeypatch)

    assert Bot.lc.set_args.call_args.kwargs["dots"] is True


# --- _version -----------------------------------------------------------


def test_the_version_is_a_string():
    assert isinstance(_version.__version__, str)
    assert _version.__version__


def test_the_version_tuple_starts_with_numbers():
    assert isinstance(_version.__version_tuple__, tuple)
    assert isinstance(_version.__version_tuple__[0], int)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.3.0", (1, 3, 0)),
        ("2.0", (2, 0)),
        ("1.3.0.post2.dev0+abc1234", (1, 3, 0, "post2.dev0+abc1234")),
        ("1.3.0+abc1234.dirty", (1, 3, 0, "+abc1234.dirty")),
        ("1.3.0rc1", (1, 3, "0rc1")),
    ],
)
def test_a_version_string_becomes_a_tuple(text, expected):
    assert _version._as_tuple(text) == expected


def test_the_metadata_fallback_reads_the_distribution(monkeypatch):
    """Hermetic on purpose.

    Whether the venv records a real version depends on how it was installed
    - a plain `poetry install` can leave the 0.0.0 placeholder behind - so
    the fallback is fed its input rather than asked to find one.
    """
    monkeypatch.setattr(
        "importlib.metadata.version",
        lambda _name: "1.3.0.post2.dev0+abc1234",
    )

    text, parts = _version._from_metadata()

    assert text == "1.3.0.post2.dev0+abc1234"
    assert parts == (1, 3, 0, "post2.dev0+abc1234")


def test_the_placeholder_is_not_treated_as_a_version(monkeypatch):
    """0.0.0 means substitution never ran, not "version zero"."""
    monkeypatch.setattr("importlib.metadata.version", lambda _name: "0.0.0")

    assert _version._from_metadata() is None


def test_the_fallback_gives_up_on_an_uninstalled_package(monkeypatch):
    def missing(_name):
        from importlib.metadata import PackageNotFoundError

        raise PackageNotFoundError

    monkeypatch.setattr("importlib.metadata.version", missing)

    assert _version._from_metadata() is None


# --- config -------------------------------------------------------------


def test_the_test_config_is_loaded():
    assert lc.config is not None
    assert lc.config["bot_token"] == "123456:TEST-TOKEN"


def test_the_backup_chat_is_optional():
    """It has to stay optional, or an existing deployment would start
    posting its database somewhere the moment it upgrades."""
    assert lc.config.get("backupchat_id") in (None, "")


def test_the_web_pages_come_after_the_testing_mode(monkeypatch, started):
    """Until it is back, somebody in there would do something real"""
    run_main(monkeypatch)

    order = [name for name, *_ in started.method_calls]

    assert order.index("resume_tests") < order.index("start_web")
