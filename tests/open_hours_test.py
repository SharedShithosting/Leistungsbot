# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""What google says about opening hours, and what the bot makes of it."""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pytest

from leistungsbot.google_place import Openness
from leistungsbot.google_place import Places

TUESDAY = date(2027, 1, 5)
SUNDAY = date(2027, 1, 3)

#: How google describes a place that never closes
AROUND_THE_CLOCK = [{"open": {"day": 0, "time": "0000"}}]


def until(time: str, day: int = 2) -> list[dict]:
    """Open on tuesday from noon"""
    return [
        {
            "open": {"day": 2, "time": "1200"},
            "close": {"day": day, "time": time},
        },
    ]


def check(periods: list[dict], day: date) -> Openness:
    places = Places.__new__(Places)
    places.gmaps = MagicMock()
    places.gmaps.place.return_value = {
        "status": "OK",
        "result": {
            "opening_hours": {"periods": periods, "weekday_text": ["Di: x"]},
        },
    }
    openness, text = places.checkOpenHours("place-a", day)
    assert text == "Di: x"
    return openness


@pytest.mark.parametrize("day", [SUNDAY, TUESDAY])
def test_a_place_that_never_closes_is_open(day):
    assert check(AROUND_THE_CLOCK, day) is Openness.OPEN


@pytest.mark.parametrize(
    "periods, expected",
    [
        (until("2300"), Openness.OPEN),
        (until("0200", day=3), Openness.OPEN),
        (until("2000"), Openness.SHORT),
        (until("1500"), Openness.CLOSED),
        ([], Openness.CLOSED),
    ],
)
def test_ordinary_opening_hours(periods, expected):
    assert check(periods, TUESDAY) is expected
