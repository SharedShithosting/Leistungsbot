# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The leistungstag that takes two polls (#108, #113)."""

from __future__ import annotations

import threading
from datetime import date
from types import SimpleNamespace

import pytest
from telebot.apihelper import ApiTelegramException

from leistungsbot import leistungs_calendar
from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.nomination import default_year
from leistungsbot.nomination import options
from tests import support


def visit(name, last=date(2025, 5, 6), rating=None):
    return {"key": name, "name": name, "last": last, "rating": rating}


# --- the rule -----------------------------------------------------------


def test_an_empty_year_has_no_options():
    assert options([]) == []


def test_up_to_ten_stay_in_the_order_they_were_visited():
    visits = [visit(f"Bar {i}", date(2025, 1, 20 - i)) for i in range(10)]

    assert options(visits) == visits[::-1]


def test_more_than_ten_are_cut_by_rating_then_by_date():
    visits = [
        visit(f"Bar {i}", date(2025, 1, 1 + i), rating=3) for i in range(11)
    ]
    visits.append(visit("Best", date(2025, 1, 1), rating=5))
    visits.append(visit("Unrated", date(2025, 12, 1)))

    names = [option["name"] for option in options(visits)]

    assert len(names) == 10
    assert "Best" in names
    assert "Unrated" not in names
    # equally good, so the older ones have to go
    assert "Bar 0" not in names and "Bar 1" not in names
    assert "Bar 2" in names


def test_in_january_it_is_about_the_year_before():
    assert default_year(date(2026, 1, 31)) == 2025
    assert default_year(date(2026, 2, 1)) == 2026


# --- the nomination -----------------------------------------------------


def add(db, name, when, type=LeistungsTyp.NORMAL):
    if not db.getLocationKey(name):
        db.addLocation(f"place-{name}", name)
    db.addLeistungsTag(when, name, 1, 2, int(type))


@pytest.fixture
def year(live):
    add(live.db, "Bar A", date(2025, 3, 4))
    add(live.db, "Bar B", date(2025, 4, 1))
    add(live.db, "Bar A", date(2025, 5, 6))
    add(live.db, "Bar C", date(2024, 5, 7))
    add(live.db, "Bar C", date(2025, 6, 3), LeistungsTyp.JAHRES)
    return live


def result(app, *votes):
    app.bot.stop_poll.return_value = SimpleNamespace(
        options=[SimpleNamespace(voter_count=count) for count in votes],
    )


def test_the_poll_offers_every_location_of_the_year_once(year):
    support.send_command(year, "/jahrespoll 2025")

    support.assert_no_dev_error(year)
    chat_id, question, offered = year.bot.send_poll.call_args.args
    assert chat_id == support.LEISTUNGSCHAT_ID
    assert "2025" in question
    # the Jahresleistungstag itself went back to an old one
    assert offered == ["Bar B", "Bar A"]
    year.bot.pin_chat_message.assert_called_once()


def test_a_long_name_is_cut_to_what_telegram_takes(year):
    add(year.db, "x" * 150, date(2025, 7, 1))

    support.send_command(year, "/jahrespoll 2025")

    offered = year.bot.send_poll.call_args.args[2]
    assert max(len(option) for option in offered) == 100


@pytest.mark.parametrize("wanted", ["2024", "1999"])
def test_one_or_no_location_is_not_a_poll(year, wanted):
    support.send_command(year, f"/jahrespoll {wanted}")

    support.assert_said(year, "zwenig")
    year.bot.send_poll.assert_not_called()


def test_there_is_only_one_at_a_time(year):
    support.send_command(year, "/jahrespoll 2025")
    support.send_command(year, "/jahrespoll 2025")

    assert year.bot.send_poll.call_count == 1
    support.assert_said(year, "/close_jahrespoll")


@pytest.mark.parametrize("command", ["/jahrespoll", "/close_jahrespoll"])
def test_not_for_everybody(year, command):
    year.plebs.add(support.ADMIN_USER_ID)

    support.send_command(year, command)

    support.assert_said(year, "nicht für den Pöbel")


# --- and what comes out of it -------------------------------------------


