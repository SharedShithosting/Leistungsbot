# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The two photos of every leistungstag (#125) and the chat's album (#126)."""

from __future__ import annotations

from datetime import date
from datetime import datetime
from types import SimpleNamespace

import pytest
import telebot

from leistungsbot import BotScheduler
from leistungsbot import leistungs_config as lc
from tests import support

ME = support.ADMIN_USER_ID
ALMA = 1001
EVENING = datetime(2026, 8, 4, 22, 0)


@pytest.fixture
def chat(live):
    live.db.addLocation("place-a", "Bar A")
    live.key = live.db.addLeistungsTag(date(2026, 8, 4), "Bar A", 1, 2, 1)
    return live


def picture(
    name="p1",
    chat_id=ME,
    document=False,
    when=EVENING,
    user_id=ME,
    message_id=5,
    mime="image/jpeg",
    **kwargs,
):
    payload = support.message_payload(
        "",
        user_id=user_id,
        chat_id=chat_id,
        chat_type="private" if chat_id > 0 else "supergroup",
        message_id=message_id,
        **kwargs,
    )
    del payload["text"]
    payload["date"] = int(when.timestamp())
    file = {"file_id": f"id-{name}", "file_unique_id": name}
    if document:
        payload["document"] = {**file, "mime_type": mime}
    else:
        small = {**file, "file_id": "small", "width": 9, "height": 9}
        payload["photo"] = [small, {**file, "width": 900, "height": 900}]
    return payload


def send(app, payload):
    support.send(app, telebot.types.Message.de_json(payload))
    support.assert_no_dev_error(app)


def offer(app, **kwargs):
    """Sends a picture and presses nothing yet"""
    payload = picture(**kwargs)
    send(app, payload)
    return payload, support.callback_payloads(support.last_markup(app))


def press(app, data, payload=None, user_id=ME, chat_id=ME):
    support.press(
        app,
        data,
        user_id=user_id,
        chat_id=chat_id,
        chat_type="private" if chat_id > 0 else "supergroup",
        reply_to_message=payload,
    )
    support.assert_no_dev_error(app)


def calls(app, *names):
    return [(n, a, k) for n, a, k in app.outbox if n in names]


def kinds(app):
    return [(p["kind"], p["file_id"]) for p in app.db.getPhotos(app.key)]


# --- the official two ---------------------------------------------------


def test_the_bot_asks_which_one_it_is(chat):
    offer(chat)
    support.assert_said(chat, "Bar A")
    labels = support.button_labels(support.last_markup(chat))
    assert labels == ["Gruppenfoto", "Unterschrift vom Koch", "Kans von beide"]


def test_both_reach_the_chat_with_a_caption(chat):
    payload, buttons = offer(chat)
    press(chat, buttons[0], payload)
    payload, buttons = offer(chat, name="p2", document=True)
    press(chat, buttons[1], payload)

    photo, file = calls(chat, "send_photo", "send_document")
    assert photo[1] == (support.LEISTUNGSCHAT_ID, "id-p1")
    assert (
        photo[2]["caption"] == "Gruppenfoto, Leistungstag 1: Bar A, 04.08.2026"
    )
    assert file[:2] == ("send_document", (support.LEISTUNGSCHAT_ID, "id-p2"))
    assert file[2]["caption"].startswith("Unterschrift vom Koch")
    assert kinds(chat) == [("gruppe", "id-p1"), ("unterschrift", "id-p2")]
    assert chat.db.getAdminLog(1)[0]["action"] == "foto"


def test_pressing_twice_posts_it_once(chat):
    payload, buttons = offer(chat)
    press(chat, buttons[0], payload)
    press(chat, buttons[0], payload)
    assert len(calls(chat, "send_photo")) == 1
    support.assert_said(chat, "hob i scho")


def test_a_better_one_replaces_the_first(chat):
    payload, buttons = offer(chat)
    press(chat, buttons[0], payload)
    payload, buttons = offer(chat, name="p2")
    label = support.button_labels(support.last_markup(chat))[0]
    assert label == "Gruppenfoto austauschn"
    press(chat, buttons[0], payload)
    assert kinds(chat) == [("gruppe", "id-p2")]


def test_neither_of_them(chat):
    payload, buttons = offer(chat)
    press(chat, buttons[2], payload)
    assert kinds(chat) == []
    assert not calls(chat, "send_photo")


def test_the_photo_was_deleted_in_the_meantime(chat):
    _, buttons = offer(chat)
    press(chat, buttons[0], None)
    support.assert_said(chat, "nuamoi")
    assert kinds(chat) == []


def test_the_leistungstag_was_purged_in_the_meantime(chat):
    payload, buttons = offer(chat)
    chat.db.removeLeistungstag(chat.key)
    press(chat, buttons[0], payload)
    support.assert_said(chat, "gibts nimma")
    assert not calls(chat, "send_photo")


def test_without_a_leistungstag(live):
    send(live, picture())
    support.assert_said(live, "Do woa nu kan Leistungstag")


