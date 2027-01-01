# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""/statistik, the numbers and what is said about them."""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pytest

from leistungsbot import leistungs_config as lc
from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.leistungs_db import LeistungsDB
from leistungsbot.leistungs_statistik import RatedLocation
from leistungsbot.leistungs_statistik import collect
from tests import support

TODAY = date(2026, 8, 10)


@pytest.fixture
def real(tmp_path, monkeypatch) -> LeistungsDB:
    """A real database without anything in it."""
    monkeypatch.setitem(
        lc.config,
        "sqlite",
        {"path": str(tmp_path / "test.sqlite")},
    )
    monkeypatch.setattr("leistungsbot.leistungs_db.Places", MagicMock())
    db = LeistungsDB()
    db.google.getPlaceInfo.return_value = {
        "geometry": {"location": {"lat": 48.3, "lng": 14.28}},
        "formatted_address": "Adresse",
        "url": "https://maps.example",
    }
    return db


@pytest.fixture
def filled(real) -> LeistungsDB:
    """Four that happened, the oldest without votes, and one to come."""
    for name in ("Bar A", "Bar B", "Bar C"):
        real.addLocation(f"place-{name}", name)
    for when, name, kind, poll in (
        (date(2025, 12, 30), "Bar A", LeistungsTyp.NORMAL, None),
        (date(2026, 7, 28), "Bar A", LeistungsTyp.NORMAL, "p1"),
        (date(2026, 8, 4), "Bar B", LeistungsTyp.ZUSATZ, "p2"),
        (date(2026, 8, 5), "Bar B", LeistungsTyp.NORMAL, "p3"),
        (date(2026, 8, 11), "Bar C", LeistungsTyp.NORMAL, "p4"),
    ):
        real.addLeistungsTag(when, name, 1, 2, int(kind), poll)
    for poll, user, name, coming in (
        ("p1", 1, "Alma", True),
        ("p1", 2, "Bertl", True),
        ("p2", 1, "Alma", True),
        ("p2", 2, "Bertl", False),
        ("p4", 2, "Bertl", True),
        ("p4", 3, "Cilli", True),
    ):
        real.recordVote(poll, user, name, coming)
    real.rateLocation("Bar A", 1, 3)
    real.rateLocation("Bar A", 2, 4)
    real.rateLocation("Bar B", 1, 4.5)
    # somebody rated a place nobody has officially been to
    real.rateLocation("Bar C", 1, 5)
    return real


def test_everything(filled):
    stats = collect(filled, today=TODAY)

    assert stats.total == 4
    assert stats.by_type == {1: 3, 3: 1}
    assert stats.by_year == {2025: 1, 2026: 3}
    assert stats.locations == 2
    assert stats.top_locations == [
        RatedLocation("Bar B", 4.5, 1),
        RatedLocation("Bar A", 3.5, 2),
    ]


def test_attendance_counts_only_recorded_and_past_leistungstage(filled):
    attendance = collect(filled, today=TODAY).attendance

    # p1, p2 and p3, which nobody wanted to come to
    assert attendance.leistungstage == 3
    assert attendance.average == 1
    assert attendance.biggest == ("Bar A", date(2026, 7, 28), 2)
    assert attendance.regulars == [("Alma", 2), ("Bertl", 1)]


def test_one_year(filled):
    stats = collect(filled, 2025, today=TODAY)

    assert stats.total == 1
    assert [location.name for location in stats.top_locations] == ["Bar A"]
    assert stats.attendance.leistungstage == 0
    assert stats.attendance.biggest is None


def test_an_empty_database(real):
    stats = collect(real)

    assert stats.total == 0
    assert stats.locations == 0
    assert stats.top_locations == []
    assert stats.attendance.average == 0


# --- the command --------------------------------------------------------


@pytest.fixture
def chat(app, filled, monkeypatch):
    """The bot, on the database above, on a fixed day."""
    app.helper.db = filled
    monkeypatch.setattr(
        "leistungsbot.handlers.statistik.leistungs_statistik.collect",
        lambda db, year: collect(db, year, today=TODAY),
    )
    return app


def test_the_group_gets_names(chat):
    support.send_command(
        chat,
        "/statistik",
        chat_id=support.LEISTUNGSCHAT_ID,
    )

    support.assert_no_dev_error(chat)
    support.assert_said(chat, "Leistungstage: 4 (3 normal, 1 Zusatz)")
    support.assert_said(chat, "2025: 1\n2026: 3")
    support.assert_said(chat, "1. Bar B 🌕🌕🌕🌕🌗 4.50 (1x bewertet)")
    support.assert_said(chat, "Rekord: 2 am 28.07.2026 in Bar A")
    support.assert_said(chat, "1. Alma: 2x")


def test_nobody_else_gets_names(chat):
    support.send_command(chat, "/statistik", chat_type="private")

    support.assert_said(chat, "Rekord: 2")
    support.assert_not_said(chat, "Alma")


def test_a_year(chat):
    support.send_command(chat, "/statistik 2025")

    support.assert_said(chat, "📊 Leistungsstatistik 2025\n")
    support.assert_not_said(chat, "Pro Joahr")
    support.assert_said(chat, "nu ned mitgschriebn")


def test_a_year_without_anything(chat):
    support.send_command(chat, "/statistik 1999")

    support.assert_said(chat, "Do gibts nu nix zum zöhn.")


@pytest.mark.parametrize("argument", ["heuer", "26", "2026 2025"])
def test_not_a_year(chat, argument):
    support.send_command(chat, f"/statistik {argument}")

    support.assert_said(chat, "Soi des a Joahr sei?")


def test_a_failure_is_reported(app):
    app.helper.db.cursor.side_effect = RuntimeError("no database")

    support.send_command(app, "/statistik")

    support.assert_said(app, "An error occurred")