def test_the_winner_becomes_a_jahresleistungstag(year):
    support.send_command(year, "/jahrespoll 2025")
    year.user_context.clear()  # as after a restart
    result(year, 2, 5)

    support.send_command(year, "/close_jahrespoll")

    support.assert_said(year, "Bar A: 5\nBar B: 2")
    (winner,) = support.callback_payloads(support.last_markup(year))
    support.press(year, winner)
    date_button = support.callback_payloads(support.last_markup(year))[0]
    support.press(year, date_button)
    publish = support.callback_payloads(support.last_markup(year))[-1]
    support.press(year, publish)

    support.assert_no_dev_error(year)
    latest = year.db.getMostRecentLeistungstag()
    assert latest["type"] == LeistungsTyp.JAHRES
    assert year.db.getLocationName(latest["location"]) == "Bar A"
    question = year.bot.send_poll.call_args.args[1]
    assert question.startswith("Jahresleistungstag")
    assert year.db.getHistoryCount(LeistungsTyp.JAHRES) == 2


def test_a_tie_is_for_the_admin_to_break(year):
    support.send_command(year, "/jahrespoll 2025")
    result(year, 3, 3)

    support.send_command(year, "/close_jahrespoll")

    support.assert_said(year, "Gleichstand")
    assert len(support.callback_payloads(support.last_markup(year))) == 2


def test_closing_again_offers_the_winner_again(year):
    """Whoever lost the button, or the bot before it was pressed"""
    support.send_command(year, "/jahrespoll 2025")
    result(year, 1, 0)
    support.send_command(year, "/close_jahrespoll")
    year.bot.send_message.reset_mock()

    support.send_command(year, "/close_jahrespoll")

    year.bot.stop_poll.assert_called_once()
    # the group has heard it already
    (call,) = year.bot.send_message.call_args_list
    assert call.args[0] == support.GROUP_CHAT_ID


def test_a_poll_somebody_closed_by_hand(year):
    """Telegram does not tell the votes then"""
    support.send_command(year, "/jahrespoll 2025")
    year.bot.stop_poll.side_effect = ApiTelegramException(
        "stopPoll",
        "",
        {"error_code": 400, "description": "poll has already been closed"},
    )

    support.send_command(year, "/close_jahrespoll")

    support.assert_said(year, "ned auslesn")
    assert len(support.callback_payloads(support.last_markup(year))) == 2


def test_a_network_error_leaves_the_poll_open(year):
    support.send_command(year, "/jahrespoll 2025")
    year.bot.stop_poll.side_effect = OSError("no network")
    support.send_command(year, "/close_jahrespoll")
    support.assert_said(year, "An error occurred")

    year.bot.stop_poll.side_effect = None
    result(year, 1, 0)
    support.send_command(year, "/close_jahrespoll")

    support.assert_said(year, "Bar B: 1")


def test_closing_without_one(live):
    support.send_command(live, "/close_jahrespoll")

    support.assert_said(live, "/jahrespoll")


def test_the_calendar_names_it():
    # leistungs-site picks its icon by this
    title = leistungs_calendar.TITLES[int(LeistungsTyp.JAHRES)]
    assert title == "Jahresleistungstag"


def test_closing_twice_at_once_keeps_the_votes(year):
    """Telegram gives them to whoever closes the poll first, and only once"""
    support.send_command(year, "/jahrespoll 2025")
    second_is_here, first_is_done = threading.Event(), threading.Event()

    def close():
        support.send_command(year, "/close_jahrespoll")

    second = threading.Thread(target=close)

    def stop_poll(*args):
        if threading.current_thread() is second:
            second_is_here.set()
            first_is_done.wait(5)
            raise ApiTelegramException(
                "stopPoll",
                "",
                {"error_code": 400, "description": "already been closed"},
            )
        second.start()
        second_is_here.wait(0.3)
        return SimpleNamespace(
            options=[SimpleNamespace(voter_count=n) for n in (2, 5)],
        )

    year.bot.stop_poll.side_effect = stop_poll
    close()
    first_is_done.set()
    second.join(5)

    options = year.db.getNomination()["options"]
    assert [option["votes"] for option in options] == [2, 5]


def test_an_old_rating_counts_as_five_at_most(year):
    year.db.rememberMember(support.ADMIN_USER_ID, "Alma")
    year.db.rateLocation("Bar A", support.ADMIN_USER_ID, 12)

    visited = year.db.getVisitedInYear(
        2025,
        int(LeistungsTyp.JAHRES),
        date(2026, 1, 1),
    )
    for locations in (visited, year.db.getVisits()):
        assert {v["rating"] for v in locations if v["name"] == "Bar A"} == {5}
