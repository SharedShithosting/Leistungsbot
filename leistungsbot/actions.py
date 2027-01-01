# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""What an admin can do, whether they ask for it in the chat or on a web page.

Each function does one thing, tells the leistungschat where that is part of
it, and writes the admin log. Whether somebody may do it is checked before,
and answering them is up to whoever calls.
"""

from __future__ import annotations

import logging
from datetime import date

from leistungsbot import adminlog
from leistungsbot import beitrag
from leistungsbot import leistungs_config as lc
from leistungsbot.rows import Leistungstag
from leistungsbot.rows import LeistungsTyp
from leistungsbot.rows import Location

#: What the admin log calls a published leistungstag: the command behind it
PUBLISHED_BY = {
    LeistungsTyp.NORMAL: "leistungspoll",
    LeistungsTyp.KONKURENZ: "konkurrenzpoll",
    LeistungsTyp.ZUSATZ: "zusatzpoll",
    LeistungsTyp.JAHRES: adminlog.JAHRESLEISTUNGSTAG,
}


def publish(
    helper,
    user,
    location: str,
    type: LeistungsTyp,
    when: date,
) -> None:
    """! Starts the poll for a leistungstag

    @param user Who wants it, anything with an `id` and a `full_name`
    """
    helper.send_leistungstag(
        lc.config["leistungschat_id"],
        location,
        type,
        when,
        False,
    )
    helper.log_action(
        user,
        PUBLISHED_BY[type],
        location=location,
        date=when.strftime(helper.dateformat),
    )


def remind(helper, user, leistungstag: Leistungstag) -> bool:
    """! @returns Whether there was anybody left to remind"""
    if not helper.remind(
        leistungstag,
        "Reminder. Morgen wird reserviert. Letzte Chance zum Abstimmen 🗳️",
    ):
        return False
    log_about(helper, user, "sendreminder", leistungstag)
    return True


def close(
    helper,
    user,
    leistungstag: Leistungstag,
    sneaky: bool = False,
) -> None:
    """! Ends the voting

    @param sneaky Without telling the leistungschat
    """
    chat_id = lc.config["leistungschat_id"]
    helper.db.closeLeistungstag(leistungstag.key)
    for undo in (helper.bot.stop_poll, helper.bot.unpin_chat_message):
        try:
            undo(chat_id, leistungstag.poll_id)
        except Exception:
            # stopped by hand, unpinned by hand, or gone
            logging.info("nothing to undo", exc_info=True)
    if not sneaky:
        helper.bot.send_message(
            chat_id,
            "Schluss, aus, vorbei die Wahl is glaufen und für de de abgstimmt haben is a Platzerl reserviert.",
            reply_to_message_id=leistungstag.poll_id,
        )
    log_about(
        helper,
        user,
        "sneaky_closepoll" if sneaky else "closepoll",
        leistungstag,
    )


def purge(helper, user, leistungstag: Leistungstag) -> bool:
    """! Removes a leistungstag, with its messages

    @returns Whether the messages are gone as well. Telegram only deletes the
             ones of the last two days.
    """
    # read now, there is nothing left to read afterwards
    location = helper.db.getLocationName(leistungstag.location)
    deleted = helper.purge_leistungstag(leistungstag.key)
    helper.log_action(
        user,
        "purge",
        leistungstag.key,
        location=location,
        date=leistungstag.date.strftime(helper.dateformat),
    )
    return deleted


def switch_location(
    helper,
    user,
    leistungstag: Leistungstag,
    location: Location,
) -> None:
    helper.db.switchLeistungstagLocation(
        leistungstag.key,
        leistungstag.location,
        location.key,
    )
    helper.log_action(
        user,
        "switcheroo",
        leistungstag.key,
        old=helper.db.getLocationName(leistungstag.location),
        new=location.name,
    )


def remove_location(helper, user, name: str) -> bool:
    """! Raises `sqlite3.IntegrityError` for one that is still in use

    @returns Whether there is a location of that name
    """
    if not helper.remove_location(name):
        return False
    helper.log_action(user, "remove_location", location=name)
    return True


def send_message(
    helper,
    user,
    text: str,
    leistungstag: Leistungstag | None,
) -> None:
    """! Says something in the leistungschat

    @param leistungstag Whose poll to reply to, if any
    """
    # line by line, a message may have more than one
    text = "\n".join(" ".join(line.split()) for line in text.splitlines())
    if leistungstag:
        helper.bot.send_message(
            lc.config["leistungschat_id"],
            text,
            reply_to_message_id=leistungstag.poll_id,
        )
    else:
        helper.bot.send_message(lc.config["leistungschat_id"], text)
    helper.log_action(
        user,
        "message",
        leistungstag.key if leistungstag else None,
        text=text,
    )


def backup(helper, user, chat_id) -> None:
    helper.send_backup(chat_id)
    helper.log_action(user, "backup")


def log_attendance(helper, user, leistungstag: Leistungstag) -> None:
    """! Writes down what the admins say about who was there"""
    attendance = helper.db.getAttendance(leistungstag.key)
    log_about(
        helper,
        user,
        "noshow",
        leistungstag,
        no_show=[
            m["name"] for m in attendance if m["coming"] and not m["came"]
        ],
        unannounced=[
            m["name"] for m in attendance if m["came"] and not m["coming"]
        ],
    )


def record_payment(
    helper,
    user,
    member: int,
    year: int,
    amount: int | None = None,
    button: str | None = None,
) -> tuple[int, int] | None:
    """! Writes down that a member paid their fee

    @param amount In cents, `None` for what is still missing
    @param button See `LeistungsDB.addPayment`
    @returns The key and the amount, or `None` if nothing was missing or the
             button has been pressed before
    """
    db = helper.db
    fee = beitrag.fee()
    amount = amount or fee - db.getPaid(year).get(member, 0)
    if amount <= 0:
        return None
    payment = db.addPayment(member, year, amount, user.id, fee, button)
    if payment is None:
        return None
    helper.log_action(
        user,
        "bezahlt",
        member=member_name(db, member),
        year=year,
        amount=beitrag.euros(amount),
    )
    return payment, amount


def take_back_payment(helper, user, key: int) -> dict | None:
    """! @returns The payment, or `None` if it is gone already"""
    db = helper.db
    payment = db.getPayment(key)
    if payment is None or not db.removePayment(key):
        return None
    helper.log_action(
        user,
        "bezahlt",
        member=member_name(db, payment["member"]),
        year=payment["period"],
        amount=beitrag.euros(payment["amount"]),
        taken_back=True,
    )
    return payment


def member_name(db, key: int) -> str:
    member = db.getMember(key)
    return member["name"] or f"#{member['user_id']}"


def log_about(
    helper,
    user,
    action: str,
    leistungstag: Leistungstag,
    **details,
) -> None:
    helper.log_action(
        user,
        action,
        leistungstag.key,
        location=helper.db.getLocationName(leistungstag.location),
        **details,
    )
