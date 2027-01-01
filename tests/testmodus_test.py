# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The testing mode: nothing that happens in it may reach the real world."""

from __future__ import annotations

import re
from datetime import date
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import telebot

from leistungsbot import leistungs_config as lc
from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.states import LeistungsState
from leistungsbot.testbot import MARK
from leistungsbot.testbot import TestBot
from leistungsbot.testbot import mark_buttons
from tests import support

ME = support.ADMIN_USER_ID
PRIVATE = {"chat_id": ME, "chat_type": "private"}
#: What only looks things up. Everything else changes something somewhere.
HARMLESS = {"get_chat_member", "get_chat_administrators", "get_me"}


def settle(app):
    """Waits for the sandboxes, they have threads of their own"""
    for sandbox in list(app.sandboxes.values()):
        sandbox.worker.submit(lambda: None).result(10)


def say(app, text, **kwargs):
    support.send_command(app, text, **{**PRIVATE, **kwargs})
    settle(app)


def push(app, data, **kwargs):
    call = support.press_raw(app, data, **{**PRIVATE, **kwargs})
    settle(app)
    return call


def buttons(app) -> dict[str, str]:
    return {
        b["text"]: b.get("callback_data")
        for b in support._buttons(support.last_markup(app))
    }


def calls(app, name):
    return [(args, kw) for n, args, kw in app.outbox if n == name]


def rows(db):
    return list(db.mydb.iterdump())


@pytest.fixture
def real(live):
    """The bot on a database that has one location and an open poll"""
    live.db.addLocation("place-a", "Bar A")
    live.db.addLocation("place-b", "Bar B")
    live.db.addLeistungsTag(
        date.today() + timedelta(days=3),
        "Bar A",
        555,
        554,
        LeistungsTyp.NORMAL,
        telegram_poll_id="real-poll",
    )
    ids = iter(range(9000, 9999))
    for name in (
        "send_message",
        "send_poll",
        "send_venue",
        "forward_message",
    ):
        record = getattr(live.bot, name).side_effect

        def send(*args, _record=record, **kwargs):
            _record(*args, **kwargs)
            number = next(ids)
            return SimpleNamespace(
                message_id=number,
                poll=SimpleNamespace(id=f"poll-{number}"),
            )

        getattr(live.bot, name).side_effect = send
    live.bot.reply_to = lambda message, text, **kwargs: live.bot.send_message(
        message.chat.id,
        text,
        **kwargs,
    )
    live.helper.calendar = MagicMock()
    live.db.subscribe(live.helper.calendar.on_change)
    yield live
    for sandbox in live.sandboxes.values():
        sandbox.close()


@pytest.fixture
def testing(real):
    """Somebody has the testing mode on, and nothing leaks out of it"""
    say(real, "/testmodus")
    support.assert_said(real, "Da Testmodus is au")
    before = rows(real.db)
    real.outbox.clear()
    yield real
    assert rows(real.db) == before
    real.helper.calendar.on_change.assert_not_called()
    for name, args, _kwargs in real.outbox:
        if name not in HARMLESS | {"answer_callback_query"}:
            chat = args[1] if name == "edit_message_text" else args[0]
            assert chat == ME, (name, args)


def publish(app) -> None:
    say(app, "/leistungspoll")
    say(app, "Bar B")
    day = next(v for k, v in buttons(app).items() if k != "Anderes Datum")
    push(app, day)
    push(app, buttons(app)["Jo"])


def test_a_poll_is_published_to_the_tester_only(testing):
    publish(testing)

    support.assert_no_dev_error(testing)
    support.assert_said(testing, "🧪 Leistungschat: de nächste Nachricht")
    support.assert_said(testing, "Hauma so veröffentlicht")
    copy = testing.sandboxes[ME].helper.db
    assert len(copy.getLeistungsTags()) == 2
    assert not calls(testing, "pin_chat_message")


def test_a_test_poll_takes_votes(testing):
    publish(testing)
    copy = testing.sandboxes[ME].helper.db
    (poll,) = [
        t
        for t in copy.getLeistungsTags()
        if t["telegram_poll_id"] != "real-poll"
    ]

    testing.bot.process_new_poll_answer(
        [
            SimpleNamespace(
                poll_id=poll["telegram_poll_id"],
                user=SimpleNamespace(id=ME, full_name="Alma"),
                voter_chat=None,
                option_ids=[0],
            ),
        ],
    )
    settle(testing)

    assert len(copy.getParticipants(poll["key"])) == 1


