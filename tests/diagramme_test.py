# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The charts of /statistik, as images (#111)."""

from __future__ import annotations

import io
from datetime import date
from types import SimpleNamespace

import pytest
from PIL import Image

from leistungsbot import diagramme
from leistungsbot.google_place import Places
from leistungsbot.leistungs_statistik import RatedLocation
from leistungsbot.leistungs_statistik import visits
from tests import support


def size(png: bytes):
    image = Image.open(io.BytesIO(png))
    assert image.format == "PNG"
    return image.size


@pytest.fixture
def filled(live):
    for name in ("Bar A", "Bar $B$ 🍺"):
        live.db.addLocation(f"place-{name}", name)
    for day, name, kind in (
        (date(2025, 8, 5), "Bar A", 1),
        (date(2026, 8, 4), "Bar A", 1),
        (date(2026, 8, 11), "Bar $B$ 🍺", 3),
        (date(2026, 12, 1), "Bar A", 4),
    ):
        live.db.addLeistungsTag(day, name, 1, 2, kind)
    live.db.rememberMember(1, "Alma")
    live.db.rateLocation("Bar A", 1, 4)
    return live


def test_the_visits_of_a_year(filled):
    found = visits(filled.db, 2026, date(2026, 12, 1))
    assert [(v.name, v.date, v.type, v.rating, v.first) for v in found] == [
        ("Bar A", date(2026, 8, 4), 1, 4, False),
        ("Bar $B$ 🍺", date(2026, 8, 11), 3, None, True),
    ]
    assert (found[0].lat, found[0].lng) == (48.3, 14.28)
    assert len(visits(filled.db, None, date(2026, 12, 2))) == 4


def test_charts_are_pictures(filled):
    assert size(diagramme.per_year({2025: 1, 2026: 3}))[0] > 800
    best = [RatedLocation("Bar $B$ 🍺" * 9, 4.5, 2)]
    assert size(diagramme.top_rated(best))[0] > 800


def test_years_without_any_are_shown_as_such():
    figure = diagramme.per_year_figure({2023: 1, 2026: 3})
    assert [bar.get_height() for bar in figure.axes[0].patches] == [1, 0, 0, 3]


def test_the_map_of_google(filled):
    filled.google.staticMap.return_value = b"a map"
    found = visits(filled.db, None, date(2026, 9, 1))
    assert diagramme.pub_map(found, filled.google) == b"a map"
    (points,) = filled.google.staticMap.call_args.args
    assert points == [(48.3, 14.28)]  # both are at the same place


def test_without_google_it_is_drawn(filled):
    filled.google.staticMap.side_effect = RuntimeError("not enabled")
    found = visits(filled.db, None, date(2026, 9, 1))
    assert size(diagramme.pub_map(found, filled.google))[0] > 800


def test_googles_no_is_not_a_map(filled, monkeypatch):
    """The client hands back whatever was in the answer, a 403 included"""
    places = Places()
    monkeypatch.setattr(
        places.gmaps.session,
        "get",
        lambda *_, **__: SimpleNamespace(
            status_code=403,
            iter_content=lambda *_: iter([b"not authorized"]),
        ),
    )
    with pytest.raises(RuntimeError, match="not authorized"):
        places.staticMap([(48.3, 14.28)])


def test_statistik_comes_with_pictures(filled):
    filled.google.staticMap.side_effect = RuntimeError
    support.send_command(filled, "/statistik")
    (args,) = [a for n, a, _ in filled.outbox if n == "send_media_group"]
    assert args[0] == support.GROUP_CHAT_ID
    assert len(args[1]) == 3
    support.assert_no_dev_error(filled)


def test_a_broken_chart_does_not_cost_the_numbers(filled, monkeypatch):
    monkeypatch.setattr(diagramme, "per_year", lambda *_: 1 / 0)
    support.send_command(filled, "/statistik")
    support.assert_said(filled, "Leistungsstatistik")
    support.assert_no_dev_error(filled)


def test_a_single_picture_is_no_group(filled):
    filled.google.staticMap.return_value = b"a map"
    filled.db.cursor().execute('DELETE FROM "location_rating";')
    support.send_command(filled, "/statistik 2025")
    assert [n for n, _, _ in filled.outbox] == ["send_message", "send_photo"]
