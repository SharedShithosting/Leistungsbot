# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The heartbeat, and what happens when it stops (#119)."""

from __future__ import annotations

import os
from unittest.mock import MagicMock

import pytest

from leistungsbot import health


@pytest.fixture
def clock():
    return MagicMock(return_value=1000.0)


@pytest.fixture
def watchdog(tmp_path, clock):
    return health.Watchdog(
        on_hang=MagicMock(),
        file=tmp_path / "heartbeat",
        max_age=600,
        clock=clock,
    )


def test_a_beating_bot_is_healthy(watchdog, clock):
    clock.return_value += 500
    watchdog.beat("polling")
    watchdog.beat("scheduler")
    clock.return_value += 500

    assert watchdog.check()
    watchdog.on_hang.assert_not_called()
    assert health.is_healthy(watchdog.file)


@pytest.mark.parametrize("stuck", health.PARTS)
def test_either_part_hanging_fires(watchdog, clock, stuck):
    clock.return_value += 601
    for part in health.PARTS:
        if part != stuck:
            watchdog.beat(part)

    assert not watchdog.check()

    watchdog.on_hang.assert_called_once_with([stuck])
    assert not watchdog.file.exists()


def test_an_old_or_missing_file_is_unhealthy(tmp_path):
    file = tmp_path / "heartbeat"
    assert not health.is_healthy(file)

    file.touch()
    os.utime(file, (0, 0))
    assert not health.is_healthy(file)


def test_every_answer_from_telegram_is_a_beat(app):
    app.bot.get_updates = MagicMock(return_value=["an update"])
    watchdog = MagicMock()

    app.watch_polling(watchdog)

    assert app.bot.get_updates(offset=3) == ["an update"]
    watchdog.beat.assert_called_once_with("polling")


def test_an_outage_is_not_a_hang(app):
    """The loop keeps trying by itself, a restart would not help"""
    app.bot.get_updates = MagicMock(side_effect=OSError("no network"))
    watchdog = MagicMock()
    app.watch_polling(watchdog)

    with pytest.raises(OSError):
        app.bot.get_updates()

    watchdog.beat.assert_called_once_with("polling")


def test_a_hang_is_reported_and_ends_the_process(app, monkeypatch):
    ended = []
    monkeypatch.setattr(os, "_exit", ended.append)
    app.bot.send_message.side_effect = OSError("no network")

    app.on_hang(["polling"])

    assert "polling" in app.bot.send_message.call_args.args[1]
    assert ended == [1]
