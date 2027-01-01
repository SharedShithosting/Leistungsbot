# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""What the bot does with the votes: who is reminded, who showed up, who is
asked for a rating, and what it all adds up to."""

from __future__ import annotations

from datetime import date
from datetime import timedelta
from unittest.mock import MagicMock

import pytest
import schedule as schedule_module
from telebot.apihelper import ApiTelegramException

from leistungsbot import leistungs_config as lc
from leistungsbot import leistungs_punkte
from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.BotScheduler import Scheduler
from leistungsbot.leistungs_statistik import collect
from tests import support

ALMA, BERTL, CILLI = 1, 2, 3
TODAY = date.today()
YESTERDAY = TODAY - timedelta(days=1)


def add(db, when, poll, name="Bar A", type=LeistungsTyp.NORMAL, **votes):
    """A leistungstag and its votes, `alma=True` being a yes"""
    if not db.getLocationKey(name):
        db.addLocation(f"place-{name}", name)
    key = db.addLeistungsTag(when, name, 555, 554, int(type), poll)
    for user, (voter, coming) in enumerate(votes.items(), 1):
        if coming is not None:
            db.recordVote(poll, user, voter.title(), coming)
    return key


@pytest.fixture
def jobs(live, monkeypatch):
    """The scheduler of the live bot, without its thread"""
    schedule_module.clear()
    monkeypatch.setattr(Scheduler, "run_continuously", MagicMock())
    live.bot.get_me.return_value = MagicMock(username="leistungsbot")
    yield Scheduler(live.bot, live.helper)
    schedule_module.clear()


def unreachable(*chats):
    """Telegram refuses a private message to whoever never wrote first"""

    def send_message(chat_id, *args, **kwargs):
        if chat_id in chats:
            raise ApiTelegramException(
                "sendMessage",
                "",
                {"error_code": 403, "description": "Forbidden"},
            )

    return send_message


def messages(app, chat_id) -> list[str]:
    return [
        call.args[1]
        for call in app.bot.send_message.call_args_list
        if call.args[0] == chat_id
    ]


# --- reminding (#115) ---------------------------------------------------


@pytest.fixture
def upcoming(live):
    """Alma, Bertl and Cilli voted before, only Alma did this time"""
    add(
        live.db,
        TODAY - timedelta(days=7),
        "p1",
        alma=True,
        bertl=True,
        cilli=False,
    )
    return add(live.db, TODAY + timedelta(days=2), "p2", alma=True)


def test_only_those_who_did_not_vote_are_mentioned(live, jobs, upcoming):
    jobs.send_reminder()

    (text,) = messages(live, support.LEISTUNGSCHAT_ID)
    assert "Übermorgen" in text
    assert '<a href="tg://user?id=2">Bertl</a>' in text
    assert "Cilli" in text
    assert "Alma" not in text


def test_a_retracted_vote_is_missing_again(live, jobs, upcoming):
    live.db.recordVote("p2", ALMA, "Alma", None)

    jobs.send_reminder()

    assert "Alma" in messages(live, support.LEISTUNGSCHAT_ID)[0]


def test_nobody_left_means_no_reminder(live, jobs, upcoming):
    live.db.recordVote("p2", BERTL, "Bertl", False)
    live.db.setMemberLeft(CILLI, True)

    jobs.send_reminder()

    assert messages(live, support.LEISTUNGSCHAT_ID) == []


def test_sendreminder_says_that_nobody_is_left(live, upcoming):
    live.db.recordVote("p2", BERTL, "Bertl", False)
    live.db.recordVote("p2", CILLI, "Cilli", False)
    support.send_command(live, "/sendreminder")

    support.press(live, {"🍻open": upcoming})

    support.assert_said(live, "scho olle obgstimmt")
    assert messages(live, support.LEISTUNGSCHAT_ID) == []


def test_the_first_recorded_poll_reminds_everybody(live, jobs):
    """Until then the bot only knows the people who already voted"""
    add(live.db, TODAY + timedelta(days=2), "p1", alma=True)

    jobs.send_reminder()

    assert len(messages(live, support.LEISTUNGSCHAT_ID)) == 1


def test_a_name_cannot_smuggle_markup_in(live, jobs, upcoming):
    live.db.rememberMember(BERTL, "<b>Bertl")

    jobs.send_reminder()

    assert "&lt;b&gt;Bertl" in messages(live, support.LEISTUNGSCHAT_ID)[0]


# --- the reservation (#121) ---------------------------------------------


@pytest.fixture
def tomorrow(live):
    key = add(
        live.db,
        TODAY + timedelta(days=1),
        "p1",
        alma=True,
        bertl=True,
        cilli=False,
    )
    live.db.closeLeistungstag(key)
    return key


def test_the_reservation_knows_how_many(live, jobs, tomorrow, monkeypatch):
    jobs.send_reservation()
    assert "Tisch für 2" in messages(live, support.LEISTUNGSADMIN_ID)[0]

    monkeypatch.setitem(lc.config, "reservation_margin", 1)
    jobs.send_reservation()
    assert "Tisch für 3" in messages(live, support.LEISTUNGSADMIN_ID)[1]


def test_without_votes_there_is_no_number(live, jobs):
    key = add(live.db, TODAY + timedelta(days=1), None)
    live.db.closeLeistungstag(key)

    jobs.send_reservation()

    assert "Tisch für" not in messages(live, support.LEISTUNGSADMIN_ID)[0]


def test_a_missing_phone_number_is_left_out(live, jobs, tomorrow):
    live.db.cursor().execute('UPDATE "locations" SET "phone" = NULL;')

    jobs.send_reservation()

    assert "None" not in messages(live, support.LEISTUNGSADMIN_ID)[0]


def test_reserved_tells_the_chat_and_ends_the_nagging(live, jobs, tomorrow):
    jobs.send_reservation()
    button = support.callback_payloads(support.last_markup(live))[0]

    support.press(live, button)
    jobs.send_reservation()

    assert "reserviert" in messages(live, support.LEISTUNGSCHAT_ID)[0]
    assert len(messages(live, support.LEISTUNGSADMIN_ID)) == 1


def test_pressing_reserved_twice_tells_the_chat_once(live, tomorrow):
    support.press(live, {"🍻reserved": [tomorrow, 1]})
    support.press(live, {"🍻reserved": [tomorrow, 1]})

    assert len(messages(live, support.LEISTUNGSCHAT_ID)) == 1


# --- who was really there (#122) ----------------------------------------


@pytest.fixture
def evening(live):
    return add(
        live.db,
        YESTERDAY,
        "p1",
        alma=True,
        bertl=True,
        cilli=False,
    )


def came(db, key) -> list[str]:
    return [m["name"] for m in db.getAttendance(key) if m["came"]]


def test_nobody_answering_leaves_the_votes(live, jobs, evening):
    jobs.ask_for_no_shows()

    labels = support.button_labels(support.last_markup(live))
    assert labels == ["✅ Alma", "✅ Bertl", "➕ Wer aundra woa do", "Fertig"]
    assert came(live.db, evening) == ["Alma", "Bertl"]


def test_marking_and_unmarking(live, evening):
    support.send_command(live, "/noshow")
    support.press(live, {"🍻noshow": [evening, BERTL]})

    assert came(live.db, evening) == ["Alma"]
    assert live.db.getParticipants(evening) == [[ALMA]]
    assert collect(live.db).attendance.average == 1
    edited = live.bot.edit_message_reply_markup.call_args.kwargs
    assert "❌ Bertl" in support.button_labels(edited["reply_markup"])

    support.press(live, {"🍻noshow": [evening, BERTL]})
    assert came(live.db, evening) == ["Alma", "Bertl"]
    support.assert_no_dev_error(live)


def test_somebody_came_without_saying_so(live, evening):
    support.press(live, {"🍻noshow_more": evening})
    edited = live.bot.edit_message_reply_markup.call_args.kwargs
    assert "➕ Cilli" in support.button_labels(edited["reply_markup"])

    support.press(live, {"🍻noshow": [evening, CILLI]})

    assert came(live.db, evening) == ["Alma", "Bertl", "Cilli"]


def test_done_is_logged_and_takes_the_keyboard_away(live, evening):
    support.press(live, {"🍻noshow": [evening, BERTL]})
    support.press(live, {"🍻noshow_done": evening})

    (entry,) = live.db.getAdminLog(5)
    assert (entry["action"], entry["leistungstag"]) == ("noshow", evening)
    assert entry["details"] == {"no_show": ["Bertl"], "location": "Bar A"}
    assert "reply_markup" not in (
        live.bot.edit_message_reply_markup.call_args.kwargs
    )


def test_a_leistungstag_without_votes_is_not_asked_about(live, jobs):
    add(live.db, YESTERDAY, None)

    jobs.ask_for_no_shows()

    live.bot.send_message.assert_not_called()


def test_noshow_without_any_leistungstag(live):
    support.send_command(live, "/noshow")

    support.assert_said(live, "nu kan Leistungstag")


# --- asking for a rating (#73) ------------------------------------------


def test_everybody_who_came_is_asked_in_private(live, jobs, evening):
    live.db.setAttended(evening, BERTL, False)
    live.db.setAttended(evening, CILLI, True)

    jobs.ask_for_ratings()

    assert len(messages(live, ALMA)) == 1
    assert messages(live, BERTL) == []
    assert len(messages(live, CILLI)) == 1
    assert messages(live, support.LEISTUNGSCHAT_ID) == []


def test_who_rated_already_is_left_alone(live, jobs, evening):
    live.db.rateLocation("Bar A", ALMA, 4)

    jobs.ask_for_ratings()

    assert messages(live, ALMA) == []


def test_the_rest_gets_one_message_in_the_group(live, jobs, evening):
    live.bot.send_message.side_effect = unreachable(ALMA, BERTL)

    jobs.ask_for_ratings()

    (text,) = messages(live, support.LEISTUNGSCHAT_ID)
    assert "Alma" in text and "Bertl" in text
    markup = live.bot.send_message.call_args.kwargs["reply_markup"]
    assert markup.keyboard[0][0].url == (
        f"https://t.me/leistungsbot?start=rate_{evening}"
    )


def private(text):
    return support.make_message(
        text,
        chat_type="private",
        chat_id=support.ADMIN_USER_ID,
    )


def give_moons(app, count):
    """Presses the buttons under the last question for a rating"""
    buttons = support.callback_payloads(support.last_markup(app))
    wanted = [b for b in buttons if b.get("🍻stars", [0])[-1] == count]
    for data in (wanted[0], buttons[-1]):
        support.press(
            app,
            data,
            chat_type="private",
            chat_id=support.ADMIN_USER_ID,
        )


@pytest.mark.parametrize("way", ["button", "link"])
def test_both_ways_rate_the_leistungstag_asked_about(live, way):
    """And not the most recent normal one, as /rate_location does"""
    key = add(live.db, YESTERDAY, "p1", "Bar K", LeistungsTyp.KONKURENZ)
    add(live.db, YESTERDAY, "p2", "Bar A")
    live.helper.google.getPlaceInfo.return_value["name"] = "Bar K"

    if way == "button":
        support.press(
            live,
            {"🍻rate": key},
            chat_id=support.ADMIN_USER_ID,
            chat_type="private",
        )
    else:
        support.send(live, private(f"/start rate_{key}"))
    give_moons(live, 4)

    support.assert_no_dev_error(live)
    assert live.db.getAvgLocationRating("Bar K") == 4
    assert live.db.getAvgLocationRating("Bar A") == 0


@pytest.mark.parametrize("argument", ["rate_999", "rate_x", "rate_"])
def test_a_link_to_nothing_is_an_ordinary_start(live, argument):
    support.send(live, private(f"/start {argument}"))

    support.assert_said(live, "Heya")
    support.assert_no_dev_error(live)


def test_what_is_still_to_come_cannot_be_rated(live):
    key = add(live.db, TODAY + timedelta(days=1), "p1")

    support.send(live, private(f"/start rate_{key}"))

    support.assert_not_said(live, "Monde")


# --- points (#117) ------------------------------------------------------


@pytest.fixture
def season(real_db):
    """Three evenings in 2026: Alma at all of them, Bertl missed the last"""
    add(real_db, date(2026, 1, 6), "p1", "Bar A", alma=True, bertl=True)
    add(real_db, date(2026, 1, 13), "p2", "Bar B", alma=True, bertl=True)
    add(real_db, date(2026, 1, 20), "p3", "Bar C", alma=True, bertl=False)
    return real_db


def board(db, year=None):
    return leistungs_punkte.leaderboard(db, year, today=date(2026, 2, 1))


def test_points_for_coming_rating_and_suggesting(season):
    points = leistungs_punkte
    season.rateLocation("Bar A", BERTL, 3)
    season.cursor().execute(
        'UPDATE "locations" SET "added_by" = ? WHERE "name" = ?;',
        (BERTL, "Bar B"),
    )

    alma, bertl = board(season)

    assert (alma.name, alma.points) == ("Alma", 3 * points.ATTENDED)
    assert bertl.points == (
        2 * points.ATTENDED + points.RATED + points.SUGGESTED
    )


def test_a_streak_ends_with_the_evening_missed(season):
    assert [s.streak for s in board(season)] == [3, 0]


def test_every_location_of_a_year_is_a_badge(season):
    alma, bertl = board(season, 2026)

    assert alma.badges == ["Olle Lokale 2026"]
    assert bertl.badges == []
    assert board(season, 2025) == []


def test_ten_evenings_are_a_badge(real_db):
    for week in range(10):
        add(
            real_db,
            date(2025, 1, 7) + timedelta(weeks=week),
            f"p{week}",
            alma=True,
        )

    assert board(real_db)[0].badges == ["10 Leistungstage"]


def test_a_no_show_gets_nothing(season):
    season.setAttended(1, BERTL, False)

    assert board(season)[1].points == leistungs_punkte.ATTENDED


def test_a_member_without_history_is_not_ranked(season):
    season.rememberMember(9, "Neich")

    assert [s.name for s in board(season)] == ["Alma", "Bertl"]


def test_the_group_sees_everybody(live, evening):
    support.send_command(
        live,
        "/leaderboard",
        chat_id=support.LEISTUNGSCHAT_ID,
    )

    support.assert_said(live, "1. Alma: 10 Punkte")
    support.assert_said(live, "2. Bertl: 10 Punkte")


def test_elsewhere_you_only_see_yourself(live, evening):
    live.db.recordVote("p1", support.ADMIN_USER_ID, "Test", True)

    support.send_command(live, "/leaderboard")

    support.assert_said(live, "Du: 10 Punkte")
    support.assert_not_said(live, "Alma")


def test_an_empty_leaderboard(live):
    support.send_command(live, "/leaderboard 1999")

    support.assert_said(live, "nix zum zöhn")


# --- found in review ----------------------------------------------------


def test_rating_in_private_does_not_hijack_a_switcheroo(live):
    """Conversations are per chat, what is remembered is per person"""
    add(live.db, YESTERDAY - timedelta(days=7), "p0", "Bar A")
    rated = add(live.db, YESTERDAY, "p1", "Bar B")
    live.db.addLocation("place-C", "Bar C")

    support.send_command(live, "/switcheroo")
    support.send_command(live, "1")
    support.send(live, private(f"/start rate_{rated}"))
    support.send_command(live, "Bar C")
    give_moons(live, 4)

    support.assert_no_dev_error(live)
    support.assert_not_said(live, "WAHLBETRUG")
    names = [v["name"] for v in live.db.getVisits() if v["date"]]
    assert names == ["Bar C", "Bar B"]
    assert live.db.getAvgLocationRating("Bar B") == 4


def test_only_a_second_rating_is_called_out(live, evening):
    for _ in range(2):
        support.send(live, private(f"/start rate_{evening}"))
        give_moons(live, 4)

    support.assert_said(live, "WAHLBETRUG")
    assert (
        support.sent_texts(live).count(
            "WAHLBETRUG!! Du host schomoi obgstimmt.",
        )
        == 1
    )


def test_a_stranger_cannot_rate(live, evening):
    live.strangers.add(support.ADMIN_USER_ID)
    support.send(live, private(f"/start rate_{evening}"))
    give_moons(live, 1)

    support.assert_said(live, "nur für Leit ausm Leistungschat")
    assert live.db.getLocationRating(1) == (0, 0)
    assert len(live.db.getMembers()) == 3


def test_a_network_error_does_not_end_the_round(live, jobs, evening):
    def send_message(chat_id, *args, **kwargs):
        if chat_id == ALMA:
            raise OSError("timeout")

    live.bot.send_message.side_effect = send_message

    jobs.ask_for_ratings()

    assert len(messages(live, BERTL)) == 1
    assert "Alma" in messages(live, support.LEISTUNGSCHAT_ID)[0]


def test_moving_it_means_booking_again(live, tomorrow):
    live.db.addLocation("place-B", "Bar B")
    live.db.setReserved(tomorrow)

    live.db.switchLeistungstagLocation(tomorrow, 1, 2)

    assert live.db.setReserved(tomorrow)


def test_an_unchanged_keyboard_is_not_an_error(live, evening):
    live.bot.edit_message_reply_markup.side_effect = ApiTelegramException(
        "editMessageReplyMarkup",
        "",
        {
            "error_code": 400,
            "description": "Bad Request: message is not modified: same",
        },
    )

    support.press(live, {"🍻noshow": [evening, BERTL]})

    support.assert_no_dev_error(live)
    assert came(live.db, evening) == ["Alma"]


def test_an_old_button_does_not_reserve_the_new_place(live, jobs, tomorrow):
    jobs.send_reservation()
    old = support.callback_payloads(support.last_markup(live))[0]
    live.db.addLocation("place-B", "Bar B")
    live.db.switchLeistungstagLocation(tomorrow, 1, 2)

    support.press(live, old)

    assert messages(live, support.LEISTUNGSCHAT_ID) == []
    support.assert_said(live, "jetzt in Bar B")
    support.press(
        live,
        support.callback_payloads(support.last_markup(live))[0],
    )
    assert "Bar B" in messages(live, support.LEISTUNGSCHAT_ID)[0]


@pytest.mark.parametrize(
    "job",
    ["send_reminder", "send_reservation", "close_previous"],
)
def test_a_job_with_nothing_to_do_is_quiet(live, jobs, job):
    getattr(jobs, job)()

    assert support.sent_texts(live) == []


def test_a_double_tap_is_not_an_error(live, evening):
    live.bot.edit_message_reply_markup.side_effect = ApiTelegramException(
        "editMessageReplyMarkup",
        "",
        {
            "error_code": 400,
            "description": "Bad Request: message is not modified: same",
        },
    )

    support.press(live, {"🍻noshow_done": evening})

    support.assert_no_dev_error(live)