def test_closing_a_test_poll_closes_the_one_in_the_private_chat(testing):
    publish(testing)
    (sent,) = [
        t["poll_id"]
        for t in testing.sandboxes[ME].helper.db.getLeistungsTags()
        if t["poll_id"] != 555
    ]
    say(testing, "/closepoll")
    push(testing, buttons(testing)["Bar B"])

    assert calls(testing, "stop_poll") == [((ME, sent), {})]
    # the goodbye answers the poll, which is there
    assert [
        kw["reply_to_message_id"]
        for _args, kw in calls(testing, "send_message")
        if kw.get("reply_to_message_id")
    ] == [sent]


def test_a_real_poll_is_only_closed_in_the_copy(testing):
    say(testing, "/closepoll")
    push(testing, buttons(testing)["Bar A"])

    support.assert_no_dev_error(testing)
    support.assert_said(testing, "da Poll wurad zuagmocht")
    assert not calls(testing, "stop_poll")
    # message 555 of the private chat is something else entirely
    assert all(
        "reply_to_message_id" not in kw
        for _args, kw in calls(testing, "send_message")
    )
    copy = testing.sandboxes[ME].helper.db
    assert copy.getLeistungsTags()[0]["closed"] == 1


def test_purging_a_real_poll_deletes_no_message(testing):
    say(testing, "/purge")
    push(testing, buttons(testing)["NORMAL"])
    push(testing, buttons(testing)["1.Bar A"])
    push(testing, buttons(testing)["Weg damit"])

    support.assert_said(testing, "zack und weg ises")
    assert not calls(testing, "delete_message")
    assert not testing.sandboxes[ME].helper.db.getLeistungsTags()


def test_writing_to_the_admins(testing):
    say(testing, "/kontakt")
    say(testing, "Hallo", message_id=77)

    support.assert_said(testing, "🧪 Admin-Gruppn: de nächste Nachricht")
    ((args, _kw),) = calls(testing, "forward_message")
    assert args == (ME, ME, 77)


def test_what_fails_in_a_test_is_told_to_the_tester(testing, google):
    google.findPlace.side_effect = RuntimeError("kaputt")
    say(testing, "/add_location")
    say(testing, "Irgendwo")
    support.assert_said(testing, "🧪 Devs:")
    support.assert_said(testing, "kaputt")


def test_an_uncaught_exception_does_not_end_the_test(testing):
    sandbox = testing.sandboxes[ME]
    sandbox.run(MagicMock(side_effect=RuntimeError("kaputt")), None, None)
    support.assert_said(testing, "kaputt")
    testing.outbox.clear()
    say(testing, "/version")
    support.assert_said(testing, "LeistungsBot - ")


# ──────────────────────────── everybody else ────────────────────────────


def test_groups_and_others_still_talk_to_the_real_bot(real):
    say(real, "/testmodus")
    support.send_command(real, "/add_location")
    support.send_command(
        real,
        "/add_location",
        user_id=43,
        chat_id=43,
        chat_type="private",
    )
    assert support.state_of(real) == LeistungsState.searchLocation.name
    assert real.bot.get_state(43, 43) == LeistungsState.searchLocation.name
    assert real.sandboxes[ME].bot.get_state(ME, ME) is None


def test_conversations_are_kept_apart(testing):
    say(testing, "/leistungspoll")
    assert testing.bot.get_state(ME, ME) is None
    assert testing.sandboxes[ME].bot.get_state(ME, ME)


def test_real_votes_are_still_counted(real):
    say(real, "/testmodus")
    real.bot.process_new_poll_answer(
        [
            SimpleNamespace(
                poll_id="real-poll",
                user=SimpleNamespace(id=43, full_name="Berta"),
                voter_chat=None,
                option_ids=[0],
            ),
        ],
    )
    assert real.db.getParticipants(1)
    assert not real.sandboxes[ME].helper.db.getParticipants(1)


# ─────────────────────────────── on and off ─────────────────────────────


def test_only_in_private_and_only_for_admins(real):
    support.send_command(real, "/testmodus")
    support.assert_said(real, "Des geht nur privat")
    real.plebs.add(ME)
    say(real, "/testmodus")
    support.assert_said(real, "nicht für den Pöbel")
    assert not real.sandboxes


def test_it_ends_for_somebody_who_is_no_admin_anymore(real):
    say(real, "/testmodus")
    folder = real.sandbox_root() / str(ME)
    assert folder.exists()
    real.plebs.add(ME)
    say(real, "/testmodus@leistungsbot")
    support.assert_said(real, "Da Testmodus is aus")
    assert not real.sandboxes
    assert not folder.exists()


