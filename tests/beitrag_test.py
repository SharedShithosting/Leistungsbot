# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The membership fees: /bezahlt, /kassa and /meinbeitrag (#129)."""

from __future__ import annotations

from datetime import date
from datetime import datetime
from types import SimpleNamespace

import confuse
import pytest

from leistungsbot import beitrag
from leistungsbot import leistungs_config as lc
from leistungsbot.verein import Role
from tests import support

ALMA, BERTL = 1001, 1002
YEAR = date.today().year


@pytest.fixture
def kassa(live, monkeypatch):
    monkeypatch.setitem(lc.config, "membership_fee", "20")
    live.alma = live.db.rememberMember(ALMA, "Alma")
    live.bertl = live.db.rememberMember(BERTL, "Bertl")
    live.plebs |= {ALMA, BERTL}
    return live


def command(app, text, user_id=support.ADMIN_USER_ID, **kwargs):
    kwargs.setdefault("chat_id", user_id)
    kwargs.setdefault("chat_type", "private")
    app.outbox.clear()
    support.send_command(app, text, user_id=user_id, **kwargs)
    support.assert_no_dev_error(app)


def buttons(app):
    return support.callback_payloads(support.last_markup(app))


def press(app, data, user_id=support.ADMIN_USER_ID, message_id=1):
    app.outbox.clear()
    support.press(
        app,
        data,
        user_id=user_id,
        chat_id=user_id,
        chat_type="private",
        message_id=message_id,
    )
    support.assert_no_dev_error(app)


# --- money --------------------------------------------------------------


@pytest.mark.parametrize(
    "text, cents",
    [
        ("20", 2000),
        ("20,5", 2050),
        ("20.05", 2005),
        ("0,1", 10),
        ("20€", 2000),
        (12.5, 1250),
        (20, 2000),
    ],
)
def test_amounts_are_cents(text, cents):
    assert beitrag.to_cents(text) == cents


@pytest.mark.parametrize(
    "text",
    ["", "Alma", "-5", "0", "1,234", "1e3", "nan", "٣", "1000000", None],
)
def test_what_is_no_amount(text):
    assert beitrag.to_cents(text) is None


@pytest.mark.parametrize("fee", [20.5, "20,50", "20.5"])
def test_the_fee_survives_the_configuration(fee):
    found = confuse.Configuration("test", read=False)
    found.set({"membership_fee": fee})
    template = {"membership_fee": lc.template["membership_fee"]}
    assert beitrag.to_cents(found.get(template).membership_fee) == 2050
    found.set({"membership_fee": 20})
    assert beitrag.to_cents(found.get(template).membership_fee) == 2000


def test_amounts_are_readable():
    assert beitrag.euros(2005) == "20,05 €"


# --- recording ----------------------------------------------------------


def test_the_picker_records_the_fee(kassa):
    command(kassa, "/bezahlt")
    assert support.button_labels(support.last_markup(kassa)) == [
        "Alma",
        "Bertl",
    ]
    press(kassa, buttons(kassa)[0])

    support.assert_said(kassa, f"Alma hot 20,00 € fia {YEAR} zoiht")
    assert kassa.db.getPaid(YEAR) == {kassa.alma: 2000}
    (entry,) = kassa.db.getAdminLog(1)
    assert entry["action"] == "bezahlt"
    assert entry["details"]["member"] == "Alma"


def test_who_has_paid_is_not_offered_again(kassa):
    kassa.db.addPayment(kassa.alma, YEAR, 2000, 1, 2000)
    command(kassa, "/bezahlt")
    assert support.button_labels(support.last_markup(kassa)) == ["Bertl"]


def test_a_second_tap_does_not_pay_twice(kassa):
    command(kassa, "/bezahlt")
    data = buttons(kassa)[0]
    press(kassa, data)
    press(kassa, data)

    support.assert_said(kassa, "scho zoiht")
    assert kassa.db.getPaid(YEAR) == {kassa.alma: 2000}


def test_a_part_now_and_the_rest_later(kassa):
    command(kassa, "/bezahlt Alma 5,50")
    press(kassa, buttons(kassa)[0])
    support.assert_said(kassa, "14,50 € fehln nu")

    command(kassa, "/bezahlt alma")
    press(kassa, buttons(kassa)[0], message_id=2)
    assert kassa.db.getPaid(YEAR) == {kassa.alma: 2000}


def test_a_double_tap_on_a_part(kassa):
    command(kassa, "/bezahlt Alma 10")
    data = buttons(kassa)[0]
    press(kassa, data)
    press(kassa, data)
    support.assert_said(kassa, "Alma hob i scho")
    assert kassa.db.getPaid(YEAR) == {kassa.alma: 1000}


def test_two_names_on_the_same_list(kassa):
    """Two quick taps, before the list is gone"""
    command(kassa, "/bezahlt")
    for data in buttons(kassa):
        press(kassa, data)
    assert kassa.db.getPaid(YEAR) == {kassa.alma: 2000, kassa.bertl: 2000}


