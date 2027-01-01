# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Sharing a location from any chat, with @<bot> <query> (#130)."""

from __future__ import annotations

from datetime import date
from datetime import timedelta
from types import SimpleNamespace

import pytest
import telebot

from tests import support


def ask(app, query, user_id=support.ADMIN_USER_ID):
    app.bot.answer_inline_query.reset_mock()
    app.bot.process_new_inline_query(
        [
            telebot.types.InlineQuery.de_json(
                {
                    "id": "q",
                    "from": {
                        "id": user_id,
                        "is_bot": False,
                        "first_name": "T",
                    },
                    "query": query,
                    "offset": "",
                },
            ),
        ],
    )
    args, kwargs = app.bot.answer_inline_query.call_args
    return [r.to_dict() for r in args[1]], SimpleNamespace(**kwargs)


@pytest.fixture
def pubs(live):
    for name in ("Zum Öltank", "Bar A", "Bar B"):
        live.db.addLocation(f"place-{name}", name)
    live.db.addLeistungsTag(date(2026, 8, 4), "Bar A", 1, 2, 1)
    live.db.addLeistungsTag(date(2026, 9, 1), "Zum Öltank", 3, 4, 1)
    live.db.addLeistungsTag(date(2026, 10, 6), "Bar A", 5, 6, 1)
    return live


def test_a_location_is_a_venue(pubs):
    member = pubs.db.rememberMember(1, "Alma")
    assert member
    pubs.db.rateLocation("Bar A", 1, 4)

    (bar, other), options = ask(pubs, "bar")

    assert bar["type"] == "venue"
    assert bar["title"] == "Bar A"
    assert (bar["latitude"], bar["longitude"]) == (48.3, 14.28)
    assert bar["address"] == (
        "Adresse A · 2x do gwesn: 04.08.2026, 06.10.2026 · 4.00/5"
    )
    assert other["address"] == "Adresse A · do woan ma nu nie"
    assert options.cache_time <= 60
    assert options.is_personal


def test_umlauts_do_not_care_about_case(pubs):
    (found,), _ = ask(pubs, "öLT")
    assert found["title"] == "Zum Öltank"


def test_an_empty_query_shows_where_it_went_last(pubs):
    results, _ = ask(pubs, "")
    assert [r["title"] for r in results] == ["Bar A", "Zum Öltank"]


def test_what_is_still_to_come_is_no_visit(pubs):
    soon = date.today() + timedelta(days=3)
    pubs.db.addLeistungsTag(soon, "Bar B", 7, 8, 1)
    (found,), _ = ask(pubs, "bar b")
    assert found["address"] == "Adresse A · do woan ma nu nie"


def test_strangers_get_nothing_but_the_way_in(pubs):
    pubs.strangers.add(666)
    results, options = ask(pubs, "bar", user_id=666)
    assert results == []
    assert options.button.start_parameter == "beitreten"


def test_telegram_takes_fifty(pubs):
    for i in range(60):
        pubs.db.addLocation(f"x{i}", f"Huette {i}")
    results, _ = ask(pubs, "huette")
    assert len(results) == 50


def test_an_error_does_not_end_the_bot(pubs, monkeypatch, caplog):
    def broken():
        raise RuntimeError("na")

    monkeypatch.setattr(pubs.db, "getVisits", broken)
    pubs.bot.process_new_inline_query(
        [
            telebot.types.InlineQuery.de_json(
                {
                    "id": "q",
                    "from": {"id": 1, "is_bot": False, "first_name": "T"},
                    "query": "",
                    "offset": "",
                },
            ),
        ],
    )
    assert "inline query" in caplog.text