def test_plebs_send_none(chat):
    chat.plebs.add(ME)
    send(chat, picture())
    support.assert_said(chat, "nicht für den Pöbel")
    press(chat, {"🍻foto": [chat.key, "gruppe"]}, picture())
    assert kinds(chat) == []


def test_a_pdf_is_no_photo(chat):
    send(chat, picture(document=True, mime="application/pdf"))
    assert chat.outbox == []


def test_the_admin_group_only_by_replying(chat):
    send(chat, picture(chat_id=support.LEISTUNGSADMIN_ID))
    assert chat.outbox == []
    chat.bot.get_me.return_value = SimpleNamespace(id=support.BOT_USER_ID)
    asked = support.message_payload("fehlt", user_id=support.BOT_USER_ID)
    asked["from"]["is_bot"] = True
    send(
        chat,
        picture(chat_id=support.LEISTUNGSADMIN_ID, reply_to_message=asked),
    )
    support.assert_said(chat, "Bar A")


def test_a_photo_for_another_conversation_stays_there(chat):
    support.send_command(chat, "/kontakt", chat_id=ME, chat_type="private")
    chat.outbox.clear()
    send(chat, picture())
    support.assert_not_said(chat, "Bar A")


# --- the reminder -------------------------------------------------------


@pytest.fixture
def ask(chat, monkeypatch):
    def run(now, days):
        clock = SimpleNamespace(now=lambda: now)
        monkeypatch.setattr(BotScheduler, "datetime", clock)
        chat.outbox.clear()
        BotScheduler.Scheduler.ask_for_photos(
            SimpleNamespace(bot=chat.bot, db=chat.db, helper=chat.helper),
            days,
        )
        return [a for _, a, _ in calls(chat, "send_message")]

    return run


def test_the_admins_are_asked_in_the_evening_and_the_day_after(ask):
    for now, days in ((EVENING, 0), (datetime(2026, 8, 5, 12, 30), 1)):
        ((to, text),) = ask(now, days)
        assert to == support.LEISTUNGSADMIN_ID
        assert "Gruppenfoto und Unterschrift vom Koch" in text


def test_only_what_is_missing(chat, ask):
    payload, buttons = offer(chat)
    press(chat, buttons[0], payload)
    ((_, text),) = ask(EVENING, 0)
    assert "Gruppenfoto" not in text
    payload, buttons = offer(chat, name="p2")
    press(chat, buttons[1], payload)
    assert ask(EVENING, 0) == []


# --- the album ----------------------------------------------------------


def post(app, name, when=EVENING, message_id=5, **kwargs):
    kwargs.setdefault("user_id", ALMA)
    send(
        app,
        picture(
            name,
            chat_id=support.LEISTUNGSCHAT_ID,
            when=when,
            message_id=message_id,
            **kwargs,
        ),
    )


@pytest.mark.parametrize(
    "when, collected",
    [
        (datetime(2026, 8, 4, 9, 0), True),
        (EVENING, True),
        (datetime(2026, 8, 5, 11, 59), True),
        (datetime(2026, 8, 5, 12, 1), False),
        (datetime(2026, 8, 3, 22, 0), False),
    ],
)
def test_photos_of_the_evening_are_collected(chat, when, collected):
    post(chat, "a", when)
    assert kinds(chat) == ([("album", "id-a")] if collected else [])
    assert chat.outbox == []


def test_when_the_evening_ends_is_configurable(chat, monkeypatch):
    monkeypatch.setitem(lc.config, "evening_ends", 3)
    post(chat, "a", datetime(2026, 8, 5, 4, 0))
    assert kinds(chat) == []


def test_two_in_a_row_belong_to_their_own(chat):
    other = chat.db.addLeistungsTag(date(2026, 8, 5), "Bar A", 3, 4, 1)
    post(chat, "a", datetime(2026, 8, 5, 1, 0))
    post(chat, "b", datetime(2026, 8, 5, 20, 0), message_id=6)
    assert kinds(chat) == [("album", "id-a")]
    assert [p["file_id"] for p in chat.db.getPhotos(other)] == ["id-b"]


def test_the_same_photo_once(chat):
    post(chat, "a")
    post(chat, "a", message_id=6)
    assert kinds(chat) == [("album", "id-a")]


def album(app, text="/album 1", **kwargs):
    app.outbox.clear()
    kwargs.setdefault("chat_id", support.LEISTUNGSCHAT_ID)
    support.send_command(app, text, **kwargs)
    support.assert_no_dev_error(app)


def test_the_album_comes_ten_at_a_time(chat):
    for i in range(13):
        post(chat, f"a{i}", message_id=i)
    album(chat)

    ((_, args, _),) = calls(chat, "send_media_group")
    assert args[0] == support.LEISTUNGSCHAT_ID
    assert [m.media for m in args[1]] == [f"id-a{i}" for i in range(10)]
    support.assert_said(chat, "10 von 13")

    (more,) = support.callback_payloads(support.last_markup(chat))
    chat.outbox.clear()
    press(chat, more, chat_id=support.LEISTUNGSCHAT_ID)
    ((_, args, _),) = calls(chat, "send_media_group")
    assert len(args[1]) == 3
    support.assert_not_said(chat, "von 13")