def test_the_log_has_no_amounts_for_the_group(kassa):
    command(kassa, "/bezahlt")
    press(kassa, buttons(kassa)[0])
    command(kassa, "/adminlog")
    support.assert_said(kassa, "20,00 €")
    command(
        kassa,
        "/adminlog",
        chat_id=support.LEISTUNGSCHAT_ID,
        chat_type="supergroup",
    )
    support.assert_said(kassa, "member: Alma")
    support.assert_not_said(kassa, "€")


def test_the_euro_sign_may_stand_alone(kassa):
    command(kassa, "/bezahlt Alma 10 €")
    press(kassa, buttons(kassa)[0])
    assert kassa.db.getPaid(YEAR) == {kassa.alma: 1000}


def test_a_late_payment_for_another_year(kassa):
    command(kassa, f"/bezahlt {YEAR - 1} @Bertl")
    press(kassa, buttons(kassa)[0])
    assert kassa.db.getPaid(YEAR - 1) == {kassa.bertl: 2000}
    assert kassa.db.getPaid(YEAR) == {}


def test_a_reply_picks_the_person(kassa):
    command(
        kassa,
        "/bezahlt 20",
        chat_id=support.LEISTUNGSCHAT_ID,
        chat_type="supergroup",
        reply_to_message=support.message_payload("do", user_id=ALMA),
    )
    support.assert_said(kassa, "Alma")
    assert kassa.db.getPaid(YEAR) == {kassa.alma: 2000}


def test_the_group_reads_no_amounts(kassa):
    group = {
        "chat_id": support.LEISTUNGSCHAT_ID,
        "chat_type": "supergroup",
    }
    command(
        kassa,
        "/bezahlt 5",
        reply_to_message=support.message_payload("do", user_id=ALMA),
        **group,
    )
    support.assert_not_said(kassa, "€")
    kassa.outbox.append(("x", (), {}))
    support.press(
        kassa,
        {"🍻unpaid": 1},
        chat_id=support.LEISTUNGSCHAT_ID,
        chat_type="supergroup",
    )
    support.assert_not_said(kassa, "€")
    assert kassa.db.getPaid(YEAR) == {}
    command(kassa, "/meinbeitrag", user_id=ALMA, **group)
    support.assert_said(kassa, "privat")
    support.assert_not_said(kassa, "€")


def test_a_name_counts_more_than_a_reply(kassa):
    command(
        kassa,
        "/bezahlt Alma 10",
        reply_to_message=support.message_payload("do", user_id=BERTL),
    )
    assert kassa.db.getPaid(YEAR) == {}
    press(kassa, buttons(kassa)[0])
    assert kassa.db.getPaid(YEAR) == {kassa.alma: 1000}


def test_a_topic_is_nobody_to_pay_for(kassa):
    """In a forum, every message answers the one that opened the topic"""
    topic = support.message_payload("", user_id=ALMA)
    del topic["text"]
    topic["forum_topic_created"] = {"name": "Kassa", "icon_color": 1}
    command(kassa, "/bezahlt", reply_to_message=topic)
    assert kassa.db.getPaid(YEAR) == {}
    assert len(buttons(kassa)) == 2


def test_a_reply_to_somebody_who_is_no_member(kassa):
    command(
        kassa,
        "/bezahlt",
        reply_to_message=support.message_payload("do", user_id=9),
    )
    support.assert_said(kassa, "ka Mitglied")


def test_the_group_does_not_see_who_owes(kassa):
    for text in ("/bezahlt", "/kassa"):
        command(
            kassa,
            text,
            chat_id=support.LEISTUNGSCHAT_ID,
            chat_type="supergroup",
        )
        support.assert_not_said(kassa, "Alma")
        support.assert_said(kassa, "privat")


def test_the_admin_group_does(kassa):
    command(
        kassa,
        "/kassa",
        chat_id=support.LEISTUNGSADMIN_ID,
        chat_type="supergroup",
    )
    support.assert_said(kassa, "Alma")


def test_nobody_of_that_name(kassa):
    command(kassa, "/bezahlt Sepp")
    support.assert_said(kassa, "find i neamd")


def test_a_mistake_is_taken_back(kassa):
    command(kassa, "/bezahlt")
    press(kassa, buttons(kassa)[0])
    undo = buttons(kassa)[0]
    press(kassa, undo)

    assert kassa.db.getPaid(YEAR) == {}
    support.assert_said(kassa, "zruckgnumma")
    assert kassa.db.getAdminLog(1)[0]["details"]["taken_back"] is True

    press(kassa, undo)
    support.assert_said(kassa, "gibts nimma")


def test_somebody_who_left_in_the_meantime(kassa):
    command(kassa, "/bezahlt")
    data = buttons(kassa)[0]
    kassa.db.setMemberLeft(kassa.alma, True)
    press(kassa, data)
    support.assert_said(kassa, "nimma dabei")
    assert kassa.db.getPaid(YEAR) == {}


