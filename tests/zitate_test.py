# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""/zitat and /zitate: the lines of the evening (#127)."""

from __future__ import annotations

from datetime import date
from datetime import datetime

import pytest

from leistungsbot.handlers import zitate
from tests import support

ALMA = 1001
STRANGER = 2002
EVENING = datetime(2026, 8, 4, 22, 0)


@pytest.fixture
def chat(live):
    live.db.addLocation("place-a", "Bar A")
    live.key = live.db.addLeistungsTag(date(2026, 8, 4), "Bar A", 1, 2, 1)
    return live


def said(text="I trink nur ans", when=EVENING, message_id=77, **kwargs):
    message = support.message_payload(
        text,
        user_id=ALMA,
        chat_id=support.LEISTUNGSCHAT_ID,
        message_id=message_id,
        **kwargs,
    )
    message["from"]["first_name"] = "Alma"
    message["date"] = int(when.timestamp())
    return message


def command(app, text="/zitat", **kwargs):
    kwargs.setdefault("chat_id", support.LEISTUNGSCHAT_ID)
    return support.send_command(app, text, **kwargs)


def test_a_reply_saves_the_line(chat):
    command(chat, reply_to_message=said())

    (quote,) = chat.db.getQuotes(chat.key)
    assert quote["text"] == "I trink nur ans"
    assert (quote["user_id"], quote["name"]) == (ALMA, "Alma")
    assert quote["saved_by"] == support.ADMIN_USER_ID
    assert quote["said"] == EVENING
    support.assert_said(chat, "gmerkt")
    support.assert_no_dev_error(chat)


def test_saving_makes_nobody_a_member(chat):
    command(chat, reply_to_message=said())
    assert chat.db.getMembers() == []


def test_the_same_line_is_saved_once(chat):
    command(chat, reply_to_message=said())
    command(chat, reply_to_message=said())

    assert len(chat.db.getQuotes(chat.key)) == 1
    support.assert_said(chat, "scho")
    support.assert_no_dev_error(chat)


@pytest.mark.parametrize(
    "when, belongs",
    [
        (datetime(2026, 8, 5, 1, 30), True),
        (datetime(2026, 8, 5, 13, 0), False),
        (datetime(2026, 8, 4, 9, 0), True),
    ],
)
def test_the_evening_goes_on_after_midnight(chat, when, belongs):
    command(chat, reply_to_message=said(when=when))
    assert bool(chat.db.getQuotes(chat.key)) is belongs
    assert chat.db.getRandomQuote()


def test_a_picture_is_no_quote(chat):
    picture = said()
    del picture["text"]
    picture["photo"] = []
    command(chat, reply_to_message=picture)

    assert chat.db.getRandomQuote() is None
    support.assert_said(chat, "Nur Text")


def test_a_novel_is_no_quote(chat):
    command(chat, reply_to_message=said("x" * (zitate.MAX_LENGTH + 1)))
    assert chat.db.getRandomQuote() is None
    support.assert_said(chat, "z'lang")


def test_what_a_bot_says_is_no_quote(chat):
    message = said()
    message["from"]["is_bot"] = True
    command(chat, reply_to_message=message)
    assert chat.db.getRandomQuote() is None


def test_a_forwarded_line_is_not_put_into_the_wrong_mouth(chat):
    message = said()
    message["forward_origin"] = {
        "type": "hidden_user",
        "date": 1,
        "sender_user_name": "Bertl",
    }
    command(chat, reply_to_message=message)
    assert chat.db.getRandomQuote() is None
    support.assert_said(chat, "Original")


def test_an_anonymous_admin_is_quoted_as_the_group(chat):
    message = said()
    message["from"] = {"id": 1087968824, "is_bot": True, "first_name": "G"}
    message["sender_chat"] = {
        "id": support.LEISTUNGSCHAT_ID,
        "type": "supergroup",
        "title": "Leistungschat",
    }
    command(chat, reply_to_message=message)
    quote = chat.db.getRandomQuote()
    assert (quote["user_id"], quote["name"]) == (None, "Leistungschat")


def test_only_the_leistungschat_is_quoted(chat):
    command(chat, chat_id=support.GROUP_CHAT_ID, reply_to_message=said())
    assert chat.db.getRandomQuote() is None
    support.assert_no_dev_error(chat)


def test_without_a_reply_there_is_a_random_one(chat):
    command(chat, reply_to_message=said())
    chat.outbox.clear()
    command(chat)
    support.assert_said(chat, "„I trink nur ans“\nAlma, 04.08.2026")


