# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
from __future__ import annotations

from datetime import date
from datetime import datetime

import pytest

from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.rows import Leistungstag
from leistungsbot.rows import Location


@pytest.fixture
def db(real_db):
    real_db.addLocation("place-a", "Bar A", 42)
    return real_db


def test_a_leistungstag_has_types(db):
    key = db.addLeistungsTag(date(2026, 8, 4), "Bar A", 555, 554, 2, "tg")

    assert db.getLeistungstag(key) == Leistungstag(
        key=key,
        location=1,
        date=date(2026, 8, 4),
        poll_id=555,
        venue_id=554,
        type=LeistungsTyp.KONKURENZ,
        telegram_poll_id="tg",
    )
    db.closeLeistungstag(key)
    assert db.getLeistungstag(key).closed is True


def test_the_numbered_one_knows_everything_too(db):
    key = db.addLeistungsTag(date(2026, 8, 4), "Bar A", 555, 554, 1, "tg")
    db.setReserved(key)

    assert db.getLeistungstagByNumber(1) == db.getLeistungstag(key)
    assert db.getLeistungstagByNumber(1).reserved is True
    assert db.getLeistungstagByNumber(2) is None


def test_a_location_has_types(db):
    found = db.getLocationInfo("Bar A")

    assert isinstance(found, Location)
    assert (found.key, found.name, found.place_id) == (1, "Bar A", "place-a")
    assert (found.visited, found.closed_down) == (False, False)
    assert found.added_by == 42
    assert isinstance(found.added_at, datetime)
    assert db.getLocationInfo("Bar Z") is None


def test_a_location_named_like_a_date_keeps_its_name(db):
    db.addLocation("place-b", "2026-01-01")

    assert db.getLocationInfoByKey(2).name == "2026-01-01"


def test_every_way_to_a_location_says_whether_it_was_visited(db):
    db.addLeistungsTag(date(2026, 8, 4), "Bar A", 555, 554, 1)

    assert [place.visited for place in db.getLocations()] == [True]
    assert db.getLocationInfoByKey(1).visited is True


def test_no_rows_are_an_empty_list(db):
    assert db.getOpenLeistungsTag() == []
    assert db.getHistory() == []
    assert db.getLeistungstageByDate(date(2026, 8, 4)) == []