def test_old_test_buttons_do_nothing_afterwards(real):
    say(real, "/testmodus")
    say(real, "/purge")
    push(real, buttons(real)["NORMAL"])
    push(real, buttons(real)["1.Bar A"])
    purge = buttons(real)["Weg damit"]
    say(real, "/testmodus")
    push(real, purge)

    assert real.db.getLeistungstag(1)
    _args, kwargs = calls(real, "answer_callback_query")[-1]
    assert kwargs["show_alert"]


def test_real_buttons_do_nothing_while_testing(real):
    say(real, "/purge")
    push(real, buttons(real)["NORMAL"])
    push(real, buttons(real)["1.Bar A"])
    purge = buttons(real)["Weg damit"]
    say(real, "/testmodus")
    push(real, purge)

    assert real.db.getLeistungstag(1)
    assert real.sandboxes[ME].helper.db.getLeistungstag(1)
    args, _kwargs = calls(real, "answer_callback_query")[-1]
    assert "Der Knopf is echt" in args[1]


def test_it_stays_off_when_the_start_fails(real, monkeypatch):
    monkeypatch.setattr(
        real.db,
        "snapshot",
        MagicMock(side_effect=OSError("voi")),
    )
    say(real, "/testmodus")
    assert not real.sandboxes
    assert not (real.sandbox_root() / str(ME)).exists()


def test_after_a_restart_the_tester_is_told(real):
    folder = real.sandbox_root() / str(ME)
    folder.mkdir(parents=True)
    real.end_interrupted_tests()
    support.assert_said(real, "Testmodus is damit aus")
    assert not folder.exists()


def test_an_update_that_comes_too_late_is_dropped(real):
    say(real, "/testmodus")
    sandbox = real.sandboxes[ME]
    sandbox.close()
    sandbox.hand_over(MagicMock(), None)


# ──────────────────────────────── the bot ───────────────────────────────


def test_every_telegram_method_in_use_is_taken_care_of():
    """One that is missing would fail in a test, with a made up token."""
    used = set()
    for path in Path(lc.__file__).parent.rglob("*.py"):
        used |= set(re.findall(r"\bbot\.([a-z]\w*)\(", path.read_text()))
    local = {
        "add_custom_filter",
        "delete_state",
        "get_state",
        "set_state",
        "reply_to",  # goes through send_message
        "message_handler",
        "infinity_polling",
        "polling",
    }
    used = {u for u in used if not u.startswith("register_")} - local
    assert used - set(vars(TestBot)) == set()


def test_marked_buttons_still_fit(app):
    markup = mark_buttons(app.helper.unkown_location_button("🍺" * 40))
    for button in support._buttons(markup):
        assert button["callback_data"].startswith(MARK)
        assert len(button["callback_data"].encode()) <= 64


def test_other_keyboards_stay_as_they_are():
    keyboard = telebot.types.ReplyKeyboardRemove()
    assert mark_buttons(keyboard) is keyboard
    assert mark_buttons(None) is None


@pytest.fixture
def bot():
    return TestBot(MagicMock(), ME)


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("approve_chat_join_request", (43,)),
        ("unban_chat_member", (43,)),
        ("create_chat_invite_link", ()),
        ("pin_chat_message", (1,)),
        ("unpin_chat_message", (1,)),
        ("delete_message", (1,)),
        ("edit_message_reply_markup", (1,)),
        ("forward_message", (support.LEISTUNGSCHAT_ID, 1)),
    ],
)
def test_changes_elsewhere_are_only_described(bot, method, args):
    assert getattr(bot, method)(lc.config["leistungsadmin_id"], *args)
    ((name, called, _kwargs),) = bot.real.mock_calls
    assert name == "send_message"
    assert called[0] == ME
    assert "Admin-Gruppn" in called[1]


def test_editing_elsewhere_is_only_described(bot):
    bot.edit_message_text("neich", support.LEISTUNGSCHAT_ID, 1)
    bot.real.edit_message_text.assert_not_called()


def test_what_was_redirected_can_be_changed(bot):
    sent = bot.send_message(support.LEISTUNGSCHAT_ID, "servas")
    bot.delete_message(support.LEISTUNGSCHAT_ID, sent.message_id)
    bot.real.delete_message.assert_called_once_with(ME, sent.message_id)


def test_the_menu_is_left_alone(bot):
    assert bot.set_my_commands([])
    assert bot.delete_my_commands()
    assert not bot.real.mock_calls


def test_an_unknown_chat_goes_by_its_id(bot):
    bot.send_message(4711, "servas")
    assert "Chat 4711" in bot.real.send_message.call_args_list[0].args[1]