def test_nothing_saved_yet(chat):
    command(chat)
    support.assert_said(chat, "nu kane")
    support.assert_no_dev_error(chat)


def test_strangers_do_not_read_along(chat):
    command(chat, reply_to_message=said())
    chat.outbox.clear()
    chat.strangers.add(STRANGER)

    command(chat, user_id=STRANGER, chat_id=STRANGER, chat_type="private")
    command(chat, "/zitate 1", chat_id=support.GROUP_CHAT_ID)

    support.assert_not_said(chat, "I trink")


def test_a_member_reads_them_in_private(chat):
    command(chat, reply_to_message=said())
    chat.outbox.clear()
    command(chat, chat_id=support.ADMIN_USER_ID, chat_type="private")
    support.assert_said(chat, "I trink")


def test_the_quotes_of_one_leistungstag(chat):
    command(chat, reply_to_message=said())
    command(chat, reply_to_message=said("Nu ans", message_id=78))
    chat.outbox.clear()

    command(chat, "/zitate 1")

    support.assert_said(chat, "Leistungstag 1: Bar A")
    support.assert_said(chat, "„I trink nur ans“ (Alma)")
    support.assert_said(chat, "„Nu ans“ (Alma)")


@pytest.mark.parametrize(
    "text, answer",
    [
        ("/zitate", "Nummer"),
        ("/zitate ans", "Nummer"),
        ("/zitate 99999999999999999999", "Nummer"),
        ("/zitate 9", "gibts ned"),
        ("/zitate 1", "nix Gscheits"),
    ],
)
def test_zitate_without_anything_to_show(chat, text, answer):
    command(chat, text)
    support.assert_said(chat, answer)
    support.assert_no_dev_error(chat)


def forget(app, user_id):
    command(app, reply_to_message=said())
    (data,) = support.callback_payloads(support.last_markup(app))
    support.press(
        app,
        data,
        user_id=user_id,
        chat_id=support.LEISTUNGSCHAT_ID,
    )


def test_the_author_takes_it_back(chat):
    chat.plebs.add(ALMA)
    forget(chat, ALMA)
    assert chat.db.getRandomQuote() is None
    chat.bot.edit_message_text.assert_called_once()
    support.assert_no_dev_error(chat)


def test_an_admin_takes_it_back(chat):
    forget(chat, support.ADMIN_USER_ID)
    assert chat.db.getRandomQuote() is None


def test_nobody_else_does(chat):
    chat.plebs.add(3003)
    forget(chat, 3003)
    assert chat.db.getRandomQuote()
    support.assert_said(chat, "Nur wer")
    chat.bot.edit_message_reply_markup.assert_not_called()


def test_pressing_twice_is_fine(chat):
    forget(chat, ALMA)
    support.press(chat, {"🍻unquote": 1}, user_id=ALMA)
    support.assert_no_dev_error(chat)


def test_the_history_has_those_without_a_number(chat):
    key = chat.db.addLeistungsTag(date(2026, 9, 1), "Bar A", 3, 4, 3)
    command(
        chat,
        reply_to_message=said("Zusatz!", when=datetime(2026, 9, 1, 22)),
    )
    chat.outbox.clear()
    private = {"chat_id": support.ADMIN_USER_ID, "chat_type": "private"}
    support.press(chat, {"🍻history": key}, **private)
    (data,) = support.callback_payloads(support.last_markup(chat))
    support.press(chat, data, **private)
    support.assert_said(chat, "„Zusatz!“ (Alma)")
    support.assert_no_dev_error(chat)

    chat.outbox.clear()
    chat.strangers.add(STRANGER)
    support.press(
        chat,
        data,
        user_id=STRANGER,
        chat_id=STRANGER,
        chat_type="private",
    )
    support.assert_not_said(chat, "Zusatz!")


def test_in_a_topic_zitat_is_still_a_random_one(chat):
    command(chat, reply_to_message=said())
    chat.outbox.clear()
    topic = said()
    del topic["text"]
    topic["forum_topic_created"] = {"name": "Bier", "icon_color": 1}
    command(chat, reply_to_message=topic)
    support.assert_said(chat, "„I trink nur ans“")


def test_a_purged_leistungstag_leaves_its_quotes(chat):
    command(chat, reply_to_message=said())
    chat.db.removeLeistungstag(chat.key)
    assert chat.db.getRandomQuote()["leistungstag"] is None