def test_files_and_photos_go_separately(chat):
    """Telegram takes no group of one, and no mixed one"""
    post(chat, "a", message_id=1)
    post(chat, "b", message_id=2)
    post(chat, "c", message_id=3, document=True)
    album(chat)
    ((_, group, _),) = calls(chat, "send_media_group")
    assert [m.media for m in group[1]] == ["id-a", "id-b"]
    ((_, single, _),) = calls(chat, "send_document")
    assert single[1] == "id-c"


def test_an_empty_album(chat):
    album(chat)
    support.assert_said(chat, "kane Fotos")
    album(chat, "/album 7")
    support.assert_said(chat, "gibts ned")
    album(chat, "/album")
    support.assert_said(chat, "Nummer")


def test_strangers_see_no_photos(chat):
    post(chat, "a")
    chat.strangers.add(9)
    album(chat, chat_id=9, user_id=9, chat_type="private")
    press(chat, {"🍻album": [chat.key, 0]}, user_id=9, chat_id=9)
    album(chat, chat_id=support.GROUP_CHAT_ID)
    press(
        chat,
        {"🍻album": [chat.key, 0]},
        chat_id=support.GROUP_CHAT_ID * -1,
    )
    assert not calls(chat, "send_photo", "send_media_group")


def forget(app, message_id=5, user_id=ALMA):
    app.outbox.clear()
    support.send_command(
        app,
        "/vergiss",
        user_id=user_id,
        chat_id=support.LEISTUNGSCHAT_ID,
        reply_to_message=picture(message_id=message_id, user_id=ALMA),
    )
    support.assert_no_dev_error(app)


def test_taking_a_photo_out(chat):
    chat.plebs |= {ALMA, 7}
    post(chat, "a")
    forget(chat, user_id=7)
    support.assert_said(chat, "Nur wer")
    assert kinds(chat)
    forget(chat)
    support.assert_said(chat, "ausm Album")
    assert kinds(chat) == []
    forget(chat)
    support.assert_said(chat, "ned im Album")


def test_an_admin_takes_out_any(chat):
    post(chat, "a")
    forget(chat, user_id=ME)
    assert kinds(chat) == []


def test_the_second_of_two_equal_photos(chat):
    post(chat, "p1", message_id=5)
    post(chat, "p1", message_id=6)
    forget(chat, message_id=6)
    assert kinds(chat) == []


def test_two_on_the_same_day(chat):
    chat.db.addLocation("place-b", "Bar B")
    other = chat.db.addLeistungsTag(date(2026, 8, 4), "Bar B", 3, 4, 2)
    payload, buttons = offer(chat)
    assert len(buttons) == 5
    wanted = {"🍻foto": [other, "gruppe"]}
    assert wanted in buttons
    assert "Gruppenfoto, Bar B" in support.button_labels(
        support.last_markup(chat),
    )
    press(chat, wanted, payload)
    assert kinds(chat) == []
    assert len(chat.db.getPhotos(other)) == 1


def test_the_one_from_yesterday_can_still_get_its_photos(chat):
    chat.db.addLeistungsTag(date(2026, 8, 5), "Bar A", 3, 4, 3)
    payload, buttons = offer(chat)
    assert len(buttons) == 5
    for kind in ("gruppe", "unterschrift"):
        payload, _ = offer(chat, name=kind)
        press(chat, {"🍻foto": [chat.key, kind]}, payload)
    _, buttons = offer(chat)
    assert len(buttons) == 3


def test_vergiss_needs_a_reply(chat):
    support.send_command(chat, "/vergiss", chat_id=support.LEISTUNGSCHAT_ID)
    support.assert_said(chat, "Antwort")


def test_the_history_leads_to_them(chat):
    press(chat, {"🍻history": chat.key})
    assert support.last_markup_or_none(chat) is None
    payload, buttons = offer(chat)
    press(chat, buttons[0], payload)
    post(chat, "a")

    press(chat, {"🍻history": chat.key})
    assert support.button_labels(support.last_markup(chat)) == ["📷 Fotos (2)"]
    chat.outbox.clear()
    press(chat, support.callback_payloads(_last(chat))[0])
    ((_, args, _),) = calls(chat, "send_media_group")
    assert args[1][0].caption.startswith("Gruppenfoto")


def _last(app):
    app.outbox.append(("x", (), {}))
    support.press(app, {"🍻history": app.key}, chat_id=ME, chat_type="private")
    return support.last_markup(app)


def test_purging_forgets_the_photos(chat):
    post(chat, "a")
    chat.db.removeLeistungstag(chat.key)
    assert chat.db.getPhotos(chat.key) == []