# --- who may ------------------------------------------------------------


def test_plebs_may_not(kassa):
    for text in ("/bezahlt", "/kassa"):
        command(kassa, text, user_id=ALMA)
        support.assert_said(kassa, "nicht für den Pöbel")


def test_plebs_may_not_press_either(kassa):
    press(kassa, {"🍻paid": [kassa.alma, 2000, YEAR]}, user_id=ALMA)
    assert kassa.db.getPaid(YEAR) == {}
    key = kassa.db.addPayment(kassa.alma, YEAR, 2000, 1, 2000)
    press(kassa, {"🍻unpaid": key}, user_id=ALMA)
    assert kassa.db.getPaid(YEAR) == {kassa.alma: 2000}


@pytest.mark.parametrize("role", [Role.KASSIER, Role.KASSIER_STV])
def test_the_kassier_needs_not_be_an_admin(kassa, role):
    kassa.db.toggleRole(role, kassa.alma)
    command(kassa, "/bezahlt", user_id=ALMA)
    press(kassa, buttons(kassa)[1], user_id=ALMA)
    assert kassa.db.getPaid(YEAR) == {kassa.bertl: 2000}


# --- looking ------------------------------------------------------------


def test_kassa_lists_who_has_paid(kassa):
    left = kassa.db.rememberMember(1003, "Sepp")
    kassa.db.addPayment(kassa.alma, YEAR, 2000, 1, 2000)
    kassa.db.addPayment(kassa.bertl, YEAR, 500, 1, 2000)
    kassa.db.addPayment(left, YEAR, 2000, 1, 2000)
    kassa.db.setMemberLeft(left, True)

    command(kassa, "/kassa")

    (text,) = support.sent_texts(kassa)
    assert f"Kassa {YEAR}" in text
    assert "45,00 €" in text
    assert "Zoiht (2):\nAlma\nSepp" in text
    assert "Offen (1):\nBertl, 15,00 €" in text


def test_kassa_takes_a_year(kassa):
    command(kassa, "/kassa 2025")
    support.assert_said(kassa, "Kassa 2025")
    command(kassa, "/kassa Alma")
    support.assert_said(kassa, "Joahr")


def test_everybody_sees_their_own(kassa):
    command(kassa, "/meinbeitrag", user_id=ALMA)
    support.assert_said(kassa, "20,00 € offen")
    kassa.db.addPayment(kassa.alma, YEAR, 2000, 1, 2000)
    command(kassa, "/meinbeitrag", user_id=ALMA)
    support.assert_said(kassa, "ois zoiht")
    support.assert_not_said(kassa, "Bertl")


def test_no_member_no_fee(kassa):
    command(kassa, "/meinbeitrag", user_id=77)
    support.assert_said(kassa, "ka Mitglied")


def test_without_a_fee_there_is_nothing_to_pay(kassa, monkeypatch):
    for fee in (None, "gratis"):
        monkeypatch.setitem(lc.config, "membership_fee", fee)
        for text in ("/bezahlt", "/kassa", "/meinbeitrag"):
            command(kassa, text)
            support.assert_said(kassa, "ka Beitrag")


# --- the reminder -------------------------------------------------------


@pytest.fixture
def remind(kassa, monkeypatch):
    from leistungsbot import BotScheduler

    monkeypatch.setitem(lc.config, "fee_reminder", True)

    def run(now):
        clock = SimpleNamespace(now=lambda: now)
        monkeypatch.setattr(BotScheduler, "datetime", clock)
        kassa.outbox.clear()
        BotScheduler.Scheduler.remind_of_fees(
            SimpleNamespace(bot=kassa.bot, db=kassa.db, helper=kassa.helper),
        )
        return [a for name, a, _ in kassa.outbox if name == "send_message"]

    return run


def test_only_who_owes_is_reminded(kassa, remind):
    kassa.db.addPayment(kassa.alma, 2026, 2000, 1, 2000)
    ((user, text),) = remind(datetime(2026, 2, 1))
    assert user == BERTL
    assert "20,00 €" in text


@pytest.mark.parametrize("day", [datetime(2026, 1, 1), datetime(2026, 2, 2)])
def test_the_first_of_the_month_but_not_new_year(remind, day):
    assert remind(day) == []


def test_it_has_to_be_switched_on(remind, monkeypatch):
    monkeypatch.setitem(lc.config, "fee_reminder", False)
    assert remind(datetime(2026, 2, 1)) == []


def test_one_who_cannot_be_reached_costs_nobody_else(kassa, remind):
    send = kassa.bot.send_message.side_effect

    def picky(*args, **kwargs):
        if args[0] == ALMA:
            raise RuntimeError("blocked")
        return send(*args, **kwargs)

    kassa.bot.send_message.side_effect = picky
    ((user, _),) = remind(datetime(2026, 2, 1))
    assert user == BERTL
